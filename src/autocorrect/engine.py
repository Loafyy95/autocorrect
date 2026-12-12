"""Correction engine - orchestrates hook, LLM, and UI automation."""

import re
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Callable

from .constants import WORD_BOUNDARY_CHARS
from .config import load_config
from .hook import KeyboardHook
from .llm_service import LLMService
from .personal_dict import add_word, add_correction, get_correction, is_known_word
from .prompts import apply_smart_punctuation, apply_capitalization
from .utils import get_logger, StoppableThread, ThreadSafeDeque, timed
from .utils import get_foreground_window, simulate_text, simulate_backspaces
from .wordlist import is_english_word
from . import grammar

logger = get_logger(__name__)

# Everyday grammar/punctuation that needs no model: unambiguous contraction fixes
_CONTRACTIONS = {
    "dont": "don't", "cant": "can't", "wont": "won't", "aint": "ain't",
    "isnt": "isn't", "arent": "aren't", "wasnt": "wasn't", "werent": "weren't",
    "didnt": "didn't", "doesnt": "doesn't", "havent": "haven't",
    "hasnt": "hasn't", "hadnt": "hadn't", "wouldnt": "wouldn't",
    "couldnt": "couldn't", "shouldnt": "shouldn't", "thats": "that's",
    "whats": "what's", "wheres": "where's", "theres": "there's",
    "heres": "here's", "youre": "you're", "theyre": "they're",
    "weve": "we've", "ive": "I've", "hes": "he's", "shes": "she's",
    "im": "I'm", "alot": "a lot",
}

# Slang, laughter, fillers and interjections — never autocorrected
_SLANG_RE = re.compile(
    r"^(?:u+h+|u+m+|h+m+|m+|e+h+|a+h+|o+h+|h+a(?:ha)+|he(?:he)+|"
    r"l+o+l+|l+m+a+o+|r+o+f+l+|i+d+k|t+b+h|i+m+[ho]+|s+m+h|b+r+u+h|"
    r"o+m+g|w+t+f|y+e+s+|n+o+p+e+)$",
    re.IGNORECASE,
)


@dataclass
class CorrectionResult:
    """Result of a correction attempt."""
    original: str
    corrected: str
    type: str  # spelling, grammar, punctuation, capitalization
    confidence: float
    applied: bool = False


