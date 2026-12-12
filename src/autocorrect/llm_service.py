"""LLM inference service using llama-cpp-python."""

import hashlib
import multiprocessing
import queue
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .constants import (
    LLM_N_CTX, LLM_N_THREADS, LLM_N_BATCH,
    LLM_N_GPU_LAYERS, LLM_TEMPERATURE, LLM_TOP_P, LLM_TOP_K
)
from .utils import get_logger, setup_logging, register_cleanup

logger = get_logger(__name__)

_FATAL = "__fatal__"


def _cache_key(req_type: str, prompt: str, max_tokens: int, temperature) -> str:
    # Key on the FULL prompt: truncating to 200 chars made every spelling request collide
    payload = f"{req_type}\x00{prompt}\x00{max_tokens}\x00{temperature}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class LLMService:
    """LLM inference service running in separate process."""

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.model_path = config.get("model_path", "")
        self.n_ctx = config.get("n_ctx", LLM_N_CTX)
        self.n_threads = config.get("n_threads", LLM_N_THREADS)
        self.n_batch = config.get("n_batch", LLM_N_BATCH)
        self.n_gpu_layers = config.get("n_gpu_layers", LLM_N_GPU_LAYERS)
        self.temperature = config.get("temperature", LLM_TEMPERATURE)

        self._process: Optional[multiprocessing.Process] = None
        # Only plain tuples cross these queues — request objects holding queue.Queue
        # members are unpicklable and could never reach the child.
        self._request_queue: "multiprocessing.Queue" = multiprocessing.Queue()
        self._result_queue: "multiprocessing.Queue" = multiprocessing.Queue()
        self._ready_event = multiprocessing.Event()
        self._shutdown_event = multiprocessing.Event()
        self._started = False
        self._fatal_error: Optional[str] = None

        # Request id -> waiter for the dispatcher thread
        self._waiters: Dict[str, Dict[str, Any]] = {}
        self._waiters_lock = threading.Lock()
        self._req_counter = 0
        self._dispatch_thread: Optional[threading.Thread] = None
        self._stopping = threading.Event()

        # Cache for frequent requests
        self._cache: Dict[str, str] = {}
        self._cache_lock = threading.Lock()
        self._cache_max_size = 1000

    def start(self) -> bool:
        """Start the LLM service process."""
        if self._started:
            return True

        if not self.model_path or not Path(self.model_path).exists():
            logger.error(f"Model not found: {self.model_path}")
            return False

        logger.info("Starting LLM service process...")
        self._stopping.clear()
        self._dispatch_thread = threading.Thread(
            target=self._dispatch_results, name="LLMDispatcher", daemon=True
        )
        self._dispatch_thread.start()

        self._process = multiprocessing.Process(
            target=self._run_service,
            args=(
                self.model_path,
                self.n_ctx,
                self.n_threads,
                self.n_batch,
                self.n_gpu_layers,
                self._request_queue,
                self._result_queue,
                self._ready_event,
                self._shutdown_event,
            ),
            daemon=True,
        )
        self._process.start()

        # Wait for the child to signal readiness; detect early death instead of hanging 60 s
        deadline = time.time() + 60
        while not self._ready_event.wait(0.25):
            if not self._process.is_alive():
                logger.error(
                    f"LLM process exited during startup: {self._fatal_error or 'unknown error'}"
                )
                self.stop()
                return False
            if time.time() > deadline:
                logger.error("LLM service failed to start in time")
                self.stop()
                return False

        self._started = True
        logger.info("LLM service process started")
        return True

    def stop(self) -> None:
        """Stop the LLM service process."""
        if self._process is None and not self._started:
            return

        logger.info("Stopping LLM service...")
        self._stopping.set()
        self._shutdown_event.set()

        if self._process is not None:
            self._process.join(timeout=5)
            if self._process.is_alive():
                self._process.terminate()
                self._process.join(timeout=2)
            self._process = None

        if self._dispatch_thread and self._dispatch_thread is not threading.current_thread():
            self._dispatch_thread.join(timeout=1)
        self._dispatch_thread = None

        self._started = False
        with self._waiters_lock:
            for waiter in self._waiters.values():
                waiter["error"] = waiter["error"] or "LLM service stopped"
                waiter["event"].set()
            self._waiters.clear()
        logger.info("LLM service stopped")

    def wait_ready(self, timeout: float = 60) -> bool:
        """Wait for service to be ready."""
        if self._started:
            return True
        return self._ready_event.wait(timeout) and self._started

    def complete(self, prompt: str, max_tokens: int = 100,
                 temperature: float = None, req_type: str = "complete") -> str:
        """Send completion request and wait for response."""
        if not self._started:
            raise RuntimeError("LLM service not started")

        cache_key = _cache_key(req_type, prompt, max_tokens, temperature)
        with self._cache_lock:
            if cache_key in self._cache:
                return self._cache[cache_key]

        with self._waiters_lock:
            self._req_counter += 1
            req_id = str(self._req_counter)
            waiter = {"event": threading.Event(), "text": None, "error": None}
            self._waiters[req_id] = waiter

        self._request_queue.put((req_id, prompt, max_tokens, temperature))

        if not waiter["event"].wait(timeout=30):
            with self._waiters_lock:
                self._waiters.pop(req_id, None)
            raise TimeoutError("LLM request timed out")

        if waiter["error"]:
            raise RuntimeError(waiter["error"])
        response = waiter["text"] or ""

        with self._cache_lock:
            if len(self._cache) >= self._cache_max_size:
                oldest = next(iter(self._cache))
                del self._cache[oldest]
            self._cache[cache_key] = response

        return response

    def _dispatch_results(self) -> None:
        """Move child responses from the shared queue to per-request waiters."""
        while not self._stopping.is_set():
            try:
                item = self._result_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            except (EOFError, OSError):
                break

            req_id, text, error = item
            if req_id == _FATAL:
                self._fatal_error = error
                with self._waiters_lock:
                    waiters = list(self._waiters.values())
                for waiter in waiters:
                    waiter["error"] = waiter["error"] or error
                    waiter["event"].set()
                continue

            with self._waiters_lock:
                waiter = self._waiters.pop(req_id, None)
            if waiter is not None:
                waiter["text"] = text
                waiter["error"] = error
                waiter["event"].set()

    def correct_spelling(self, word: str) -> str:
        """Correct spelling of a single word."""
        from .prompts import build_spelling_prompt, parse_spelling_response
        prompt = build_spelling_prompt(word)
        response = self.complete(prompt, max_tokens=20, temperature=0.0, req_type="spelling")
        return parse_spelling_response(response)

    def correct_grammar(self, text: str, context: str = "") -> str:
        """Correct grammar in text."""
        from .prompts import build_grammar_prompt, parse_grammar_response
        prompt = build_grammar_prompt(text, context)
        response = self.complete(prompt, max_tokens=len(text) + 50, temperature=0.1, req_type="grammar")
        return parse_grammar_response(response)

    def predict_next(self, context: str) -> List[str]:
        """Predict next words."""
        from .prompts import build_prediction_prompt, parse_prediction_response
        prompt = build_prediction_prompt(context)
        response = self.complete(prompt, max_tokens=50, temperature=0.3, req_type="prediction")
        return parse_prediction_response(response)

    def fix_punctuation(self, text: str) -> str:
        """Fix punctuation."""
        from .prompts import build_punctuation_prompt, parse_punctuation_response
        prompt = build_punctuation_prompt(text)
        response = self.complete(prompt, max_tokens=len(text) + 20, temperature=0.0, req_type="punctuation")
        return parse_punctuation_response(response)

    def fix_capitalization(self, text: str) -> str:
        """Fix capitalization."""
        from .prompts import build_capitalization_prompt, parse_capitalization_response
        prompt = build_capitalization_prompt(text)
        response = self.complete(prompt, max_tokens=len(text) + 20, temperature=0.0, req_type="capitalization")
        return parse_capitalization_response(response)

    def suggest(self, word: str, limit: int = 3) -> List[str]:
        """No local suggestion ranking for the LLM path."""
        return []

    @staticmethod
    def _run_service(model_path: str, n_ctx: int, n_threads: int, n_batch: int,
                     n_gpu_layers: int, request_queue: "multiprocessing.Queue",
                     result_queue: "multiprocessing.Queue",
                     ready_event: "multiprocessing.Event",
                     shutdown_event: "multiprocessing.Event") -> None:
        """Run the LLM service in a separate process."""
        setup_logging("llm_service", 20)  # INFO level

        import logging
        logger = logging.getLogger("llm_service")

        try:
            from llama_cpp import Llama

            logger.info(f"Loading model: {model_path}")
            llm = Llama(
                model_path=model_path,
                n_ctx=n_ctx,
                n_threads=n_threads,
                n_batch=n_batch,
                n_gpu_layers=n_gpu_layers,
                verbose=False,
                use_mmap=True,
                use_mlock=False,
            )
            logger.info("Model loaded successfully")

            # Only signal ready after the model actually loaded
            ready_event.set()

            while not shutdown_event.is_set():
                try:
                    req_id, prompt, max_tokens, temperature = request_queue.get(timeout=0.5)
                except queue.Empty:
                    continue

                try:
                    output = llm(
                        prompt,
                        max_tokens=max_tokens,
                        temperature=temperature if temperature is not None else 0.1,
                        top_p=LLM_TOP_P,
                        top_k=LLM_TOP_K,
                        stop=["\n\n", "Input:", "Output:", "Corrected:", "Predictions:"],
                        echo=False,
                    )
                    text = output["choices"][0]["text"]
                    result_queue.put((req_id, text, None))
                except Exception as e:
                    result_queue.put((req_id, None, str(e)))

        except Exception as e:
            logger.exception(f"LLM service error: {e}")
            try:
                result_queue.put((_FATAL, None, str(e)))
            except Exception:
                pass
        finally:
            logger.info("LLM service process exiting")


