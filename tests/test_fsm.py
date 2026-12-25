from src.gestures.fsm import FSM, Observation, State


def make_fsm():
    return FSM(
        open_palm_hold_ms=500,
        pinch_pending_window_ms=180,
        click_double_window_ms=350,
        drag_min_px=8.0,
        tracking_lost_ms=150,
    )


def test_activation_requires_held_open_palm():
    f = make_fsm()
    out = f.step(Observation(now_ms=0, hand_present=True, open_palm=True))
    assert f.state is State.IDLE
    assert out == []
    out = f.step(Observation(now_ms=499, hand_present=True, open_palm=True))
    assert f.state is State.IDLE
    out = f.step(Observation(now_ms=500, hand_present=True, open_palm=True))
    assert f.state is State.ACTIVE
    assert [i.kind for i in out] == ["activate"]


def test_single_click_promoted_after_double_window():
    f = make_fsm()
    f.step(Observation(now_ms=0, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=500, hand_present=True, open_palm=True))
    assert f.state is State.ACTIVE
    # Quick pinch down+up at (100,100), no movement.
    f.step(Observation(now_ms=600, hand_present=True, pinch_event="down", cursor_px=(100, 100)))
    assert f.state is State.PINCH_PENDING
    out = f.step(Observation(now_ms=700, hand_present=True, pinch_event="up", cursor_px=(100, 100)))
    # No click intent yet (pending double-click).
    assert "click" not in [i.kind for i in out]
    # Wait past the double-click window.
    out = f.step(Observation(now_ms=1100, hand_present=True, cursor_px=(100, 100)))
    assert any(i.kind == "click" for i in out)


def test_double_pinch_emits_double_click():
    f = make_fsm()
    f.step(Observation(now_ms=0, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=500, hand_present=True, open_palm=True))
    # first pinch
    f.step(Observation(now_ms=600, hand_present=True, pinch_event="down", cursor_px=(50, 50)))
    f.step(Observation(now_ms=700, hand_present=True, pinch_event="up", cursor_px=(50, 50)))
    # second pinch within 350ms
    f.step(Observation(now_ms=800, hand_present=True, pinch_event="down", cursor_px=(50, 50)))
    out = f.step(Observation(now_ms=900, hand_present=True, pinch_event="up", cursor_px=(50, 50)))
    kinds = [i.kind for i in out]
    assert "double_click" in kinds


def test_long_pinch_still_clicks():
    """pinchUp after the 180ms window with no movement must still click."""
    f = make_fsm()
    f.step(Observation(now_ms=0, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=500, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=600, hand_present=True, pinch_event="down", cursor_px=(100, 100)))
    # Hold pinch for 400ms (past the 180ms window), no movement.
    f.step(Observation(now_ms=800, hand_present=True, cursor_px=(100, 100)))
    out = f.step(Observation(now_ms=1000, hand_present=True, pinch_event="up", cursor_px=(100, 100)))
    # Click should be queued (and then emitted after the double-click window).
    out2 = f.step(Observation(now_ms=1400, hand_present=True, cursor_px=(100, 100)))
    kinds = [i.kind for i in out] + [i.kind for i in out2]
    assert "click" in kinds


def test_drag_starts_immediately_on_movement():
    """Drag should start as soon as motion exceeds threshold, not after the 180ms window."""
    f = make_fsm()
    f.step(Observation(now_ms=0, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=500, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=600, hand_present=True, pinch_event="down", cursor_px=(50, 50)))
    # Movement at 650ms — well inside the pinch-pending window, but > 8px.
    out = f.step(Observation(now_ms=650, hand_present=True, cursor_px=(100, 100)))
    assert f.state is State.DRAGGING
    assert any(i.kind == "drag_start" and i.pos == (50, 50) for i in out)


def test_drag_start_and_end():
    f = make_fsm()
    f.step(Observation(now_ms=0, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=500, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=600, hand_present=True, pinch_event="down", cursor_px=(50, 50)))
    # Still pinching past window and moved far enough.
    out = f.step(Observation(now_ms=800, hand_present=True, cursor_px=(100, 100)))
    assert f.state is State.DRAGGING
    assert any(i.kind == "drag_start" and i.pos == (50, 50) for i in out)
    out = f.step(Observation(now_ms=850, hand_present=True, cursor_px=(120, 120)))
    assert any(i.kind == "drag_move" and i.pos == (120, 120) for i in out)
    out = f.step(Observation(now_ms=900, hand_present=True, pinch_event="up", cursor_px=(130, 130)))
    assert f.state is State.ACTIVE
    assert any(i.kind == "drag_end" and i.pos == (130, 130) for i in out)


def test_drag_cancel_on_lost():
    f = make_fsm()
    f.step(Observation(now_ms=0, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=500, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=600, hand_present=True, pinch_event="down", cursor_px=(50, 50)))
    f.step(Observation(now_ms=800, hand_present=True, cursor_px=(100, 100)))
    assert f.state is State.DRAGGING
    # Hand lost; last_seen_ms = 800; now at 1000 > 150 window → lost.
    out = f.step(Observation(now_ms=1000, hand_present=False))
    kinds = [i.kind for i in out]
    assert "drag_cancel" in kinds
    cancel = next(i for i in out if i.kind == "drag_cancel")
    assert cancel.pos == (50, 50)  # back to origin


def test_fist_cancels_drag_to_origin():
    f = make_fsm()
    f.step(Observation(now_ms=0, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=500, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=600, hand_present=True, pinch_event="down", cursor_px=(50, 50)))
    f.step(Observation(now_ms=800, hand_present=True, cursor_px=(100, 100)))
    out = f.step(Observation(now_ms=850, hand_present=True, fist=True, cursor_px=(100, 100)))
    assert any(i.kind == "drag_cancel" and i.pos == (50, 50) for i in out)


def test_lost_during_pinch_pending_discards():
    f = make_fsm()
    f.step(Observation(now_ms=0, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=500, hand_present=True, open_palm=True))
    f.step(Observation(now_ms=600, hand_present=True, pinch_event="down", cursor_px=(50, 50)))
    # Immediately lose hand → pending pinch dropped silently.
    out = f.step(Observation(now_ms=800, hand_present=False))
    assert f.state is State.ACTIVE
    assert [i.kind for i in out] == []  # no click, no drag_start
