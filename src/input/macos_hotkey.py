"""Post arbitrary macOS keyboard shortcuts via Quartz CGEvent.

Lets the swipe → Space-switch wire up to any combo the user has set in
System Settings. The default assumes `Ctrl+Left` / `Ctrl+Right` (the
Mission Control "Move left/right a Space" shortcut), but Sequoia
occasionally hides that row from the UI, in which case the user picks
whatever combo they do have free (for example `Ctrl+Option+Left`).
"""
from __future__ import annotations

import re
from typing import Callable

try:
    from Quartz import (  # type: ignore
        CGEventCreateKeyboardEvent,
        CGEventPost,
        CGEventSetFlags,
        kCGEventFlagMaskAlternate,
        kCGEventFlagMaskCommand,
        kCGEventFlagMaskControl,
        kCGEventFlagMaskShift,
        kCGHIDEventTap,
    )
    _HAVE_QUARTZ = True
except Exception:
    _HAVE_QUARTZ = False


# US-QWERTY virtual keycodes for the keys we care about.
_KEYCODES: dict[str, int] = {
    "left": 123, "right": 124, "down": 125, "up": 126,
    "space": 49, "return": 36, "enter": 36, "escape": 53, "esc": 53,
    "tab": 48, "delete": 51, "backspace": 51,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
    "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    # Letters — unshifted US QWERTY.
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7,
    "c": 8, "v": 9, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15,
    "y": 16, "t": 17, "o": 31, "u": 32, "i": 34, "p": 35, "l": 37,
    "j": 38, "k": 40, "n": 45, "m": 46,
    # Digits.
    "0": 29, "1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22,
    "7": 26, "8": 28, "9": 25,
}

_MODS: dict[str, int] = {}
if _HAVE_QUARTZ:
    _MODS = {
        "ctrl": kCGEventFlagMaskControl,
        "control": kCGEventFlagMaskControl,
        "alt": kCGEventFlagMaskAlternate,
        "option": kCGEventFlagMaskAlternate,
        "opt": kCGEventFlagMaskAlternate,
        "shift": kCGEventFlagMaskShift,
        "cmd": kCGEventFlagMaskCommand,
        "command": kCGEventFlagMaskCommand,
        "meta": kCGEventFlagMaskCommand,
    }


_poster: Callable = CGEventPost if _HAVE_QUARTZ else (lambda *a, **k: None)


def set_poster(fn: Callable) -> None:
    """Inject a fake poster for tests."""
    global _poster
    _poster = fn


def parse_combo(combo: str) -> tuple[int, int] | None:
    """Return (keycode, flags) from a combo like 'ctrl+option+left'.
    Returns None if the combo can't be parsed.
    """
    parts = [p for p in re.split(r"[+\s]+", combo.strip().lower()) if p]
    flags = 0
    keycode: int | None = None
    for p in parts:
        if p in _MODS:
            flags |= _MODS[p]
            continue
        if p in _KEYCODES:
            keycode = _KEYCODES[p]
            continue
        return None
    if keycode is None:
        return None
    return keycode, flags


def send_hotkey(combo: str) -> bool:
    """Post a keyDown + keyUp pair for the given combo. Returns True on
    success, False if the combo was unparseable or Quartz is missing.
    """
    if not _HAVE_QUARTZ:
        return False
    parsed = parse_combo(combo)
    if parsed is None:
        return False
    keycode, flags = parsed
    down = CGEventCreateKeyboardEvent(None, keycode, True)
    up = CGEventCreateKeyboardEvent(None, keycode, False)
    if flags:
        CGEventSetFlags(down, flags)
        CGEventSetFlags(up, flags)
    _poster(kCGHIDEventTap, down)
    _poster(kCGHIDEventTap, up)
    return True
