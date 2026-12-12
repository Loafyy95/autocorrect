"""Low-level keyboard hook for Windows (WH_KEYBOARD_LL)."""

import ctypes
import ctypes.wintypes
import os
import queue as _queue
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set

from .constants import (
    WH_KEYBOARD_LL, WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP,
    VK_SPACE, VK_RETURN, VK_TAB, VK_BACK, VK_CONTROL, VK_SHIFT, VK_MENU,
    VK_OEM_PERIOD, VK_OEM_COMMA, VK_OEM_QUESTION, VK_OEM_1,
    WORD_BOUNDARY_CHARS
)
from .utils import get_logger, get_foreground_window, get_window_process_name

logger = get_logger(__name__)

WM_QUIT = 0x0012
LLKHF_INJECTED = 0x10
VK_DECIMAL = 0x6E  # numpad '.'
# Test-only: allow simulated keystrokes through the hook for self-tests
_ALLOW_INJECTED = os.environ.get("AUTOCORRECT_ALLOW_INJECTED") == "1"


# Define KBDLLHOOKSTRUCT since it's not in ctypes.wintypes
class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", ctypes.wintypes.DWORD),
        ("scanCode", ctypes.wintypes.DWORD),
        ("flags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),  # ULONG_PTR equivalent
    ]


# WINFUNCTYPE with LRESULT (LONG_PTR) return type — plain c_long truncates on x64
HOOKPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, ctypes.c_int, ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM
)
LPKBDLLHOOKSTRUCT = ctypes.POINTER(KBDLLHOOKSTRUCT)

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.SetWindowsHookExW.argtypes = [
    ctypes.c_int, HOOKPROC, ctypes.c_void_p, ctypes.wintypes.DWORD
]
user32.UnhookWindowsHookEx.restype = ctypes.wintypes.BOOL
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.CallNextHookEx.argtypes = [
    ctypes.c_void_p, ctypes.c_int, ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM
]
user32.GetMessageW.restype = ctypes.wintypes.BOOL
user32.GetMessageW.argtypes = [
    ctypes.POINTER(ctypes.wintypes.MSG), ctypes.wintypes.HWND,
    ctypes.wintypes.UINT, ctypes.wintypes.UINT
]
user32.TranslateMessage.argtypes = [ctypes.POINTER(ctypes.wintypes.MSG)]
user32.DispatchMessageW.restype = ctypes.c_ssize_t
user32.DispatchMessageW.argtypes = [ctypes.POINTER(ctypes.wintypes.MSG)]
user32.PostThreadMessageW.argtypes = [
    ctypes.wintypes.DWORD, ctypes.wintypes.UINT,
    ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM
]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
kernel32.GetCurrentThreadId.restype = ctypes.wintypes.DWORD


@dataclass
class Keystroke:
    """Single keystroke event."""
    vk_code: int
    scan_code: int
    flags: int
    time: int
    char: str = ""
    is_key_up: bool = False


@dataclass
class AppBuffer:
    """Keystroke buffer for a specific application."""
    process_name: str
    hwnd: int
    keystrokes: List[Keystroke] = field(default_factory=list)
    last_activity: float = field(default_factory=time.time)
    word_buffer: str = ""
    sentence_buffer: str = ""
    recent_chars: str = ""
    pending_correction: bool = False


@dataclass
class _BoundaryTask:
    """Word boundary queued for correction off the hook thread."""
    word: str
    context: str
    hwnd: int
    boundary: str
    chars_at: int  # len of recent_chars when the task was queued


