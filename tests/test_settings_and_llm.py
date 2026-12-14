"""Unit tests for Stage 6 (settings parsing, startup) and Stage 7 (Ollama cleanup)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
import requests

from hydra_voice.system.startup import get_startup_command
from hydra_voice.text.llm_cleanup import OllamaCleaner, is_ollama_available
from hydra_voice.ui.settings import (
    format_dictionary_text,
    format_snippets_text,
    parse_dictionary_text,
    parse_snippets_text,
)


def test_dictionary_parse_and_format() -> None:
    raw = "HydraVoice, Siddharth\nCTranslate2\nHydraVoice\n"
    parsed = parse_dictionary_text(raw)
    assert parsed == ["HydraVoice", "Siddharth", "CTranslate2"]
    assert format_dictionary_text(parsed) == "HydraVoice\nSiddharth\nCTranslate2"


def test_snippets_parse_and_format() -> None:
    raw = "my email => alex@example.com\nsign off => Best regards,\\nAlex.\ninvalid line\n"
    parsed = parse_snippets_text(raw)
    assert parsed == {
        "my email": "alex@example.com",
        "sign off": "Best regards,\nAlex.",
    }
    assert format_snippets_text(parsed) == (
        "my email => alex@example.com\nsign off => Best regards,\\nAlex."
    )


def test_startup_command_non_empty() -> None:
    cmd = get_startup_command()
    assert "hydra_voice.main" in cmd or cmd.endswith('.exe"')


def test_ollama_cleaner_silent_fallback_when_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_post(*args: object, **kwargs: object) -> object:
        raise requests.ConnectionError("Ollama not running")

    monkeypatch.setattr(requests, "post", fail_post)
    cleaner = OllamaCleaner()
    assert cleaner.clean("Meet me on Tuesday, no, Wednesday.") == "Meet me on Tuesday, no, Wednesday."


def test_ollama_cleaner_fallback_on_non_200_and_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    resp = MagicMock()
    resp.status_code = 500
    monkeypatch.setattr(requests, "post", lambda *a, **kw: resp)

    cleaner = OllamaCleaner()
    assert cleaner.clean("Hello world.") == "Hello world."

    resp.status_code = 200
    resp.json.return_value = {"response": "   "}
    assert cleaner.clean("Hello world.") == "Hello world."


def test_ollama_cleaner_success_and_dictionary_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"response": "Meet me on Wednesday."}

    def fake_post(url: str, json: dict, timeout: float) -> MagicMock:
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return resp

    monkeypatch.setattr(requests, "post", fake_post)
    cleaner = OllamaCleaner(model="qwen2.5:1.5b", timeout_s=4.0)
    out = cleaner.clean("Meet me on Tuesday, no, Wednesday.", dictionary=["HydraVoice", "Siddharth"])
    assert out == "Meet me on Wednesday."
    assert captured["url"].endswith("/api/generate")
    assert captured["json"]["model"] == "qwen2.5:1.5b"
    assert "HydraVoice, Siddharth" in captured["json"]["prompt"]
    assert captured["timeout"] == 4.0


def test_is_ollama_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        requests,
        "get",
        lambda *a, **kw: (_ for _ in ()).throw(requests.ConnectionError("down")),
    )
    assert is_ollama_available() is False

    ok_resp = MagicMock()
    ok_resp.status_code = 200
    monkeypatch.setattr(requests, "get", lambda *a, **kw: ok_resp)
    assert is_ollama_available() is True
