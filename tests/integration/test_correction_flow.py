"""Integration tests for full correction flow."""

import tempfile
from pathlib import Path

import pytest
from unittest.mock import Mock, MagicMock, patch

from autocorrect.engine import CorrectionEngine
from autocorrect.personal_dict import init_db, add_correction, get_stats, set_db_paths
from autocorrect.config import load_config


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


class MockLLMService:
    """Mock LLM service for integration testing."""

    def __init__(self):
        self.call_log = []

    def correct_spelling(self, word: str) -> str:
        self.call_log.append(("spelling", word))
        corrections = {
            "teh": "the",
            "recieve": "receive",
            "accomodate": "accommodate",
            "adress": "address",
            "seperate": "separate",
        }
        return corrections.get(word, word)

    def correct_grammar(self, text: str, context: str = "") -> str:
        self.call_log.append(("grammar", text))
        corrections = {
            "he go to school": "He goes to school.",
            "she dont like it": "She doesn't like it.",
            "they was happy": "They were happy.",
        }
        return corrections.get(text.lower(), text)

    def predict_next(self, context: str) -> list:
        self.call_log.append(("prediction", context))
        predictions = {
            "hello ": ["world", "there", "friend"],
            "how are ": ["you", "you doing", "things"],
        }
        return predictions.get(context, [])

    def fix_punctuation(self, text: str) -> str:
        self.call_log.append(("punctuation", text))
        return text

    def fix_capitalization(self, text: str) -> str:
        self.call_log.append(("capitalization", text))
        return text

    def start(self):
        return True

    def wait_ready(self, timeout=30):
        return True

    def stop(self):
        pass


@pytest.fixture
def engine(temp_dict):
    """Create engine with mock LLM."""
    # temp_dict fixture runs first (autouse), setting up isolated DB paths
    init_db()
    config = load_config()
    config["general"]["enabled"] = True
    config["correction"]["spelling_enabled"] = True
    config["correction"]["grammar_enabled"] = True
    config["correction"]["prediction_enabled"] = True
    # keep the suite hermetic: never start LanguageTool on test sentences
    config.setdefault("testing", {})["disable_grammar"] = True
    # hermetic: never install a real system-wide keyboard hook during tests
    config["testing"]["skip_hook"] = True

    llm = MockLLMService()
    eng = CorrectionEngine(llm, config)
    eng.start()
    yield eng
    eng.stop()


def test_spelling_correction_flow(engine):
    """Test full spelling correction flow."""
    # Mock the apply_correction to capture what would be applied
    applied = []
    def mock_apply(hwnd, orig, corr, ctype, conf):
        applied.append({"original": orig, "corrected": corr, "type": ctype})
        return True

    engine._apply_correction = mock_apply

    # Simulate typing "teh " (with space boundary)
    engine._on_word_boundary("teh", "", 12345)

    assert len(applied) == 1
    assert applied[0]["original"] == "teh"
    assert applied[0]["corrected"] == "the"
    assert applied[0]["type"] == "spelling"


def test_grammar_correction_flow(engine):
    """Test full grammar correction flow."""
    applied = []
    def mock_apply(hwnd, orig, corr, ctype, conf):
        applied.append({"original": orig, "corrected": corr, "type": ctype})
        return True

    engine._apply_correction = mock_apply

    # Grammar correction triggers when context ends with sentence terminator
    # Simulate: user typed "he go to school." (with period)
    # The period triggers grammar correction on the preceding sentence
    engine._on_word_boundary("he", "", 12345)
    engine._on_word_boundary("go", "he ", 12345)
    engine._on_word_boundary("to", "he go ", 12345)
    engine._on_word_boundary("school", "he go to ", 12345)
    # Typing period triggers grammar correction on "he go to school"
    engine._on_word_boundary(".", "he go to school ", 12345)

    # Should have triggered grammar correction
    grammar_corrections = [a for a in applied if a["type"] == "grammar"]
    assert len(grammar_corrections) >= 1


