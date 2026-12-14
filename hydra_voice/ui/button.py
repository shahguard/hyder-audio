"""Floating, draggable, no-focus microphone button using plain tkinter + Win32 ctypes."""

from __future__ import annotations

import ctypes
import queue
import tkinter as tk
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable, List, Literal, Optional, Tuple


ButtonState = Literal["idle", "loading", "listening", "processing", "error"]

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SW_SHOWNOACTIVATE = 4

DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)

_STATE_COLORS = {
    "idle": ("#22C55E", "#16A34A", "Hydra Voice: Ready"),
    "loading": ("#F59E0B", "#D97706", "Hydra Voice: Loading model..."),
    "listening": ("#EF4444", "#DC2626", "Hydra Voice: Listening..."),
    "processing": ("#F59E0B", "#D97706", "Hydra Voice: Processing..."),
    "error": ("#6B7280", "#4B5563", "Hydra Voice: Error"),
}


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


_MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL,
    wintypes.HMONITOR,
    wintypes.HDC,
    ctypes.POINTER(wintypes.RECT),
    wintypes.LPARAM,
)


def enable_dpi_awareness() -> None:
    """Enable Per-Monitor v2 DPI awareness before creating any tkinter window."""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        if user32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
            return
    except Exception:
        pass

    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except Exception:
        pass

    try:
        ctypes.WinDLL("user32", use_last_error=True).SetProcessDPIAware()
    except Exception:
        pass


def get_monitor_work_areas() -> List[Tuple[int, int, int, int]]:
    """Return (left, top, right, bottom) work areas for all active monitors."""
    areas: List[Tuple[int, int, int, int]] = []
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)

        def _enum_cb(
            hmon: int,
            _hdc: int,
            _lprc: object,
            _lparam: int,
        ) -> bool:
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                r = info.rcWork
                areas.append((int(r.left), int(r.top), int(r.right), int(r.bottom)))
            return True

        cb = _MONITORENUMPROC(_enum_cb)
        user32.EnumDisplayMonitors(None, None, cb, 0)
    except Exception:
        pass
    return areas


def clamp_to_monitors(
    x: Optional[int],
    y: Optional[int],
    width: int,
    height: int,
    work_areas: Optional[List[Tuple[int, int, int, int]]] = None,
) -> Tuple[int, int]:
    """Clamp (x, y) to the nearest visible monitor work area, or default to bottom-right."""
    areas = work_areas if work_areas is not None else get_monitor_work_areas()
    if not areas:
        areas = [(0, 0, 1920, 1080)]

    if x is None or y is None:
        left, top, right, bottom = areas[0]
        return right - width - 32, bottom - height - 48

    cx = x + width // 2
    cy = y + height // 2

    def _dist_sq(area: Tuple[int, int, int, int]) -> int:
        l, t, r, b = area
        dx = max(l - cx, 0, cx - r)
        dy = max(t - cy, 0, cy - b)
        return dx * dx + dy * dy

    left, top, right, bottom = min(areas, key=_dist_sq)
    clamped_x = max(left, min(x, right - width))
    clamped_y = max(top, min(y, bottom - height))
    return clamped_x, clamped_y


def apply_no_activate_style(window: tk.Misc) -> int:
    """Apply WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW to the top-level Win32 HWND."""
    window.update_idletasks()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    wid = window.winfo_id()
    hwnd = user32.GetParent(wid) or wid

    if ctypes.sizeof(ctypes.c_void_p) == 8:
        get_long = user32.GetWindowLongPtrW
        set_long = user32.SetWindowLongPtrW
        get_long.restype = ctypes.c_ssize_t
        set_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    else:
        get_long = user32.GetWindowLongW
        set_long = user32.SetWindowLongW
        get_long.restype = ctypes.c_long
        set_long.restype = ctypes.c_long
        set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]

    ex_style = int(get_long(hwnd, GWL_EXSTYLE))
    new_style = ex_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
    set_long(hwnd, GWL_EXSTYLE, new_style)
    user32.SetWindowPos(
        hwnd,
        0,
        0,
        0,
        0,
        0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
    )
    return int(hwnd)


@dataclass(frozen=True)
class _UiEvent:
    kind: str
    payload: object


