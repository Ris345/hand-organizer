from src.gestures.pinch import PinchLatch


def test_hysteresis():
    p = PinchLatch(down_ratio=0.35, up_ratio=0.50, debounce_ms=100)
    assert p.update(0.60, 0) is None
    assert p.update(0.40, 10) is None  # between thresholds, no event
    assert p.update(0.30, 20) == "down"
    assert p.update(0.40, 30) is None  # still below up ratio
    assert p.update(0.55, 40) == "up"


def test_debounce():
    p = PinchLatch(down_ratio=0.35, up_ratio=0.50, debounce_ms=100)
    assert p.update(0.30, 0) == "down"
    assert p.update(0.60, 50) == "up"
    # Immediate re-pinch within debounce window → no event.
    assert p.update(0.30, 60) is None
    # After debounce window.
    assert p.update(0.30, 200) == "down"
