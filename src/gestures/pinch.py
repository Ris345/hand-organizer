"""Pinch detector: thumb-tip to index-tip distance normalized by hand size,
with hysteresis so the signal doesn't chatter at the boundary.
"""
from __future__ import annotations

import math
from typing import Sequence

from .pose import INDEX_MCP, INDEX_TIP, MIDDLE_TIP, THUMB_TIP, WRIST


def _dist(landmarks: Sequence, a: int, b: int) -> float:
    p, q = landmarks[a], landmarks[b]
    return math.hypot(p.x - q.x, p.y - q.y)


def pinch_ratio(landmarks: Sequence) -> float:
    """Thumb-tip ↔ index-tip distance, divided by wrist ↔ index-MCP (hand size).
    Smaller → closer to a pinch. Invariant to hand distance from camera.
    """
    hand_size = _dist(landmarks, WRIST, INDEX_MCP) or 1e-6
    return _dist(landmarks, THUMB_TIP, INDEX_TIP) / hand_size


def middle_pinch_ratio(landmarks: Sequence) -> float:
    """Same shape as pinch_ratio but between thumb-tip and middle-finger-tip."""
    hand_size = _dist(landmarks, WRIST, INDEX_MCP) or 1e-6
    return _dist(landmarks, THUMB_TIP, MIDDLE_TIP) / hand_size


class PinchLatch:
    """Hysteresis + debounce on top of the raw ratio signal."""

    def __init__(self, down_ratio: float, up_ratio: float, debounce_ms: int) -> None:
        self._down = down_ratio
        self._up = up_ratio
        self._debounce_ms = debounce_ms
        self._active = False
        self._last_release_ms: float | None = None

    @property
    def active(self) -> bool:
        return self._active

    def update(self, ratio: float, now_ms: float) -> str | None:
        """Return 'down', 'up', or None."""
        if not self._active and ratio < self._down:
            if self._last_release_ms is not None and (now_ms - self._last_release_ms) < self._debounce_ms:
                return None
            self._active = True
            return "down"
        if self._active and ratio > self._up:
            self._active = False
            self._last_release_ms = now_ms
            return "up"
        return None
