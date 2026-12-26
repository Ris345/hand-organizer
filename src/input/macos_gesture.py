"""Synthesize a macOS four-finger trackpad swipe via CGEvent.

Posts the private `kCGEventTypeGesture` subtype `kIOHIDEventTypeSwipe` that
WindowServer handles identically to a real trackpad gesture. This lets us
switch Spaces on Sequoia without depending on any keyboard-shortcut
binding in System Settings.

Caveats:
    * Field numbers and the gesture type are undocumented. They have been
      stable since macOS 10.8 but could break in any future release.
    * Requires Accessibility permission (same as mouse injection).
"""
from __future__ import annotations

from typing import Callable

try:
    from Quartz import (  # type: ignore
        CGEventCreate,
        CGEventPost,
        CGEventSetIntegerValueField,
        CGEventSetType,
        kCGHIDEventTap,
    )
    _HAVE_QUARTZ = True
except Exception:
    _HAVE_QUARTZ = False


# Undocumented constants pulled from reverse-engineering / NSEvent headers.
_NSEventTypeGesture = 29
_kIOHIDEventTypeSwipe = 31
_FIELD_HID_EVENT_TYPE = 110
_FIELD_SWIPE_DIRECTION = 115
# Swipe direction values. 1 = right, 2 = left (observed on macOS 10.14+).
_SWIPE_LEFT = 2
_SWIPE_RIGHT = 1


_poster: Callable = CGEventPost if _HAVE_QUARTZ else (lambda *a, **k: None)


def set_poster(fn: Callable) -> None:
    """Inject a fake poster for tests."""
    global _poster
    _poster = fn


def swipe(direction: str) -> bool:
    """Post a four-finger horizontal swipe. direction: 'left' | 'right'.

    Returns True if the event was posted (not whether the OS honored it).
    """
    if not _HAVE_QUARTZ:
        return False
    if direction not in ("left", "right"):
        return False
    dir_val = _SWIPE_LEFT if direction == "left" else _SWIPE_RIGHT
    try:
        event = CGEventCreate(None)
        if event is None:
            return False
        CGEventSetType(event, _NSEventTypeGesture)
        CGEventSetIntegerValueField(event, _FIELD_HID_EVENT_TYPE,
                                    _kIOHIDEventTypeSwipe)
        CGEventSetIntegerValueField(event, _FIELD_SWIPE_DIRECTION, dir_val)
        _poster(kCGHIDEventTap, event)
        return True
    except Exception as e:
        print(f"[gesture] swipe({direction}) failed: {e}", flush=True)
        return False