class KeyboardHook:
    """Low-level keyboard hook (WH_KEYBOARD_LL)."""

    def __init__(self, on_word_boundary: Callable[..., None],
                 on_keystroke: Callable[[Keystroke], None] = None,
                 config: Dict = None):
        self.on_word_boundary = on_word_boundary
        self.on_keystroke = on_keystroke
        self.config = config or {}

        self._hook: Optional[int] = None
        self._hook_proc = None  # Keep reference to prevent GC
        self._hook_thread: Optional[threading.Thread] = None
        self._thread_id: int = 0
        self._installed_event = threading.Event()
        self._running = False

        # Per-app buffers
        self._buffers: Dict[int, AppBuffer] = {}
        self._buffers_lock = threading.Lock()
        self._max_buffer_chars = self.config.get("privacy", {}).get("max_buffer_chars", 500)

        # Block/allow lists (lowercased — process names are matched lowercase)
        self._block_list: Set[str] = {
            p.lower() for p in self.config.get("apps", {}).get("block_list", [])
        }
        self._allow_list: Set[str] = {
            p.lower() for p in self.config.get("apps", {}).get("allow_list", [])
        }

        # Word boundary detection ("'" deliberately absent: contractions stay one word)
        self._word_boundary_vks = {
            VK_SPACE, VK_RETURN, VK_TAB,
            VK_OEM_PERIOD, VK_OEM_COMMA, VK_OEM_QUESTION,
            VK_OEM_1, VK_DECIMAL,
        }

        # Correction worker: the hook callback must return fast (~300ms budget),
        # so boundary words are queued and corrected on a separate thread.
        self._correction_queue: "_queue.Queue[Optional[_BoundaryTask]]" = _queue.Queue(maxsize=4)
        self._worker_thread: Optional[threading.Thread] = None
        self._worker_stop = threading.Event()

    # ─── Lifecycle ───
    def start(self) -> bool:
        """Start the keyboard hook."""
        if self._running:
            return True

        logger.info("Starting keyboard hook...")
        self._running = True
        self._installed_event.clear()
        self._hook_thread = threading.Thread(
            target=self._hook_loop, name="KeyboardHook", daemon=True
        )
        self._hook_thread.start()

        if not self._installed_event.wait(timeout=3) or not self._hook:
            logger.error("Failed to install keyboard hook")
            self._running = False
            return False

        self._worker_stop.clear()
        self._worker_thread = threading.Thread(
            target=self._correction_worker, name="CorrectionWorker", daemon=True
        )
        self._worker_thread.start()

        logger.info("Keyboard hook started")
        return True

    def stop(self) -> None:
        """Stop the keyboard hook."""
        if not self._running and self._hook_thread is None:
            return

        logger.info("Stopping keyboard hook...")
        self._running = False

        # Unblock the hook thread's message pump
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._hook_thread:
            self._hook_thread.join(timeout=2)
            self._hook_thread = None
        self._thread_id = 0

        # Stop the correction worker
        self._worker_stop.set()
        try:
            self._correction_queue.put_nowait(None)
        except _queue.Full:
            pass
        if self._worker_thread:
            self._worker_thread.join(timeout=2)
            self._worker_thread = None

        with self._buffers_lock:
            self._buffers.clear()

        logger.info("Keyboard hook stopped")

    def _hook_loop(self) -> None:
        """Install the hook and pump messages (required for WH_KEYBOARD_LL delivery)."""
        try:
            def hook_callback(nCode: int, wParam: int, lParam: int) -> int:
                return self._hook_callback_impl(nCode, wParam, lParam)

            self._hook_proc = HOOKPROC(hook_callback)
            self._hook = user32.SetWindowsHookExW(
                WH_KEYBOARD_LL,
                self._hook_proc,
                None,  # hMod must be NULL for low-level hooks
                0
            )

            if not self._hook:
                error_code = kernel32.GetLastError()
                logger.error(f"SetWindowsHookEx failed with error code: {error_code}")
                return

            self._thread_id = kernel32.GetCurrentThreadId()
            self._installed_event.set()

            # The callback is only dispatched to this thread while it pumps messages
            msg = ctypes.wintypes.MSG()
            while self._running:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:  # 0 = WM_QUIT, -1 = error
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as e:
            logger.error(f"Hook loop error: {e}")
        finally:
            if self._hook:
                user32.UnhookWindowsHookEx(self._hook)
                self._hook = None
            self._installed_event.set()
            logger.debug("Keyboard hook message pump exited")

    # ─── Hook callback ───
    def _hook_callback_impl(self, nCode: int, wParam: int, lParam: int) -> int:
        """Low-level hook callback — must stay fast."""
        if nCode < 0:
            return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

        try:
            if wParam in (WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP):
                kb_struct = ctypes.cast(lParam, LPKBDLLHOOKSTRUCT).contents

                # Ignore events our own correction injection generates
                if not (kb_struct.flags & LLKHF_INJECTED) or _ALLOW_INJECTED:
                    vk_code = kb_struct.vkCode
                    is_key_up = wParam in (WM_KEYUP, WM_SYSKEYUP)
                    if not is_key_up:
                        logger.debug(
                            f"Key: vk=0x{vk_code:02X} scan=0x{kb_struct.scanCode:02X} "
                            f"flags=0x{kb_struct.flags:X} wparam=0x{wParam:X}"
                        )

                    if not is_key_up:
                        if self._modifier_down(VK_CONTROL) or self._modifier_down(VK_MENU):
                            # Ctrl/Alt chords (paste, cut, Ctrl+Backspace, selection)
                            # change text invisibly — drop buffer state rather than
                            # corrupt a later replacement with it.
                            hwnd = get_foreground_window()
                            if hwnd:
                                self._reset_buffers(hwnd)
                            return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

                    if not is_key_up:
                        hwnd = get_foreground_window()
                        if hwnd:
                            process_name = get_window_process_name(hwnd)
                            if (process_name and self._should_block(process_name)) \
                                    or (self._allow_list and not process_name):
                                return user32.CallNextHookEx(
                                    self._hook, nCode, wParam, lParam
                                )

                            char = self._vk_to_char(vk_code, kb_struct.scanCode, kb_struct.flags)
                            ks = Keystroke(
                                vk_code=vk_code,
                                scan_code=kb_struct.scanCode,
                                flags=kb_struct.flags,
                                time=kb_struct.time,
                                char=char,
                                is_key_up=is_key_up
                            )
                            if self.on_keystroke:
                                try:
                                    self.on_keystroke(ks)
                                except Exception:
                                    pass
                            self._process_keystroke(hwnd, process_name, ks)
        except Exception as e:
            logger.error(f"Hook callback error: {e}")

        return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

    @staticmethod
    def _modifier_down(vk_code: int) -> bool:
        """True while the modifier key is physically held."""
        return bool(user32.GetAsyncKeyState(vk_code) & 0x8000)

    def _reset_buffers(self, hwnd: int) -> None:
        """Drop per-window text state (used when text changed invisibly)."""
        with self._buffers_lock:
            buf = self._buffers.get(hwnd)
            if buf:
                buf.word_buffer = ""
                buf.sentence_buffer = ""
                buf.recent_chars = ""

    def _should_block(self, process_name: str) -> bool:
        """Check if app should be blocked."""
        pname = process_name.lower()

        if pname in self._block_list:
            return True

        if self._allow_list:
            return pname not in self._allow_list

        return False

    def _vk_to_char(self, vk_code: int, scan_code: int, flags: int) -> str:
        """Convert virtual key to character."""
        if vk_code == VK_SPACE:
            return " "
        elif vk_code == VK_RETURN:
            return "\n"
        elif vk_code == VK_TAB:
            return "\t"
        elif vk_code == VK_BACK:
            return "\b"
        # OEM punctuation resolved from the VK directly: ToUnicode returns
        # nothing for these keys inside the hook callback on this machine,
        # which silently ate "." and with it every sentence-end grammar check.
        # Shift is honored so '/' ':' '<' '>' are not mistaken for their pairs.
        shifted = self._modifier_down(VK_SHIFT)
        if vk_code == VK_OEM_PERIOD:
            return ">" if shifted else "."
        elif vk_code == VK_DECIMAL:
            return "."
        elif vk_code == VK_OEM_COMMA:
            return "<" if shifted else ","
        elif vk_code == VK_OEM_QUESTION:
            return "?" if shifted else "/"
        elif vk_code == VK_OEM_1:
            return ":" if shifted else ";"

        try:
            kb_state = (ctypes.c_byte * 256)()
            user32.GetKeyboardState(kb_state)
            if self._modifier_down(VK_SHIFT):
                kb_state[VK_SHIFT] = 0x80

            buf = ctypes.create_unicode_buffer(10)
            result = user32.ToUnicode(vk_code, scan_code, kb_state, buf, len(buf), 0)
            if result > 0:
                return buf.value
            # -1 = dead key: the call consumed the accent; nothing printable yet
            return ""
        except Exception:
            return ""

    # ─── Keystroke processing (hook thread) ───
    def _process_keystroke(self, hwnd: int, process_name: str, ks: Keystroke) -> None:
        """Process a keystroke for the given app."""
        with self._buffers_lock:
            if hwnd not in self._buffers:
                self._buffers[hwnd] = AppBuffer(
                    process_name=process_name,
                    hwnd=hwnd
                )

            buffer = self._buffers[hwnd]
            buffer.last_activity = time.time()

            # Handle backspace: trim the word buffer, or — at a word boundary —
            # the sentence mirror, so it never claims text the user deleted.
            if ks.vk_code == VK_BACK:
                if buffer.word_buffer:
                    buffer.word_buffer = buffer.word_buffer[:-1]
                    buffer.recent_chars = buffer.recent_chars[:-1]
                else:
                    if buffer.keystrokes:
                        buffer.keystrokes.pop()
                    if buffer.sentence_buffer:
                        buffer.sentence_buffer = buffer.sentence_buffer[:-1]
                    if buffer.recent_chars:
                        buffer.recent_chars = buffer.recent_chars[:-1]
                return

            # Add to keystroke history
            buffer.keystrokes.append(ks)
            if len(buffer.keystrokes) > 200:
                buffer.keystrokes = buffer.keystrokes[-100:]

            # Boundary check BEFORE appending, so boundary chars never enter the
            # word buffer (a trailing space previously made every extraction "").
            boundary: Optional[str] = None
            if ks.char and ks.char in WORD_BOUNDARY_CHARS:
                boundary = ks.char
            elif ks.vk_code in self._word_boundary_vks:
                boundary = ""

            if boundary is not None:
                # Recent-chars log: printable separators as-is; Enter/Tab as a
                # non-whitespace sentinel so they invalidate pending corrections.
                ch = ks.char if (ks.char and ks.char.isprintable()) else "\x00"
                buffer.recent_chars = (buffer.recent_chars + ch)[-100:]
                self._on_word_boundary_detected(buffer, boundary)
                return

            if ks.char and ks.char.isprintable():
                buffer.recent_chars = (buffer.recent_chars + ks.char)[-100:]
                buffer.word_buffer += ks.char

                if len(buffer.word_buffer) > self._max_buffer_chars:
                    buffer.word_buffer = buffer.word_buffer[-self._max_buffer_chars:]

    def _on_word_boundary_detected(self, buffer: AppBuffer, boundary: str) -> None:
        """Queue the last word for correction; the buffer always clears."""
        try:
            text = buffer.word_buffer
            word = self._extract_last_word(text)

            # Enter/Tab end the sentence — never corrected, and the rolling
            # sentence context resets so grammar checks stay per-line.
            if not boundary or not boundary.isprintable():
                buffer.sentence_buffer = ""
                return

            # Empty word is still a valid sentence end: "word ." (space before
            # the period) must grammar-check the sentence typed so far.
            # Other separators with an empty word (double space, ", ", ")")
            # join the sentence text too — otherwise the reconstructed
            # sentence diverges from the visible text and the replacement
            # erases the wrong span.
            if not word and boundary not in ".!?":
                buffer.sentence_buffer = (buffer.sentence_buffer + boundary)[-500:]
                return

            # Rolling sentence text: prefix passed as context, so the engine
            # can grammar-check the whole sentence when it ends in . ! ?
            sentence_prefix = buffer.sentence_buffer
            if boundary in ".!?":
                buffer.sentence_buffer = ""
            else:
                buffer.sentence_buffer = (sentence_prefix + word + boundary)[-500:]

            min_len = self.config.get("correction", {}).get("min_word_length", 2)
            if word and len(word) < min_len:
                return

            task = _BoundaryTask(
                word=word, context=sentence_prefix, hwnd=buffer.hwnd,
                boundary=boundary, chars_at=len(buffer.recent_chars),
            )
            try:
                self._correction_queue.put_nowait(task)
            except _queue.Full:
                logger.debug("Correction queue full, dropping boundary")
        finally:
            buffer.word_buffer = ""

    def _correction_worker(self) -> None:
        """Run corrections off the hook thread, skipping stale work."""
        while not self._worker_stop.is_set():
            try:
                task = self._correction_queue.get(timeout=0.2)
            except _queue.Empty:
                continue
            if task is None or self._worker_stop.is_set():
                break

            # Stale guards: focus moved, or the user typed more since the boundary.
            # Pure trailing whitespace is normal after a sentence and is harmless:
            # the correction extends over it.
            if get_foreground_window() != task.hwnd:
                logger.debug(f"Skipping stale correction for '{task.word}' (focus moved)")
                continue
            with self._buffers_lock:
                buf = self._buffers.get(task.hwnd)
                chars_since = buf.recent_chars[task.chars_at:] if buf else ""
            if len(chars_since) > 4 or (chars_since and not chars_since.isspace()):
                logger.debug(f"Skipping stale correction for '{task.word}' (input continued)")
                continue
            trailing = chars_since
            logger.debug(
                f"Task accepted: {task.word!r} boundary={task.boundary!r} trailing={trailing!r}"
            )

            if self.on_word_boundary:
                try:
                    self.on_word_boundary(
                        task.word, task.context, task.hwnd, task.boundary, trailing, task.chars_at
                    )
                except Exception as e:
                    logger.error(f"Word boundary callback error: {e}")

    def check_stale(self, hwnd: int, token: int) -> Optional[str]:
        """Trailing whitespace typed since `token`, or None if the task is stale.

        Re-validated by the engine *after* slow work (LanguageTool), right
        before injecting keystrokes.
        """
        if get_foreground_window() != hwnd:
            return None
        with self._buffers_lock:
            buf = self._buffers.get(hwnd)
            chars_since = buf.recent_chars[token:] if buf else ""
        if len(chars_since) > 4 or (chars_since and not chars_since.isspace()):
            return None
        return chars_since

    def splice_buffers(self, hwnd: int, original: str, corrected: str,
                       boundary: str = "") -> None:
        """Keep sentence/recent mirrors in sync after an applied replacement."""
        suffix = original + boundary
        repl = corrected + boundary
        if not suffix:
            return
        with self._buffers_lock:
            buf = self._buffers.get(hwnd)
            if not buf:
                return
            if buf.sentence_buffer.endswith(suffix):
                buf.sentence_buffer = (
                    buf.sentence_buffer[: len(buf.sentence_buffer) - len(suffix)] + repl
                )[-500:]
            if buf.recent_chars.endswith(suffix):
                buf.recent_chars = (
                    buf.recent_chars[: len(buf.recent_chars) - len(suffix)] + repl
                )[-100:]

    @staticmethod
    def _extract_last_word(text: str) -> str:
        """Extract the last word from text."""
        if not text:
            return ""

        for i in range(len(text) - 1, -1, -1):
            if text[i] in WORD_BOUNDARY_CHARS:
                return text[i+1:].strip()

        return text.strip()

    def get_buffer_text(self, hwnd: int) -> str:
        """Get current buffer text for a window."""
        with self._buffers_lock:
            if hwnd in self._buffers:
                return self._buffers[hwnd].word_buffer
        return ""

    def clear_buffer(self, hwnd: int) -> None:
        """Clear buffer for a window."""
        with self._buffers_lock:
            if hwnd in self._buffers:
                self._buffers[hwnd].word_buffer = ""
                self._buffers[hwnd].keystrokes.clear()

    def update_config(self, config: Dict) -> None:
        """Update configuration."""
        self.config = config
        self._max_buffer_chars = config.get("privacy", {}).get("max_buffer_chars", 500)
        self._block_list = {p.lower() for p in config.get("apps", {}).get("block_list", [])}
        self._allow_list = {p.lower() for p in config.get("apps", {}).get("allow_list", [])}
