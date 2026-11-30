"""Start at login: a shortcut in the user's Startup folder.

The shortcut itself is the setting (no copy in settings.json), so deleting it by
hand in Explorer is respected.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

NAME = "PointRead.lnk"


def startup_dir() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def launch_command() -> tuple[str, str, str]:
    """(target, arguments, working dir) that start this app without a console."""
    if getattr(sys, "frozen", False):          # PyInstaller build
        exe = Path(sys.executable)
        return str(exe), "", str(exe.parent)
    py = Path(sys.executable)
    pythonw = py.with_name("pythonw.exe")
    project = Path(__file__).resolve().parents[1]
    return str(pythonw if pythonw.exists() else py), "-m pointread", str(project)


def is_enabled(folder: Path | None = None) -> bool:
    return ((folder or startup_dir()) / NAME).exists()


def enable(folder: Path | None = None) -> Path:
    from comtypes.client import CreateObject
    path = (folder or startup_dir()) / NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    target, args, cwd = launch_command()
    shell = CreateObject("WScript.Shell", dynamic=True)
    lnk = shell.CreateShortcut(str(path))
    lnk.TargetPath = target
    lnk.Arguments = args
    lnk.WorkingDirectory = cwd
    lnk.Description = "PointRead: hold Ctrl and point at text to hear it"
    lnk.Save()
    return path


def disable(folder: Path | None = None) -> None:
    try:
        ((folder or startup_dir()) / NAME).unlink()
    except FileNotFoundError:
        pass


def read_shortcut(path: Path) -> tuple[str, str, str]:
    from comtypes.client import CreateObject
    lnk = CreateObject("WScript.Shell", dynamic=True).CreateShortcut(str(path))
    return lnk.TargetPath, lnk.Arguments, lnk.WorkingDirectory
