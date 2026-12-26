"""Behavioral tests for SwipeTracker.

Values here are lifted from real-world session logs so regressions show
up as actual swipe failures the user would see.
"""
from src.gestures.swipe import SwipeTracker


def run(tracker: SwipeTracker, cx_values, dt_ms=33):
    fires = []
    t = 0
    for i, cx in enumerate(cx_values):
        d = tracker.update(now_ms=t, active=True, cx=cx)
        if d is not None:
            fires.append((i, d))
        t += dt_ms
    return fires


def test_slow_steady_right_sweep_fires():
    tr = SwipeTracker(allowed_directions="right")
    cx = [0.3 + i * 0.015 for i in range(20)]  # 0.3 → 0.585
    fires = run(tr, cx)
    rights = [f for f in fires if f[1] == "right"]
    assert len(rights) >= 1, rights


def test_wiggle_does_not_fire():
    tr = SwipeTracker(allowed_directions="right")
    cx = [0.5 + (0.003 if i % 2 else -0.003) for i in range(40)]
    assert run(tr, cx) == []


def test_oscillation_fires_once_per_stroke():
    """Each rightward half-stroke = exactly one fire. Trackpad-style."""
    tr = SwipeTracker(allowed_directions="right")
    cx = (
        [0.3 + i * 0.03 for i in range(6)]
        + [0.45 - i * 0.03 for i in range(6)]
        + [0.30 + i * 0.03 for i in range(6)]
        + [0.45 - i * 0.03 for i in range(6)]
        + [0.30 + i * 0.03 for i in range(6)]
    )
    fires = run(tr, cx, dt_ms=50)
    rights = [f for f in fires if f[1] == "right"]
    assert len(rights) == 3, f"expected exactly 3 right fires on 3 strokes, got {rights}"


def test_two_sweeps_fire_twice():
    tr = SwipeTracker(allowed_directions="right")
    seq = (
        [0.3 + i * 0.015 for i in range(20)]
        + [0.6] * 5
        + [0.6 - i * 0.02 for i in range(10)]
        + [0.4 + i * 0.015 for i in range(20)]
    )
    fires = run(tr, seq, dt_ms=50)
    rights = [f for f in fires if f[1] == "right"]
    assert len(rights) >= 2, rights


def test_left_filtered_when_right_only():
    tr = SwipeTracker(allowed_directions="right")
    cx = [0.8 - i * 0.015 for i in range(20)]
    assert run(tr, cx) == []


def test_glitch_jump_is_dropped():
    tr = SwipeTracker(allowed_directions="both", threshold=0.12)
    # Single-frame huge jump.
    cx = [0.5, 0.51, 0.52, 0.95, 0.53, 0.54, 0.55]
    fires = run(tr, cx)
    assert fires == [], fires


def test_continuous_sweep_fires_once_per_stroke():
    """A long monotonic rightward sweep fires exactly once — the
    stroke-based detector doesn't multi-fire within a single stroke."""
    tr = SwipeTracker(allowed_directions="right")
    cx = [0.1 + i * 0.03 for i in range(30)]  # 0.1 → 1.0, no reversal
    fires = run(tr, cx, dt_ms=33)
    rights = [f for f in fires if f[1] == "right"]
    assert len(rights) == 1, f"expected exactly 1 fire on one stroke, got {rights}"


def test_replay_oscillating_hand_fires_multiple_times():
    """Replay of the oscillation pattern — 3 distinct right strokes
    with left returns between them. Exactly 3 right fires expected."""
    tr = SwipeTracker(allowed_directions="right")
    cx = [
        0.70, 0.74, 0.77, 0.80, 0.83,
        0.80, 0.75, 0.68, 0.60, 0.55,
        0.60, 0.65, 0.72, 0.78, 0.83,
        0.78, 0.70, 0.62, 0.56,
        0.60, 0.68, 0.75, 0.81, 0.85,
    ]
    fires = run(tr, cx, dt_ms=50)
    rights = [f for f in fires if f[1] == "right"]
    assert len(rights) == 3, f"expected exactly 3 right fires, got {rights}"


def test_left_sweep_fires_in_both_mode():
    tr = SwipeTracker(allowed_directions="both")
    cx = [0.8 - i * 0.015 for i in range(20)]  # 0.8 → 0.515, pure left
    fires = run(tr, cx, dt_ms=33)
    lefts = [f for f in fires if f[1] == "left"]
    assert len(lefts) >= 1, f"expected a left fire, got {fires}"


def test_oscillation_fires_both_directions():
    tr = SwipeTracker(allowed_directions="both")
    cx = (
        [0.3 + i * 0.03 for i in range(6)]
        + [0.45 - i * 0.03 for i in range(6)]
        + [0.30 + i * 0.03 for i in range(6)]
    )
    fires = run(tr, cx, dt_ms=50)
    kinds = {f[1] for f in fires}
    assert "right" in kinds and "left" in kinds, f"got {fires}"


def test_short_gap_keeps_stroke_state():
    """A short active=False gap preserves the in-progress stroke — the
    user's fingers briefly spread, we must not forget we were tracking
    a rightward motion."""
    tr = SwipeTracker(allowed_directions="right", grace_ms=1000)
    # Start a right stroke.
    for i in range(5):
        tr.update(now_ms=i * 33, active=True, cx=0.5 + i * 0.01)
    stroke_dir_before = tr._stroke_dir
    stroke_start_before = tr._stroke_start
    # 150ms posture gap.
    tr.update(now_ms=5 * 33 + 150, active=False, cx=None)
    # Resume. Stroke state must be preserved.
    tr.update(now_ms=5 * 33 + 150 + 33, active=True, cx=0.56)
    assert tr._stroke_dir == stroke_dir_before
    assert tr._stroke_start == stroke_start_before


def test_posture_lost_resets():
    tr = SwipeTracker(allowed_directions="both", threshold=0.12)
    for i in range(5):
        tr.update(now_ms=i * 33, active=True, cx=0.5 + i * 0.015)
    # Long posture loss.
    for i in range(10):
        tr.update(now_ms=1000 + i * 33, active=False, cx=None)
    # Resume at the same final cx — no fire from carried state.
    fires = []
    t = 2000
    for cx in [0.575, 0.577, 0.579, 0.581]:
        d = tr.update(now_ms=t, active=True, cx=cx)
        if d is not None:
            fires.append(d)
        t += 33
    assert fires == [], fires
