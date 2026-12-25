"""Three/four-finger swipe tracker. Pure logic — no CV or OS calls."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class SwipeTracker:
    # Horizontal travel (in normalized-frame units) needed to fire.
    threshold: float = 0.10
    # Cooldown after a fire, so one gesture = one Space switch.
    cooldown_ms: int = 400
    # Grace period: short detection drops don't reset the anchor.
    grace_ms: int = 250

    _anchor_x: Optional[float] = None
    _last_active_ms: float = -1e9
    _last_fire_ms: float = -1e9

    def update(self, now_ms: float, active: bool, cx: Optional[float]) -> Optional[str]:
        if active and cx is not None:
            self._last_active_ms = now_ms
            if self._anchor_x is None:
                self._anchor_x = cx
                return None
            if now_ms - self._last_fire_ms < self.cooldown_ms:
                return None
            dx = cx - self._anchor_x
            if abs(dx) < self.threshold:
                return None
            self._last_fire_ms = now_ms
            self._anchor_x = cx  # reset so a continued sweep fires again
            return "right" if dx > 0 else "left"
        # Inactive this frame — only drop anchor if we've been inactive long
        # enough that it's a real gesture end, not a momentary detection drop.
        if now_ms - self._last_active_ms > self.grace_ms:
            self._anchor_x = None
        return None
