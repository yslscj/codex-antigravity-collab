"""Provision and verify the per-user background worker used by the installer."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import windows_shortcut

import background_wake as wake

LINK = "Codex Antigravity Background Handoffs.lnk"
DESCRIPTION = "Codex Antigravity Collab - background handoffs"
def setup_login(base, codex, helper, isolated, check=False):
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file():
        raise ValueError("Use -PythonPath with a Windows Python installation containing pythonw.exe for silent login.")
    folder = (base / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup"
              if isolated else windows_shortcut.startup_directory())
    path = folder / LINK
    flags = ["-I", "-S", "-B"]
    if helper.name == "private_app_server.py":
        flags = ["-I", "-B"]
        probe = subprocess.run([sys.executable, *flags, "-c",
                                "import msvcrt, ntsecuritycon, pywintypes, win32api, win32con, win32event, "
                                "win32file, win32process, win32security"],
                               capture_output=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if probe.returncode:
            raise ValueError("Install pywin32 in the selected Python environment (a virtual environment is supported); "
                             "the isolated login helper cannot use user-site packages.")
    args = subprocess.list2cmdline([*flags, str(helper), str(codex)])
    if path.exists():
        target, previous, owner = windows_shortcut.read(path)
        if target == pythonw and previous == args:
            return
        if check:
            raise ValueError("Windows login shortcut no longer matches this installation.")
        legacy_script = ("import subprocess, sys; sys.exit(subprocess.run(sys.argv[1:], "
                         "creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL, "
                         "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode)")
        legacy = '-I -S -c "' + legacy_script + '" "' + str(wake.managed_cli(codex)) + '" app-server daemon start'
        if owner != DESCRIPTION and not (target.name.lower() == "pythonw.exe" and previous == legacy):
            raise ValueError("An unrelated Windows login shortcut already uses this name.")
    if check:
        raise ValueError("Windows login shortcut is missing. Re-run Install.ps1.")
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as stage:
        candidate = Path(stage) / LINK
        windows_shortcut.write(candidate, pythonw, args, helper.parent, DESCRIPTION)
        if windows_shortcut.read(candidate) != (pythonw, args, DESCRIPTION):
            raise ValueError("Windows login shortcut verification failed.")
        os.replace(candidate, path)


def package_entry(root):
    try:
        info = json.loads((root / "codex-package.json").read_text(encoding="utf-8"))
        entry = info["entrypoint"].replace("\\", "/")
        if info["variant"] == "codex" and entry in {"bin/codex.exe", "codex.exe", "codex-x86_64-pc-windows-msvc.exe"}:
            path = root / entry
            if path.is_file():
                return path
    except (OSError, KeyError, AttributeError, ValueError):
        pass
    return None


def winget_package(local):
    folder = local / "Microsoft/WinGet/Packages/OpenAI.Codex_Microsoft.Winget.Source_8wekyb3d8bbwe"
    return package_entry(folder)


def provision(codex):
    managed = wake.managed_cli(codex)
    if managed.is_file():
        wake.ensure_running(codex)
    else:
        local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        package = winget_package(local)
        if not package:
            winget = shutil.which("winget.exe")
            if not winget:
                raise ValueError("Install Microsoft's App Installer (WinGet) and run Install.ps1 again.")
            result = wake.run([winget, "install", "--exact", "--id", "OpenAI.Codex", "--scope", "user",
                               "--source", "winget", "--silent", "--disable-interactivity",
                               "--accept-source-agreements", "--accept-package-agreements"], codex, timeout=300)
            package = winget_package(local)
            if not package:
                raise ValueError(f"WinGet did not provision the OpenAI.Codex user package (exit {result.returncode}). "
                                 "Check WinGet source/network and install OpenAI.Codex, then retry.")
        wake.ensure_running(codex, package)
    require_queue(codex)


def require_queue(codex, executable=None, remote=False):
    result = wake.run([executable or wake.managed_cli(codex), "queue", "--help"], codex, timeout=10)
    flags = set(result.stdout.split())
    if result.returncode or not {"--thread", "--message", "--resume"} <= flags:
        raise ValueError("The installed Codex CLI lacks queue --resume. Update OpenAI.Codex and rerun Install.ps1.")
    if remote and "--remote" not in flags:
        raise ValueError("The installed Codex CLI lacks queue --remote. Update Codex Desktop and rerun Install.ps1.")
