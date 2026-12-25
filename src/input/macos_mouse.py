"""macOS mouse adapter via Quartz CGEvent.

Invariants:
    - `is_button_down` always matches the actual OS state.
    - `release_if_held()` can be called any number of times safely.
    - At process exit (normal, Esc, signal, crash), `release_if_held()` runs.
"""
from __future__ import annotations

import atexit
import signal
import sys
from typing import Callable, Optional

try:
    from Quartz import (
        CGEventCreateMouseEvent,
        CGEventCreateKeyboardEvent,
        CGEventPost,
        CGEventSetFlags,
        CGEventSetIntegerValueField,
        kCGEventFlagMaskControl,
        kCGEventLeftMouseDown,
        kCGEventLeftMouseDragged,
        kCGEventLeftMouseUp,
        kCGEventMouseMoved,
        kCGEventRightMouseDown,
        kCGEventRightMouseUp,
        kCGHIDEventTap,
        kCGMouseButtonLeft,
        kCGMouseButtonRight,
        kCGMouseEventClickState,
    )
    _HAVE_QUARTZ = True
except Exception:
    _HAVE_QUARTZ = False

try:
    from ApplicationServices import (  # type: ignore
        AXIsProcessTrusted,
        AXIsProcessTrustedWithOptions,
        kAXTrustedCheckOptionPrompt,
    )
    _HAVE_AX = True
except Exception:
    _HAVE_AX = False


def request_accessibility(prompt: bool = True) -> bool:
    """Return True if the process already has Accessibility permission.
    When prompt=True, trigger the native macOS prompt if not granted yet.
    """
    if not _HAVE_AX:
        return False
    try:
        options = {kAXTrustedCheckOptionPrompt: bool(prompt)}
        return bool(AXIsProcessTrustedWithOptions(options))
    except Exception:
        return bool(AXIsProcessTrusted())


# Injection seam for tests.
_poster: Callable = CGEventPost if _HAVE_QUARTZ else (lambda *a, **k: None)


def set_poster(fn: Callable) -> None:
    global _poster
    _poster = fn


class MouseAdapter:
    def __init__(self) -> None:
        self._down = False
        self._last_pos: tuple[float, float] = (0.0, 0.0)
        self._installed = False
        self._install_safety()

    # ----- safety -----
    def _install_safety(self) -> None:
        if self._installed:
            return
        atexit.register(self.release_if_held)
        # Note: signal handlers can only be set from the main thread; caller is
        # responsible for constructing the adapter on the main thread.
        try:
            signal.signal(signal.SIGINT, self._signal_handler)
            signal.signal(signal.SIGTERM, self._signal_handler)
        except (ValueError, OSError):
            pass
        self._installed = True

    def _signal_handler(self, signum, frame):  # pragma: no cover - interactive
        self.release_if_held()
        sys.exit(128 + signum)

    # ----- public ops -----
    @staticmethod
    def accessibility_granted() -> bool:
        if not _HAVE_QUARTZ:
            return False
        return bool(AXIsProcessTrusted())

    @property
    def is_button_down(self) -> bool:
        return self._down

    def move_to(self, x: float, y: float) -> None:
        self._last_pos = (x, y)
        if self._down:
            self._post_mouse(kCGEventLeftMouseDragged, x, y)
        else:
            self._post_mouse(kCGEventMouseMoved, x, y)

    def click(self, x: float, y: float) -> None:
        self._last_pos = (x, y)
        self._post_mouse(kCGEventLeftMouseDown, x, y)
        self._post_mouse(kCGEventLeftMouseUp, x, y)

    def right_click(self, x: float, y: float) -> None:
        self._last_pos = (x, y)
        self._post_mouse(kCGEventRightMouseDown, x, y, button=kCGMouseButtonRight)
        self._post_mouse(kCGEventRightMouseUp, x, y, button=kCGMouseButtonRight)

    def double_click(self, x: float, y: float) -> None:
        self._last_pos = (x, y)
        # First click: clickState=1
        self._post_mouse(kCGEventLeftMouseDown, x, y, click_state=1)
        self._post_mouse(kCGEventLeftMouseUp, x, y, click_state=1)
        # Second click: clickState=2 — macOS recognizes this as a double-click.
        self._post_mouse(kCGEventLeftMouseDown, x, y, click_state=2)
        self._post_mouse(kCGEventLeftMouseUp, x, y, click_state=2)

    def start_drag(self, x: float, y: float) -> None:
        if self._down:
            return  # idempotent
        self._last_pos = (x, y)
        self._post_mouse(kCGEventLeftMouseDown, x, y)
        self._down = True

    def end_drag(self, x: float, y: float) -> None:
        if not self._down:
            return
        self._last_pos = (x, y)
        self._post_mouse(kCGEventLeftMouseUp, x, y)
        self._down = False

    def send_ctrl_arrow(self, direction: str) -> None:
        """direction: 'left' or 'right'. Sends Control+Arrow (macOS: switch Space)."""
        if not _HAVE_QUARTZ:
            return
        keycode = 123 if direction == "left" else 124
        down = CGEventCreateKeyboardEvent(None, keycode, True)
        up = CGEventCreateKeyboardEvent(None, keycode, False)
        CGEventSetFlags(down, kCGEventFlagMaskControl)
        CGEventSetFlags(up, kCGEventFlagMaskControl)
        _poster(kCGHIDEventTap, down)
        _poster(kCGHIDEventTap, up)

    def release_if_held(self) -> None:
        if not self._down:
            return
        x, y = self._last_pos
        try:
            self._post_mouse(kCGEventLeftMouseUp, x, y)
        finally:
            self._down = False

    # ----- low-level -----
    def _post_mouse(self, ev_type, x: float, y: float,
                    click_state: Optional[int] = None,
                    button=None) -> None:
        if not _HAVE_QUARTZ:
            return
        btn = button if button is not None else kCGMouseButtonLeft
        ev = CGEventCreateMouseEvent(None, ev_type, (float(x), float(y)), btn)
        if click_state is not None:
            CGEventSetIntegerValueField(ev, kCGMouseEventClickState, click_state)
        _poster(kCGHIDEventTap, ev)
