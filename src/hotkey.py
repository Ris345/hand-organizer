"""Global Esc hotkey via pyobjc NSEvent."""
from __future__ import annotations

from typing import Callable

try:
    from AppKit import NSEvent, NSKeyDownMask  # type: ignore
    _HAVE = True
except Exception:
    _HAVE = False


def install_esc_hotkey(on_esc: Callable[[], None]):
    """Install a global monitor for Esc keydown. Returns the monitor handle
    (keep a reference alive)."""
    if not _HAVE:
        return None

    def handler(event):
        # keyCode 53 is Escape on macOS.
        if event.keyCode() == 53:
            on_esc()
    return NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(NSKeyDownMask, handler)
