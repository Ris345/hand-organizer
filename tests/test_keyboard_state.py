from src.keyboard.state import ModifierState


def mk(window=350):
    return ModifierState(double_tap_window_ms=window)


def test_initial_state_is_off_alpha():
    s = mk()
    assert s.shift == "off" and s.layer == "alpha"
    assert s.shift_active is False


def test_single_tap_enables_one_shot():
    s = mk()
    s.tap_shift(now_ms=100)
    assert s.shift == "one_shot"
    assert s.shift_active is True


def test_double_tap_within_window_locks_caps():
    s = mk(window=300)
    s.tap_shift(now_ms=100)
    s.tap_shift(now_ms=300)
    assert s.shift == "caps_lock"


def test_double_tap_outside_window_toggles_off():
    s = mk(window=200)
    s.tap_shift(now_ms=100)
    # 400 ms later — outside window → just toggles the one_shot off.
    s.tap_shift(now_ms=400)
    assert s.shift == "off"


def test_tap_exits_caps_lock():
    s = mk()
    s.tap_shift(now_ms=100)
    s.tap_shift(now_ms=200)
    assert s.shift == "caps_lock"
    s.tap_shift(now_ms=1000)
    assert s.shift == "off"


def test_one_shot_consumed_after_char():
    s = mk()
    s.tap_shift(now_ms=100)
    assert s.shift_active
    s.consume_shift_after_char()
    assert s.shift == "off"


def test_caps_persists_across_chars():
    s = mk()
    s.tap_shift(now_ms=100)
    s.tap_shift(now_ms=200)
    assert s.shift == "caps_lock"
    for _ in range(5):
        s.consume_shift_after_char()
    assert s.shift == "caps_lock"
    assert s.shift_active is True


def test_layer_toggle_round_trip():
    s = mk()
    assert s.layer == "alpha"
    s.toggle_layer()
    assert s.layer == "symbols"
    s.toggle_layer()
    assert s.layer == "alpha"
