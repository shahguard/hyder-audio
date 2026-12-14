"""Unit tests for Stage 2 rule-based cleanup (fillers, commands, Devanagari, snippets)."""

from __future__ import annotations

from hydra_voice.text.rules import (
    apply_spoken_commands,
    clean_text_rules,
    expand_snippets,
    fix_spacing_and_capitalization,
    remove_fillers,
)


def test_english_filler_removal_positions() -> None:
    # Start, middle, and end
    assert remove_fillers("Um hello there") == "hello there"
    assert remove_fillers("I think uh we should go") == "I think we should go"
    assert remove_fillers("Sounds good um") == "Sounds good"
    assert remove_fillers("So, you know, it works") == "So it works"
    assert remove_fillers("I like this feature") == "I like this feature"


def test_hindi_romanized_fillers_conservative() -> None:
    assert remove_fillers("Iska matlab kya hai") == "Iska matlab kya hai"
    assert remove_fillers("Toh main kal aaunga") == "Toh main kal aaunga"
    assert remove_fillers("I was, matlab, thinking about it") == "I was, thinking about it"
    assert remove_fillers("Toh, toh, let us start") == "let us start"
    assert remove_fillers("Matlab, we need to fix this") == "we need to fix this"


def test_hindi_devanagari_fillers_conservative() -> None:
    # Real Hindi sentences must be preserved
    assert remove_fillers("इसका मतलब क्या है") == "इसका मतलब क्या है"
    assert remove_fillers("तो मैं कल आऊंगा") == "तो मैं कल आऊंगा"
    assert remove_fillers("यानी आप आ रहे हैं") == "यानी आप आ रहे हैं"

    # Hesitation/parenthetical/repeated Devanagari fillers are removed
    assert remove_fillers("मैं, मतलब, घर जा रहा हूँ") == "मैं, घर जा रहा हूँ"
    assert remove_fillers("तो, तो, शुरू करते हैं") == "शुरू करते हैं"
    assert remove_fillers("यानी, मुझे लगता है") == "मुझे लगता है"


def test_devanagari_danda_spacing_and_mixed_text() -> None:
    assert fix_spacing_and_capitalization("नमस्ते ।आप कैसे हैं ।") == "नमस्ते। आप कैसे हैं।"
    mixed = "um नमस्ते । hello world full stop"
    assert clean_text_rules(mixed) == "नमस्ते। Hello world."


def test_spoken_commands_and_punctuation() -> None:
    raw = "hello comma world new line how are you question mark new paragraph i am fine full stop"
    assert clean_text_rules(raw) == "Hello, world\nHow are you?\n\nI am fine."


def test_real_use_of_comma_in_sentence() -> None:
    assert clean_text_rules("use a comma here") == "Use a comma here"
    assert clean_text_rules("comma separated values") == "Comma separated values"
    assert clean_text_rules("the question mark is missing") == "The question mark is missing"


def test_repeated_commands() -> None:
    assert clean_text_rules("hello new line new line world") == "Hello\n\nWorld"
    assert clean_text_rules("wait comma comma please") == "Wait, please"


def test_hindi_mixed_spoken_commands() -> None:
    raw = "नमस्ते full stop how are you question mark"
    assert clean_text_rules(raw) == "नमस्ते. How are you?"


def test_filler_only_returns_empty() -> None:
    assert clean_text_rules("um uh erm") == ""


def test_snippets_case_insensitive_and_empty_trigger() -> None:
    snippets = {"": "ignored", "My Phone": "+91-99999-00000"}
    assert clean_text_rules("MY PHONE", snippets=snippets) == "+91-99999-00000"


def test_spacing_and_capitalization() -> None:
    assert fix_spacing_and_capitalization("hello ,world.how are you ?") == "Hello, world. How are you?"


def test_snippets_exact_inline_and_with_punctuation() -> None:
    snippets = {
        "my email": "alex@example.com",
        "sign off": "Best regards,\nAlex.",
        "v1.0 tag": "release-v1.0!",
    }
    assert clean_text_rules("My email.", snippets=snippets) == "alex@example.com"
    assert clean_text_rules("Sign off!", snippets=snippets) == "Best regards,\nAlex."
    assert (
        expand_snippets("Please use v1.0 tag for this", snippets)
        == "Please use release-v1.0! for this"
    )


def test_empty_and_whitespace_inputs() -> None:
    assert clean_text_rules("") == ""
    assert clean_text_rules("   \t\n  ") == ""
    assert apply_spoken_commands("") == ""
    assert expand_snippets("", {"a": "b"}) == ""
