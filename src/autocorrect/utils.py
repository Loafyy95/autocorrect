"""Utility functions for autocorrect."""

import atexit
import ctypes
import ctypes.wintypes
import logging
import os
import sys
import threading
import time
from collections import deque
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from typing import Any, Callable, Deque, Dict, Generic, List, Optional, TypeVar

from .constants import LOG_DIR

T = TypeVar("T")

# ─── Logging ───
_loggers: Dict[str, logging.Logger] = {}
_log_lock = threading.Lock()


def setup_logging(name: str = "autocorrect", level: int = logging.INFO) -> logging.Logger:
    """Setup and return a logger."""
    global _loggers
    with _log_lock:
        if name in _loggers:
            return _loggers[name]

        # Logger level filters before handlers: DEBUG only reaches the debug
        # file handler when the logger itself allows it
        env_level = os.environ.get("AUTOCORRECT_LOG_LEVEL")
        if env_level:
            level = getattr(logging, env_level.upper(), level)

        logger = logging.getLogger(name)
        logger.setLevel(level)
        logger.propagate = False

        # Clear existing handlers
        logger.handlers.clear()

        # Console handler — sys.stdout is None under pythonw.exe (no console)
        if sys.stdout is not None:
            console = logging.StreamHandler(sys.stdout)
            console.setLevel(level)
            console.setFormatter(logging.Formatter(
                "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
                datefmt="%H:%M:%S"
            ))
            logger.addHandler(console)

        # File handler
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        log_file = LOG_DIR / f"{name}.log"
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(funcName)s:%(lineno)d | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        ))
        logger.addHandler(file_handler)

        _loggers[name] = logger
        return logger


def get_logger(name: str) -> logging.Logger:
    """Get existing logger or create new one."""
    if name in _loggers:
        return _loggers[name]
    return setup_logging(name)


