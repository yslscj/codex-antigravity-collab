"""Manage the current user's local Codex worker without opening a desktop window."""
import json
import os
from pathlib import Path
import subprocess
import sys

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(args, home, timeout=20):
    return subprocess.run([str(x) for x in args], env={**os.environ, "CODEX_HOME": str(home)},
                          creationflags=HIDDEN, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout)


def managed_cli(home):
    return Path(home) / "packages/app-server-daemon/current/bin/codex.exe"


def status(exe, home):
    result = run([exe, "app-server", "daemon", "version"], home, timeout=6)
    if result.returncode:
        return {}
    data = json.loads(result.stdout)
    return data if isinstance(data, dict) else {}


def ensure_running(home, bootstrap=None):
    """Starting is idempotent. A ready result requires a separate server response."""
    home = Path(home)
    exe = managed_cli(home)
    if exe.is_file():
        try:
            current = status(exe, home)
            if current.get("status") == "running":
                return current
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    starter = bootstrap or exe
    if not starter.is_file():
        raise ValueError("Local Codex worker is missing. Re-run Install.ps1.")
    started = run([starter, "app-server", "daemon", "start"], home, timeout=45)
    if started.returncode:
        raise ValueError("Local Codex worker could not start: " + started.stderr.strip()[-350:])
    current = status(exe, home)
    if current.get("status") != "running":
        raise ValueError("Local Codex worker did not report running. Run Install.ps1 -Check.")
    return current


if __name__ == "__main__":
    try:
        ensure_running(Path(sys.argv[1]))
    except (OSError, ValueError, subprocess.SubprocessError):
        sys.exit(1)
