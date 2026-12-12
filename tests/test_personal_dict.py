"""Tests for personal dictionary module."""

import tempfile
import os
from pathlib import Path

import pytest

# Set up test environment
os.environ["HOME"] = tempfile.gettempdir()

from autocorrect.personal_dict import (
    init_db, add_word, add_correction, get_correction,
    is_known_word, get_top_words, get_top_corrections,
    search_words, delete_word, delete_correction, get_stats,
    export_dictionary, import_dictionary, set_db_paths
)


@pytest.fixture(autouse=True)
def temp_dict():
    """Create a temporary dictionary for each test."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir_path = Path(tmpdir)
        db_path = tmpdir_path / "test_dict.db"
        key_path = tmpdir_path / "test_key.bin"
        set_db_paths(db_path, key_path)
        init_db()
        yield
        # Cleanup handled by TemporaryDirectory


def test_init_db():
    """Test database initialization."""
    init_db()
    stats = get_stats()
    assert stats["unique_words"] == 0
    assert stats["unique_corrections"] == 0


def test_add_word():
    """Test adding words."""
    init_db()

    add_word("hello")
    add_word("world")
    add_word("hello")  # Duplicate

    assert is_known_word("hello")
    assert is_known_word("world")
    assert not is_known_word("unknown")

    stats = get_stats()
    assert stats["unique_words"] == 2
    assert stats["total_word_occurrences"] == 3


def test_add_correction():
    """Test adding corrections."""
    init_db()

    add_correction("teh", "the")
    add_correction("recieve", "receive")

    assert get_correction("teh") == "the"
    assert get_correction("recieve") == "receive"
    assert get_correction("unknown") is None


def test_get_top_words():
    """Test getting top words."""
    init_db()

    for _ in range(5):
        add_word("common")
    for _ in range(3):
        add_word("less_common")
    add_word("rare")

    top = get_top_words(limit=10, min_count=1)
    assert len(top) == 3
    assert top[0]["word"] == "common"
    assert top[0]["count"] == 5
    assert top[1]["word"] == "less_common"
    assert top[1]["count"] == 3


def test_get_top_corrections():
    """Test getting top corrections."""
    init_db()

    for _ in range(4):
        add_correction("teh", "the")
    for _ in range(2):
        add_correction("adress", "address")

    top = get_top_corrections(limit=10)
    assert len(top) == 2
    assert top[0]["bad_word"] == "teh"
    assert top[0]["count"] == 4


def test_search_words():
    """Test searching words."""
    init_db()

    add_word("hello")
    add_word("help")
    add_word("world")

    results = search_words("hel")
    assert len(results) == 2
    words = [r["word"] for r in results]
    assert "hello" in words
    assert "help" in words


def test_delete_word():
    """Test deleting words."""
    init_db()

    add_word("todelete")
    assert is_known_word("todelete")

    assert delete_word("todelete")
    assert not is_known_word("todelete")
    assert not delete_word("nonexistent")


def test_delete_correction():
    """Test deleting corrections."""
    init_db()

    add_correction("bad", "good")
    assert get_correction("bad") == "good"

    assert delete_correction("bad")
    assert get_correction("bad") is None
    assert not delete_correction("nonexistent")


def test_get_stats():
    """Test statistics."""
    init_db()

    add_word("aa")
    add_word("bb")
    add_word("aa")
    add_correction("x", "y")

    stats = get_stats()
    assert stats["unique_words"] == 2
    assert stats["unique_corrections"] == 1
    assert stats["total_word_occurrences"] == 3
    assert stats["total_correction_occurrences"] == 1


def test_export_import():
    """Test export and import."""
    import tempfile

    init_db()

    add_word("export_test")
    add_correction("badexp", "goodexp")

    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
        temp_path = Path(f.name)

    try:
        assert export_dictionary(temp_path)

        # Reset and import
        import autocorrect.personal_dict as pd
        pd.init_db()  # Re-init clears

        words, corrections = import_dictionary(temp_path)
        assert words == 1
        assert corrections == 1
        assert is_known_word("export_test")
        assert get_correction("badexp") == "goodexp"
    finally:
        temp_path.unlink(missing_ok=True)


def test_case_insensitive():
    """Test case insensitivity."""
    init_db()

    add_word("Hello")
    add_word("WORLD")

    assert is_known_word("hello")
    assert is_known_word("world")
    assert get_correction("Teh") is None  # Not added yet

    add_correction("TeH", "The")
    assert get_correction("teh") == "the"


def test_storage_is_encrypted():
    """Words and corrections must not appear in plaintext in the DB file."""
    init_db()

    add_word("secretzz")
    add_correction("typzz", "goodzz")

    import autocorrect.personal_dict as pd
    raw = pd._DB_PATH.read_bytes()
    assert b"secretzz" not in raw
    assert b"typzz" not in raw
    assert b"goodzz" not in raw

    # Lookups still work
    assert is_known_word("secretzz")
    assert get_correction("typzz") == "goodzz"