def test_learned_correction_priority(engine):
    """Test that learned corrections take priority over LLM."""
    # Add a custom learned correction
    add_correction("customtypo", "customfix")

    applied = []
    def mock_apply(hwnd, orig, corr, ctype, conf):
        applied.append({"original": orig, "corrected": corr, "type": ctype})
        return True

    engine._apply_correction = mock_apply

    engine._on_word_boundary("customtypo", "", 12345)

    assert len(applied) == 1
    assert applied[0]["corrected"] == "customfix"
    assert applied[0]["type"] == "learned"


def test_known_word_no_correction(engine):
    """Test that known words don't trigger correction."""
    from autocorrect.personal_dict import add_word
    add_word("knownword")

    engine._apply_correction = Mock()

    engine._on_word_boundary("knownword", "", 12345)

    engine._apply_correction.assert_not_called()


def test_prediction_triggered(engine):
    """Test that predictions are triggered after words."""
    predictions_received = []
    def mock_prediction(preds):
        predictions_received.extend(preds)

    engine._on_prediction = mock_prediction

    engine._on_word_boundary("hello", "", 12345)

    # Give time for async prediction
    import time
    time.sleep(0.1)

    assert len(predictions_received) > 0
    assert "world" in predictions_received


def test_block_list_pushed_to_hook(engine):
    """Block-list edits reach the keyboard hook without a service restart."""
    hook = Mock()
    engine._hook = hook
    engine.config["apps"]["block_list"] = ["notepad.exe"]

    engine._on_word_boundary("hello", "", 12345)

    hook.update_config.assert_called()


def test_min_word_length(engine):
    """Test minimum word length for corrections."""
    # engine._on_word_boundary re-reads the shared config cache, which this
    # mutation reaches directly (no hook in the hermetic test setup).
    engine.config["correction"]["min_word_length"] = 4

    engine._apply_correction = Mock()

    # Short word should not trigger
    engine._on_word_boundary("teh", "", 12345)
    engine._apply_correction.assert_not_called()

    # Longer word should trigger
    engine._on_word_boundary("recieve", "", 12345)
    engine._apply_correction.assert_called()


def test_stats_tracking(engine):
    """Test statistics are tracked correctly."""
    # Mock _replace_in_control to succeed so stats are incremented
    engine._replace_in_control = lambda hwnd, orig, corr: True

    # Spelling correction
    engine._on_word_boundary("teh", "", 12345)

    stats = engine.get_stats()
    assert stats["spelling_corrections"] == 1
    assert stats["grammar_corrections"] == 0


def test_config_updates(engine):
    """Test configuration updates propagate."""
    # Disable spelling
    engine.config["correction"]["spelling_enabled"] = False
    engine.update_config(engine.config)

    # Use mock to verify no call when disabled
    mock_apply = Mock()
    engine._apply_correction = mock_apply
    engine._on_word_boundary("teh", "", 12345)
    mock_apply.assert_not_called()

    # Re-enable
    engine.config["correction"]["spelling_enabled"] = True
    engine.update_config(engine.config)

    # Use a different word to avoid personal dict interference
    # (first call added "teh" to known words)
    mock_apply2 = Mock()
    engine._apply_correction = mock_apply2
    engine._on_word_boundary("recieve", "", 12345)
    mock_apply2.assert_called()


def test_slang_and_capitalized_words_untouched(engine):
    """Slang, fillers, stretched words, ALL-CAPS and capitalized words are never corrected."""
    engine._apply_correction = Mock()
    for word in ("uhhh", "uhhhhh", "lol", "omg", "sooo", "Bruh", "WTF", "Teh"):
        engine._on_word_boundary(word, "", 12345)
    engine._apply_correction.assert_not_called()


