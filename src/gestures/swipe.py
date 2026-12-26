"""Four-finger swipe tracker. Pure logic — no CV or OS calls."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class SwipeTracker:
    """Trackpad-style stroke detector.

    A **stroke** is a span of hand motion in one direction. A new stroke
    begins when the direction reverses by at least `reversal_distance`.
    Each stroke fires at most once — the frame its peak-from-start
    distance crosses `threshold`.

    Trackpad semantics: 1 physical sweep = 1 Space switch, with no
    cooldown gating subsequent sweeps. A quick back-and-forth will fire
    on each half-stroke that exceeds the threshold.
    """

    # Required displacement from stroke start to fire.
    threshold: float = 0.05
    # How much the hand must retreat from a stroke's peak to start a
    # new stroke. Smaller = new strokes detected sooner; larger = more
    # hysteresis against jitter.
    reversal_distance: float = 0.04
    # Posture-lost window after which anchors fully reset.
    grace_ms: int = 1000
    # Single-frame cx jumps bigger than this are detector glitches.
    max_frame_jump: float = 0.30
    # Ignore per-frame deltas smaller than this when choosing a direction.
    direction_threshold: float = 0.005
    # "right", "left", or "both".
    allowed_directions: str = "right"

    _stroke_start: Optional[float] = None
    _stroke_peak: Optional[float] = None
    _stroke_dir: Optional[str] = None
    _stroke_fired: bool = False
    _last_cx: Optional[float] = None
    _last_active_ms: float = -1e9
    _was_inactive: bool = False  # true if previous update had active=False

    def _reset(self, cx: Optional[float] = None) -> None:
        self._stroke_start = cx
        self._stroke_peak = cx
        self._stroke_dir = None
        self._stroke_fired = False
        self._last_cx = cx

    def update(self, now_ms: float, active: bool, cx: Optional[float]
               ) -> Optional[str]:
        if active and cx is not None:
            gap = now_ms - self._last_active_ms
            if gap > self.grace_ms:
                self._reset(cx)
            elif self._was_inactive:
                # Resuming after a posture-loss gap — don't synthesize a
                # huge delta across the dropout. Keep stroke state so
                # the in-progress sweep survives the brief loss.
                self._last_cx = cx
            self._was_inactive = False
            self._last_active_ms = now_ms
            # Glitch frame — drop it.
            if (self._last_cx is not None
                    and abs(cx - self._last_cx) > self.max_frame_jump):
                self._last_cx = cx
                return None
            prev = self._last_cx
            self._last_cx = cx
            delta = (cx - prev) if prev is not None else 0.0

            # Determine or update the current stroke.
            if self._stroke_dir is None:
                if delta > self.direction_threshold:
                    self._stroke_dir = "right"
                    self._stroke_start = prev if prev is not None else cx
                    self._stroke_peak = cx
                    self._stroke_fired = False
                elif delta < -self.direction_threshold:
                    self._stroke_dir = "left"
                    self._stroke_start = prev if prev is not None else cx
                    self._stroke_peak = cx
                    self._stroke_fired = False
            else:
                if self._stroke_dir == "right":
                    # Still going right → update peak.
                    if self._stroke_peak is None or cx > self._stroke_peak:
                        self._stroke_peak = cx
                    # Reversed enough → new left stroke.
                    if (self._stroke_peak is not None
                            and cx < self._stroke_peak - self.reversal_distance):
                        self._stroke_dir = "left"
                        self._stroke_start = self._stroke_peak
                        self._stroke_peak = cx
                        self._stroke_fired = False
                else:  # left stroke
                    if self._stroke_peak is None or cx < self._stroke_peak:
                        self._stroke_peak = cx
                    if (self._stroke_peak is not None
                            and cx > self._stroke_peak + self.reversal_distance):
                        self._stroke_dir = "right"
                        self._stroke_start = self._stroke_peak
                        self._stroke_peak = cx
                        self._stroke_fired = False

            # Fire once per stroke when peak has crossed the threshold.
            if (self._stroke_fired
                    or self._stroke_dir is None
                    or self._stroke_start is None
                    or self._stroke_peak is None):
                return None
            if self._stroke_dir == "right":
                travel = self._stroke_peak - self._stroke_start
                if (travel >= self.threshold
                        and self.allowed_directions in ("right", "both")):
                    self._stroke_fired = True
                    print(f"[swipe-debug] FIRE right: travel={travel:.3f} "
                          f"start={self._stroke_start:.3f} peak={self._stroke_peak:.3f}",
                          flush=True)
                    return "right"
            else:
                travel = self._stroke_start - self._stroke_peak
                if (travel >= self.threshold
                        and self.allowed_directions in ("left", "both")):
                    self._stroke_fired = True
                    return "left"
            return None
        # Posture lost branch.
        self._was_inactive = True
        if now_ms - self._last_active_ms > self.grace_ms:
            self._reset(None)
        return None
