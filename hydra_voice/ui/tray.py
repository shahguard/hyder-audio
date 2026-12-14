"""Native Win32 system tray icon using ctypes (Shell_NotifyIconW).

Isolated in ui/tray.py with zero third-party LGPL dependencies.
"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import Callable, Optional


WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_COMMAND = 0x0111
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
MF_CHECKED = 0x00000008
MF_UNCHECKED = 0x00000000

TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020
TPM_RIGHTBUTTON = 0x0002

IDI_APPLICATION = 32512
IMAGE_ICON = 1
LR_DEFAULTSIZE = 0x00000040

ID_TOGGLE_RECORD = 1001
ID_SETTINGS = 1002
ID_TOGGLE_PAUSE = 1003
ID_QUIT = 1004

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


def _setup_win32():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.UnregisterClassW.restype = wintypes.BOOL
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None
    user32.CreatePopupMenu.argtypes = []
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    user32.AppendMenuW.restype = wintypes.BOOL
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.DestroyMenu.restype = wintypes.BOOL
    user32.TrackPopupMenu.argtypes = [
        wintypes.HMENU,
        wintypes.UINT,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        ctypes.c_void_p,
    ]
    user32.TrackPopupMenu.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
    user32.CreateIconIndirect.restype = wintypes.HICON
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL
    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
    user32.LoadIconW.restype = wintypes.HICON

    gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
    gdi32.CreateBitmap.restype = wintypes.HBITMAP
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL

    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL

    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    return user32, shell32, kernel32, gdi32


_USER32, _SHELL32, _KERNEL32, _GDI32 = _setup_win32()


def create_solid_circle_icon(r: int, g: int, b: int, size: int = 16) -> int:
    """Create a 16x16 BGRA Win32 HICON with a solid colored circle."""
    pixels = bytearray(size * size * 4)
    cx = (size - 1) / 2.0
    cy = (size - 1) / 2.0
    radius = (size - 2) / 2.0
    for y in range(size):
        for x in range(size):
            dx = x - cx
            dy = y - cy
            if dx * dx + dy * dy <= radius * radius:
                idx = (y * size + x) * 4
                pixels[idx : idx + 4] = bytes((b, g, r, 255))

    buf = (ctypes.c_ubyte * len(pixels)).from_buffer(pixels)
    hbm_color = _GDI32.CreateBitmap(size, size, 1, 32, buf)
    mask_bytes = (ctypes.c_ubyte * (size * size // 8))()
    hbm_mask = _GDI32.CreateBitmap(size, size, 1, 1, mask_bytes)
    if not hbm_color or not hbm_mask:
        if hbm_color:
            _GDI32.DeleteObject(hbm_color)
        if hbm_mask:
            _GDI32.DeleteObject(hbm_mask)
        return int(_USER32.LoadIconW(None, ctypes.cast(IDI_APPLICATION, wintypes.LPCWSTR)))

    info = ICONINFO(fIcon=True, xHotspot=0, yHotspot=0, hbmMask=hbm_mask, hbmColor=hbm_color)
    hicon = _USER32.CreateIconIndirect(ctypes.byref(info))
    _GDI32.DeleteObject(hbm_color)
    _GDI32.DeleteObject(hbm_mask)
    return int(hicon)


class TrayIcon:
    """System tray icon with Start/Stop, Settings, Pause hotkey, and Quit."""

    def __init__(
        self,
        on_toggle_recording: Optional[Callable[[], None]] = None,
        on_open_settings: Optional[Callable[[], None]] = None,
        on_toggle_pause: Optional[Callable[[], None]] = None,
        on_quit: Optional[Callable[[], None]] = None,
    ) -> None:
        self._on_toggle_recording = on_toggle_recording
        self._on_open_settings = on_open_settings
        self._on_toggle_pause = on_toggle_pause
        self._on_quit = on_quit

        self._listening = False
        self._paused = False
        self._running = False
        self._hwnd: Optional[int] = None
        self._thread: Optional[threading.Thread] = None
        self._ready_event = threading.Event()
        self._wndproc_ref: Optional[WNDPROC] = None
        self._class_name = f"HydraVoiceTray_{id(self)}"

        self._icon_idle = 0
        self._icon_listening = 0
        self._icon_paused = 0

    def start(self) -> None:
        """Start the tray icon message loop on a background daemon thread."""
        if self._running:
            return
        self._running = True
        self._ready_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="HydraTrayThread", daemon=True)
        self._thread.start()
        self._ready_event.wait(timeout=3.0)

    def stop(self) -> None:
        """Remove the tray icon and stop the background message loop."""
        if not self._running:
            return
        self._running = False
        if self._hwnd:
            _USER32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        self._thread = None
        self._hwnd = None

    def set_listening(self, listening: bool) -> None:
        """Update tray icon/tooltip to reflect recording state."""
        self._listening = listening
        self._refresh_icon()

    def set_paused(self, paused: bool) -> None:
        """Update tray icon/tooltip to reflect hotkey-paused state."""
        self._paused = paused
        self._refresh_icon()

    def _current_icon_and_tip(self) -> tuple[int, str]:
        if self._listening:
            return self._icon_listening, "Hydra Voice — Listening"
        if self._paused:
            return self._icon_paused, "Hydra Voice — Hotkey Paused"
        return self._icon_idle, "Hydra Voice — Ready"

    def _refresh_icon(self) -> None:
        if not self._hwnd:
            return
        hicon, tip = self._current_icon_and_tip()
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_ICON | NIF_TIP
        nid.hIcon = hicon
        nid.szTip = tip[:127]
        _SHELL32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _show_menu(self) -> None:
        if not self._hwnd:
            return
        hmenu = _USER32.CreatePopupMenu()
        if not hmenu:
            return
        try:
            rec_label = "Stop Dictation" if self._listening else "Start Dictation"
            _USER32.AppendMenuW(hmenu, MF_STRING, ID_TOGGLE_RECORD, rec_label)
            _USER32.AppendMenuW(hmenu, MF_STRING, ID_SETTINGS, "Settings...")
            pause_flags = MF_STRING | (MF_CHECKED if self._paused else MF_UNCHECKED)
            _USER32.AppendMenuW(hmenu, pause_flags, ID_TOGGLE_PAUSE, "Pause Hotkey")
            _USER32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            _USER32.AppendMenuW(hmenu, MF_STRING, ID_QUIT, "Quit")

            pt = wintypes.POINT()
            _USER32.GetCursorPos(ctypes.byref(pt))
            _USER32.SetForegroundWindow(self._hwnd)
            _USER32.TrackPopupMenu(
                hmenu,
                TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON,
                pt.x,
                pt.y,
                0,
                self._hwnd,
                None,
            )
        finally:
            _USER32.DestroyMenu(hmenu)

    def _handle_command(self, cmd_id: int) -> None:
        if cmd_id == ID_TOGGLE_RECORD and self._on_toggle_recording is not None:
            self._on_toggle_recording()
        elif cmd_id == ID_SETTINGS and self._on_open_settings is not None:
            self._on_open_settings()
        elif cmd_id == ID_TOGGLE_PAUSE and self._on_toggle_pause is not None:
            self._on_toggle_pause()
        elif cmd_id == ID_QUIT and self._on_quit is not None:
            self._on_quit()

    def _run_loop(self) -> None:
        hinstance = _KERNEL32.GetModuleHandleW(None)
        self._icon_idle = create_solid_circle_icon(34, 197, 94)
        self._icon_listening = create_solid_circle_icon(239, 68, 68)
        self._icon_paused = create_solid_circle_icon(107, 114, 128)

        def _wnd_proc(hwnd: int, msg: int, w_param: int, l_param: int) -> int:
            if msg == WM_TRAYICON:
                if l_param in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._show_menu()
                    return 0
                if l_param == WM_LBUTTONUP and self._on_toggle_recording is not None:
                    self._on_toggle_recording()
                    return 0
            elif msg == WM_COMMAND:
                self._handle_command(int(w_param) & 0xFFFF)
                return 0
            elif msg == WM_CLOSE:
                _USER32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                _USER32.PostQuitMessage(0)
                return 0
            return int(_USER32.DefWindowProcW(hwnd, msg, w_param, l_param))

        self._wndproc_ref = WNDPROC(_wnd_proc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinstance
        wc.lpszClassName = self._class_name
        _USER32.RegisterClassExW(ctypes.byref(wc))

        hwnd = _USER32.CreateWindowExW(
            0, self._class_name, "HydraVoiceTray", 0, 0, 0, 0, 0, None, None, hinstance, None
        )
        self._hwnd = int(hwnd) if hwnd else None

        if self._hwnd:
            hicon, tip = self._current_icon_and_tip()
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self._hwnd
            nid.uID = 1
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = WM_TRAYICON
            nid.hIcon = hicon
            nid.szTip = tip[:127]
            _SHELL32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

        self._ready_event.set()

        msg = wintypes.MSG()
        while _USER32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _USER32.TranslateMessage(ctypes.byref(msg))
            _USER32.DispatchMessageW(ctypes.byref(msg))

        if self._hwnd:
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self._hwnd
            nid.uID = 1
            _SHELL32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            self._hwnd = None

        for hicon in (self._icon_idle, self._icon_listening, self._icon_paused):
            if hicon:
                _USER32.DestroyIcon(hicon)
        self._icon_idle = self._icon_listening = self._icon_paused = 0
        _USER32.UnregisterClassW(self._class_name, hinstance)