class CorrectionEngine:
    """Main correction engine coordinating all components."""

    def __init__(self, llm_service: LLMService, config: Dict = None):
        self.llm = llm_service
        self.config = config or load_config()
        self._current_boundary = ""
        self._current_trailing = ""
        self._pending_popup = None

        # Components
        self._hook: Optional[KeyboardHook] = None
        self._running = False

        # State
        self._pending_corrections: Dict[int, CorrectionResult] = {}
        self._correction_lock = threading.Lock()
        self._last_correction_time = 0
        self._correction_cooldown = 0.05  # 50ms minimum between corrections

        # Statistics
        self._stats = {
            "spelling_corrections": 0,
            "grammar_corrections": 0,
            "predictions_shown": 0,
            "start_time": time.time(),
        }

        # Prediction cache
        self._prediction_cache: Dict[str, List[str]] = {}
        self._cache_lock = threading.Lock()

        # Correction callbacks
        self._on_correction: Optional[Callable[[CorrectionResult], None]] = None
        self._on_prediction: Optional[Callable[[List[str]], None]] = None

    def set_callbacks(self, on_correction: Callable = None, on_prediction: Callable = None) -> None:
        """Set callbacks for UI updates."""
        self._on_correction = on_correction
        self._on_prediction = on_prediction

    def start(self) -> bool:
        """Start the correction engine."""
        if self._running:
            return True

        logger.info("Starting correction engine...")

        # Check if we should skip the keyboard hook (for testing)
        if self.config.get("testing", {}).get("skip_hook", False):
            logger.info("Skipping keyboard hook (test mode)")
            self._hook = None
            self._running = True
            logger.info("Correction engine started (test mode)")
            return True

        # Create keyboard hook
        self._hook = KeyboardHook(
            on_word_boundary=self._on_word_boundary,
            on_keystroke=self._on_keystroke,
            config=self.config
        )

        if not self._hook.start():
            logger.error("Failed to start keyboard hook")
            return False

        self._running = True

        # Provision the JRE (first run only) and warm LanguageTool so the
        # first sentence check isn't a multi-second wait.
        if (self.config.get("correction", {}).get("grammar_enabled", True)
                and not self.config.get("testing", {}).get("disable_grammar")):
            def _grammar_setup():
                if not grammar.jre_present():
                    grammar.ensure_jre()
                grammar.warm_up()
            threading.Thread(target=_grammar_setup, name="GrammarSetup", daemon=True).start()

        logger.info("Correction engine started")
        return True

    def stop(self) -> None:
        """Stop the correction engine."""
        if not self._running:
            return

        logger.info("Stopping correction engine...")
        self._running = False

        if self._hook:
            self._hook.stop()
            self._hook = None

        logger.info("Correction engine stopped")

    def _on_keystroke(self, keystroke) -> None:
        """Handle individual keystroke — typing dismisses the popup + its timer."""
        self._cancel_pending_popup()
        try:
            from . import suggest_popup
            suggest_popup.hide()
        except Exception:
            pass

        if not self.config.get("correction", {}).get("prediction_enabled", True):
            return

        # Could trigger prediction here, but we'll do it on word boundary
        pass

    def _on_word_boundary(self, word: str, context: str, hwnd: int, boundary: str = "",
                          trailing: str = "", token: int = None) -> None:
        """Handle word boundary - check and correct."""
        self._current_boundary = boundary
        self._current_trailing = trailing
        if not self._running:
            return

        # Pick up settings changes while running (cheap when file unchanged)
        try:
            self.config = load_config()
        except Exception:
            pass
        # Settings edited in the UI must also reach the hook (block list,
        # minimum word length, buffer cap) without a service restart.
        if self._hook is not None:
            try:
                self._hook.update_config(self.config)
            except Exception:
                pass

        # Honor the tray "enabled" toggle
        if not self.config.get("general", {}).get("enabled", True):
            return

        # Sentence-level grammar when the sentence ends (. ! ?), fully offline.
        # The hook passes the sentence so far as context.
        if (boundary in ".!?" and not self.config.get("testing", {}).get("disable_grammar")
                and self.config.get("correction", {}).get("grammar_enabled", True)):
            sentence = (context + word + boundary).strip()
            if 8 <= len(sentence) <= 300:
                corrected_sentence = grammar.correct(sentence)
                logger.debug(f"Grammar check: {sentence!r} -> {corrected_sentence!r}")
                if corrected_sentence and corrected_sentence != sentence:
                    # LanguageTool can block for a while; re-validate right
                    # before injecting so text typed meanwhile is never eaten.
                    fresh_trailing = trailing
                    if token is not None and self._hook is not None:
                        checked = self._hook.check_stale(hwnd, token)
                        if checked is None:
                            logger.debug("Skipping sentence fix: input continued during grammar check")
                            return
                        fresh_trailing = checked
                    if self._replace_sentence(hwnd, sentence, corrected_sentence, fresh_trailing):
                        return

        # The grammar path above is the only valid use of an empty word
        if not word:
            return

        # Never touch slang, fillers, stretched words, ALL-CAPS or capitalized words
        if self._should_skip_word(word):
            return

        # Cooldown check (thread-safe) — configurable via correction_delay_ms
        cooldown = self.config.get("correction", {}).get("correction_delay_ms", 50) / 1000.0
        now = time.time()
        with self._correction_lock:
            if now - self._last_correction_time < cooldown:
                return

        # Check min word length (skip for sentence terminators and the pronoun "i")
        min_len = self.config.get("correction", {}).get("min_word_length", 2)
        if len(word) < min_len and word not in ".!?" and word != "i":
            return

        # Check for learned correction FIRST (before known word check)
        learned = get_correction(word)
        if learned:
            self._apply_correction(hwnd, word, learned, "learned", 1.0)
            return

        # Skip if word is in personal dictionary (known correct word)
        if is_known_word(word):
            add_word(word)  # Increment count
            return

        # Everyday grammar first: the pronoun "i" and unambiguous contractions
        # (they outrank dictionary membership — the extended list contains
        # entries like "youre")
        if word == "i":
            self._apply_correction(hwnd, word, "I", "capitalization", 1.0)
            self._trigger_prediction(context + "I ")
            return
        fixed = _CONTRACTIONS.get(word.lower())
        if fixed:
            self._apply_correction(hwnd, word, fixed, "spelling", 1.0)
            self._trigger_prediction(context + fixed + " ")
            return

        # Built-in English dictionary: real words are left alone
        if is_english_word(word):
            self._trigger_prediction(context + word + " ")
            return

        # Determine correction type based on context
        correction_type = self._determine_correction_type(word, context)

        # Perform correction
        corrected = self._correct_word(word, context, correction_type)

        if corrected and corrected.lower() != word.lower():
            confidence = 0.9 if correction_type == "spelling" else 0.7
            if correction_type == "spelling" and self._popup_enabled():
                # Offer choices first; the best option auto-applies on pause
                options = self._popup_options(word, corrected)
                if options and self._maybe_show_popup(word, hwnd, token, options):
                    return
            self._apply_correction(hwnd, word, corrected, correction_type, confidence)
        elif correction_type == "spelling":
            # No confident fix — offer Android-style alternatives instead
            options = self._popup_options(word, None)
            if options:
                self._maybe_show_popup(word, hwnd, token, options)

        # No unconditional add_word here: it marked every typo "known" after one
        # failed attempt, permanently skipping the word from then on. Words are
        # only learned when the user types them correctly (is_known_word branch).

        # Trigger prediction for next word
        self._trigger_prediction(context + word + " ")

    @staticmethod
    def _should_skip_word(word: str) -> bool:
        """Slang, fillers, stretched and capitalized words are never corrected."""
        if len(word) >= 2 and word.isupper():
            return True   # WTF, OK, NASA
        if word[:1].isupper():
            return True   # proper nouns / sentence starts
        if _SLANG_RE.match(word):
            return True   # lol, omg, uhh...
        if re.search(r"(.)\1{2,}", word):
            return True   # uhhh, sooo, yesss
        return False

    def _determine_correction_type(self, word: str, context: str) -> str:
        """Determine what type of correction to apply."""
        correction_config = self.config.get("correction", {})

        # Check if sentence boundary (grammar)
        # 1. Current word is a sentence terminator
        if word in ".!?":
            if correction_config.get("grammar_enabled", True):
                return "grammar"

        # 2. Context contains terminator + whitespace near the end
        if context:
            import re
            tail = context[-50:] if len(context) > 50 else context
            if re.search(r'[.!?]\s+', tail):
                if correction_config.get("grammar_enabled", True):
                    return "grammar"
            # Also check stripped end
            stripped = context.rstrip()
            if stripped and stripped[-1] in ".!?":
                if correction_config.get("grammar_enabled", True):
                    return "grammar"

        # Default to spelling
        if correction_config.get("spelling_enabled", True):
            return "spelling"

        return "none"

    def _correct_word(self, word: str, context: str, correction_type: str) -> Optional[str]:
        """Correct a word based on type."""
        try:
            if correction_type == "spelling":
                return self.llm.correct_spelling(word)

            elif correction_type == "grammar":
                # For grammar, correct the whole sentence
                # If word is a sentence terminator, the sentence is the context
                # Otherwise, extract from context + word
                if word in ".!?":
                    sentence = context.rstrip()
                else:
                    sentence = self._extract_sentence(context + word)

                if sentence and sentence != word:
                    corrected = self.llm.correct_grammar(sentence, context)
                    # Extract just the corrected word
                    return self._extract_corrected_word(word, sentence, corrected)

            elif correction_type == "punctuation":
                corrected = self.llm.fix_punctuation(word)
                return corrected if corrected != word else None

            elif correction_type == "capitalization":
                corrected = self.llm.fix_capitalization(word)
                return corrected if corrected != word else None

        except Exception as e:
            logger.error(f"Correction failed: {e}")

        return None

    def _extract_sentence(self, text: str) -> str:
        """Extract the last sentence from text."""
        # Find last sentence boundary
        for i in range(len(text) - 1, -1, -1):
            if text[i] in ".!?":
                return text[i+1:].strip()
        return text.strip()

    def _extract_corrected_word(self, original_word: str, original_sentence: str, corrected_sentence: str) -> Optional[str]:
        """Extract the corrected word from a corrected sentence."""
        # Simple approach: find the word position and extract corresponding word
        orig_words = original_sentence.split()
        corr_words = corrected_sentence.split()

        if len(orig_words) == len(corr_words):
            for i, (o, c) in enumerate(zip(orig_words, corr_words)):
                if o.lower() == original_word.lower():
                    return c

        # Fallback: return first different word
        for o, c in zip(orig_words, corr_words):
            if o != c:
                return c

        return None

    def _apply_correction(self, hwnd: int, original: str, corrected: str,
                          correction_type: str, confidence: float) -> bool:
        """Apply correction to the focused control."""
        # Create result
        result = CorrectionResult(
            original=original,
            corrected=corrected,
            type=correction_type,
            confidence=confidence
        )

        # Apply via UI automation
        success = self._replace_in_control(hwnd, original, corrected)

        if success:
            result.applied = True

            # Keep hook mirrors in sync with the on-screen text
            if self._hook is not None:
                try:
                    self._hook.splice_buffers(hwnd, original, corrected, self._current_boundary)
                except Exception:
                    pass

            # Automatic guesses are NOT learned: one wrong guess must never
            # lock itself in as a "learned" correction. Only the user's own
            # popup picks (_apply_choice) become learned entries.

            with self._correction_lock:
                self._last_correction_time = time.time()
                if correction_type == "spelling":
                    self._stats["spelling_corrections"] += 1
                elif correction_type == "grammar":
                    self._stats["grammar_corrections"] += 1

            # Callback
            if self._on_correction:
                try:
                    self._on_correction(result)
                except Exception:
                    pass

            logger.debug(f"Corrected: {original} -> {corrected} ({correction_type})")
            return True

        logger.debug(f"Failed to apply correction: {original} -> {corrected} ({correction_type})")
        return False

    def _replace_in_control(self, hwnd: int, original: str, corrected: str) -> bool:
        """Replace text in the target control."""
        # Never inject into a window the user has already left
        if hwnd:
            foreground = get_foreground_window()
            if foreground and foreground != hwnd:
                logger.debug("Skipping replacement: focus changed")
                return False

        try:
            boundary = self._current_boundary
            # The boundary character (and any accepted trailing whitespace)
            # sits between the word and the caret, so it must be eaten too and
            # retyped after the corrected word.
            # Atomic batched Backspaces: deterministic in every app (Ctrl+Backspace
            # is app-defined and silently failed to erase in real targets).
            backspace_count = len(original) + (1 if boundary else 0) + len(self._current_trailing)
            if not simulate_backspaces(backspace_count):
                return False
            return simulate_text(corrected + boundary + self._current_trailing)
        except Exception as e:
            logger.error(f"Replace failed: {e}")
            return False

    def _popup_enabled(self) -> bool:
        return self.config.get("correction", {}).get("popup_enabled", True)

    def _popup_options(self, word: str, corrected: Optional[str]) -> list:
        """Up to 3 alternatives; a confident fix leads the list."""
        suggest = getattr(self.llm, "suggest", None)
        if suggest is None:
            return []
        try:
            options = list(suggest(word, limit=3))
        except Exception:
            options = []
        if corrected and corrected.lower() != word.lower():
            if corrected.lower() in {o.lower() for o in options}:
                options = [corrected] + [o for o in options if o.lower() != corrected.lower()]
            else:
                options = [corrected] + options
        return options[:3]

    def _maybe_show_popup(self, word: str, hwnd: int, token: int = None,
                          options: list = None) -> bool:
        """Show up to 3 alternatives + 1 emoji. The first option auto-applies
        after correction.popup_auto_apply_ms unless the user picks or types."""
        if not self._popup_enabled():
            return False
        if options is None:
            options = self._popup_options(word, None)
        if not options:
            return False
        try:
            from . import suggest_popup
            from .emoji import suggest_emoji
        except Exception:
            return False
        emoji = ""
        if self.config.get("correction", {}).get("emoji_enabled", True):
            emoji = suggest_emoji(word, *options)

        boundary = self._current_boundary
        trailing = self._current_trailing
        auto_ms = int(self.config.get("correction", {}).get("popup_auto_apply_ms", 900) or 0)
        logger.debug(f"Popup show: word={word!r} options={options!r} auto_ms={auto_ms}")

        self._cancel_pending_popup()

        def on_pick(chosen: str) -> None:
            self._cancel_pending_popup()
            self._apply_choice(hwnd, word, chosen, boundary, trailing)

        def on_pause() -> None:
            self._pause_pending_popup()

        def on_resume() -> None:
            self._resume_pending_popup()

        try:
            suggest_popup.show(hwnd, word, options, emoji, on_pick, auto_ms,
                               on_pause, on_resume)
        except Exception as e:
            logger.debug(f"Popup failed: {e}")
            return False

        if auto_ms > 0:
            timer = threading.Timer(auto_ms / 1000.0, self._auto_pick)
            timer.daemon = True
            with self._correction_lock:
                self._pending_popup = {
                    "timer": timer, "hwnd": hwnd, "word": word,
                    "first": options[0], "boundary": boundary,
                    "trailing": trailing, "token": token,
                    "paused": False,
                    "remaining": auto_ms / 1000.0,
                    "deadline": time.monotonic() + auto_ms / 1000.0,
                }
            timer.start()
        return True

    def _pause_pending_popup(self) -> None:
        """Mouse entered the popup: hold the auto-pick until it leaves."""
        with self._correction_lock:
            pending = self._pending_popup
            if not pending or pending.get("paused"):
                return
            pending["paused"] = True
            if pending.get("timer"):
                pending["timer"].cancel()
                pending["timer"] = None
            pending["remaining"] = max(
                0.05, pending.get("deadline", 0) - time.monotonic())
        logger.debug("Auto-pick paused (hover)")

    def _resume_pending_popup(self) -> None:
        """Mouse left the popup: restart the countdown with the time left."""
        with self._correction_lock:
            pending = self._pending_popup
            if not pending or not pending.get("paused"):
                return
            pending["paused"] = False
            remaining = pending.get("remaining", 0.9)
            pending["deadline"] = time.monotonic() + remaining
            timer = threading.Timer(remaining, self._auto_pick)
            timer.daemon = True
            pending["timer"] = timer
            timer.start()
        logger.debug("Auto-pick resumed (hover ended)")

    def _cancel_pending_popup(self) -> None:
        with self._correction_lock:
            pending = self._pending_popup
            self._pending_popup = None
        if pending and pending.get("timer"):
            try:
                pending["timer"].cancel()
            except Exception:
                pass

    def _auto_pick(self) -> None:
        """Timer callback: apply the first option if the user stayed idle."""
        with self._correction_lock:
            pending = self._pending_popup
            self._pending_popup = None
        if not pending:
            return
        try:
            from . import suggest_popup
            suggest_popup.hide()
        except Exception:
            pass
        # Anything typed since the popup appeared cancels the auto-pick
        if pending.get("token") is not None and self._hook is not None:
            if self._hook.check_stale(pending["hwnd"], pending["token"]) is None:
                logger.debug("Auto-pick skipped: input continued")
                return
        logger.debug(f"Auto-pick applying {pending['first']!r} for {pending['word']!r}")
        self._apply_choice(pending["hwnd"], pending["word"], pending["first"],
                           pending["boundary"], pending["trailing"], learn=False)

    def _apply_choice(self, hwnd: int, word: str, chosen: str, boundary: str,
                      trailing: str = "", learn: bool = None) -> bool:
        """Apply a suggestion. learn=None uses the config option learn_from_popup.
        Auto-pick timer passes learn=False explicitly to never write the dictionary.
        """
        # Determine if we should learn from this pick
        if learn is None:
            learn = self.config.get("correction", {}).get("learn_from_popup", False)
        if hwnd:
            foreground = get_foreground_window()
            if foreground and foreground != hwnd:
                return False
        try:
            count = len(word) + (1 if boundary else 0) + len(trailing)
            if not simulate_backspaces(count):
                return False
            if simulate_text(chosen + boundary + trailing):
                if self._hook is not None:
                    try:
                        self._hook.splice_buffers(hwnd, word, chosen, boundary)
                    except Exception:
                        pass
                # Never learn an emoji pick as a word→emoji correction, and
                # never learn automatic (timer) picks at all
                if learn and chosen.replace(" ", "").isalpha():
                    add_correction(word, chosen)
                with self._correction_lock:
                    self._last_correction_time = time.time()
                    self._stats["spelling_corrections"] += 1
                logger.debug(f"Picked suggestion: {word!r} -> {chosen!r}")
                return True
        except Exception as e:
            logger.error(f"Apply choice failed: {e}")
        return False

    def _replace_sentence(self, hwnd: int, original: str, corrected: str,
                          trailing: str = "") -> bool:
        """Replace a whole just-typed sentence after a grammar check.

        trailing holds whitespace typed after the sentence end; it is eaten
        together with the sentence and retyped after the correction.
        """
        if hwnd:
            foreground = get_foreground_window()
            if foreground and foreground != hwnd:
                return False
        try:
            if not simulate_backspaces(len(original) + len(trailing)):
                return False
            if simulate_text(corrected + trailing):
                with self._correction_lock:
                    self._last_correction_time = time.time()
                    self._stats["grammar_corrections"] += 1
                logger.info(f"Grammar fix applied ({len(original)} -> {len(corrected)} chars)")
                logger.debug(f"Grammar: {original!r} -> {corrected!r}")
                return True
            return False
        except Exception as e:
            logger.error(f"Sentence replace failed: {e}")
            return False

    def _trigger_prediction(self, context: str) -> None:
        """Trigger next-word prediction."""
        if not self.config.get("correction", {}).get("prediction_enabled", True):
            return

        # No consumer is registered: skip the second LLM round-trip per word
        if self._on_prediction is None:
            return

        try:
            predictions = self.llm.predict_next(context)
            if predictions:
                self._stats["predictions_shown"] += 1
                if self._on_prediction:
                    self._on_prediction(predictions)
        except Exception as e:
            logger.debug(f"Prediction failed: {e}")

    def get_stats(self) -> Dict:
        """Get engine statistics."""
        return {
            **self._stats,
            "uptime": time.time() - self._stats["start_time"],
        }

    def update_config(self, config: Dict) -> None:
        """Update configuration."""
        self.config = config
        if self._hook:
            self._hook.update_config(config)


# Global instance
_engine: Optional[CorrectionEngine] = None


def get_engine(llm_service: LLMService = None, config: Dict = None) -> CorrectionEngine:
    """Get or create global correction engine."""
    global _engine
    if _engine is None and llm_service:
        _engine = CorrectionEngine(llm_service, config)
    return _engine