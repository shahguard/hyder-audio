"""Global hotkey listener using a Win32 WH_KEYBOARD_LL hook (ctypes).

Runs the hook on a dedicated thread with its own Win32 message loop.
The hook callback only enqueues events and always calls CallNextHookEx.
"""

from __future__ import annotations

import ctypes
import queue
import threading
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable, Dict, FrozenSet, Optional, Set, Tuple


WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
HC_ACTION = 0

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

VK_LSHIFT, VK_RSHIFT, VK_SHIFT = 0xA0, 0xA1, 0x10
VK_LCONTROL, VK_RCONTROL, VK_CONTROL = 0xA2, 0xA3, 0x11
VK_LMENU, VK_RMENU, VK_MENU = 0xA4, 0xA5, 0x12
VK_LWIN, VK_RWIN = 0x5B, 0x5C

_MODIFIER_ALIASES: Dict[str, str] = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "shift": "shift",
    "alt": "alt",
    "win": "win",
    "super": "win",
    "windows": "win",
}

_MODIFIER_VKS: Dict[str, FrozenSet[int]] = {
    "ctrl": frozenset({VK_CONTROL, VK_LCONTROL, VK_RCONTROL}),
    "shift": frozenset({VK_SHIFT, VK_LSHIFT, VK_RSHIFT}),
    "alt": frozenset({VK_MENU, VK_LMENU, VK_RMENU}),
    "win": frozenset({VK_LWIN, VK_RWIN}),
}

_ALL_MODIFIER_VKS: FrozenSet[int] = frozenset().union(*_MODIFIER_VKS.values())

_KEY_NAME_TO_VK: Dict[str, int] = {
    **{f"f{i}": 0x6F + i for i in range(1, 25)},
    **{chr(c): c for c in range(ord("a"), ord("z") + 1)},
    **{str(d): 0x30 + d for d in range(0, 10)},
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "insert": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "pause": 0x13,
    "capslock": 0x14,
    "scrolllock": 0x91,
    "printscreen": 0x2C,
    "`": 0xC0,
    "grave": 0xC0,
    "-": 0xBD,
    "=": 0xBB,
    "[": 0xDB,
    "]": 0xDD,
    "\\": 0xDC,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
}

# Normalize lowercase key names to uppercase for case-insensitive lookup
_KEY_LOOKUP: Dict[str, int] = {}
for _k, _v in _KEY_NAME_TO_VK.items():
    _KEY_LOOKUP[_k.lower()] = _v


class HotkeyConfigError(ValueError):
    """Raised when a hotkey string is invalid or reserved by Windows."""


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


@dataclass(frozen=True)
class HotkeyCombo:
    """Parsed representation of a hotkey combination."""

    raw: str
    modifiers: FrozenSet[str]
    vk_code: int


def parse_hotkey(combo: str) -> HotkeyCombo:
    """Parse and validate a hotkey string such as 'F9' or 'Ctrl+Shift+Space'."""
    if not combo or not combo.strip():
        raise HotkeyConfigError("Hotkey cannot be empty.")

    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts:
        raise HotkeyConfigError(f"Invalid hotkey '{combo}'.")

    modifiers: Set[str] = set()
    main_vk: Optional[int] = None

    for part in parts:
        if part in _MODIFIER_ALIASES:
            modifiers.add(_MODIFIER_ALIASES[part])
        elif part in _KEY_LOOKUP:
            if main_vk is not None:
                raise HotkeyConfigError(
                    f"Hotkey '{combo}' has multiple non-modifier keys. Use at most one main key."
                )
            main_vk = _KEY_LOOKUP[part]
        else:
            raise HotkeyConfigError(
                f"Unknown key '{part}' in hotkey '{combo}'. Example valid hotkeys: F9, Ctrl+Space, Alt+F10."
            )

    if main_vk is None:
        raise HotkeyConfigError(
            f"Hotkey '{combo}' must include a main key (e.g., F9 or Ctrl+Space), not only modifiers."
        )

    # Guard reserved Windows system combinations
    if modifiers == {"ctrl", "alt"} and main_vk == _KEY_LOOKUP["delete"]:
        raise HotkeyConfigError("Ctrl+Alt+Delete is reserved by Windows.")
    if modifiers == {"win"} and main_vk == _KEY_LOOKUP["l"]:
        raise HotkeyConfigError("Win+L is reserved by Windows.")

    return HotkeyCombo(raw=combo.strip(), modifiers=frozenset(modifiers), vk_code=main_vk)


