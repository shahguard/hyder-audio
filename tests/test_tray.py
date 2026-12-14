"""Unit tests for Stage 5 native Win32 TrayIcon."""

from __future__ import annotations

import ctypes

from hydra_voice.ui.tray import (
    ID_QUIT,
    ID_SETTINGS,
    ID_TOGGLE_PAUSE,
    ID_TOGGLE_RECORD,
    TrayIcon,
    create_solid_circle_icon,
)


def test_create_and_destroy_icon() -> None:
    hicon = create_solid_circle_icon(34, 197, 94)
    assert hicon != 0
    assert ctypes.WinDLL("user32", use_last_error=True).DestroyIcon(hicon)


def test_tray_command_dispatch_and_state_tips() -> None:
    events: list[str] = []
    tray = TrayIcon(
        on_toggle_recording=lambda: events.append("toggle"),
        on_open_settings=lambda: events.append("settings"),
        on_toggle_pause=lambda: events.append("pause"),
        on_quit=lambda: events.append("quit"),
    )

    assert tray._current_icon_and_tip()[1] == "Hydra Voice — Ready"
    tray.set_paused(True)
    assert tray._current_icon_and_tip()[1] == "Hydra Voice — Hotkey Paused"
    tray.set_listening(True)
    assert tray._current_icon_and_tip()[1] == "Hydra Voice — Listening"

    tray._handle_command(ID_TOGGLE_RECORD)
    tray._handle_command(ID_SETTINGS)
    tray._handle_command(ID_TOGGLE_PAUSE)
    tray._handle_command(ID_QUIT)
    assert events == ["toggle", "settings", "pause", "quit"]


def test_tray_start_and_stop_lifecycle() -> None:
    tray = TrayIcon()
    tray.start()
    assert tray._hwnd is not None
    tray.set_listening(True)
    tray.set_paused(True)
    tray.stop()
    assert tray._hwnd is None
