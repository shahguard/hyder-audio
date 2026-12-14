"""Windows clipboard + Ctrl+V / Shift+Insert paste and SendInput Unicode typing.

Uses Win32 APIs via ctypes (zero third-party clipboard dependencies).
Never logs pasted text.
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from typing import List, Optional, Tuple


# Win32 constants
CF_UNICODETEXT = 13
_GDI_HANDLE_FORMATS = {2, 3, 9, 14}  # CF_BITMAP, CF_METAFILEPICT, CF_PALETTE, CF_ENHMETAFILE
GMEM_MOVEABLE = 0x0002
GMEM_ZEROINIT = 0x0040

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_RETURN = 0x0D
VK_INSERT = 0x2D
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_V = 0x56

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION = 20
ERROR_ACCESS_DENIED = 5

ULONG_PTR = ctypes.c_size_t


class PasteError(RuntimeError):
    """Raised when pasting or typing into the active window fails."""


class ElevatedWindowError(PasteError):
    """Raised when the focused window is elevated (admin) and blocks input injection."""


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("ki", KEYBDINPUT),
        ("mi", MOUSEINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


class TOKEN_ELEVATION_STRUCT(ctypes.Structure):
    _fields_ = [("TokenIsElevated", wintypes.DWORD)]


def _setup_win32():
    """Configure Win32 DLL signatures safely for 64-bit Windows."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.CountClipboardFormats.argtypes = []
    user32.CountClipboardFormats.restype = ctypes.c_int
    user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    user32.EnumClipboardFormats.restype = wintypes.UINT
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = wintypes.SHORT
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalSize.restype = ctypes.c_size_t
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi32.GetTokenInformation.restype = wintypes.BOOL

    return user32, kernel32, advapi32


_USER32, _KERNEL32, _ADVAPI32 = _setup_win32()


def _is_token_elevated(process_handle: int) -> Optional[bool]:
    """Return True if process token is elevated, False if not, None on error."""
    token = wintypes.HANDLE()
    if not _ADVAPI32.OpenProcessToken(process_handle, TOKEN_QUERY, ctypes.byref(token)):
        return None
    try:
        elev = TOKEN_ELEVATION_STRUCT()
        ret_len = wintypes.DWORD(0)
        ok = _ADVAPI32.GetTokenInformation(
            token,
            TOKEN_ELEVATION,
            ctypes.byref(elev),
            ctypes.sizeof(elev),
            ctypes.byref(ret_len),
        )
        if not ok:
            return None
        return bool(elev.TokenIsElevated)
    finally:
        _KERNEL32.CloseHandle(token)


def is_foreground_elevated_blocked() -> bool:
    """Return True if the foreground window is elevated while Hydra Voice is not."""
    current_elev = _is_token_elevated(_KERNEL32.GetCurrentProcess())
    if current_elev:
        return False

    hwnd = _USER32.GetForegroundWindow()
    if not hwnd:
        return False

    pid = wintypes.DWORD(0)
    _USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return False

    proc = _KERNEL32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not proc:
        err = ctypes.get_last_error()
        return err == ERROR_ACCESS_DENIED
    try:
        target_elev = _is_token_elevated(proc)
        if target_elev is None:
            return ctypes.get_last_error() == ERROR_ACCESS_DENIED
        return bool(target_elev)
    finally:
        _KERNEL32.CloseHandle(proc)


def wait_for_modifiers_released(timeout_s: float = 0.8) -> bool:
    """Wait until Ctrl, Shift, Alt, and Win keys are released, or timeout expires."""
    modifiers = (VK_CONTROL, VK_SHIFT, VK_MENU, VK_LWIN, VK_RWIN)
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if all((_USER32.GetAsyncKeyState(vk) & 0x8000) == 0 for vk in modifiers):
            return True
        time.sleep(0.015)
    return False


def _open_clipboard_with_retry(attempts: int = 8, delay_s: float = 0.015) -> bool:
    """Try opening the Win32 clipboard with brief retries."""
    for _ in range(attempts):
        if _USER32.OpenClipboard(None):
            return True
        time.sleep(delay_s)
    return False


def save_clipboard_formats() -> Optional[List[Tuple[int, bytes]]]:
    """Snapshot all HGLOBAL clipboard formats.

    Returns None if the clipboard cannot be opened or if existing formats
    cannot be safely preserved.
    """
    if not _open_clipboard_with_retry():
        return None
    try:
        total_formats = _USER32.CountClipboardFormats()
        saved: List[Tuple[int, bytes]] = []
        fmt = _USER32.EnumClipboardFormats(0)
        while fmt:
            if fmt not in _GDI_HANDLE_FORMATS:
                handle = _USER32.GetClipboardData(fmt)
                if handle:
                    size = _KERNEL32.GlobalSize(handle)
                    if size > 0:
                        ptr = _KERNEL32.GlobalLock(handle)
                        if ptr:
                            try:
                                saved.append((fmt, ctypes.string_at(ptr, size)))
                            finally:
                                _KERNEL32.GlobalUnlock(handle)
            fmt = _USER32.EnumClipboardFormats(fmt)

        if total_formats > 0 and not saved:
            # Non-empty clipboard with only non-HGLOBAL/unreadable formats: do not clobber.
            return None
        return saved
    finally:
        _USER32.CloseClipboard()


