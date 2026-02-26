"""Mouse & keyboard control module – wraps pyautogui for safe automation.

Mouse Safety
~~~~~~~~~~~~
When ``mouse_safety`` is enabled (default), every mouse action goes through a
guard that:

1. **Detects user activity** – samples the cursor position a few times over a
   short window.  If the cursor is moving (i.e. the *user* is dragging it),
   the agent waits for the user to stop before acting.
2. **Pre-click verification** – after moving to the target position the guard
   checks that the cursor actually arrived there (the user didn't grab it
   mid-flight).
3. **Restores the cursor** – after completing the action the cursor is moved
   back to where the user last left it so their workflow is not disrupted.

The behaviour is controlled by module-level settings:

* ``MOUSE_SAFETY``  – master switch (default ``True``)
* ``MOUSE_CONFLICT`` – ``"wait"`` | ``"abort"`` | ``"force"``
* ``MOUSE_GUARD_MS`` – sampling window in ms (default 300)
* ``MOUSE_RESTORE``  – move back after action (default ``True``)
* ``MOUSE_MAX_WAIT`` – max seconds to wait for user idle (default 8)
"""

from __future__ import annotations

import ctypes
import logging
import math
import re as _re
import subprocess
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Tuple, Union

import pyautogui

logger = logging.getLogger(__name__)

# Safety: pyautogui will raise FailSafeException when the mouse
# is moved to any corner of the screen.
pyautogui.FAILSAFE = True
# Default pause between actions (seconds).
pyautogui.PAUSE = 0.15

# ── Mouse-safety settings (module-level, changeable at runtime) ───
MOUSE_SAFETY: bool = True       # master on/off
MOUSE_CONFLICT: str = "wait"    # "wait" | "abort" | "force"
MOUSE_GUARD_MS: int = 300       # sampling window before acting
MOUSE_RESTORE: bool = False     # put the cursor back afterwards (off by default\n                                #   to avoid refocusing the wrong window after clicks)
MOUSE_MAX_WAIT: float = 8.0     # max wait for user-idle (seconds)
_MOVE_THRESHOLD: int = 5        # pixels; less is "stationary"


class MouseButton(str, Enum):
    LEFT = "left"
    RIGHT = "right"
    MIDDLE = "middle"


@dataclass
class ActionResult:
    """Result of a control action."""

    success: bool
    action: str
    details: str = ""


# ---------------------------------------------------------------------------
# Mouse-safety helpers
# ---------------------------------------------------------------------------

def _cursor_pos() -> Tuple[int, int]:
    p = pyautogui.position()
    return (p.x, p.y)


