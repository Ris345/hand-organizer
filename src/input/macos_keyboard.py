"""macOS keyboard injection via Quartz CGEvent.

Characters are posted using `CGEventKeyboardSetUnicodeString` on a synthetic
keyDown/keyUp pair. This lets us type arbitrary unicode (including shifted
symbols) without caring about the physical US layout the OS currently has.

Special navigation keys (Return, Backspace, Space) use real virtual keycodes
so apps that listen for keycode rather than character — notably Terminal and
line-based TUIs — behave correctly.
"""
from __future__ import annotations

from typing import Callable

try:
    from Quartz import (  # type: ignore
        CGEventCreateKeyboardEvent,
        CGEventKeyboardSetUnicodeString,
        CGEventPost,
        kCGHIDEventTap,
    )
    _HAVE_QUARTZ = True
except Exception:
    _HAVE_QUARTZ = False


# macOS virtual keycodes for the real keys we use.
_KEYCODE_RETURN = 36
_KEYCODE_SPACE = 49
_KEYCODE_DELETE = 51  # "Backspace" on PC keyboards


_poster: Callable = CGEventPost if _HAVE_QUARTZ else (lambda *a, **k: None)


def set_poster(fn: Callable) -> None:
    """Inject a fake poster for tests."""
    global _poster
    _poster = fn


def _post_keycode(keycode: int) -> None:
    if not _HAVE_QUARTZ:
        return
    down = CGEventCreateKeyboardEvent(None, keycode, True)
    up = CGEventCreateKeyboardEvent(None, keycode, False)
    _poster(kCGHIDEventTap, down)
    _poster(kCGHIDEventTap, up)


class KeyboardAdapter:
    """Stateless injector — no modifier latching lives here; that's the
    responsibility of the keyboard state machine, which asks us to type the
    already-cased character.
    """

    def type_char(self, char: str) -> None:
        """Type exactly `char` into the focused app."""
        if not char:
            return
        if char == "\n":
            _post_keycode(_KEYCODE_RETURN)
            return
        if char == " ":
            _post_keycode(_KEYCODE_SPACE)
            return
        if not _HAVE_QUARTZ:
            return
        # Use keyCode 0 as a carrier; the Unicode string overrides it.
        down = CGEventCreateKeyboardEvent(None, 0, True)
        up = CGEventCreateKeyboardEvent(None, 0, False)
        CGEventKeyboardSetUnicodeString(down, len(char), char)
        CGEventKeyboardSetUnicodeString(up, len(char), char)
        _poster(kCGHIDEventTap, down)
        _poster(kCGHIDEventTap, up)

    def backspace(self) -> None:
        _post_keycode(_KEYCODE_DELETE)

    def enter(self) -> None:
        _post_keycode(_KEYCODE_RETURN)
