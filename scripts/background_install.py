"""Provision and verify the per-user background worker used by the installer."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import background_wake as wake

LINK = "Codex Antigravity Background Handoffs.lnk"
DESCRIPTION = "Codex Antigravity Collab - background handoffs"
SHORTCUT_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$cfg = $env:COLLAB_SHORTCUT | ConvertFrom-Json
$dir = $cfg.startup
if (!$dir) { $dir = [Environment]::GetFolderPath([Environment+SpecialFolder]::Startup) }
if (!$dir) { throw 'Windows Startup folder unavailable.' }
$path = Join-Path $dir $cfg.name
$exists = Test-Path -LiteralPath $path
$shell = New-Object -ComObject WScript.Shell
if ($exists) {
    $old = $shell.CreateShortcut($path)
    $matches = $old.TargetPath -eq $cfg.exe -and $old.Arguments -ceq $cfg.args
    if ($matches) { exit 0 }
    if ($cfg.check) { throw 'Login shortcut no longer matches the installation.' }
    $legacy = (Split-Path $old.TargetPath -Leaf) -eq 'pythonw.exe' -and $old.Arguments -ceq $cfg.legacy
    if ($old.Description -cne $cfg.owner -and !$legacy) { throw 'An unrelated shortcut already uses this name.' }
}
if ($cfg.check) { throw 'Login shortcut is missing. Re-run Install.ps1.' }
[void][IO.Directory]::CreateDirectory($dir)
$link = $shell.CreateShortcut($path)
$link.TargetPath = $cfg.exe
$link.Arguments = $cfg.args
$link.WorkingDirectory = $cfg.work
$link.Description = $cfg.owner
$link.Save()
$verify = $shell.CreateShortcut($path)
if ($verify.TargetPath -ne $cfg.exe -or $verify.Arguments -cne $cfg.args) { throw 'Shortcut verification failed.' }
"""


def setup_login(base, codex, helper, isolated, check=False):
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file():
        raise ValueError("Use -PythonPath with a Windows Python installation containing pythonw.exe for silent login.")
    startup = base / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup" if isolated else None
    legacy_script = ("import subprocess, sys; sys.exit(subprocess.run(sys.argv[1:], "
                     "creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL, "
                     "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode)")
    legacy = '-I -S -c "' + legacy_script + '" "' + str(wake.managed_cli(codex)) + '" app-server daemon start'
    config = dict(startup=str(startup) if startup else "", name=LINK, owner=DESCRIPTION,
                  exe=str(pythonw), work=str(helper.parent), check=check, legacy=legacy,
                  args=subprocess.list2cmdline(["-I", "-S", "-B", str(helper), str(codex)]))
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", SHORTCUT_SCRIPT],
                            env={**os.environ, "COLLAB_SHORTCUT": json.dumps(config, ensure_ascii=False)},
                            capture_output=True, timeout=20, creationflags=wake.HIDDEN)
    if result.returncode:
        raise ValueError("Windows login shortcut: " + result.stderr.decode(errors="replace")[:650])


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


def require_queue(codex):
    result = wake.run([wake.managed_cli(codex), "queue", "--help"], codex, timeout=10)
    flags = set(result.stdout.split())
    if result.returncode or not {"--thread", "--message", "--resume"} <= flags:
        raise ValueError("The installed Codex CLI lacks queue --resume. Update OpenAI.Codex and rerun Install.ps1.")
