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


class DualPinch:
    """Mutually-exclusive thumb-pinch detector for index and middle fingers.

    On each frame, if neither finger is pinched, whichever ratio is smallest
    and below `down_ratio` wins. Once one finger is active, the other is
    locked out until the active one releases (ratio > up_ratio).

    This matters because pressing thumb-to-middle also naturally pulls the
    index toward the thumb; without the lockout, a middle-pinch right-click
    gets swallowed by a spurious index-pinch left-click firing on the same
    frame.
    """

    def __init__(self, down_ratio: float, up_ratio: float, debounce_ms: int) -> None:
        self._down = down_ratio
        self._up = up_ratio
        self._debounce_ms = debounce_ms
        self._kind: str | None = None  # None | "index" | "middle"
        self._last_release_ms: float | None = None

    @property
    def active(self) -> bool:
        return self._kind is not None

    @property
    def kind(self) -> str | None:
        return self._kind

    def update(self, r_index: float, r_middle: float, now_ms: float
               ) -> tuple[str | None, str | None]:
        """Return (event, kind) — event is 'down'/'up'/None."""
        if self._kind is None:
            if r_index <= r_middle:
                cand_r, cand_kind = r_index, "index"
            else:
                cand_r, cand_kind = r_middle, "middle"
            if cand_r < self._down:
                if (self._last_release_ms is not None
                        and (now_ms - self._last_release_ms) < self._debounce_ms):
                    return (None, None)
                self._kind = cand_kind
                return ("down", cand_kind)
            return (None, None)
        active_r = r_index if self._kind == "index" else r_middle
        if active_r > self._up:
            kind = self._kind
            self._kind = None
            self._last_release_ms = now_ms
            return ("up", kind)
        return (None, None)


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
