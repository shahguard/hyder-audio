"""Tier-1 rule-based text cleanup: fillers, spoken commands, spacing, and snippets."""

from __future__ import annotations

import re
from typing import Mapping, Optional


# Spoken punctuation / formatting commands (longest phrases first).
# Negative lookbehind/lookahead avoids replacing grammatical uses like "use a comma here".
_ARTICLE_PREFIX = r"(?<!\ba\s)(?<!\ban\s)(?<!\bthe\s)(?<!\bthis\s)(?<!\bthat\s)(?<!\bno\s)"
_SPOKEN_COMMANDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(_ARTICLE_PREFIX + r"\bnew\s+paragraph\b(?!\s+(?:character|key))[.,!?]*", re.IGNORECASE),
        "\n\n",
    ),
    (
        re.compile(_ARTICLE_PREFIX + r"\bnew\s+line\b(?!\s+(?:character|key))[.,!?]*", re.IGNORECASE),
        "\n",
    ),
    (
        re.compile(_ARTICLE_PREFIX + r"\bquestion\s+mark\b(?!\s+(?:key|icon))[.,!?]*", re.IGNORECASE),
        "?",
    ),
    (
        re.compile(_ARTICLE_PREFIX + r"\bfull\s+stop\b(?!\s+(?:key|here))[.,!?]*", re.IGNORECASE),
        ".",
    ),
    (
        re.compile(
            _ARTICLE_PREFIX + r"\bcomma\b(?!-|\s+(?:separated|splice|key|here))[.,!?]*",
            re.IGNORECASE,
        ),
        ",",
    ),
)

# Unambiguous English hesitation fillers
_ENGLISH_FILLER_RE = re.compile(
    r"(?:(?<=^)|(?<=[\s,।]))(?:um+|uh+|uhm+|erm+|ah+)(?=$|[\s,।.!?])",
    re.IGNORECASE,
)

# "you know" only when used as a parenthetical/hesitation filler
_YOU_KNOW_RE = re.compile(
    r"(?:,\s*\byou\s+know\b\s*,|(?:^|(?<=\s))you\s+know\s*,)",
    re.IGNORECASE,
)

# Conservative Hindi/Hinglish fillers (romanized + Devanagari) ONLY when clearly
# used as repeated, comma-parenthetical, or leading-comma hesitation markers.
_HINDI_FILLER_TOKEN = r"(?:matlab|toh|yaani|मतलब|तो|यानी)"
_HINDI_REPEAT_FILLER_RE = re.compile(
    rf"(?:(?<=^)|(?<=[\s,।]))({_HINDI_FILLER_TOKEN})(?:\s*,?\s*\1)+(?=$|[\s,।.!?])",
    re.IGNORECASE,
)
_HINDI_PAREN_FILLER_RE = re.compile(
    rf",\s*{_HINDI_FILLER_TOKEN}\s*,",
    re.IGNORECASE,
)
_HINDI_LEADING_FILLER_RE = re.compile(
    rf"^\s*{_HINDI_FILLER_TOKEN}\s*,\s*",
    re.IGNORECASE,
)


def remove_fillers(text: str) -> str:
    """Remove common English fillers and conservative Hindi/Devanagari hesitation fillers."""
    out = _HINDI_REPEAT_FILLER_RE.sub("", text)
    out = _HINDI_PAREN_FILLER_RE.sub(",", out)
    out = _HINDI_LEADING_FILLER_RE.sub("", out)
    out = _YOU_KNOW_RE.sub(" ", out)
    out = _ENGLISH_FILLER_RE.sub("", out)
    # Clean up orphaned commas/spaces left by filler removal
    out = re.sub(r"\s*,\s*,+", ",", out)
    out = re.sub(r"^\s*,\s*", "", out)
    out = re.sub(r"\s*,\s*$", "", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out.strip()


def apply_spoken_commands(text: str) -> str:
    """Replace spoken formatting/punctuation commands with their symbols."""
    out = text
    for pattern, replacement in _SPOKEN_COMMANDS:
        out = pattern.sub(replacement, out)
    return out


def fix_spacing_and_capitalization(text: str) -> str:
    """Normalize whitespace around punctuation (including Devanagari danda) and capitalize."""
    if not text:
        return ""

    # Normalize spaces around newlines
    out = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
    # Collapse >2 consecutive newlines to a paragraph break
    out = re.sub(r"\n{3,}", "\n\n", out)
    # Collapse multiple spaces/tabs on a line
    out = re.sub(r"[ \t]{2,}", " ", out)
    # Remove space before punctuation (including Devanagari danda "।")
    out = re.sub(r"[ \t]+([,.?!:;।])", r"\1", out)
    # Collapse duplicate punctuation like ".." or ",," or "।।"
    out = re.sub(r"([,.?!।])\1+", r"\1", out)
    # Ensure a space after punctuation when followed by a non-space/non-punct character
    out = re.sub(r"([,.?!:;।])([^\s\n,.?!:;।])", r"\1 \2", out)

    # Capitalize start of text, after sentence-ending punctuation (including "।"), and after newlines
    chars = list(out)
    cap_next = True
    for i, ch in enumerate(chars):
        if cap_next and ch.isalpha():
            if ch.isascii():
                chars[i] = ch.upper()
            cap_next = False
        elif ch in ".?!।\n":
            cap_next = True
        elif not ch.isspace():
            cap_next = False

    return "".join(chars).strip()


def expand_snippets(text: str, snippets: Optional[Mapping[str, str]]) -> str:
    """Expand trigger phrases from personal snippets (case-insensitive)."""
    if not text or not snippets:
        return text

    # Exact whole-utterance match (ignoring trailing punctuation/whitespace)
    normalized = re.sub(r"[\s.?!,।]+$", "", text.strip()).lower()
    for trigger, expansion in snippets.items():
        trig_clean = re.sub(r"[\s.?!,।]+$", "", trigger.strip()).lower()
        if trig_clean and normalized == trig_clean:
            return expansion

    # Otherwise, replace longer triggers first (works even when trigger contains punctuation)
    out = text
    for trigger in sorted(snippets.keys(), key=len, reverse=True):
        trig_clean = trigger.strip()
        if not trig_clean:
            continue
        pattern = re.compile(rf"(?<!\w){re.escape(trig_clean)}(?!\w)", re.IGNORECASE)
        out = pattern.sub(lambda _m, exp=snippets[trigger]: exp, out)
    return out


def clean_text_rules(text: str, snippets: Optional[Mapping[str, str]] = None) -> str:
    """Run the full Tier-1 rule-based cleanup pipeline."""
    if not text or not text.strip():
        return ""

    out = remove_fillers(text)
    out = apply_spoken_commands(out)
    out = fix_spacing_and_capitalization(out)
    out = expand_snippets(out, snippets)
    return out