# ─── Threading ───
class StoppableThread(threading.Thread):
    """Thread with stop event."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._stop_event = threading.Event()
        self.daemon = True

    def stop(self, timeout: Optional[float] = None) -> bool:
        """Signal thread to stop and wait."""
        self._stop_event.set()
        self.join(timeout)
        return not self.is_alive()

    def stopped(self) -> bool:
        """Check if stop was signaled."""
        return self._stop_event.is_set()

    def wait(self, timeout: Optional[float] = None) -> bool:
        """Wait for stop signal."""
        return self._stop_event.wait(timeout)


def run_in_thread(target: Callable[..., T], *args, **kwargs) -> StoppableThread:
    """Run function in a daemon thread."""
    thread = StoppableThread(target=target, args=args, kwargs=kwargs)
    thread.start()
    return thread


class ThreadSafeDeque(Generic[T]):
    """Thread-safe deque with maxlen."""

    def __init__(self, maxlen: int):
        self._deque: Deque[T] = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def append(self, item: T) -> None:
        with self._lock:
            self._deque.append(item)

    def extend(self, items: List[T]) -> None:
        with self._lock:
            self._deque.extend(items)

    def pop(self) -> Optional[T]:
        with self._lock:
            return self._deque.pop() if self._deque else None

    def popleft(self) -> Optional[T]:
        with self._lock:
            return self._deque.popleft() if self._deque else None

    def clear(self) -> None:
        with self._lock:
            self._deque.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._deque)

    def __iter__(self):
        with self._lock:
            return iter(list(self._deque))

    def to_list(self) -> List[T]:
        with self._lock:
            return list(self._deque)

    def get_last(self, n: int) -> List[T]:
        with self._lock:
            return list(self._deque)[-n:] if n > 0 else []


# ─── Timing ───
class Timer:
    """Simple timer context manager."""

    def __init__(self, name: str = "Timer", logger: Optional[logging.Logger] = None):
        self.name = name
        self.logger = logger or get_logger("timer")
        self.start_time: float = 0
        self.elapsed: float = 0

    def __enter__(self):
        self.start_time = time.perf_counter()
        return self

    def __exit__(self, *args):
        self.elapsed = time.perf_counter() - self.start_time
        self.logger.debug(f"{self.name} took {self.elapsed*1000:.1f}ms")


def timed(func: Callable[..., T]) -> Callable[..., T]:
    """Decorator to log function execution time."""
    @wraps(func)
    def wrapper(*args, **kwargs) -> T:
        logger = get_logger(func.__module__)
        start = time.perf_counter()
        try:
            return func(*args, **kwargs)
        finally:
            elapsed = time.perf_counter() - start
            logger.debug(f"{func.__name__} took {elapsed*1000:.1f}ms")
    return wrapper


# ─── Win32 Helpers ───
def is_admin() -> bool:
    """Check if running with admin privileges."""
    try:
        import ctypes
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False


def get_foreground_window() -> int:
    """Get handle of foreground window."""
    try:
        import ctypes
        return ctypes.windll.user32.GetForegroundWindow()
    except Exception:
        return 0


_process_name_warned = False


def get_window_process_name(hwnd: int) -> str:
    """Get process name from window handle."""
    global _process_name_warned
    try:
        import ctypes
        import ctypes.wintypes

        pid = ctypes.wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        OpenProcess = kernel32.OpenProcess
        OpenProcess.restype = ctypes.c_void_p
        OpenProcess.argtypes = [ctypes.wintypes.DWORD, ctypes.wintypes.BOOL, ctypes.wintypes.DWORD]
        QueryFullProcessImageNameW = kernel32.QueryFullProcessImageNameW
        QueryFullProcessImageNameW.restype = ctypes.wintypes.BOOL
        QueryFullProcessImageNameW.argtypes = [
            ctypes.c_void_p, ctypes.wintypes.DWORD,
            ctypes.wintypes.LPWSTR, ctypes.POINTER(ctypes.wintypes.DWORD)
        ]
        CloseHandle = kernel32.CloseHandle
        CloseHandle.argtypes = [ctypes.c_void_p]

        handle = OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ""

        try:
            buf = ctypes.create_unicode_buffer(260)
            size = ctypes.wintypes.DWORD(260)
            if not QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                if not _process_name_warned:
                    _process_name_warned = True
                    get_logger(__name__).warning(
                        f"QueryFullProcessImageNameW failed (err={ctypes.get_last_error()})"
                    )
                return ""
            return os.path.basename(buf.value)
        finally:
            CloseHandle(handle)
    except Exception:
        return ""


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.wintypes.DWORD),
        ("flags", ctypes.wintypes.DWORD),
        ("hwndActive", ctypes.wintypes.HWND),
        ("hwndFocus", ctypes.wintypes.HWND),
        ("hwndCapture", ctypes.wintypes.HWND),
        ("hwndMenuOwner", ctypes.wintypes.HWND),
        ("hwndMoveSize", ctypes.wintypes.HWND),
        ("hwndCaret", ctypes.wintypes.HWND),
        ("rcCaret", ctypes.wintypes.RECT),
    ]


def get_caret_screen_pos(hwnd: int) -> Optional[tuple]:
    """Screen position (x, y) just below the caret, or None."""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        info = _GUITHREADINFO()
        info.cbSize = ctypes.sizeof(_GUITHREADINFO)
        tid = user32.GetWindowThreadProcessId(hwnd, None)
        if user32.GetGUIThreadInfo(tid, ctypes.byref(info)) and info.hwndCaret:
            pt = ctypes.wintypes.POINT(info.rcCaret.left, info.rcCaret.bottom)
            user32.ClientToScreen(info.hwndCaret, ctypes.byref(pt))
            return (pt.x, pt.y)
    except Exception:
        pass
    try:
        pt = ctypes.wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return (pt.x, pt.y)
    except Exception:
        return None


def get_window_class_name(hwnd: int) -> str:
    """Get window class name."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(256)
        ctypes.windll.user32.GetClassNameW(hwnd, buf, 256)
        return buf.value
    except Exception:
        return ""


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.wintypes.WORD),
        ("wScan", ctypes.wintypes.WORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.wintypes.LONG),
        ("dy", ctypes.wintypes.LONG),
        ("mouseData", ctypes.wintypes.DWORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.wintypes.DWORD),
        ("wParamL", ctypes.wintypes.WORD),
        ("wParamH", ctypes.wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    # 40 bytes on x64 — the previous struct omitted the union arms and was rejected by SendInput
    _fields_ = [("type", ctypes.wintypes.DWORD), ("u", _INPUTUNION)]


def simulate_key(vk_code: int, key_up: bool = False) -> None:
    """Simulate a key press/release."""
    try:
        flags = 0x0002 if key_up else 0  # KEYEVENTF_KEYUP
        ctypes.windll.user32.keybd_event(vk_code, 0, flags, 0)
    except Exception:
        pass


def simulate_backspaces(count: int, settle: float = 0.03) -> bool:
    """Press Backspace `count` times as one atomic SendInput batch.

    Batching keeps FIFO ordering with the text typed right after; timed
    per-key calls intermittently lose events and corrupt replacements.
    """
    if count <= 0:
        return True
    try:
        KEYEVENTF_KEYUP = 0x0002
        INPUT_KEYBOARD = 1
        events = []
        for _ in range(count):
            events.append(_INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(
                ki=_KEYBDINPUT(0x08, 0, 0, 0, 0))))
            events.append(_INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(
                ki=_KEYBDINPUT(0x08, 0, KEYEVENTF_KEYUP, 0, 0))))
        arr = (_INPUT * len(events))(*events)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        SendInput = user32.SendInput
        SendInput.restype = ctypes.wintypes.UINT
        SendInput.argtypes = [ctypes.wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
        sent = SendInput(len(events), arr, ctypes.sizeof(_INPUT))
        if sent != len(events):
            get_logger(__name__).warning(f"SendInput accepted {sent}/{len(events)} backspaces")
            return False
        time.sleep(settle)
        return True
    except Exception as e:
        get_logger(__name__).warning(f"simulate_backspaces failed: {e}")
        return False


def simulate_text(text: str) -> bool:
    """Type text via SendInput unicode events. True only if every event was accepted."""
    if not text:
        return True
    try:
        KEYEVENTF_UNICODE = 0x0004
        KEYEVENTF_KEYUP = 0x0002
        INPUT_KEYBOARD = 1

        inputs = []
        for char in text:
            # KEYEVENTF_UNICODE takes UTF-16 code units; astral characters
            # (emoji) must be sent as their surrogate pair, not ord().
            data = char.encode("utf-16-le")
            for i in range(0, len(data), 2):
                unit = int.from_bytes(data[i:i + 2], "little")
                inputs.append(_INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(
                    ki=_KEYBDINPUT(0, unit, KEYEVENTF_UNICODE, 0, 0))))
                inputs.append(_INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(
                    ki=_KEYBDINPUT(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0))))

        arr = (_INPUT * len(inputs))(*inputs)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        SendInput = user32.SendInput
        SendInput.restype = ctypes.wintypes.UINT
        SendInput.argtypes = [ctypes.wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
        sent = SendInput(len(inputs), arr, ctypes.sizeof(_INPUT))
        if sent != len(inputs):
            get_logger(__name__).warning(
                f"SendInput accepted {sent}/{len(inputs)} events (err={ctypes.get_last_error()})"
            )
            return False
        return True
    except Exception as e:
        get_logger(__name__).warning(f"SendInput failed: {e}")
        return False


# ─── Misc ───
class LRUCache(Generic[T]):
    """Simple LRU cache."""

    def __init__(self, maxsize: int = 128):
        self.maxsize = maxsize
        self._cache: Dict[str, T] = {}
        self._order: Deque[str] = deque()
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[T]:
        with self._lock:
            if key in self._cache:
                self._order.remove(key)
                self._order.append(key)
                return self._cache[key]
            return None

    def set(self, key: str, value: T) -> None:
        with self._lock:
            if key in self._cache:
                self._order.remove(key)
            elif len(self._cache) >= self.maxsize:
                oldest = self._order.popleft()
                self._cache.pop(oldest, None)
            self._cache[key] = value
            self._order.append(key)

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
            self._order.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._cache)


