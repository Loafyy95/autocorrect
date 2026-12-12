"""Android-style suggestion popup: rounded white card with animation.

Shows up to three word suggestions and one emoji; the first option is
auto-applied by the engine after a pause (a thin bar shows that countdown).
Runs its own tkinter thread inside the service process.
"""

import queue
import threading
from typing import Callable, List, Optional

from .utils import get_caret_screen_pos, get_foreground_window, get_logger

logger = get_logger(__name__)

_popup: Optional["_Popup"] = None
_lock = threading.Lock()

AUTO_HIDE_MS = 4500
ACCENT = "#5b7cfa"


def show(hwnd: int, word: str, suggestions: List[str], emoji: str,
         on_pick: Callable[[str], None], auto_ms: int = 0,
         on_pause: Callable[[], None] = None,
         on_resume: Callable[[], None] = None) -> None:
    """Show (or replace) the popup. No-op if the UI failed to start."""
    global _popup
    with _lock:
        if _popup is None:
            _popup = _Popup()
        _popup.post(("show", hwnd, word, suggestions, emoji, on_pick, auto_ms,
                     on_pause, on_resume))


def hide() -> None:
    with _lock:
        if _popup is not None:
            _popup.post(("hide",))


class _Popup:
    def __init__(self):
        self._queue: "queue.Queue" = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="SuggestPopup", daemon=True)
        self._thread.start()

    def post(self, item) -> None:
        try:
            self._queue.put_nowait(item)
        except Exception:
            pass

    def _run(self) -> None:
        try:
            import tkinter as tk

            root = tk.Tk()
            root.withdraw()
            win = tk.Toplevel(root)
            win.withdraw()
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.configure(bg="#e3e6ec")  # 1px card border

            card = tk.Frame(win, bg="#ffffff", padx=5, pady=5)
            card.pack(padx=1, pady=1)
            chips = tk.Frame(card, bg="#ffffff")
            chips.pack(fill="x")
            bar = tk.Frame(win, bg=ACCENT, height=2)

            state = {"hwnd": 0, "on_pick": None, "timer": None,
                     "anim": None, "bar_anim": None, "region_hwnd": None,
                     "on_pause": None, "on_resume": None,
                     "bar_cw": 0, "bar_ticks": 0, "bar_done": 0}

            # Never steal focus (WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
            try:
                import ctypes
                user32 = ctypes.windll.user32
                win.update_idletasks()
                h = user32.GetParent(win.winfo_id()) or win.winfo_id()
                GWL_EXSTYLE = -20
                ex = user32.GetWindowLongW(h, GWL_EXSTYLE)
                user32.SetWindowLongW(h, GWL_EXSTYLE, ex | 0x08000000 | 0x00000080)
                state["region_hwnd"] = h
            except Exception:
                state["region_hwnd"] = None

            def rounded():
                h = state.get("region_hwnd")
                if not h:
                    return
                try:
                    import ctypes
                    win.update_idletasks()
                    w, ht = win.winfo_width(), win.winfo_height()
                    r = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w + 1, ht + 1, 16, 16)
                    ctypes.windll.user32.SetWindowRgn(h, r, True)
                except Exception:
                    pass

            def stop_anims():
                for k in ("anim", "bar_anim"):
                    if state.get(k):
                        try:
                            root.after_cancel(state[k])
                        except Exception:
                            pass
                        state[k] = None

            def clear_chips():
                for child in chips.winfo_children():
                    child.destroy()

            def do_hide(*_):
                stop_anims()
                try:
                    bar.place_forget()
                except Exception:
                    pass
                win.withdraw()
                state["on_pick"] = None
                if state["timer"]:
                    try:
                        root.after_cancel(state["timer"])
                    except Exception:
                        pass
                    state["timer"] = None

            def pick(text):
                cb = state["on_pick"]
                do_hide()
                if cb:
                    try:
                        cb(text)
                    except Exception as e:
                        logger.debug(f"Suggestion apply failed: {e}")

            def chip(text, emoji_chip=False):
                lbl = tk.Label(
                    chips, text=text, bg="#ffffff", fg="#141821",
                    font=("Segoe UI", 15 if emoji_chip else 11,
                          "bold" if emoji_chip else "normal"),
                    padx=12, pady=7, cursor="hand2",
                )
                lbl.pack(side="left", padx=1)
                lbl.bind("<Button-1>", lambda e: pick(text))
                lbl.bind("<Enter>", lambda e: lbl.configure(bg="#eef1f8"))
                lbl.bind("<Leave>", lambda e: lbl.configure(bg="#ffffff"))

            def animate_in(x, y):
                steps = [(0.30, 10), (0.65, 5), (0.90, 2), (1.0, 0)]

                def step(i=0):
                    if i >= len(steps):
                        state["anim"] = None
                        return
                    alpha, off = steps[i]
                    try:
                        win.attributes("-alpha", alpha)
                        win.geometry(f"+{x}+{y + off}")
                    except Exception:
                        return
                    state["anim"] = root.after(16, step, i + 1)

                step()

            def animate_bar(auto_ms):
                try:
                    card.update_idletasks()
                    cw = card.winfo_width()
                    ch = card.winfo_height()
                    bar.place(in_=card, x=0, y=ch - 2, width=cw, height=2)
                except Exception:
                    return
                state["bar_cw"] = cw
                state["bar_ticks"] = max(1, auto_ms // 30) if auto_ms > 0 else 0
                state["bar_done"] = 0
                if auto_ms <= 0:
                    return
                shrink()

            def shrink():
                ticks = state.get("bar_ticks") or 1
                i = state.get("bar_done", 0)
                if i > ticks:
                    state["bar_anim"] = None
                    return
                try:
                    bar.place_configure(width=max(0, int(state["bar_cw"] * (1 - i / ticks))))
                except Exception:
                    return
                state["bar_done"] = i + 1
                state["bar_anim"] = root.after(30, shrink)

            def pause_events(_=None):
                """Hover: freeze the bar + auto-hide + auto-pick countdown."""
                if state.get("bar_anim"):
                    try:
                        root.after_cancel(state["bar_anim"])
                    except Exception:
                        pass
                    state["bar_anim"] = None
                if state.get("timer"):
                    try:
                        root.after_cancel(state["timer"])
                    except Exception:
                        pass
                    state["timer"] = None
                cb = state.get("on_pause")
                if cb:
                    try:
                        cb()
                    except Exception:
                        pass

            def resume_events(_=None):
                cb = state.get("on_resume")
                if cb:
                    try:
                        cb()
                    except Exception:
                        pass
                if win.winfo_viewable():
                    if state.get("bar_ticks") and state["bar_done"] <= state["bar_ticks"] \
                            and not state.get("bar_anim"):
                        shrink()
                    state["timer"] = root.after(AUTO_HIDE_MS, do_hide)

            def do_show(hwnd, word, suggestions, emoji, on_pick, auto_ms,
                        on_pause=None, on_resume=None):
                stop_anims()
                clear_chips()
                try:
                    bar.place_forget()
                except Exception:
                    pass
                state["hwnd"] = hwnd
                state["on_pick"] = on_pick
                state["on_pause"] = on_pause
                state["on_resume"] = on_resume
                for s in suggestions[:3]:
                    chip(s)
                if emoji:
                    chip(emoji, emoji_chip=True)
                # Hover pauses the countdown on the window and every child
                for w in [win, card, chips, *chips.winfo_children()]:
                    w.bind("<Enter>", pause_events)
                    w.bind("<Leave>", resume_events)
                win.update_idletasks()

                pos = get_caret_screen_pos(hwnd)
                if not pos:
                    do_hide()
                    return
                w = win.winfo_reqwidth()
                ht = win.winfo_reqheight()
                x, y = pos[0], pos[1] + 8
                sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
                x = max(8, min(x, sw - w - 8))
                y = max(8, min(y, sh - ht - 40))
                try:
                    win.attributes("-alpha", 0.0)
                except Exception:
                    pass
                win.deiconify()
                win.lift()
                win.update_idletasks()
                rounded()
                logger.debug(
                    f"Popup shown at {x},{y} size {win.winfo_width()}x{win.winfo_height()} "
                    f"viewable={win.winfo_viewable()}"
                )
                animate_in(x, y)
                animate_bar(auto_ms)

                if state["timer"]:
                    try:
                        root.after_cancel(state["timer"])
                    except Exception:
                        pass
                state["timer"] = root.after(AUTO_HIDE_MS, do_hide)

            def check_focus():
                try:
                    if win.winfo_viewable() and state["hwnd"]:
                        if get_foreground_window() != state["hwnd"]:
                            do_hide()
                except Exception:
                    pass
                root.after(300, check_focus)

            def poll():
                try:
                    while True:
                        item = self._queue.get_nowait()
                        try:
                            if item[0] == "show":
                                do_show(*item[1:])
                            else:
                                do_hide()
                        except Exception as e:
                            logger.debug(f"Popup event failed: {e}")
                except queue.Empty:
                    pass
                root.after(60, poll)

            check_focus()
            poll()
            root.mainloop()
        except Exception as e:
            logger.warning(f"Suggestion popup unavailable: {e}")
