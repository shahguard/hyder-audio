"""Windows startup registry helper (HKCU Run key)."""

from __future__ import annotations

import os
import sys
from typing import Optional

if os.name == "nt":
    import winreg
else:  # pragma: no cover
    winreg = None  # type: ignore[assignment]


RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_VALUE_NAME = "HydraVoice"


def get_startup_command() -> str:
    """Return the command line to launch Hydra Voice at Windows sign-in."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        pythonw = exe[:-10] + "pythonw.exe"
        if os.path.exists(pythonw):
            exe = pythonw
    return f'"{exe}" -m hydra_voice.main'


def set_start_with_windows(enabled: bool, command: Optional[str] = None) -> None:
    """Enable or disable launching Hydra Voice at Windows sign-in."""
    if winreg is None:
        return
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE
    ) as key:
        if enabled:
            winreg.SetValueEx(
                key, APP_VALUE_NAME, 0, winreg.REG_SZ, command or get_startup_command()
            )
        else:
            try:
                winreg.DeleteValue(key, APP_VALUE_NAME)
            except FileNotFoundError:
                pass
