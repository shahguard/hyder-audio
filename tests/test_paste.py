"""Unit tests for Stage 3 Windows paste/clipboard logic (using mocks)."""

from __future__ import annotations

import pytest

import hydra_voice.system.paste as paste_mod
from hydra_voice.system.paste import ElevatedWindowError, PasteError, paste_text


def test_elevated_window_raises_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paste_mod, "is_foreground_elevated_blocked", lambda: True)
    with pytest.raises(ElevatedWindowError, match="Administrator"):
        paste_text("hello")


def test_auto_falls_back_to_typing_when_clipboard_cannot_save(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    typed: list[str] = []
    monkeypatch.setattr(paste_mod, "is_foreground_elevated_blocked", lambda: False)
    monkeypatch.setattr(paste_mod, "wait_for_modifiers_released", lambda timeout_s=0.8: True)
    monkeypatch.setattr(paste_mod, "save_clipboard_formats", lambda: None)
    monkeypatch.setattr(paste_mod, "type_unicode_text", lambda t: typed.append(t))

    used = paste_text("Hello world", paste_method="auto")
    assert used == "typing"
    assert typed == ["Hello world"]


def test_clipboard_only_refuses_to_clobber_unreadable_clipboard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(paste_mod, "is_foreground_elevated_blocked", lambda: False)
    monkeypatch.setattr(paste_mod, "wait_for_modifiers_released", lambda timeout_s=0.8: True)
    monkeypatch.setattr(paste_mod, "save_clipboard_formats", lambda: None)

    with pytest.raises(PasteError, match="snapshot"):
        paste_text("Hello world", paste_method="clipboard")


def test_clipboard_saves_pastes_and_restores(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[object] = []
    saved_snapshot = [(13, b"old\x00\x00")]

    monkeypatch.setattr(paste_mod, "is_foreground_elevated_blocked", lambda: False)
    monkeypatch.setattr(paste_mod, "wait_for_modifiers_released", lambda timeout_s=0.8: True)
    monkeypatch.setattr(paste_mod, "save_clipboard_formats", lambda: saved_snapshot)
    monkeypatch.setattr(paste_mod, "set_clipboard_unicode", lambda t: events.append(("set", t)))
    monkeypatch.setattr(
        paste_mod,
        "send_paste_shortcut",
        lambda use_shift_insert=False: events.append(("shortcut", use_shift_insert)),
    )
    monkeypatch.setattr(
        paste_mod,
        "restore_clipboard_formats",
        lambda fmts: events.append(("restore", fmts)) or True,
    )

    used = paste_text("New text", paste_method="auto", use_shift_insert=True, restore_delay_s=0.0)
    assert used == "clipboard"
    assert events == [
        ("set", "New text"),
        ("shortcut", True),
        ("restore", saved_snapshot),
    ]


def test_typing_method_skips_clipboard(monkeypatch: pytest.MonkeyPatch) -> None:
    typed: list[str] = []
    monkeypatch.setattr(paste_mod, "is_foreground_elevated_blocked", lambda: False)
    monkeypatch.setattr(paste_mod, "wait_for_modifiers_released", lambda timeout_s=0.8: True)
    monkeypatch.setattr(
        paste_mod,
        "save_clipboard_formats",
        lambda: (_ for _ in ()).throw(AssertionError("clipboard should not be touched")),
    )
    monkeypatch.setattr(paste_mod, "type_unicode_text", lambda t: typed.append(t))

    used = paste_text("Direct typing", paste_method="typing")
    assert used == "typing"
    assert typed == ["Direct typing"]
