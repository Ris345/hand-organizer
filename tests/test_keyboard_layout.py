from src.keyboard.layout import (
    build_layout, hit_test, resolve_press, key_label,
)


def test_layout_covers_full_alpha_set():
    layout = build_layout()
    chars = {k.base for k in layout if k.special == ""}
    # Every QWERTY letter + comma + period must be present.
    for c in "abcdefghijklmnopqrstuvwxyz":
        assert c in chars, f"missing {c!r}"
    assert "," in chars and "." in chars


def test_left_hand_cannot_press_right_half():
    layout = build_layout()
    # A right-hand key: "y" lives in the first right row.
    y_key = next(k for k in layout if k.base == "y" and k.hand == "R")
    cx = y_key.x + y_key.w / 2
    cy = y_key.y + y_key.h / 2
    # Right hand hits it.
    assert hit_test(layout, cx, cy, "Right") is y_key
    # Left hand drifting into the right half: no hit.
    assert hit_test(layout, cx, cy, "Left") is None


def test_either_hand_can_press_space_and_shift():
    layout = build_layout()
    space = next(k for k in layout if k.special == "space")
    shift = next(k for k in layout if k.special == "shift")
    for key in (space, shift):
        cx = key.x + key.w / 2
        cy = key.y + key.h / 2
        assert hit_test(layout, cx, cy, "Left") is key
        assert hit_test(layout, cx, cy, "Right") is key


def test_hit_outside_returns_none():
    layout = build_layout()
    assert hit_test(layout, -0.1, 0.5, "Left") is None
    assert hit_test(layout, 0.5, 1.5, "Right") is None


def test_resolve_press_respects_shift_and_layer():
    layout = build_layout()
    a_key = next(k for k in layout if k.base == "a")
    assert resolve_press(a_key, "alpha", shift_active=False) == ("char", "a")
    assert resolve_press(a_key, "alpha", shift_active=True) == ("char", "A")
    # In symbols layer the same cell yields a symbol; exact char depends on
    # the row map — just check the kind + non-empty value.
    kind, val = resolve_press(a_key, "symbols", shift_active=False)
    assert kind == "char" and len(val) == 1


def test_resolve_press_special_keys():
    layout = build_layout()
    bs = next(k for k in layout if k.special == "backspace")
    sh = next(k for k in layout if k.special == "shift")
    lr = next(k for k in layout if k.special == "layer")
    rt = next(k for k in layout if k.special == "return")
    assert resolve_press(bs, "alpha", False) == ("special", "backspace")
    assert resolve_press(sh, "alpha", False) == ("special", "shift")
    assert resolve_press(lr, "alpha", False) == ("special", "layer")
    assert resolve_press(rt, "alpha", False) == ("special", "return")


def test_space_resolves_to_char_space():
    layout = build_layout()
    sp = next(k for k in layout if k.special == "space")
    assert resolve_press(sp, "alpha", False) == ("char", " ")


def test_key_label_switches_with_layer():
    layout = build_layout()
    lk = next(k for k in layout if k.special == "layer")
    assert key_label(lk, "alpha", False) == "123"
    assert key_label(lk, "symbols", False) == "ABC"


def test_keys_do_not_overlap_within_row():
    layout = build_layout()
    # Group character keys by row (same y, h) and check non-overlap.
    def rows():
        buckets: dict[tuple, list] = {}
        for k in layout:
            buckets.setdefault((round(k.y, 4), round(k.h, 4)), []).append(k)
        return buckets.values()
    for row in rows():
        row = sorted(row, key=lambda k: k.x)
        for a, b in zip(row, row[1:]):
            assert a.x + a.w <= b.x + 1e-6, f"overlap: {a.id} {b.id}"
