"""Self-test: type into a real Win32 edit control and verify corrections.

Creates a throwaway window with a standard EDIT control (its own thread
owns the window and message loop), starts the real hook + engine in-process
(simulated keys allowed via hook env flag), types "teh " and "recieve "
with SendInput, and asserts the control text was corrected. Usage:

    AUTOCORRECT_ALLOW_INJECTED=1 python scripts/self_test_typing.py
"""

import ctypes
import ctypes.wintypes as wt
import json
import sys
import threading
import time

sys.path.insert(0, "src")

from autocorrect.config import load_config  # noqa: E402
from autocorrect.engine import CorrectionEngine  # noqa: E402
from autocorrect.llm_service import FallbackLLMService  # noqa: E402
from autocorrect.utils import simulate_text  # noqa: E402

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32")

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WNDCLASS(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR),
    ]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD), ("flags", wt.DWORD),
        ("hwndActive", wt.HWND), ("hwndFocus", wt.HWND), ("hwndCapture", wt.HWND),
        ("hwndMenuOwner", wt.HWND), ("hwndMoveSize", wt.HWND), ("hwndCaret", wt.HWND),
        ("rcCaret", wt.RECT),
    ]


user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.RegisterClassW.restype = wt.ATOM
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
user32.CreateWindowExW.restype = wt.HWND
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
]
user32.DestroyWindow.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.UpdateWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.GetForegroundWindow.restype = wt.HWND
user32.SetFocus.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
kernel32.GetModuleHandleW.restype = wt.HINSTANCE
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]

STATE = {"hwnd": None, "edit": None, "result": None, "error": None}
_done = threading.Event()
_proc_ref = None  # keep WNDPROC alive


def _wndproc(hwnd, msg, wp, lp):
    if msg == 0x0010:  # WM_CLOSE
        user32.DestroyWindow(hwnd)
        user32.PostQuitMessage(0)
        return 0
    return user32.DefWindowProcW(hwnd, msg, wp, lp)


def _focused_edit() -> bool:
    info = GUITHREADINFO()
    info.cbSize = ctypes.sizeof(GUITHREADINFO)
    tid = user32.GetWindowThreadProcessId(STATE["hwnd"], None)
    if not user32.GetGUIThreadInfo(tid, ctypes.byref(info)):
        return False
    return info.hwndFocus == STATE["edit"]


def _read_edit_text() -> str:
    edit = STATE["edit"]
    n = user32.GetWindowTextLengthW(edit)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(edit, buf, n + 1)
    return buf.value


def _typing():
    try:
        time.sleep(0.8)
        user32.SetForegroundWindow(STATE["hwnd"])
        time.sleep(0.2)
        for _ in range(30):
            # Never type unless OUR window is truly the foreground window,
            # otherwise the keys land in whatever the user has focused.
            if (user32.GetForegroundWindow() == STATE["hwnd"]
                    and _focused_edit()):
                break
            time.sleep(0.1)
        else:
            STATE["error"] = "could not gain foreground focus; not typing"
            return
        for chunk in ("teh ", "recieve "):
            for ch in chunk:
                simulate_text(ch)  # injected; allowed through the hook by env flag
                time.sleep(0.04)
            time.sleep(1.0)  # let the correction worker act
        STATE["result"] = _read_edit_text()
    except Exception as e:
        STATE["error"] = f"typing failed: {e}"
    finally:
        _done.set()
        user32.PostMessageW(STATE["hwnd"], 0x0010, 0, 0)  # WM_CLOSE


def _run_gui():
    global _proc_ref
    state = STATE
    _proc_ref = WNDPROC(_wndproc)
    wc = WNDCLASS()
    wc.lpfnWndProc = _proc_ref
    wc.hInstance = kernel32.GetModuleHandleW(None)
    wc.lpszClassName = "ACC SelfTest"
    wc.hCursor = user32.LoadCursorW(None, 32512)
    user32.RegisterClassW(ctypes.byref(wc))
    hwnd = user32.CreateWindowExW(
        0, "ACC SelfTest", "ACC SelfTest", 0x00CF0000,
        80, 80, 520, 220, None, None, wc.hInstance, None)
    edit = user32.CreateWindowExW(
        0, "EDIT", "", 0x40000000 | 0x10000000 | 0x00800000 | 0x0001 | 0x0004,
        10, 10, 480, 170, hwnd, None, wc.hInstance, None)
    state["hwnd"], state["edit"] = hwnd, edit
    user32.ShowWindow(hwnd, 5)
    user32.UpdateWindow(hwnd)
    user32.SetForegroundWindow(hwnd)
    user32.SetFocus(edit)  # same thread owns the window: this works
    threading.Thread(target=_typing, daemon=True).start()
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


def main() -> int:
    cfg = load_config()
    cfg.setdefault("testing", {})["disable_grammar"] = True
    llm = FallbackLLMService({})
    llm.start()
    engine = CorrectionEngine(llm, cfg)
    if not engine.start():
        print(json.dumps({"error": "engine failed to start"}))
        return 1

    threading.Thread(target=_run_gui, name="SelfTestWindow", daemon=True).start()
    finished = _done.wait(20)
    engine.stop()

    if not finished:
        print(json.dumps({"error": "timeout"}))
        return 1
    if STATE["error"]:
        print(json.dumps({"error": STATE["error"]}))
        return 1
    text = STATE["result"] or ""
    ok = text == "the receive "
    print(json.dumps({"text": text, "expected": "the receive ", "ok": ok}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
