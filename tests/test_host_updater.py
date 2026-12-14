import subprocess
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.mega_updater import Worker


def git(path, *args):
    return subprocess.run(["git", *args], cwd=path, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout.strip()


class FakeDockerWorker(Worker):
    def __init__(self, root):
        super().__init__(root, "synthetic")
        self.compose_calls = []
        self.fail_deploy = False

    def run(self, args, timeout=120):
        if args[0] == "docker":
            self.compose_calls.append(args)
            code = 1 if self.fail_deploy and "up" in args else 0
            return subprocess.CompletedProcess(args, code, "", "")
        return super().run(args, timeout)


class HostUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.origin = self.root / "origin.git"
        self.producer = self.root / "producer"
        self.checkout = self.root / "checkout"
        git(self.root, "init", "--bare", str(self.origin))
        git(self.root, "clone", str(self.origin), str(self.producer))
        for path in [self.producer]:
            git(path, "config", "user.name", "Synthetic")
            git(path, "config", "user.email", "synthetic@example.invalid")
        (self.producer / "file.txt").write_text("first")
        git(self.producer, "add", "file.txt")
        git(self.producer, "commit", "-m", "first")
        git(self.producer, "push", "-u", "origin", "HEAD")
        git(self.root, "clone", str(self.origin), str(self.checkout))
        git(self.checkout, "config", "user.name", "Synthetic")
        git(self.checkout, "config", "user.email", "synthetic@example.invalid")
        self.worker = FakeDockerWorker(self.checkout)

    def tearDown(self):
        self.tmp.cleanup()

    def advance_remote(self):
        (self.producer / "file.txt").write_text("second")
        git(self.producer, "commit", "-am", "second")
        git(self.producer, "push")
        return git(self.producer, "rev-parse", "HEAD")

    def test_no_update_does_not_restart_services(self):
        self.assertEqual(self.worker.deploy(), "unchanged")
        self.assertEqual(self.worker.compose_calls, [])

    def test_fast_forward_builds_and_checks_services(self):
        target = self.advance_remote()
        self.assertEqual(self.worker.deploy(), "updated")
        self.assertEqual(git(self.checkout, "rev-parse", "HEAD"), target)
        self.assertIn(["docker", "compose", "--project-name", "synthetic", "up", "-d", "--build"], self.worker.compose_calls)
        self.assertTrue(any("frontend" in call and "wget" in call for call in self.worker.compose_calls))

    def test_dirty_checkout_is_never_changed(self):
        self.advance_remote()
        before = git(self.checkout, "rev-parse", "HEAD")
        (self.checkout / "local.txt").write_text("keep")
        self.assertEqual(self.worker.deploy(), "dirty")
        self.assertEqual(git(self.checkout, "rev-parse", "HEAD"), before)
        self.assertEqual((self.checkout / "local.txt").read_text(), "keep")
        self.assertEqual(self.worker.compose_calls, [])

    def test_diverged_checkout_is_never_reset(self):
        self.advance_remote()
        (self.checkout / "local.txt").write_text("local commit")
        git(self.checkout, "add", "local.txt")
        git(self.checkout, "commit", "-m", "local")
        before = git(self.checkout, "rev-parse", "HEAD")
        self.assertEqual(self.worker.deploy(), "diverged")
        self.assertEqual(git(self.checkout, "rev-parse", "HEAD"), before)
        self.assertEqual(self.worker.compose_calls, [])

    def test_failed_deployment_is_not_reported_as_success(self):
        self.advance_remote()
        self.worker.fail_deploy = True
        self.assertEqual(self.worker.deploy(), "deploy")

    def test_worker_commands_use_checkout_directory(self):
        result = self.worker.run([sys.executable, "-c", "import os; print(os.getcwd())"])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(Path(result.stdout.strip()), self.checkout.resolve())


class InstallerTests(unittest.TestCase):
    def test_installer_creates_supervised_service_for_compose_project(self):
        from unittest.mock import patch
        from scripts import install_updater
        with tempfile.TemporaryDirectory() as temp:
            calls = []

            def fake_run(args, **kwargs):
                calls.append(args)
                if args[:3] == ["docker", "compose", "config"]:
                    return subprocess.CompletedProcess(args, 0, '{"name":"synthetic-project"}', "")
                return subprocess.CompletedProcess(args, 0, "", "")

            with patch.object(install_updater.Path, "home", return_value=Path(temp)), \
                    patch.object(install_updater.shutil, "which", return_value="/usr/bin/python3"), \
                    patch.object(install_updater.subprocess, "run", side_effect=fake_run):
                self.assertEqual(install_updater.main(), 0)
            files = list((Path(temp) / ".config/systemd/user").glob("*.service"))
            self.assertEqual(len(files), 1)
            unit = files[0].read_text()
            self.assertIn('"--project" "synthetic-project"', unit)
            self.assertIn("Restart=always", unit)
            self.assertNotIn("WorkingDirectory=", unit)
            self.assertIn(["systemctl", "--user", "enable", "--now", files[0].name], calls)

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze not available")
    def test_generated_unit_passes_real_systemd_validation(self):
        from unittest.mock import patch
        from scripts import install_updater
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "home"
            root = Path(temp) / "repo with spaces %value"
            scripts = root / "scripts"
            scripts.mkdir(parents=True)
            shutil.copy(Path(install_updater.__file__).with_name("mega_updater.py"), scripts / "mega_updater.py")
            fake_file = scripts / "install_updater.py"
            def fake_run(args, **kwargs):
                return subprocess.CompletedProcess(args, 0, '{"name":"synthetic-project"}' if args[0] == 'docker' else '', '')
            with patch.object(install_updater, "__file__", str(fake_file)), \
                    patch.object(install_updater.Path, "home", return_value=home), \
                    patch.object(install_updater.shutil, "which", return_value=sys.executable), \
                    patch.object(install_updater.subprocess, "run", side_effect=fake_run):
                self.assertEqual(install_updater.main(), 0)
            unit, = (home / ".config/systemd/user").glob("*.service")
            result = subprocess.run(["systemd-analyze", "verify", str(unit)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_systemd_arguments_escape_special_characters(self):
        from scripts.install_updater import quote
        self.assertEqual(quote('/tmp/a b/%x"'), '"/tmp/a b/%%x\\\""')
        with self.assertRaises(ValueError):
            quote('bad\npath')


if __name__ == "__main__":
    unittest.main()
