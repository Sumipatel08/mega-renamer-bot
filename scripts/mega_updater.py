#!/usr/bin/env python3
"""Host-side worker for the owner-only Telegram /update command.

Run as the checkout owner with Git and Docker Compose access. MongoDB is reached
through `docker compose exec`; no Docker socket is mounted into the bot.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

ID = "compose-updater"


class Worker:
    def __init__(self, root, project=None):
        self.root = Path(root).resolve()
        self.compose = ["docker", "compose"] + (["--project-name", project] if project else [])
        self.db_name = None
        self.stop_heartbeat = threading.Event()

    def run(self, args, timeout=120):
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        return subprocess.run(args, cwd=self.root, env=env, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout, check=False)

    def database(self, expression):
        script = 'const c=db.getSiblingDB(' + json.dumps(self.db_name) + ').bot_updater; ' + expression
        result = self.run(self.compose + ["exec", "-T", "mongo", "mongosh", "--quiet", "--eval", script], 30)
        if result.returncode:
            raise RuntimeError("MongoDB command failed")
        return result.stdout.strip()

    def heartbeat(self):
        self.database('c.updateOne({_id:"compose-updater"}, {$set:{heartbeat_ms:Date.now()}, '
                      '$setOnInsert:{state:"idle",notified:true}}, {upsert:true});')

    def heartbeat_loop(self):
        while not self.stop_heartbeat.wait(5):
            try:
                self.heartbeat()
            except (OSError, subprocess.TimeoutExpired, RuntimeError):
                print("Updater heartbeat failed; will retry.", flush=True)

    def finish(self, request_id, result):
        self.database('c.updateOne({_id:"compose-updater",state:"running",request_id:' + json.dumps(request_id) +
                      '}, {$set:{state:"finished",result:' + json.dumps(result) + ',notified:false,requires_manual_repair:' + json.dumps(result in ("deploy", "unexpected")) + '}});')

    def recover_interrupted(self):
        # A restarted worker cannot know whether a previous deployment finished.
        self.database('c.updateOne({_id:"compose-updater",state:"running"}, '
                      '{$set:{state:"finished",result:"deploy",notified:false,requires_manual_repair:true}});')

    def claim(self):
        output = self.database('const r=c.findOneAndUpdate({_id:"compose-updater",state:"queued"}, '
                               '{$set:{state:"running"}}, {returnDocument:"after"}); print(JSON.stringify(r));')
        return json.loads(output.splitlines()[-1]) if output else None

    def deploy(self):
        status = self.run(["git", "status", "--porcelain", "--untracked-files=normal"])
        if status.returncode:
            return "unexpected"
        if status.stdout.strip():
            return "dirty"
        branch = self.run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"])
        if branch.returncode or not branch.stdout.strip():
            return "upstream"
        remote = self.run(["git", "config", "--get", f"branch.{branch.stdout.strip()}.remote"])
        upstream = self.run(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"])
        if remote.returncode or remote.stdout.strip() != "origin" or upstream.returncode:
            return "upstream"
        if self.run(["git", "fetch", "--no-tags", "origin"]).returncode:
            return "fetch"
        check_branch = self.run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"])
        if check_branch.returncode or check_branch.stdout.strip() != branch.stdout.strip():
            return "upstream"
        current = self.run(["git", "rev-parse", "HEAD"])
        target = self.run(["git", "rev-parse", "@{upstream}"])
        if current.returncode or target.returncode:
            return "upstream"
        if current.stdout.strip() == target.stdout.strip():
            return "unchanged"
        target_commit = target.stdout.strip()
        if self.run(["git", "merge-base", "--is-ancestor", "HEAD", target_commit]).returncode:
            return "diverged"
        if self.run(["git", "merge", "--ff-only", target_commit]).returncode:
            return "diverged"
        if self.run(self.compose + ["up", "-d", "--build"], timeout=None).returncode:
            return "deploy"
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            check = self.run(self.compose + ["exec", "-T", "bot", "python", "-c",
                "import json,urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/status',timeout=3))['running']"], 10)
            if check.returncode == 0:
                front = self.run(self.compose + ["exec", "-T", "frontend", "wget", "-q", "-O", "/dev/null", "http://127.0.0.1/"], 10)
                if front.returncode == 0:
                    return "updated"
            time.sleep(5)
        return "deploy"

    def serve(self, once=False):
        db = self.run(self.compose + ["exec", "-T", "bot", "python", "-c", "import os; print(os.environ['DB_NAME'])"])
        if db.returncode or not db.stdout.strip():
            raise RuntimeError("Cannot read the bot database name")
        self.db_name = db.stdout.strip()
        self.heartbeat()
        self.recover_interrupted()
        thread = threading.Thread(target=self.heartbeat_loop, daemon=True)
        thread.start()
        try:
            while True:
                request = self.claim()
                if request:
                    request_id = request.get("request_id", "")
                    if not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}", request_id):
                        # Do not execute work based on malformed database input.
                        self.database('c.updateOne({_id:"compose-updater",state:"running"}, '
                                      '{$set:{state:"finished",result:"unexpected",notified:false,requires_manual_repair:true}});')
                    else:
                        try:
                            result = self.deploy()
                        except (OSError, subprocess.TimeoutExpired, RuntimeError):
                            result = "unexpected"
                        self.finish(request_id, result)
                    # A supervisor restarts this worker to load the newly updated host code.
                    return
                if once:
                    return
                time.sleep(5)
        finally:
            self.stop_heartbeat.set()
            thread.join(timeout=35)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--project", default=None)
    parser.add_argument("--once", action="store_true", help="Poll once; intended for diagnostics")
    parser.add_argument("--ack-repair", action="store_true", help="Clear a finished uncertain update after manual repair")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    if args.ack_repair:
        try:
            worker = Worker(root, args.project)
            db = worker.run(worker.compose + ["exec", "-T", "bot", "python", "-c", "import os; print(os.environ['DB_NAME'])"])
            if db.returncode or not db.stdout.strip():
                raise RuntimeError("Bot unavailable")
            worker.db_name = db.stdout.strip()
            output = worker.database('const r=c.updateOne({_id:"compose-updater",state:"finished",requires_manual_repair:true}, '
                                     '{$set:{requires_manual_repair:false}}); print(JSON.stringify(r.matchedCount));')
            if not output or json.loads(output.splitlines()[-1]) != 1:
                print("No finished update needs repair acknowledgement.", file=sys.stderr)
                return 1
            print("Repair acknowledged. The updater can accept new requests.")
            return 0
        except (OSError, ValueError, subprocess.TimeoutExpired, RuntimeError):
            print("Could not acknowledge repair; check bot and MongoDB availability.", file=sys.stderr)
            return 1
    lock_dir = Path.home() / ".cache" / "mega-renamer-updater"
    lock_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = lock_dir / (hashlib.sha256(str(root).encode()).hexdigest() + ".lock")
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Updater already running for this checkout.", file=sys.stderr)
            return 1
        try:
            Worker(root, args.project).serve(once=args.once)
        except (OSError, ValueError, subprocess.TimeoutExpired, RuntimeError):
            print("Updater stopped; check Docker, Git, and MongoDB availability.", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
