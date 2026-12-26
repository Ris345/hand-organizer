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

    # Required displacement from stroke start to fire. 0.07 is tuned
    # against real-user traces to be above hand-jitter but below a
    # deliberate flick.
    threshold: float = 0.07
    # cx is treated as unreliable when near the frame edges — MediaPipe
    # reports extreme values (even > 1.0) when the hand is leaving the
    # camera view, and those produce phantom large strokes. Frames with
    # cx outside this range are dropped like glitches.
    min_valid_cx: float = 0.05
    max_valid_cx: float = 0.95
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
    # Global post-fire cooldown applied regardless of direction. Blocks
    # a right fire's natural hand-recoil from immediately firing a
    # phantom left (and vice versa).
    global_cooldown_ms: int = 400
    # Exponential-moving-average smoothing weight on the input cx.
    # 0.0 = no smoothing. Higher = more smoothing. 0.3 damps single-
    # frame MediaPipe jitter without eating enough of a natural hand
    # recoil to break reversal detection on back-to-back sweeps.
    smoothing_alpha: float = 0.3

    _stroke_start: Optional[float] = None
    _stroke_peak: Optional[float] = None
    _stroke_dir: Optional[str] = None
    _stroke_fired: bool = False
    _last_cx: Optional[float] = None
    _smoothed_cx: Optional[float] = None
    _last_active_ms: float = -1e9
    _last_fire_ms: float = -1e9
    _was_inactive: bool = False  # true if previous update had active=False
    # Set True for exactly the one frame on which the stroke direction
    # reversed (right↔left). Controller reads this for diagnostic logs.
    _reversal_this_frame: bool = False

    def _reset(self, cx: Optional[float] = None) -> None:
        self._stroke_start = cx
        self._stroke_peak = cx
        self._stroke_dir = None
        self._stroke_fired = False
        self._last_cx = cx
        self._smoothed_cx = cx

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
            # Off-frame cx — MediaPipe's edge values are noisy and
            # produce phantom strokes when the hand leaves the camera.
            if cx < self.min_valid_cx or cx > self.max_valid_cx:
                # Don't update _last_cx or stroke state; treat as if the
                # hand briefly left posture at the edge.
                return None
            # Glitch frame — drop it.
            if (self._last_cx is not None
                    and abs(cx - self._last_cx) > self.max_frame_jump):
                self._last_cx = cx
                return None
            self._last_cx = cx

            # EMA-smooth the raw cx. All downstream stroke math uses the
            # smoothed value (`sx`) so single-frame jitter from MediaPipe
            # doesn't drive spurious strokes.
            prev_sx = self._smoothed_cx
            if prev_sx is None:
                self._smoothed_cx = cx
            else:
                a = self.smoothing_alpha
                self._smoothed_cx = a * prev_sx + (1.0 - a) * cx
            sx = self._smoothed_cx
            delta = (sx - prev_sx) if prev_sx is not None else 0.0

            # Clear the per-frame reversal flag — set below when a flip
            # actually happens in the stroke-tracking logic.
            self._reversal_this_frame = False

            # Determine or update the current stroke.
            if self._stroke_dir is None:
                if delta > self.direction_threshold:
                    self._stroke_dir = "right"
                    self._stroke_start = prev_sx if prev_sx is not None else sx
                    self._stroke_peak = sx
                    self._stroke_fired = False
                elif delta < -self.direction_threshold:
                    self._stroke_dir = "left"
                    self._stroke_start = prev_sx if prev_sx is not None else sx
                    self._stroke_peak = sx
                    self._stroke_fired = False
            else:
                if self._stroke_dir == "right":
                    if self._stroke_peak is None or sx > self._stroke_peak:
                        self._stroke_peak = sx
                    if (self._stroke_peak is not None
                            and sx < self._stroke_peak - self.reversal_distance):
                        self._stroke_dir = "left"
                        self._stroke_start = self._stroke_peak
                        self._stroke_peak = sx
                        self._stroke_fired = False
                        self._reversal_this_frame = True
                else:  # left stroke
                    if self._stroke_peak is None or sx < self._stroke_peak:
                        self._stroke_peak = sx
                    if (self._stroke_peak is not None
                            and sx > self._stroke_peak + self.reversal_distance):
                        self._stroke_dir = "right"
                        self._stroke_start = self._stroke_peak
                        self._stroke_peak = sx
                        self._stroke_fired = False
                        self._reversal_this_frame = True

            # Fire once per stroke when peak has crossed the threshold.
            if (self._stroke_fired
                    or self._stroke_dir is None
                    or self._stroke_start is None
                    or self._stroke_peak is None):
                return None
            # Global cooldown — blocks a phantom opposite-direction fire
            # that would otherwise come from the hand's natural recoil
            # immediately after a successful fire.
            if now_ms - self._last_fire_ms < self.global_cooldown_ms:
                return None
            if self._stroke_dir == "right":
                travel = self._stroke_peak - self._stroke_start
                if (travel >= self.threshold
                        and self.allowed_directions in ("right", "both")):
                    self._stroke_fired = True
                    self._last_fire_ms = now_ms
                    print(f"[swipe-debug] FIRE right: travel={travel:.3f} "
                          f"start={self._stroke_start:.3f} peak={self._stroke_peak:.3f}",
                          flush=True)
                    return "right"
            else:
                travel = self._stroke_start - self._stroke_peak
                if (travel >= self.threshold
                        and self.allowed_directions in ("left", "both")):
                    self._stroke_fired = True
                    self._last_fire_ms = now_ms
                    print(f"[swipe-debug] FIRE left: travel={travel:.3f} "
                          f"start={self._stroke_start:.3f} peak={self._stroke_peak:.3f}",
                          flush=True)
                    return "left"
            return None
        # Posture lost branch.
        self._was_inactive = True
        if now_ms - self._last_active_ms > self.grace_ms:
            self._reset(None)
        return None
