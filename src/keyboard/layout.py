"""Split-QWERTY keyboard layout + hit testing.

The keyboard occupies a rectangle (the "bar") at the bottom of the primary
screen. All keys are laid out in bar-normalized coordinates (0..1 along both
axes) so rendering and hit testing stay in sync no matter the actual pixel
size.

Each key is bound to a hand ("L", "R", or "both"). A fingertip from the
Left hand can only press keys with hand in {"L", "both"} (and symmetrically
for the Right hand). This keeps a hand that drifts across the midline from
accidentally pressing the other half.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional


Hand = Literal["L", "R", "both"]
SpecialKind = Literal["", "shift", "layer", "backspace", "return", "space"]


@dataclass(frozen=True)
class Key:
    id: str
    hand: Hand
    x: float
    y: float
    w: float
    h: float
    # Character payloads per (layer, shift) combination. Empty string for
    # special keys; the special field carries the semantic action.
    base: str = ""          # alpha layer, no shift
    shifted: str = ""       # alpha layer, shifted
    sym: str = ""           # symbols layer
    sym_shifted: str = ""   # symbols layer, shifted
    special: SpecialKind = ""


# Alpha-layer character rows for each half (unshifted / shifted).
_ALPHA_L = [
    [("q", "Q"), ("w", "W"), ("e", "E"), ("r", "R"), ("t", "T")],
    [("a", "A"), ("s", "S"), ("d", "D"), ("f", "F"), ("g", "G")],
    [("z", "Z"), ("x", "X"), ("c", "C"), ("v", "V")],
]
_ALPHA_R = [
    [("y", "Y"), ("u", "U"), ("i", "I"), ("o", "O"), ("p", "P")],
    [("h", "H"), ("j", "J"), ("k", "K"), ("l", "L")],
    [("b", "B"), ("n", "N"), ("m", "M"), (",", "<"), (".", ">")],
]

# Symbols-layer rows. Same shape as alpha so the same key cells reuse.
_SYM_L = [
    [("1", "!"), ("2", "@"), ("3", "#"), ("4", "$"), ("5", "%")],
    [("-", "_"), ("=", "+"), ("[", "{"), ("]", "}"), ("\\", "|")],
    [("`", "~"), ("/", "?"), (";", ":"), ("'", "\"")],
]
_SYM_R = [
    [("6", "^"), ("7", "&"), ("8", "*"), ("9", "("), ("0", ")")],
    [("<", "<"), (">", ">"), ("{", "{"), ("}", "}")],
    [("!", "!"), ("?", "?"), ("@", "@"), (",", "<"), (".", ">")],
]


def _lay_row(keys: list[tuple[str, str, str, str]], hand: Hand, row_y: float,
             row_h: float, x_from: float, x_to: float, row_idx: int) -> list[Key]:
    """Lay a row of character keys evenly across [x_from, x_to]."""
    n = len(keys)
    if n == 0:
        return []
    span = x_to - x_from
    w = span / n
    out: list[Key] = []
    for i, (base, shifted, sym, sym_shifted) in enumerate(keys):
        kid = f"{hand.lower()}{row_idx}_{i}_{base}"
        out.append(Key(
            id=kid, hand=hand,
            x=x_from + i * w, y=row_y, w=w, h=row_h,
            base=base, shifted=shifted, sym=sym, sym_shifted=sym_shifted,
        ))
    return out


def build_layout() -> list[Key]:
    """Return the full set of keys in bar-normalized coordinates."""
    # Four rows; row 4 is the shared modifier/space row.
    row_h = 0.22
    row_ys = [0.02, 0.26, 0.50, 0.74]
    gutter = 0.02
    l_from, l_to = 0.0, 0.5 - gutter / 2
    r_from, r_to = 0.5 + gutter / 2, 1.0

    keys: list[Key] = []
    for r in range(3):
        left_row = [
            (_ALPHA_L[r][i][0], _ALPHA_L[r][i][1],
             _SYM_L[r][i][0] if i < len(_SYM_L[r]) else "",
             _SYM_L[r][i][1] if i < len(_SYM_L[r]) else "")
            for i in range(len(_ALPHA_L[r]))
        ]
        right_row = [
            (_ALPHA_R[r][i][0], _ALPHA_R[r][i][1],
             _SYM_R[r][i][0] if i < len(_SYM_R[r]) else "",
             _SYM_R[r][i][1] if i < len(_SYM_R[r]) else "")
            for i in range(len(_ALPHA_R[r]))
        ]
        keys.extend(_lay_row(left_row, "L", row_ys[r], row_h, l_from, l_to, r))
        keys.extend(_lay_row(right_row, "R", row_ys[r], row_h, r_from, r_to, r))

    # Row 4 — shared modifiers + space, spanning the full width.
    y = row_ys[3]
    # Layout: [123] [shift]  [ ----- space ----- ]  [backspace] [return]
    specials_w = [0.12, 0.12, 0.40, 0.18, 0.18]
    specials = [
        Key(id="layer", hand="both", x=0.0, y=y, w=specials_w[0], h=row_h,
            special="layer"),
        Key(id="shift", hand="both", x=specials_w[0], y=y,
            w=specials_w[1], h=row_h, special="shift"),
        Key(id="space", hand="both",
            x=sum(specials_w[:2]), y=y, w=specials_w[2], h=row_h,
            base=" ", shifted=" ", sym=" ", sym_shifted=" ",
            special="space"),
        Key(id="backspace", hand="both",
            x=sum(specials_w[:3]), y=y, w=specials_w[3], h=row_h,
            special="backspace"),
        Key(id="return", hand="both",
            x=sum(specials_w[:4]), y=y, w=specials_w[4], h=row_h,
            special="return"),
    ]
    keys.extend(specials)
    return keys


def hit_test(layout: list[Key], nx: float, ny: float,
             hand: str) -> Optional[Key]:
    """Return the key at bar-normalized (nx, ny) for the given hand.

    `hand` is "Left" or "Right" (MediaPipe's handedness label). Keys bound
    to the opposite half are ignored; shared keys match either hand.
    """
    if not (0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0):
        return None
    want: Hand = "L" if hand == "Left" else "R"
    for k in layout:
        if k.x <= nx < k.x + k.w and k.y <= ny < k.y + k.h:
            if k.hand == "both" or k.hand == want:
                return k
    return None


def key_label(key: Key, layer: str, shift_active: bool) -> str:
    """Display label for a key given current layer + shift state.

    `layer` is "alpha" or "symbols". `shift_active` means either one-shot
    shift or caps lock is engaged.
    """
    if key.special == "shift":
        return "⇧"
    if key.special == "layer":
        return "ABC" if layer == "symbols" else "123"
    if key.special == "backspace":
        return "⌫"
    if key.special == "return":
        return "⏎"
    if key.special == "space":
        return " "
    if layer == "symbols":
        return key.sym_shifted if shift_active else key.sym
    return key.shifted if shift_active else key.base


def resolve_press(key: Key, layer: str, shift_active: bool) -> tuple[str, str]:
    """Return (kind, value) for the press action.

    kind: "char" | "special"
    value: for char → the unicode string to type
           for special → the special action name ("shift"/"layer"/"backspace"/"return")
    """
    if key.special in ("shift", "layer", "backspace", "return"):
        return ("special", key.special)
    # space is a char press of U+0020.
    label = key_label(key, layer, shift_active)
    return ("char", label)