# ─── Fallback LLM Service (no llama-cpp-python needed) ───
class FallbackLLMService:
    """Pure-Python fallback using symspellpy + rule-based corrections.
    No llama-cpp-python or compilation needed.
    """

    def __init__(self, config: Dict[str, Any] = None):
        self.config = config or {}
        self._started = False
        self._cache: Dict[str, str] = {}
        self._cache_lock = threading.Lock()
        self._cache_max_size = 1000

        # Initialize symspell for fast spelling correction
        self._symspell = None
        self._init_symspell()

    def _init_symspell(self):
        """Initialize symspell with built-in dictionary."""
        try:
            from symspellpy import SymSpell
            self._symspell = SymSpell(max_dictionary_edit_distance=2, prefix_length=7)
            try:
                import importlib.resources
                with importlib.resources.path("symspellpy", "frequency_dictionary_en_82_765.txt") as dict_path:
                    self._symspell.load_dictionary(str(dict_path), term_index=0, count_index=1)
            except (ImportError, FileNotFoundError):
                import symspellpy
                import os
                dict_path = os.path.join(os.path.dirname(symspellpy.__file__), "frequency_dictionary_en_82_765.txt")
                if os.path.exists(dict_path):
                    self._symspell.load_dictionary(dict_path, term_index=0, count_index=1)
        except Exception as e:
            logger.warning(f"Could not load symspell dictionary: {e}")
            self._symspell = None

    def start(self) -> bool:
        """Start the fallback service (no-op, always succeeds)."""
        self._started = True
        logger.info("Fallback LLM service started (pure Python)")
        return True

    def stop(self) -> None:
        """Stop the service."""
        self._started = False

    def wait_ready(self, timeout: float = 60) -> bool:
        return True

    def complete(self, prompt: str, max_tokens: int = 100,
                 temperature: float = None, req_type: str = "complete") -> str:
        """Process request using rule-based fallbacks."""
        cache_key = _cache_key(req_type, prompt, max_tokens, temperature)
        with self._cache_lock:
            if cache_key in self._cache:
                return self._cache[cache_key]

        if "Correct the spelling" in prompt or req_type == "spelling":
            response = self._fallback_spelling(prompt)
        elif "Correct grammar" in prompt or req_type == "grammar":
            response = self._fallback_grammar(prompt)
        elif "Predict the next" in prompt or req_type == "prediction":
            response = self._fallback_prediction(prompt)
        elif "Fix punctuation" in prompt or req_type == "punctuation":
            response = self._fallback_punctuation(prompt)
        elif "Fix capitalization" in prompt or req_type == "capitalization":
            response = self._fallback_capitalization(prompt)
        else:
            response = ""

        with self._cache_lock:
            if len(self._cache) >= self._cache_max_size:
                oldest = next(iter(self._cache))
                del self._cache[oldest]
            self._cache[cache_key] = response

        return response

    def _extract_word_from_prompt(self, prompt: str) -> str:
        """Extract the word to correct from spelling prompt."""
        for line in prompt.split('\n'):
            if line.startswith('Input:'):
                return line.replace('Input:', '').strip()
        return ""

    @staticmethod
    def _rank_suggestions(suggestions, lowered: str):
        """Rank candidates: same first letter first, then distance, then the
        dictionary's frequency order. Turns raw frequency order ("high" before
        "right" for "righ") into the intuitive one."""
        ranked = []
        seen = set()
        for order, s in enumerate(suggestions):
            if s.distance <= 0 or s.term == lowered or s.term in seen:
                continue
            seen.add(s.term)
            same_first = 0 if s.term[:1] == lowered[:1] else 1
            ranked.append((s.term, s.distance, same_first, order))
        ranked.sort(key=lambda c: (c[2], c[1], c[3]))
        return ranked

    def _fallback_spelling(self, prompt: str) -> str:
        """Fallback spelling correction using symspell."""
        word = self._extract_word_from_prompt(prompt)
        if not word:
            return word

        from .wordlist import is_english_word
        if is_english_word(word):
            return word

        # Never rewrite tokens with digits (file names, versions, codes)
        if any(c.isdigit() for c in word):
            return word

        if self._symspell:
            from symspellpy import Verbosity
            suggestions = self._symspell.lookup(word.lower(), Verbosity.CLOSEST, max_edit_distance=2)
            if suggestions:
                lowered = word.lower()
                ranked = self._rank_suggestions(suggestions, lowered)
                if ranked:
                    term, dist, same_first, _ = ranked[0]
                    if word[:1].isupper():
                        return word
                    if dist == 1 and (len(lowered) > 3 or len(term) == len(lowered)):
                        return term
                    # distance 2: only pure transpositions (same length, same
                    # first letter) — "teh"->"the", "wokring"->"working"
                    if dist == 2 and len(term) == len(lowered) and same_first == 0:
                        return term

        return word

    def suggest(self, word: str, limit: int = 3) -> List[str]:
        """Alternative spellings for the suggestion popup."""
        if not self._symspell or not word:
            return []
        from .wordlist import is_english_word
        if is_english_word(word) or word[:1].isupper():
            return []
        from symspellpy import Verbosity
        try:
            suggestions = self._symspell.lookup(word.lower(), Verbosity.ALL, max_edit_distance=2)
        except Exception:
            return []
        results = []
        lowered = word.lower()
        candidates = self._rank_suggestions(suggestions, lowered)
        for term, _dist, _sf, _order in candidates[:limit]:
            results.append(term)
        return results

    def _fallback_grammar(self, prompt: str) -> str:
        """Fallback grammar correction using rule-based approach."""
        text = ""
        for line in prompt.split('\n'):
            if line.startswith('Text to correct:'):
                text = line.replace('Text to correct:', '').strip()
                break
            elif line.startswith('Text:'):
                text = line.replace('Text:', '').strip()

        if not text:
            return ""

        from .prompts import apply_smart_punctuation, apply_capitalization
        result = apply_smart_punctuation(text)
        result = apply_capitalization(result)
        return result

    def _fallback_prediction(self, prompt: str) -> str:
        """Fallback prediction - return empty (no prediction without LLM)."""
        return '[]'

    def _fallback_punctuation(self, prompt: str) -> str:
        """Fallback punctuation fix."""
        text = ""
        for line in prompt.split('\n'):
            if line.startswith('Text:'):
                text = line.replace('Text:', '').strip()
                break
        if not text:
            return ""
        from .prompts import apply_smart_punctuation
        return apply_smart_punctuation(text)

    def _fallback_capitalization(self, prompt: str) -> str:
        """Fallback capitalization fix."""
        text = ""
        for line in prompt.split('\n'):
            if line.startswith('Text:'):
                text = line.replace('Text:', '').strip()
                break
        if not text:
            return ""
        from .prompts import apply_capitalization
        return apply_capitalization(text)

    # Public API methods (same interface as LLMService)
    def correct_spelling(self, word: str) -> str:
        from .prompts import build_spelling_prompt, parse_spelling_response
        prompt = build_spelling_prompt(word)
        return self.complete(prompt, max_tokens=20, temperature=0.0, req_type="spelling")

    def correct_grammar(self, text: str, context: str = "") -> str:
        from .prompts import build_grammar_prompt, parse_grammar_response
        prompt = build_grammar_prompt(text, context)
        return self.complete(prompt, max_tokens=len(text) + 50, temperature=0.1, req_type="grammar")

    def predict_next(self, context: str) -> List[str]:
        from .prompts import build_prediction_prompt, parse_prediction_response
        prompt = build_prediction_prompt(context)
        return parse_prediction_response(self.complete(prompt, max_tokens=50, temperature=0.3, req_type="prediction"))

    def fix_punctuation(self, text: str) -> str:
        from .prompts import build_punctuation_prompt, parse_punctuation_response
        prompt = build_punctuation_prompt(text)
        return parse_punctuation_response(self.complete(prompt, max_tokens=len(text) + 20, temperature=0.0, req_type="punctuation"))

    def fix_capitalization(self, text: str) -> str:
        from .prompts import build_capitalization_prompt, parse_capitalization_response
        prompt = build_capitalization_prompt(text)
        return parse_capitalization_response(self.complete(prompt, max_tokens=len(text) + 20, temperature=0.0, req_type="capitalization"))


# Global service instance for simple usage
_global_service: Optional[Any] = None
_service_lock = threading.Lock()


def get_global_service(config: Dict[str, Any] = None):
    """Get or create global LLM service (tries LLMService, falls back to FallbackLLMService)."""
    global _global_service
    with _service_lock:
        if _global_service is None:
            try:
                from llama_cpp import Llama  # noqa: F401
                _global_service = LLMService(config or {})
            except ImportError:
                logger.info("llama-cpp-python not available, using fallback service")
                _global_service = FallbackLLMService(config or {})
            register_cleanup(_global_service.stop)
        return _global_service