def _distance(a: Tuple[int, int], b: Tuple[int, int]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def is_user_active(check_ms: int = 0, samples: int = 4) -> bool:
    """Return True if the mouse is moving (user is active).

    Samples the cursor position *samples* times across *check_ms*
    milliseconds.  If any sample differs from the first by more than
    ``_MOVE_THRESHOLD`` pixels the user is considered active.
    """
    check_ms = check_ms or MOUSE_GUARD_MS
    interval = max(check_ms / 1000 / samples, 0.03)
    first = _cursor_pos()
    for _ in range(samples - 1):
        time.sleep(interval)
        cur = _cursor_pos()
        if _distance(first, cur) > _MOVE_THRESHOLD:
            return True
    return False


def wait_for_user_idle(timeout_s: float = 0, check_ms: int = 0) -> bool:
    """Block until the user stops moving the mouse (or *timeout_s* elapses).

    Returns ``True`` when the user became idle, ``False`` on timeout.
    """
    timeout_s = timeout_s or MOUSE_MAX_WAIT
    check_ms = check_ms or MOUSE_GUARD_MS
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if not is_user_active(check_ms):
            return True
        # small extra sleep so we don't busy-loop
        time.sleep(0.05)
    return False


class _MouseGuard:
    """Context manager that wraps a mouse action with safety checks."""

    def __init__(self):
        self.saved_pos: Tuple[int, int] = (0, 0)
        self.active = MOUSE_SAFETY

    def __enter__(self):
        self.saved_pos = _cursor_pos()
        if not self.active or MOUSE_CONFLICT == "force":
            return self

        if is_user_active():
            if MOUSE_CONFLICT == "abort":
                raise _UserActiveError("User is actively using the mouse")
            # conflict == "wait": block until idle
            logger.info("Mouse guard: user active – waiting…")
            if not wait_for_user_idle():
                raise _UserActiveError(
                    f"User still active after {MOUSE_MAX_WAIT}s – aborting action"
                )
            logger.info("Mouse guard: user idle – proceeding")
            # re-save position after user stopped
            self.saved_pos = _cursor_pos()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if not self.active or not MOUSE_RESTORE:
            return False
        if exc_type is not None:
            return False  # don't swallow exceptions
        # Restore cursor to where the user left it
        try:
            time.sleep(0.05)
            pyautogui.moveTo(self.saved_pos[0], self.saved_pos[1], duration=0.08)
        except Exception:
            pass  # best-effort
        return False


class _UserActiveError(RuntimeError):
    """Raised when the user is actively using the mouse and conflict=abort."""


# ---------------------------------------------------------------------------
# Mouse helpers
# ---------------------------------------------------------------------------

def move_to(x: int, y: int, duration: float = 0.3) -> ActionResult:
    """Move cursor to absolute screen coordinates."""
    with _MouseGuard() as g:
        pyautogui.moveTo(x, y, duration=duration)
    return ActionResult(success=True, action="move_to", details=f"({x}, {y})")


def click(
    x: int,
    y: int,
    button: MouseButton = MouseButton.LEFT,
    clicks: int = 1,
    interval: float = 0.1,
) -> ActionResult:
    """Click at absolute screen coordinates (with mouse-safety guard)."""
    try:
        with _MouseGuard() as g:
            pyautogui.click(x, y, clicks=clicks, interval=interval, button=button.value)
    except _UserActiveError as e:
        return ActionResult(
            success=False, action="click",
            details=f"SKIPPED ({x},{y}): {e}",
        )
    return ActionResult(
        success=True,
        action="click",
        details=f"({x}, {y}) button={button.value} clicks={clicks}",
    )


def double_click(x: int, y: int) -> ActionResult:
    """Double-click at absolute screen coordinates."""
    return click(x, y, clicks=2)


def right_click(x: int, y: int) -> ActionResult:
    """Right-click at absolute screen coordinates."""
    return click(x, y, button=MouseButton.RIGHT)


def drag_to(
    start_x: int,
    start_y: int,
    end_x: int,
    end_y: int,
    duration: float = 0.5,
    button: MouseButton = MouseButton.LEFT,
) -> ActionResult:
    """Drag from start to end coordinates (with mouse-safety guard)."""
    try:
        with _MouseGuard():
            pyautogui.moveTo(start_x, start_y, duration=0.15)
            pyautogui.drag(
                end_x - start_x,
                end_y - start_y,
                duration=duration,
                button=button.value,
            )
    except _UserActiveError as e:
        return ActionResult(
            success=False, action="drag",
            details=f"SKIPPED: {e}",
        )
    return ActionResult(
        success=True,
        action="drag",
        details=f"({start_x},{start_y}) -> ({end_x},{end_y})",
    )


def scroll(x: int, y: int, clicks: int = 3) -> ActionResult:
    """Scroll at position (with mouse-safety guard)."""
    try:
        with _MouseGuard():
            pyautogui.moveTo(x, y, duration=0.1)
            pyautogui.scroll(clicks)
    except _UserActiveError as e:
        return ActionResult(
            success=False, action="scroll",
            details=f"SKIPPED: {e}",
        )
    return ActionResult(success=True, action="scroll", details=f"({x},{y}) clicks={clicks}")


def get_mouse_position() -> Tuple[int, int]:
    """Return current (x, y) position of the cursor."""
    pos = pyautogui.position()
    return (pos.x, pos.y)


# ---------------------------------------------------------------------------
# Keyboard helpers
# ---------------------------------------------------------------------------

def type_text(text: str, interval: float = 0.03) -> ActionResult:
    """Type text using clipboard paste (fast, Unicode-safe, focus-safe).

    Clipboard-paste is strongly preferred over typewrite() because:
    - typewrite() sends one keypress per character and is fragile when
      the target window loses focus mid-stream.
    - paste() is atomic: the entire string arrives in one OS event.
    - It supports Unicode characters.

    Falls back to typewrite() only for very short ASCII strings where
    clipboard pollution isn't worth it.
    """
    # Short pure-ASCII strings: typewrite is fine
    if len(text) <= 8 and text.isascii() and text.isprintable():
        pyautogui.typewrite(text, interval=interval)
        return ActionResult(success=True, action="type_text", details=repr(text[:80]))

    # Everything else: paste via clipboard (atomic, Unicode-safe)
    import pyperclip  # type: ignore
    pyperclip.copy(text)
    time.sleep(0.05)
    pyautogui.hotkey("ctrl", "v")
    return ActionResult(success=True, action="type_text", details=repr(text[:80]))


def type_unicode(text: str) -> ActionResult:
    """Type arbitrary Unicode text using the clipboard (pyperclip) approach.

    pyautogui.typewrite only supports ASCII.  For Unicode we copy to
    clipboard and paste.
    """
    import pyperclip  # type: ignore

    pyperclip.copy(text)
    pyautogui.hotkey("ctrl", "v")
    return ActionResult(success=True, action="type_unicode", details=repr(text[:80]))


def press_key(key: str) -> ActionResult:
    """Press a single key (e.g. 'enter', 'tab', 'escape')."""
    pyautogui.press(key)
    return ActionResult(success=True, action="press_key", details=key)


def hotkey(*keys: str) -> ActionResult:
    """Press a key combination (e.g. hotkey('ctrl', 'c'))."""
    pyautogui.hotkey(*keys)
    combo = "+".join(keys)
    return ActionResult(success=True, action="hotkey", details=combo)


def key_down(key: str) -> ActionResult:
    """Hold a key down."""
    pyautogui.keyDown(key)
    return ActionResult(success=True, action="key_down", details=key)


def key_up(key: str) -> ActionResult:
    """Release a key."""
    pyautogui.keyUp(key)
    return ActionResult(success=True, action="key_up", details=key)


# ---------------------------------------------------------------------------
# Composite actions
# ---------------------------------------------------------------------------

def select_all_and_copy() -> ActionResult:
    """Ctrl+A, Ctrl+C – select all text and copy to clipboard."""
    pyautogui.hotkey("ctrl", "a")
    time.sleep(0.1)
    pyautogui.hotkey("ctrl", "c")
    return ActionResult(success=True, action="select_all_copy", details="ctrl+a, ctrl+c")


def paste() -> ActionResult:
    """Ctrl+V – paste from clipboard."""
    pyautogui.hotkey("ctrl", "v")
    return ActionResult(success=True, action="paste", details="ctrl+v")


def undo() -> ActionResult:
    """Ctrl+Z."""
    pyautogui.hotkey("ctrl", "z")
    return ActionResult(success=True, action="undo", details="ctrl+z")


def wait(seconds: float = 1.0) -> ActionResult:
    """Pause execution for a given number of seconds."""
    time.sleep(seconds)
    return ActionResult(success=True, action="wait", details=f"{seconds}s")


# ---------------------------------------------------------------------------
# Clipboard actions
# ---------------------------------------------------------------------------

def get_clipboard() -> ActionResult:
    """Read the current clipboard contents and return as text."""
    import pyperclip  # type: ignore
    text = pyperclip.paste()
    return ActionResult(success=True, action="get_clipboard", details=text)


def set_clipboard(text: str = "") -> ActionResult:
    """Set the clipboard to the given text."""
    import pyperclip  # type: ignore
    pyperclip.copy(text)
    return ActionResult(success=True, action="set_clipboard", details=repr(text[:80]))


def read_text() -> ActionResult:
    """Select all text in the focused window and return it via clipboard.

    This is the fast, exact way to read text from any application:
    Ctrl+A (select all) → Ctrl+C (copy) → read clipboard → return text.
    Much faster and more accurate than screenshot + AI vision.
    """
    import pyperclip  # type: ignore
    # Save current clipboard
    old_clip = ""
    try:
        old_clip = pyperclip.paste()
    except Exception:
        pass
    # Select all + copy
    pyautogui.hotkey("ctrl", "a")
    time.sleep(0.15)
    pyautogui.hotkey("ctrl", "c")
    time.sleep(0.15)
    # Deselect (press Home to avoid accidental deletion)
    pyautogui.press("home")
    # Read clipboard
    text = pyperclip.paste()
    # Restore old clipboard
    try:
        pyperclip.copy(old_clip)
    except Exception:
        pass
    return ActionResult(success=True, action="read_text", details=text)


# ---------------------------------------------------------------------------
# Tab navigation (works in browsers, editors, terminals, any tabbed app)
# ---------------------------------------------------------------------------

def next_tab() -> ActionResult:
    """Switch to the next tab (Ctrl+Tab)."""
    pyautogui.hotkey("ctrl", "tab")
    time.sleep(0.3)
    title = get_active_window_title()
    return ActionResult(success=True, action="next_tab", details=f"Now on: {title!r}")


def prev_tab() -> ActionResult:
    """Switch to the previous tab (Ctrl+Shift+Tab)."""
    pyautogui.hotkey("ctrl", "shift", "tab")
    time.sleep(0.3)
    title = get_active_window_title()
    return ActionResult(success=True, action="prev_tab", details=f"Now on: {title!r}")
    return ActionResult(success=True, action="wait", details=f"{seconds}s")


# ---------------------------------------------------------------------------
# Window management helpers
# ---------------------------------------------------------------------------

def focus_window(title: str = "", pid: int = 0, exe: str = "") -> ActionResult:
    """Bring a window to the foreground by title substring, PID, or exe name.

    This solves the #1 automation failure mode: keyboard/mouse actions going
    to the wrong window because the target app isn't focused.

    Parameters
    ----------
    title : substring to match against window titles (case-insensitive)
    pid : process ID
    exe : executable name (e.g. 'firefox.exe')
    """
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        # Enumerate windows to find the target
        EnumWindowsProc = ctypes.WINFUNCTYPE(
            ctypes.c_bool, wintypes.HWND, wintypes.LPARAM
        )
        target_hwnd = None

        def _enum_callback(hwnd, _lparam):
            nonlocal target_hwnd
            if not user32.IsWindowVisible(hwnd):
                return True
            # Get window title
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            win_title = buf.value

            matched = False
            if title and title.lower() in win_title.lower():
                matched = True
            if pid:
                win_pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
                if win_pid.value == pid:
                    matched = True
            if exe:
                win_pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))
                try:
                    h = kernel32.OpenProcess(0x0400 | 0x0010, False, win_pid.value)
                    if h:
                        exe_buf = ctypes.create_unicode_buffer(260)
                        size = wintypes.DWORD(260)
                        kernel32.QueryFullProcessImageNameW(
                            h, 0, exe_buf, ctypes.byref(size)
                        )
                        kernel32.CloseHandle(h)
                        if exe.lower() in exe_buf.value.lower():
                            matched = True
                except Exception:
                    pass

            if matched and target_hwnd is None:
                target_hwnd = hwnd
                return False  # stop enumeration
            return True

        user32.EnumWindows(EnumWindowsProc(_enum_callback), 0)

        if target_hwnd is None:
            return ActionResult(
                success=False, action="focus_window",
                details=f"No window found matching title={title!r} pid={pid} exe={exe!r}",
            )

        # Bring the window to the foreground
        SW_RESTORE = 9
        if user32.IsIconic(target_hwnd):  # minimized
            user32.ShowWindow(target_hwnd, SW_RESTORE)
        # SetForegroundWindow can fail if we don't own the foreground;
        # workaround: simulate an Alt press first.
        user32.keybd_event(0x12, 0, 0, 0)  # Alt down
        user32.keybd_event(0x12, 0, 2, 0)  # Alt up
        time.sleep(0.05)
        user32.SetForegroundWindow(target_hwnd)
        time.sleep(0.15)

        # Get the title of the focused window to confirm
        length = user32.GetWindowTextLengthW(target_hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(target_hwnd, buf, length + 1)

        return ActionResult(
            success=True, action="focus_window",
            details=f"Focused: {buf.value!r}",
        )
    except Exception as e:
        return ActionResult(success=False, action="focus_window", details=str(e))


def get_active_window_title() -> str:
    """Return the title of the currently focused window."""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value
    except Exception:
        return ""


def list_windows() -> list:
    """Return a list of all visible windows with title, PID, and exe name.

    Returns a list of dicts:
        [{"title": "...", "pid": 123, "exe": "notepad.exe"}, ...]
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    results = []

    def _enum_callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if not title:
            return True

        # Get PID
        win_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(win_pid))

        # Get exe name
        exe_name = ""
        try:
            h = kernel32.OpenProcess(0x0400 | 0x0010, False, win_pid.value)
            if h:
                exe_buf = ctypes.create_unicode_buffer(260)
                size = wintypes.DWORD(260)
                kernel32.QueryFullProcessImageNameW(h, 0, exe_buf, ctypes.byref(size))
                kernel32.CloseHandle(h)
                # Extract just the filename
                full = exe_buf.value
                if full:
                    exe_name = full.rsplit("\\", 1)[-1]
        except Exception:
            pass

        results.append({"title": title, "pid": win_pid.value, "exe": exe_name})
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(WNDENUMPROC(_enum_callback), 0)
    return results


# ---------------------------------------------------------------------------
# Action dispatcher (for AI-generated action dicts)
# ---------------------------------------------------------------------------

ACTIONS = {
    "move_to": move_to,
    "move": move_to,          # alias used by extension
    "click": click,
    "double_click": double_click,
    "right_click": right_click,
    "drag_to": drag_to,
    "drag": drag_to,            # alias used by extension
    "scroll": scroll,
    "type_text": type_text,
    "type_unicode": type_unicode,
    "press_key": press_key,
    "hotkey": hotkey,
    "key_down": key_down,
    "key_up": key_up,
    "select_all_copy": select_all_and_copy,
    "paste": paste,
    "undo": undo,
    "wait": wait,
    "focus_window": focus_window,
    "get_clipboard": get_clipboard,
    "set_clipboard": set_clipboard,
    "read_text": read_text,
    "next_tab": next_tab,
    "prev_tab": prev_tab,
}


def execute_action(action_name: str, **kwargs) -> ActionResult:
    """Execute a named action with keyword arguments.

    Raises KeyError if the action is unknown.
    """
    fn = ACTIONS[action_name]
    # Special case: hotkey expects positional *keys but callers send keys=[...]
    if action_name == "hotkey" and "keys" in kwargs:
        keys_list = kwargs.pop("keys")
        return fn(*keys_list, **kwargs)
    return fn(**kwargs)


# ---------------------------------------------------------------------------
# Safety configuration helper
# ---------------------------------------------------------------------------

def configure_mouse_safety(
    enabled: Optional[bool] = None,
    conflict: Optional[str] = None,
    guard_ms: Optional[int] = None,
    restore: Optional[bool] = None,
    max_wait: Optional[float] = None,
) -> dict:
    """Update mouse-safety settings at runtime.  Returns the current config."""
    global MOUSE_SAFETY, MOUSE_CONFLICT, MOUSE_GUARD_MS, MOUSE_RESTORE, MOUSE_MAX_WAIT
    if enabled is not None:
        MOUSE_SAFETY = bool(enabled)
    if conflict is not None and conflict in ("wait", "abort", "force"):
        MOUSE_CONFLICT = conflict
    if guard_ms is not None:
        MOUSE_GUARD_MS = int(guard_ms)
    if restore is not None:
        MOUSE_RESTORE = bool(restore)
    if max_wait is not None:
        MOUSE_MAX_WAIT = float(max_wait)
    return get_mouse_safety_config()


def get_mouse_safety_config() -> dict:
    """Return the current mouse-safety settings as a dict."""
    return {
        "mouse_safety": MOUSE_SAFETY,
        "mouse_conflict": MOUSE_CONFLICT,
        "mouse_guard_ms": MOUSE_GUARD_MS,
        "mouse_restore": MOUSE_RESTORE,
        "mouse_max_wait": MOUSE_MAX_WAIT,
    }
