"""Single-instance guard using a Windows named mutex (ctypes)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Optional


ERROR_ALREADY_EXISTS = 183


class SingleInstanceError(RuntimeError):
    """Raised when another instance of Hydra Voice is already running."""


class SingleInstanceGuard:
    """Acquires a named Win32 mutex to ensure only one app instance runs."""

    def __init__(self, mutex_name: str = "Local\\HydraVoiceSingleInstanceMutex") -> None:
        self._mutex_name = mutex_name
        self._handle: Optional[int] = None
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.CreateMutexW.argtypes = [
            wintypes.LPVOID,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        self._kernel32.CreateMutexW.restype = wintypes.HANDLE
        self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel32.CloseHandle.restype = wintypes.BOOL

    def acquire(self) -> bool:
        """Try to acquire the mutex. Returns True if acquired, False if already running."""
        if self._handle is not None:
            return True
        handle = self._kernel32.CreateMutexW(None, False, self._mutex_name)
        if not handle:
            return False
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            self._kernel32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        """Release the mutex handle if held."""
        if self._handle is not None:
            self._kernel32.CloseHandle(self._handle)
            self._handle = None

    def __enter__(self) -> "SingleInstanceGuard":
        if not self.acquire():
            raise SingleInstanceError("Hydra Voice is already running.")
        return self

    def __exit__(self, *args: object) -> None:
        self.release()