class FloatingButton:
    """Always-on-top, draggable, no-focus floating mic button with live level meter."""

    SIZE = 64
    DRAG_THRESHOLD_PX = 5

    def __init__(
        self,
        root: tk.Tk,
        x: Optional[int] = None,
        y: Optional[int] = None,
        on_click: Optional[Callable[[], None]] = None,
        on_position_change: Optional[Callable[[int, int], None]] = None,
        on_open_settings: Optional[Callable[[], None]] = None,
        on_quit: Optional[Callable[[], None]] = None,
    ) -> None:
        self._root = root
        self._on_click = on_click
        self._on_position_change = on_position_change
        self._on_open_settings = on_open_settings
        self._on_quit = on_quit

        self._queue: queue.SimpleQueue[_UiEvent] = queue.SimpleQueue()
        self._state: ButtonState = "idle"
        self._level: float = 0.0
        self._error_message: str = ""

        self._drag_start_root_x = 0
        self._drag_start_root_y = 0
        self._win_start_x = 0
        self._win_start_y = 0
        self._dragged = False

        self._win = tk.Toplevel(root)
        self._win.withdraw()
        self._win.overrideredirect(True)
        self._win.attributes("-topmost", True)
        self._win.configure(bg="#111827")

        pos_x, pos_y = clamp_to_monitors(x, y, self.SIZE, self.SIZE)
        self._win.geometry(f"{self.SIZE}x{self.SIZE}+{pos_x}+{pos_y}")

        self._canvas = tk.Canvas(
            self._win,
            width=self.SIZE,
            height=self.SIZE,
            bg="#111827",
            highlightthickness=0,
            bd=0,
        )
        self._canvas.pack(fill="both", expand=True)

        # Level meter outer ring + main circle + mic glyph
        self._meter_ring = self._canvas.create_oval(
            4, 4, self.SIZE - 4, self.SIZE - 4, outline="#111827", width=3
        )
        self._circle = self._canvas.create_oval(
            10, 10, self.SIZE - 10, self.SIZE - 10, fill="#22C55E", outline="#16A34A", width=2
        )
        self._label = self._canvas.create_text(
            self.SIZE // 2,
            self.SIZE // 2,
            text="MIC",
            fill="#FFFFFF",
            font=("Segoe UI", 10, "bold"),
        )

        self._tooltip_win: Optional[tk.Toplevel] = None
        self._hwnd = apply_no_activate_style(self._win)
        ctypes.WinDLL("user32", use_last_error=True).ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)

        self._canvas.bind("<ButtonPress-1>", self._on_press)
        self._canvas.bind("<B1-Motion>", self._on_motion)
        self._canvas.bind("<ButtonRelease-1>", self._on_release)
        self._canvas.bind("<ButtonRelease-3>", self._on_right_click)
        self._canvas.bind("<Enter>", self._on_enter)
        self._canvas.bind("<Leave>", self._on_leave)

        self._menu = tk.Menu(self._win, tearoff=0)
        if self._on_open_settings is not None:
            self._menu.add_command(label="Settings...", command=self._handle_settings)
            self._menu.add_separator()
        self._menu.add_command(label="Quit", command=self._handle_quit)

        self._polling = True
        self._poll_queue()

    @property
    def hwnd(self) -> int:
        """Win32 HWND of the floating button window."""
        return self._hwnd

    @property
    def state(self) -> ButtonState:
        """Current visual state."""
        return self._state

    def post_state(self, state: ButtonState, error_message: str = "") -> None:
        """Thread-safe: update button state (idle, listening, processing, error)."""
        self._queue.put(_UiEvent("state", (state, error_message)))

    def post_level(self, level: float) -> None:
        """Thread-safe: update live RMS audio level in [0.0, 1.0]."""
        self._queue.put(_UiEvent("level", max(0.0, min(1.0, float(level)))))

    def post_call(self, fn: Callable[[], None]) -> None:
        """Thread-safe: schedule a callable on the tkinter UI thread."""
        self._queue.put(_UiEvent("call", fn))

    def destroy(self) -> None:
        """Stop queue polling and destroy the floating window."""
        self._polling = False
        self._hide_tooltip()
        try:
            self._win.destroy()
        except tk.TclError:
            pass

    def _poll_queue(self) -> None:
        if not self._polling:
            return
        while True:
            try:
                ev = self._queue.get_nowait()
            except queue.Empty:
                break
            if ev.kind == "state":
                state, err = ev.payload  # type: ignore[misc]
                self._apply_state(state, err)
            elif ev.kind == "level":
                self._level = float(ev.payload)  # type: ignore[arg-type]
                if self._state == "listening":
                    self._render()
            elif ev.kind == "call":
                fn = ev.payload  # type: ignore[assignment]
                if callable(fn):
                    fn()
        self._root.after(25, self._poll_queue)

    def _apply_state(self, state: ButtonState, error_message: str) -> None:
        self._state = state
        self._error_message = error_message if state == "error" else ""
        if state != "listening":
            self._level = 0.0
        if state != "error":
            self._hide_tooltip()
        self._render()

    def _render(self) -> None:
        fill, outline, _ = _STATE_COLORS[self._state]
        self._canvas.itemconfigure(self._circle, fill=fill, outline=outline)

        if self._state == "listening":
            # Expand/brighten outer meter ring based on live RMS level
            pad = max(2, int(8 - self._level * 6))
            self._canvas.coords(
                self._meter_ring, pad, pad, self.SIZE - pad, self.SIZE - pad
            )
            ring_color = "#FCA5A5" if self._level > 0.15 else "#7F1D1D"
            self._canvas.itemconfigure(
                self._meter_ring, outline=ring_color, width=2 + int(self._level * 3)
            )
            self._canvas.itemconfigure(self._label, text="REC")
        elif self._state in ("processing", "loading"):
            self._canvas.coords(self._meter_ring, 4, 4, self.SIZE - 4, self.SIZE - 4)
            self._canvas.itemconfigure(self._meter_ring, outline="#FDE68A", width=2)
            self._canvas.itemconfigure(
                self._label, text="LOAD" if self._state == "loading" else "..."
            )
        elif self._state == "error":
            self._canvas.coords(self._meter_ring, 4, 4, self.SIZE - 4, self.SIZE - 4)
            self._canvas.itemconfigure(self._meter_ring, outline="#9CA3AF", width=2)
            self._canvas.itemconfigure(self._label, text="ERR")
        else:
            self._canvas.coords(self._meter_ring, 4, 4, self.SIZE - 4, self.SIZE - 4)
            self._canvas.itemconfigure(self._meter_ring, outline="#111827", width=2)
            self._canvas.itemconfigure(self._label, text="MIC")

    def _on_press(self, event: tk.Event) -> None:  # type: ignore[type-arg]
        self._drag_start_root_x = event.x_root
        self._drag_start_root_y = event.y_root
        self._win_start_x = self._win.winfo_x()
        self._win_start_y = self._win.winfo_y()
        self._dragged = False

    def _on_motion(self, event: tk.Event) -> None:  # type: ignore[type-arg]
        dx = event.x_root - self._drag_start_root_x
        dy = event.y_root - self._drag_start_root_y
        if not self._dragged and (abs(dx) >= self.DRAG_THRESHOLD_PX or abs(dy) >= self.DRAG_THRESHOLD_PX):
            self._dragged = True
        if self._dragged:
            new_x = self._win_start_x + dx
            new_y = self._win_start_y + dy
            self._win.geometry(f"+{new_x}+{new_y}")

    def _on_release(self, _event: tk.Event) -> None:  # type: ignore[type-arg]
        if self._dragged:
            x, y = clamp_to_monitors(
                self._win.winfo_x(), self._win.winfo_y(), self.SIZE, self.SIZE
            )
            self._win.geometry(f"+{x}+{y}")
            if self._on_position_change is not None:
                self._on_position_change(x, y)
            return

        if self._on_click is not None:
            self._on_click()

    def _on_enter(self, _event: tk.Event) -> None:  # type: ignore[type-arg]
        if self._state == "error" and self._error_message:
            self._show_tooltip(self._error_message)

    def _on_leave(self, _event: tk.Event) -> None:  # type: ignore[type-arg]
        self._hide_tooltip()

    def _on_right_click(self, event: tk.Event) -> None:  # type: ignore[type-arg]
        if self._on_quit is None and self._on_open_settings is None:
            return
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

    def _handle_settings(self) -> None:
        if self._on_open_settings is not None:
            self._on_open_settings()

    def _handle_quit(self) -> None:
        if self._on_quit is not None:
            self._on_quit()

    def _show_tooltip(self, text: str) -> None:
        self._hide_tooltip()
        tip = tk.Toplevel(self._win)
        tip.withdraw()
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        lbl = tk.Label(
            tip,
            text=text,
            bg="#1F2937",
            fg="#F9FAFB",
            padx=8,
            pady=4,
            font=("Segoe UI", 9),
            justify="left",
            wraplength=260,
        )
        lbl.pack()
        x = self._win.winfo_x()
        y = self._win.winfo_y() - 36
        tip.geometry(f"+{x}+{max(0, y)}")
        tip_hwnd = apply_no_activate_style(tip)
        ctypes.WinDLL("user32", use_last_error=True).ShowWindow(tip_hwnd, SW_SHOWNOACTIVATE)
        self._tooltip_win = tip

    def _hide_tooltip(self) -> None:
        if self._tooltip_win is not None:
            try:
                self._tooltip_win.destroy()
            except tk.TclError:
                pass
            self._tooltip_win = None
