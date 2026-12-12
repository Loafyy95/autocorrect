"""Tests for the fallback LLM service."""

import pytest

from autocorrect.llm_service import FallbackLLMService


def test_spelling_cache_does_not_collide():
    """Cache keys must differ per word (was: prompt[:200] shared by all words)."""
    svc = FallbackLLMService({})
    if svc._symspell is None:
        pytest.skip("symspell dictionary unavailable")

    assert svc.correct_spelling("teh") == "the"
    assert svc.correct_spelling("recieve") == "receive"
    assert svc.correct_spelling("adress") == "address"


def test_proper_nouns_not_rewritten():
    """Capitalized words must never be rewritten."""
    svc = FallbackLLMService({})
    if svc._symspell is None:
        pytest.skip("symspell dictionary unavailable")

    assert svc.correct_spelling("Zelensky") == "Zelensky"


def test_suggest_returns_popup_choices():
    """Introspection for the suggestion popup: up to 3 real alternatives."""
    svc = FallbackLLMService({})
    if svc._symspell is None:
        pytest.skip("symspell dictionary unavailable")

    options = svc.suggest("teh")
    assert options
    assert "the" in options
    assert len(options) <= 3


def test_no_random_related_word_rewrites():
    """Known words and alphanumeric tokens are never rewritten."""
    svc = FallbackLLMService({})
    if svc._symspell is None:
        pytest.skip("symspell dictionary unavailable")

    assert svc.correct_spelling("warzone") == "warzone"  # known via wordlist
    assert svc.correct_spelling("mp3") == "mp3"          # digits: never rewrite
    assert svc.correct_spelling("win10") == "win10"


def test_emoji_suggestions():
    from autocorrect.emoji import suggest_emoji
    assert suggest_emoji("happy") == "😄"
    assert suggest_emoji("zzzzzz") == ""
