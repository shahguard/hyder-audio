"""Unit tests for Stage 4: hotkeys, single-instance guard, and floating button helpers."""

from __future__ import annotations

import pytest

from hydra_voice.system.hotkeys import (
    VK_CONTROL,
    VK_LMENU,
    WM_KEYDOWN,
    WM_KEYUP,
    HotkeyConfigError,
    HotkeyListener,
    parse_hotkey,
)
from hydra_voice.system.single_instance import SingleInstanceError, SingleInstanceGuard
from hydra_voice.ui.button import clamp_to_monitors


def test_parse_hotkey_valid_and_invalid() -> None:
    c1 = parse_hotkey("F9")
    assert c1.vk_code == 0x78
    assert c1.modifiers == frozenset()

    c2 = parse_hotkey("Ctrl+Shift+Space")
    assert c2.vk_code == 0x20
    assert c2.modifiers == frozenset({"ctrl", "shift"})

    for bad in ("", "Ctrl", "Ctrl+UnknownKey", "Ctrl+Alt+Delete", "Win+L", "A+B"):
        with pytest.raises(HotkeyConfigError):
            parse_hotkey(bad)


def test_hotkey_toggle_ignores_autorepeat_and_pause() -> None:
    calls: list[str] = []
    listener = HotkeyListener(hotkey="F9", push_to_talk=False, on_toggle=lambda: calls.append("toggle"))
    vk_f9 = 0x78

    # Press + auto-repeat + release -> only 1 toggle
    listener.process_key_event(WM_KEYDOWN, vk_f9)
    listener.process_key_event(WM_KEYDOWN, vk_f9)
    listener.process_key_event(WM_KEYUP, vk_f9)
    assert calls == ["toggle"]

    # Paused -> ignored
    listener.pause()
    listener.process_key_event(WM_KEYDOWN, vk_f9)
    listener.process_key_event(WM_KEYUP, vk_f9)
    assert calls == ["toggle"]

    listener.resume()
    listener.process_key_event(WM_KEYDOWN, vk_f9)
    listener.process_key_event(WM_KEYUP, vk_f9)
    assert calls == ["toggle", "toggle"]


def test_hotkey_push_to_talk_start_stop_and_modifier_release() -> None:
    events: list[str] = []
    listener = HotkeyListener(
        hotkey="Ctrl+Space",
        push_to_talk=True,
        on_ptt_start=lambda: events.append("start"),
        on_ptt_stop=lambda: events.append("stop"),
    )
    vk_space = 0x20

    listener.process_key_event(WM_KEYDOWN, VK_CONTROL)
    listener.process_key_event(WM_KEYDOWN, vk_space)
    listener.process_key_event(WM_KEYDOWN, vk_space)  # auto-repeat ignored
    assert events == ["start"]

    # Releasing Ctrl while Space is still held must stop PTT
    listener.process_key_event(WM_KEYUP, VK_CONTROL)
    listener.process_key_event(WM_KEYUP, vk_space)
    assert events == ["start", "stop"]


def test_clamp_to_monitors() -> None:
    monitors = [(0, 0, 1920, 1080), (1920, 0, 3840, 1080)]
    # Default when None
    x, y = clamp_to_monitors(None, None, 64, 64, work_areas=monitors)
    assert (x, y) == (1920 - 64 - 32, 1080 - 64 - 48)

    # Way off-screen clamps onto nearest monitor
    cx, cy = clamp_to_monitors(5000, 2000, 64, 64, work_areas=monitors)
    assert cx == 3840 - 64
    assert cy == 1080 - 64


def test_single_instance_mutex() -> None:
    name = "Local\\HydraVoiceTestMutex_Unique_12345"
    g1 = SingleInstanceGuard(name)
    g2 = SingleInstanceGuard(name)
    assert g1.acquire() is True
    assert g2.acquire() is False
    with pytest.raises(SingleInstanceError):
        with SingleInstanceGuard(name):
            pass
    g1.release()
    assert g2.acquire() is True
    g2.release()


def test_hotkey_swallow_toggle_and_ptt() -> None:
    # Default Ctrl+Alt+Space: swallow main key Space, never swallow bare modifiers
    listener = HotkeyListener(hotkey="Ctrl+Alt+Space", push_to_talk=True, swallow_hotkey=True)
    vk_space = 0x20

    assert listener.should_swallow_event(WM_KEYDOWN, VK_CONTROL) is False
    assert listener.should_swallow_event(WM_KEYDOWN, VK_LMENU) is False
    assert listener.should_swallow_event(WM_KEYDOWN, vk_space) is True
    assert listener.should_swallow_event(WM_KEYUP, vk_space) is True
    assert listener.should_swallow_event(WM_KEYUP, VK_LMENU) is False
    assert listener.should_swallow_event(WM_KEYUP, VK_CONTROL) is False

    # Paused or swallow disabled -> never swallow
    listener.pause()
    assert listener.should_swallow_event(WM_KEYDOWN, VK_CONTROL) is False
    assert listener.should_swallow_event(WM_KEYDOWN, VK_LMENU) is False
    assert listener.should_swallow_event(WM_KEYDOWN, vk_space) is False

    listener_noswallow = HotkeyListener(hotkey="F9", swallow_hotkey=False)
    assert listener_noswallow.should_swallow_event(WM_KEYDOWN, 0x78) is False