def _alloc_and_copy(data: bytes) -> int:
    """Allocate a moveable global memory block and copy bytes into it."""
    hmem = _KERNEL32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, len(data))
    if not hmem:
        raise PasteError("GlobalAlloc failed while preparing clipboard data.")
    ptr = _KERNEL32.GlobalLock(hmem)
    if not ptr:
        _KERNEL32.GlobalFree(hmem)
        raise PasteError("GlobalLock failed while preparing clipboard data.")
    try:
        ctypes.memmove(ptr, data, len(data))
    finally:
        _KERNEL32.GlobalUnlock(hmem)
    return hmem


def set_clipboard_unicode(text: str) -> None:
    """Replace the clipboard contents with CF_UNICODETEXT."""
    if not _open_clipboard_with_retry():
        raise PasteError("Could not open Windows clipboard.")
    try:
        if not _USER32.EmptyClipboard():
            raise PasteError("Could not clear Windows clipboard.")
        payload = text.encode("utf-16-le") + b"\x00\x00"
        hmem = _alloc_and_copy(payload)
        if not _USER32.SetClipboardData(CF_UNICODETEXT, hmem):
            _KERNEL32.GlobalFree(hmem)
            raise PasteError("SetClipboardData failed for CF_UNICODETEXT.")
    finally:
        _USER32.CloseClipboard()


def restore_clipboard_formats(formats: List[Tuple[int, bytes]]) -> bool:
    """Restore previously saved clipboard formats."""
    if not _open_clipboard_with_retry():
        return False
    try:
        if not _USER32.EmptyClipboard():
            return False
        for fmt, data in formats:
            if not data:
                continue
            hmem = _alloc_and_copy(data)
            if not _USER32.SetClipboardData(fmt, hmem):
                _KERNEL32.GlobalFree(hmem)
        return True
    finally:
        _USER32.CloseClipboard()


def _make_key_input(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    return INPUT(
        type=INPUT_KEYBOARD,
        union=_INPUT_UNION(
            ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
        ),
    )


def _send_inputs(events: List[INPUT]) -> None:
    if not events:
        return
    arr = (INPUT * len(events))(*events)
    sent = _USER32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
    if sent != len(events):
        raise PasteError(f"SendInput sent {sent} of {len(events)} keyboard events.")


def send_paste_shortcut(use_shift_insert: bool = False) -> None:
    """Send Ctrl+V (or Shift+Insert for legacy consoles) via SendInput."""
    mod_vk = VK_SHIFT if use_shift_insert else VK_CONTROL
    key_vk = VK_INSERT if use_shift_insert else VK_V
    events = [
        _make_key_input(vk=mod_vk),
        _make_key_input(vk=key_vk),
        _make_key_input(vk=key_vk, flags=KEYEVENTF_KEYUP),
        _make_key_input(vk=mod_vk, flags=KEYEVENTF_KEYUP),
    ]
    _send_inputs(events)


def type_unicode_text(text: str) -> None:
    """Type text directly into the focused window via SendInput KEYEVENTF_UNICODE."""
    events: List[INPUT] = []
    for ch in text:
        if ch == "\r":
            continue
        if ch == "\n":
            events.append(_make_key_input(vk=VK_RETURN))
            events.append(_make_key_input(vk=VK_RETURN, flags=KEYEVENTF_KEYUP))
            continue
        utf16 = ch.encode("utf-16-le")
        for i in range(0, len(utf16), 2):
            code_unit = int.from_bytes(utf16[i : i + 2], "little")
            events.append(_make_key_input(scan=code_unit, flags=KEYEVENTF_UNICODE))
            events.append(
                _make_key_input(scan=code_unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
            )
    _send_inputs(events)


def paste_text(
    text: str,
    paste_method: str = "auto",
    use_shift_insert: bool = False,
    restore_delay_s: float = 0.15,
) -> str:
    """Paste text into the focused window and return the method used ('clipboard' or 'typing')."""
    if not text:
        return "clipboard"

    method = paste_method.lower().strip()
    if method not in {"auto", "clipboard", "typing"}:
        raise ValueError(f"Invalid paste_method '{paste_method}'. Use auto, clipboard, or typing.")

    if is_foreground_elevated_blocked():
        raise ElevatedWindowError(
            "The active window is running as Administrator. "
            "Hydra Voice cannot paste into elevated apps unless Hydra Voice is also run as Administrator."
        )

    wait_for_modifiers_released()

    if method == "typing":
        type_unicode_text(text)
        return "typing"

    saved = save_clipboard_formats()
    if saved is None:
        if method == "auto":
            type_unicode_text(text)
            return "typing"
        raise PasteError(
            "Could not safely snapshot existing clipboard contents; aborted to avoid overwriting clipboard."
        )

    try:
        set_clipboard_unicode(text)
        send_paste_shortcut(use_shift_insert=use_shift_insert)
        time.sleep(restore_delay_s)
        return "clipboard"
    except Exception as exc:
        if method == "auto":
            restore_clipboard_formats(saved)
            type_unicode_text(text)
            return "typing"
        raise PasteError(f"Clipboard paste failed: {exc}") from exc
    finally:
        restore_clipboard_formats(saved)
