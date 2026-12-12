"""Tests for the built-in English word list."""

from autocorrect.wordlist import is_english_word, word_count


def test_common_words_are_known():
    assert is_english_word("hello")
    assert is_english_word("computer")
    assert is_english_word("Hello")  # case-insensitive
    assert is_english_word("warzone")  # curated additions
    assert is_english_word("john")  # names (4+ letters tier)


def test_nonsense_is_unknown():
    assert not is_english_word("zzqqx")


def test_short_typos_stay_unknown():
    """The extended list contains archaic entries like 'teh'; the length tier
    must keep them unknown so the core correction still works."""
    assert not is_english_word("teh")
    assert not is_english_word("yoy")


def test_dictionary_is_large():
    """The wordlist is bundled with the package: 300k+ words out of the box."""
    assert word_count() > 300_000