def singleton(cls: type) -> type:
    """Singleton decorator."""
    instances: Dict[type, Any] = {}
    lock = threading.Lock()

    @wraps(cls)
    def wrapper(*args, **kwargs):
        with lock:
            if cls not in instances:
                instances[cls] = cls(*args, **kwargs)
            return instances[cls]
    return wrapper


@contextmanager
def suppress_exceptions(logger: Optional[logging.Logger] = None, reraise: bool = False):
    """Context manager to suppress and log exceptions."""
    log = logger or get_logger("suppress")
    try:
        yield
    except Exception as e:
        log.exception(f"Suppressed exception: {e}")
        if reraise:
            raise


def format_bytes(bytes_val: int) -> str:
    """Format bytes as human-readable string."""
    for unit in ["B", "KB", "MB", "GB"]:
        if bytes_val < 1024:
            return f"{bytes_val:.1f} {unit}"
        bytes_val /= 1024
    return f"{bytes_val:.1f} TB"


def get_process_memory() -> int:
    """Get current process memory usage in bytes."""
    try:
        import psutil
        return psutil.Process(os.getpid()).memory_info().rss
    except Exception:
        return 0


# ─── Cleanup ───
_cleanup_functions: List[Callable[[], None]] = []
_cleanup_lock = threading.Lock()


def register_cleanup(func: Callable[[], None]) -> None:
    """Register a function to be called at exit."""
    with _cleanup_lock:
        _cleanup_functions.append(func)


def run_cleanup() -> None:
    """Run all registered cleanup functions."""
    with _cleanup_lock:
        for func in _cleanup_functions:
            try:
                func()
            except Exception:
                pass


atexit.register(run_cleanup)