def _setup_user32():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostThreadMessageW.restype = wintypes.BOOL
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = wintypes.SHORT
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND

    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    return user32, kernel32


_USER32, _KERNEL32 = _setup_user32()


class HotkeyListener:
    """Global low-level keyboard hook listener supporting toggle and push-to-talk."""

    def __init__(
        self,
        hotkey: str = "Ctrl+Alt+Space",
        push_to_talk: bool = False,
        swallow_hotkey: bool = True,
        on_toggle: Optional[Callable[[], None]] = None,
        on_ptt_start: Optional[Callable[[], None]] = None,
        on_ptt_stop: Optional[Callable[[], None]] = None,
    ) -> None:
        self._combo = parse_hotkey(hotkey)
        self._push_to_talk = push_to_talk
        self._swallow_hotkey = swallow_hotkey
        self._on_toggle = on_toggle
        self._on_ptt_start = on_ptt_start
        self._on_ptt_stop = on_ptt_stop

        self._paused = False
        self._running = False
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._event_queue: queue.SimpleQueue[Tuple[int, int]] = queue.SimpleQueue()

        self._hook_thread: Optional[threading.Thread] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._hook_thread_id: Optional[int] = None
        self._hhook: Optional[int] = None
        self._hook_proc: Optional[HOOKPROC] = None
        self._start_error: Optional[str] = None

        self._hook_pressed_vks: Set[int] = set()
        self._swallowed_main_down = False
        self._pressed_vks: Set[int] = set()
        self._ptt_active = False
        self._ptt_hwnd: Optional[int] = None
        self._lock = threading.Lock()

    @property
    def is_paused(self) -> bool:
        """Whether hotkey triggers are currently paused."""
        return self._paused

    def pause(self) -> None:
        """Pause hotkey triggers without unhooking."""
        with self._lock:
            self._paused = True
            was_ptt = self._ptt_active
            self._ptt_active = False
            self._pressed_vks.clear()
        if was_ptt and self._on_ptt_stop is not None:
            self._on_ptt_stop()

    def resume(self) -> None:
        """Resume hotkey triggers."""
        with self._lock:
            self._paused = False
            self._pressed_vks.clear()

    def update_config(
        self,
        hotkey: str,
        push_to_talk: bool,
        swallow_hotkey: Optional[bool] = None,
    ) -> None:
        """Validate and apply a new hotkey or mode."""
        new_combo = parse_hotkey(hotkey)
        with self._lock:
            was_ptt = self._ptt_active
            self._combo = new_combo
            self._push_to_talk = push_to_talk
            if swallow_hotkey is not None:
                self._swallow_hotkey = swallow_hotkey
            self._ptt_active = False
            self._pressed_vks.clear()
            self._hook_pressed_vks.clear()
            self._swallowed_main_down = False
        if was_ptt and self._on_ptt_stop is not None:
            self._on_ptt_stop()

    def start(self) -> None:
        """Start the hook thread and event worker thread."""
        if self._running:
            return
        self._stop_event.clear()
        self._ready_event.clear()
        self._start_error = None
        self._running = True

        self._worker_thread = threading.Thread(
            target=self._worker_loop,
            name="HydraHotkeyWorker",
            daemon=True,
        )
        self._hook_thread = threading.Thread(
            target=self._hook_loop,
            name="HydraHotkeyHook",
            daemon=True,
        )
        self._worker_thread.start()
        self._hook_thread.start()
        self._ready_event.wait(timeout=3.0)
        if self._start_error:
            self.stop()
            raise RuntimeError(self._start_error)

    def stop(self) -> None:
        """Unhook cleanly and stop background threads."""
        if not self._running:
            return
        self._running = False
        self._stop_event.set()
        if self._hook_thread_id is not None:
            _USER32.PostThreadMessageW(self._hook_thread_id, WM_QUIT, 0, 0)
        if self._hook_thread is not None:
            self._hook_thread.join(timeout=2.0)
        if self._worker_thread is not None:
            self._worker_thread.join(timeout=2.0)
        self._hook_thread = None
        self._worker_thread = None
        self._hook_thread_id = None
        self._hhook = None
        self._hook_proc = None

    def should_swallow_event(self, w_param: int, vk_code: int) -> bool:
        """Decide synchronously whether to swallow a key event (never bare modifiers)."""
        if not self._swallow_hotkey or self._paused:
            return False

        is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
        is_up = w_param in (WM_KEYUP, WM_SYSKEYUP)

        if is_down:
            self._hook_pressed_vks.add(vk_code)
            if vk_code in _ALL_MODIFIER_VKS:
                return False
            active_mods = {
                mod_name
                for mod_name, vks in _MODIFIER_VKS.items()
                if any(vk in self._hook_pressed_vks for vk in vks)
            }
            if vk_code == self._combo.vk_code and active_mods == self._combo.modifiers:
                self._swallowed_main_down = True
                return True
            return False

        if is_up:
            self._hook_pressed_vks.discard(vk_code)
            if vk_code in _ALL_MODIFIER_VKS:
                return False
            if vk_code == self._combo.vk_code and self._swallowed_main_down:
                self._swallowed_main_down = False
                return True
        return False

    def _hook_loop(self) -> None:
        self._hook_thread_id = int(_KERNEL32.GetCurrentThreadId())

        def _low_level_proc(n_code: int, w_param: int, l_param: int) -> int:
            if n_code == HC_ACTION and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN, WM_KEYUP, WM_SYSKEYUP):
                kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(kb.vkCode)
                wp = int(w_param)
                self._event_queue.put((wp, vk))
                if self.should_swallow_event(wp, vk):
                    return 1
            return int(_USER32.CallNextHookEx(self._hhook, n_code, w_param, l_param))

        self._hook_proc = HOOKPROC(_low_level_proc)
        self._hhook = _USER32.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, None, 0)
        if not self._hhook:
            err = ctypes.get_last_error()
            self._start_error = f"Failed to install global keyboard hook (Win32 error {err})."
            self._ready_event.set()
            return

        self._ready_event.set()
        msg = wintypes.MSG()
        while _USER32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _USER32.TranslateMessage(ctypes.byref(msg))
            _USER32.DispatchMessageW(ctypes.byref(msg))

        if self._hhook:
            _USER32.UnhookWindowsHookEx(self._hhook)
            self._hhook = None

    def _active_modifiers(self) -> Set[str]:
        active: Set[str] = set()
        for mod_name, vks in _MODIFIER_VKS.items():
            if any(vk in self._pressed_vks for vk in vks):
                active.add(mod_name)
        return active

    def _combo_matches(self, vk: int) -> bool:
        return vk == self._combo.vk_code and self._active_modifiers() == self._combo.modifiers

    def _check_stuck_ptt(self) -> None:
        """Release PTT if focus changed or the main key is no longer physically down."""
        with self._lock:
            if not self._ptt_active:
                return
            current_hwnd = _USER32.GetForegroundWindow()
            key_down = (_USER32.GetAsyncKeyState(self._combo.vk_code) & 0x8000) != 0
            if (self._ptt_hwnd and current_hwnd != self._ptt_hwnd) or not key_down:
                self._ptt_active = False
                self._pressed_vks.clear()
                cb = self._on_ptt_stop
            else:
                return
        if cb is not None:
            cb()

    def process_key_event(self, w_param: int, vk_code: int) -> None:
        """Process a single key event (public for deterministic unit testing)."""
        is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
        is_up = w_param in (WM_KEYUP, WM_SYSKEYUP)

        action_cb: Optional[Callable[[], None]] = None
        with self._lock:
            if self._paused:
                return

            if is_down:
                # Ignore key auto-repeat
                if vk_code in self._pressed_vks:
                    return
                self._pressed_vks.add(vk_code)

                if self._combo_matches(vk_code):
                    if self._push_to_talk:
                        if not self._ptt_active:
                            self._ptt_active = True
                            self._ptt_hwnd = _USER32.GetForegroundWindow()
                            action_cb = self._on_ptt_start
                    else:
                        action_cb = self._on_toggle

            elif is_up:
                self._pressed_vks.discard(vk_code)
                if self._push_to_talk and self._ptt_active:
                    # Stop PTT if main key or any required modifier was released
                    released_required_mod = any(
                        vk_code in _MODIFIER_VKS[m] for m in self._combo.modifiers
                    )
                    if vk_code == self._combo.vk_code or released_required_mod:
                        self._ptt_active = False
                        action_cb = self._on_ptt_stop

        if action_cb is not None:
            action_cb()

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                w_param, vk_code = self._event_queue.get(timeout=0.1)
                self.process_key_event(w_param, vk_code)
            except queue.Empty:
                self._check_stuck_ptt()
