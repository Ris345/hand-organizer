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
        CGEventSetFlags,
        kCGEventFlagMaskShift,
        kCGHIDEventTap,
    )
    _HAVE_QUARTZ = True
except Exception:
    _HAVE_QUARTZ = False


# macOS virtual keycodes for the real keys we use.
_KEYCODE_RETURN = 36
_KEYCODE_SPACE = 49
_KEYCODE_DELETE = 51  # "Backspace" on PC keyboards


# US-QWERTY char → (keycode, needs_shift). Covers everything the virtual
# keyboard can emit. Web apps (Google Docs, etc.) key on the DOM keycode,
# not the unicode-string overlay, so we MUST send real keycodes for ASCII.
_US_KEYMAP: dict = {
    'a': (0, False),  's': (1, False),  'd': (2, False),  'f': (3, False),
    'h': (4, False),  'g': (5, False),  'z': (6, False),  'x': (7, False),
    'c': (8, False),  'v': (9, False),  'b': (11, False), 'q': (12, False),
    'w': (13, False), 'e': (14, False), 'r': (15, False), 'y': (16, False),
    't': (17, False),
    '1': (18, False), '2': (19, False), '3': (20, False), '4': (21, False),
    '6': (22, False), '5': (23, False), '=': (24, False), '9': (25, False),
    '7': (26, False), '-': (27, False), '8': (28, False), '0': (29, False),
    ']': (30, False), 'o': (31, False), 'u': (32, False), '[': (33, False),
    'i': (34, False), 'p': (35, False), 'l': (37, False), 'j': (38, False),
    "'": (39, False), 'k': (40, False), ';': (41, False), '\\': (42, False),
    ',': (43, False), '/': (44, False), 'n': (45, False), 'm': (46, False),
    '.': (47, False), '`': (50, False),
    # Uppercase letters share the keycode with shift.
    **{c.upper(): (kc, True) for c, (kc, _) in {
        'a': (0, False), 's': (1, False), 'd': (2, False), 'f': (3, False),
        'h': (4, False), 'g': (5, False), 'z': (6, False), 'x': (7, False),
        'c': (8, False), 'v': (9, False), 'b': (11, False), 'q': (12, False),
        'w': (13, False), 'e': (14, False), 'r': (15, False), 'y': (16, False),
        't': (17, False), 'o': (31, False), 'u': (32, False), 'i': (34, False),
        'p': (35, False), 'l': (37, False), 'j': (38, False), 'k': (40, False),
        'n': (45, False), 'm': (46, False),
    }.items()},
    # Shifted punctuation / numbers.
    '!': (18, True), '@': (19, True), '#': (20, True), '$': (21, True),
    '^': (22, True), '%': (23, True), '+': (24, True), '(': (25, True),
    '&': (26, True), '_': (27, True), '*': (28, True), ')': (29, True),
    '}': (30, True), '{': (33, True), '"': (39, True), ':': (41, True),
    '|': (42, True), '<': (43, True), '?': (44, True), '>': (47, True),
    '~': (50, True),
}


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
        if not _HAVE_QUARTZ:
            return
        mapping = _US_KEYMAP.get(char)
        if mapping is not None:
            keycode, needs_shift = mapping
            print(f"[kbd-send] char={char!r} keycode={keycode} shift={needs_shift}",
                  flush=True)
            down = CGEventCreateKeyboardEvent(None, keycode, True)
            up = CGEventCreateKeyboardEvent(None, keycode, False)
            if needs_shift:
                CGEventSetFlags(down, kCGEventFlagMaskShift)
                CGEventSetFlags(up, kCGEventFlagMaskShift)
            _poster(kCGHIDEventTap, down)
            _poster(kCGHIDEventTap, up)
            return
        # Fallback for non-ASCII: unicode-string overlay on keycode 0.
        # Most web apps ignore this, but it works in native Cocoa text.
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
