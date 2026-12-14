"""Tier-2 optional local LLM cleanup behind a swappable TextCleaner interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional, Sequence

import requests

from hydra_voice.text.rules import clean_text_rules


class TextCleaner(ABC):
    """Abstract interface for text post-processing / cleanup."""

    @abstractmethod
    def clean(self, text: str, dictionary: Sequence[str] = ()) -> str:
        """Clean and format dictated text."""


class RuleBasedCleaner(TextCleaner):
    """Tier-1 deterministic rule-based cleaner."""

    def __init__(self, snippets: Optional[dict[str, str]] = None) -> None:
        self._snippets = snippets or {}

    def clean(self, text: str, dictionary: Sequence[str] = ()) -> str:
        del dictionary
        return clean_text_rules(text, snippets=self._snippets)


def is_ollama_available(
    base_url: str = "http://127.0.0.1:11434",
    timeout_s: float = 1.5,
) -> bool:
    """Return True if a local Ollama server responds on /api/tags."""
    try:
        resp = requests.get(f"{base_url.rstrip('/')}/api/tags", timeout=timeout_s)
        return resp.status_code == 200
    except requests.RequestException:
        return False


class OllamaCleaner(TextCleaner):
    """Optional local LLM cleanup using Ollama (qwen2.5:1.5b, Apache-2.0).

    Fixes grammar, punctuation, and self-corrections without answering or
    adding content. Silently falls back to the input text if Ollama is not
    running or times out.
    """

    def __init__(
        self,
        model: str = "qwen2.5:1.5b",
        base_url: str = "http://127.0.0.1:11434",
        timeout_s: float = 5.0,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s

    def _build_prompt(self, text: str, dictionary: Sequence[str]) -> str:
        terms = ", ".join(t.strip() for t in dictionary if t.strip())
        dict_block = f"\nPreferred spellings/jargon: {terms}" if terms else ""
        return (
            "You are a dictation cleanup filter. Clean up the dictated text below:\n"
            "- Fix grammar and punctuation.\n"
            "- Apply spoken self-corrections (e.g. 'Tuesday, no, Wednesday' -> 'Wednesday').\n"
            "- Preserve the speaker's language (English, Hindi, or mixed).\n"
            "- NEVER answer questions, NEVER add new content, NEVER explain.\n"
            "- Return ONLY the cleaned text and nothing else."
            f"{dict_block}\n\n"
            f"Dictated text:\n{text}"
        )

    def clean(self, text: str, dictionary: Sequence[str] = ()) -> str:
        """Clean text via local Ollama, silently returning input text on any failure."""
        if not text or not text.strip():
            return text

        payload = {
            "model": self.model,
            "prompt": self._build_prompt(text, dictionary),
            "stream": False,
            "options": {"temperature": 0.0},
        }
        try:
            resp = requests.post(
                f"{self.base_url}/api/generate",
                json=payload,
                timeout=self.timeout_s,
            )
            if resp.status_code != 200:
                return text
            data = resp.json()
            cleaned = str(data.get("response", "")).strip()
            if not cleaned:
                return text
            return cleaned
        except (requests.RequestException, ValueError, KeyError):
            return text
