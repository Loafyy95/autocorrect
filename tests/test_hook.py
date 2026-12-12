"""Tests for the keyboard hook: boundary handling and message-pump liveness."""

import time

import pytest

from autocorrect.hook import KeyboardHook, Keystroke

CONFIG = {"correction": {"min_word_length": 2}, "privacy": {}, "apps": {}}


def make_hook():
    boundaries = []
    hook = KeyboardHook(
        on_word_boundary=lambda word, context, hwnd, boundary="": boundaries.append(
            (word, context, hwnd, boundary)
        ),
        config=CONFIG,
    )
    return hook, boundaries


def key(char, vk, scan=0):
    return Keystroke(vk_code=vk, scan_code=scan, flags=0, time=0, char=char)


def feed(hook, hwnd, chars, vk_map):
    for c in chars:
        hook._process_keystroke(hwnd, "notepad.exe", key(c, vk_map.get(c, 0x41)))


def test_space_boundary_produces_word():
    """Typing 'teh ' must queue exactly one boundary task with the word 'teh'."""
    hook, boundaries = make_hook()
    feed(hook, 12345, "teh ", {})

    task = hook._correction_queue.get_nowait()
    assert task.word == "teh"
    assert task.boundary == " "
    assert task.hwnd == 12345
    # buffer cleared, and the space never entered the buffer
    assert hook.get_buffer_text(12345) == ""


def test_period_after_space_still_triggers_sentence():
    """'school .' (space before the period) must still emit a sentence-end task."""
    hook, boundaries = make_hook()
    feed(hook, 12345, "he go to school ", {})
    # drain word tasks so the queue isn't full (no worker runs in this test)
    while not hook._correction_queue.empty():
        hook._correction_queue.get_nowait()
    hook._process_keystroke(12345, "notepad.exe", key(".", 0xBE))

    task = hook._correction_queue.get_nowait()
    assert task.word == ""
    assert task.boundary == "."
    assert task.context == "he go to school "


def test_enter_boundary_clears_without_correction():
    """Enter is a boundary but is never replaced (line breaks stay intact)."""
    hook, boundaries = make_hook()
    feed(hook, 12345, "teh", {})
    hook._process_keystroke(12345, "notepad.exe", key("\n", 0x0D))

    assert hook._correction_queue.empty()
    assert hook.get_buffer_text(12345) == ""


def test_contractions_stay_one_word():
    """An apostrophe inside a word must not split it."""
    hook, boundaries = make_hook()
    feed(hook, 12345, "don't ", {})

    task = hook._correction_queue.get_nowait()
    assert task.word == "don't"
    assert task.boundary == " "


def test_hook_callback_never_raises():
    """The low-level callback must not raise — Windows silently kills the hook.

    Regression guard: an AttributeError in this callback once made every
    keystroke die before reaching the buffer.
    """
    import ctypes

    from autocorrect.hook import KBDLLHOOKSTRUCT, WM_KEYDOWN, WM_KEYUP

    hook, _ = make_hook()
    ks = KBDLLHOOKSTRUCT(vkCode=0x41, scanCode=0x1E, flags=0, time=0, dwExtraInfo=0)
    addr = ctypes.addressof(ks)
    for wparam in (WM_KEYDOWN, WM_KEYUP):
        ret = hook._hook_callback_impl(0, wparam, addr)
        assert isinstance(ret, int)


def test_hook_pumps_messages():
    """The hook thread must stay alive pumping messages after start()."""
    hook, _ = make_hook()
    if not hook.start():
        pytest.skip("SetWindowsHookEx unavailable in this environment")
    try:
        time.sleep(0.3)
        assert hook._hook_thread is not None and hook._hook_thread.is_alive()
        assert hook._thread_id != 0
    finally:
        hook.stop()
    assert hook._hook_thread is None
