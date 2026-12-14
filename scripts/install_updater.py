#!/usr/bin/env python3
"""Install a user-level systemd service for this checkout's updater."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


def quote(value):
    if "\n" in value or "\r" in value:
        raise ValueError("Paths with line breaks are not supported")
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'


def main():
    root = Path(__file__).resolve().parents[1]
    python = shutil.which("python3")
    if not python:
        print("python3 is required.", file=sys.stderr)
        return 1
    result = subprocess.run(["docker", "compose", "config", "--format", "json"], cwd=root, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        print("Could not read Compose config. Check Docker and backend/.env.", file=sys.stderr)
        return 1
    try:
        project = json.loads(result.stdout)["name"]
        unit_dir = Path.home() / ".config" / "systemd" / "user"
        unit_dir.mkdir(parents=True, exist_ok=True)
        name = "mega-renamer-updater-" + hashlib.sha256(str(root).encode()).hexdigest()[:12] + ".service"
        command = " ".join(map(quote, [python, str(root / "scripts/mega_updater.py"), "--root", str(root), "--project", project]))
        # The worker passes its absolute checkout path as cwd to Git and Compose.
        # WorkingDirectory= does not parse ExecStart-style quoted arguments.
        unit = ("[Unit]\nDescription=MEGA Renamer host updater\nAfter=network-online.target\n\n"
                "[Service]\nType=simple\nExecStart=" + command +
                "\nRestart=always\nRestartSec=5\n\n[Install]\nWantedBy=default.target\n")
        (unit_dir / name).write_text(unit)
    except (KeyError, ValueError, OSError):
        print("Could not create the updater service.", file=sys.stderr)
        return 1
    for args in (["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", "--now", name]):
        try:
            if subprocess.run(args, check=False).returncode:
                print("Could not start the user service. Check systemd user access.", file=sys.stderr)
                return 1
        except OSError:
            print("systemctl is not available.", file=sys.stderr)
            return 1
    print(f"Updater service started: {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