def test_english_words_skip_spelling(engine):
    """Built-in dictionary words are never sent to the spelling corrector."""
    engine._apply_correction = Mock()
    engine._on_word_boundary("hello", "", 12345)
    engine._apply_correction.assert_not_called()
    assert not any(kind == "spelling" for kind, _ in engine.llm.call_log)


def test_contractions_fixed(engine):
    """Common contractions are fixed without any model."""
    applied = []
    engine._apply_correction = lambda hwnd, orig, corr, ctype, conf: applied.append((orig, corr, ctype)) or True

    engine._on_word_boundary("dont", "", 12345)
    assert applied and applied[0][1] == "don't"

    applied.clear()
    engine._on_word_boundary("youre", "", 12345)
    assert applied and applied[0][1] == "you're"


def test_pronoun_i_capitalized(engine):
    """Lowercase 'i' becomes 'I' (Android-style)."""
    applied = []
    engine._apply_correction = lambda hwnd, orig, corr, ctype, conf: applied.append((orig, corr, ctype)) or True

    engine._on_word_boundary("i", "", 12345)
    assert applied and applied[0][1] == "I"


def test_popup_lists_choices_with_best_first(engine, monkeypatch):
    """A misspelled word opens the popup with the best suggestion first."""
    import autocorrect.suggest_popup as popup
    shown = {}
    monkeypatch.setattr(
        popup, "show",
        lambda hwnd, word, suggestions, emoji, on_pick, auto_ms=0,
        on_pause=None, on_resume=None:
            shown.update(word=word, suggestions=list(suggestions), auto_ms=auto_ms))
    monkeypatch.setattr(popup, "hide", lambda: None)

    engine.config["correction"]["popup_enabled"] = True
    engine.config["correction"]["popup_auto_apply_ms"] = 0
    engine.llm.suggest = lambda word, limit=3: ["right", "high", "height"]

    engine._on_word_boundary("righ", "", 12345, " ")

    assert shown.get("word") == "righ"
    assert shown.get("suggestions", [None])[0] == "right"
    assert len(shown["suggestions"]) <= 3


def test_popup_hover_pauses_auto_pick(engine, monkeypatch):
    """Hovering the popup holds the auto-pick; leaving resumes with time left."""
    import time as _time
    import autocorrect.suggest_popup as popup
    captured = {}
    monkeypatch.setattr(
        popup, "show",
        lambda hwnd, word, suggestions, emoji, on_pick, auto_ms=0,
        on_pause=None, on_resume=None:
            captured.update(on_pause=on_pause, on_resume=on_resume))
    monkeypatch.setattr(popup, "hide", lambda: None)

    applied = []
    engine._apply_choice = lambda hwnd, word, chosen, boundary="", trailing="", learn=True: \
        applied.append(chosen) or True
    engine.config["correction"]["popup_enabled"] = True
    engine.config["correction"]["popup_auto_apply_ms"] = 300
    engine.llm.suggest = lambda word, limit=3: ["right", "rich"]

    engine._on_word_boundary("righ", "", 12345, " ")
    _time.sleep(0.1)
    captured["on_pause"]()          # mouse over the card
    _time.sleep(0.5)                # past the original deadline: must NOT apply
    assert not applied
    captured["on_resume"]()         # mouse left
    _time.sleep(0.5)
    assert applied == ["right"]


def test_unknown_word_skip_guard(engine):
    """Capitalized words never reach the popup or a correction."""
    engine._apply_correction = Mock()
    engine.llm.suggest = lambda word, limit=3: ["right"]
    engine._on_word_boundary("Righ", "", 12345, " ")
    engine._apply_correction.assert_not_called()


def test_personal_dict_stats(engine):
    """Test personal dictionary statistics."""
    init_db()
    from autocorrect.personal_dict import add_word, add_correction

    add_word("testword")
    add_correction("bad", "good")

    stats = get_stats()
    assert stats["unique_words"] >= 1
    assert stats["unique_corrections"] >= 1