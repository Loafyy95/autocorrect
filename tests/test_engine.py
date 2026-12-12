"""Tests for correction engine."""

import pytest
from unittest.mock import Mock, MagicMock, patch

from autocorrect.engine import CorrectionEngine, CorrectionResult
from autocorrect.personal_dict import init_db, add_correction, add_word


class MockLLMService:
    """Mock LLM service for testing."""

    def __init__(self):
        self.responses = {}

    def correct_spelling(self, word: str) -> str:
        return self.responses.get(f"spelling:{word}", word)

    def correct_grammar(self, text: str, context: str = "") -> str:
        return self.responses.get(f"grammar:{text}", text)

    def predict_next(self, context: str) -> list:
        return self.responses.get(f"prediction:{context}", [])

    def fix_punctuation(self, text: str) -> str:
        return self.responses.get(f"punctuation:{text}", text)

    def fix_capitalization(self, text: str) -> str:
        return self.responses.get(f"capitalization:{text}", text)

    def start(self):
        return True

    def wait_ready(self, timeout=30):
        return True

    def stop(self):
        pass


@pytest.fixture
def mock_llm():
    """Create mock LLM service."""
    return MockLLMService()


@pytest.fixture
def config():
    """Test configuration."""
    return {
        "general": {"enabled": True},
        "correction": {
            "spelling_enabled": True,
            "grammar_enabled": True,
            "prediction_enabled": True,
            "auto_capitalize": True,
            "smart_punctuation": True,
            "correction_delay_ms": 50,
            "min_word_length": 2,
        },
        "apps": {"allow_list": [], "block_list": []},
        "llm": {},
        "privacy": {"max_buffer_chars": 500},
        "testing": {"skip_hook": True},
    }


def test_engine_creation(mock_llm, config):
    """Test engine creation."""
    engine = CorrectionEngine(mock_llm, config)
    assert engine is not None
    assert engine.config == config


def test_determine_correction_type(mock_llm, config):
    """Test correction type determination."""
    engine = CorrectionEngine(mock_llm, config)

    # Spelling for regular words
    assert engine._determine_correction_type("teh", "hello ") == "spelling"

    # Grammar for sentence boundaries (context must END with .!? )
    assert engine._determine_correction_type("go", "He ") == "spelling"  # Not sentence end
    assert engine._determine_correction_type("go", "He goes. ") == "grammar"  # Ends with period
    assert engine._determine_correction_type("go", "Hello! ") == "grammar"  # Ends with exclamation
    assert engine._determine_correction_type("go", "What? ") == "grammar"  # Ends with question


def test_extract_sentence(mock_llm, config):
    """Test sentence extraction."""
    engine = CorrectionEngine(mock_llm, config)

    assert engine._extract_sentence("Hello world. This is a test") == "This is a test"
    assert engine._extract_sentence("No punctuation here") == "No punctuation here"
    assert engine._extract_sentence("End with period. ") == ""


def test_extract_corrected_word(mock_llm, config):
    """Test extracting corrected word from sentence."""
    engine = CorrectionEngine(mock_llm, config)

    # Same word count
    result = engine._extract_corrected_word("go", "He go", "He goes")
    assert result == "goes"

    # Different word counts
    result = engine._extract_corrected_word("to", "want to go", "want to")
    assert result is None


def test_learned_correction(mock_llm, config):
    """Test that learned corrections are used."""
    init_db()
    add_correction("custom", "learned")

    engine = CorrectionEngine(mock_llm, config)
    engine.start()

    # Mock the apply method
    applied = []
    def mock_apply(hwnd, orig, corr, ctype, conf):
        applied.append((orig, corr))
        return True
    engine._apply_correction = mock_apply

    # Trigger word boundary
    engine._on_word_boundary("custom", "", 12345)

    assert len(applied) == 1
    assert applied[0] == ("custom", "learned")

    engine.stop()


def test_personal_dict_integration(mock_llm, config):
    """Test personal dictionary integration."""
    init_db()
    add_word("knownword")

    engine = CorrectionEngine(mock_llm, config)
    engine.start()

    # Known words should not trigger correction
    engine._apply_correction = Mock()

    engine._on_word_boundary("knownword", "", 12345)

    # Should not have called apply_correction
    engine._apply_correction.assert_not_called()

    engine.stop()


def test_stats(mock_llm, config):
    """Test statistics tracking."""
    engine = CorrectionEngine(mock_llm, config)

    stats = engine.get_stats()
    assert "spelling_corrections" in stats
    assert "grammar_corrections" in stats
    assert "predictions_shown" in stats
    assert "uptime" in stats
    assert stats["spelling_corrections"] == 0


def test_update_config(mock_llm, config):
    """Test config update."""
    engine = CorrectionEngine(mock_llm, config)
    engine.start()

    new_config = config.copy()
    new_config["correction"]["spelling_enabled"] = False
    engine.update_config(new_config)

    assert engine.config["correction"]["spelling_enabled"] is False
    engine.stop()