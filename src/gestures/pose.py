"""Shape classifiers: open palm, fist. Pure functions over 21 landmarks."""
from __future__ import annotations

import math
from typing import Sequence

# MediaPipe landmark indices
WRIST = 0
THUMB_TIP, THUMB_IP, THUMB_MCP = 4, 3, 2
INDEX_TIP, INDEX_PIP, INDEX_MCP = 8, 6, 5
MIDDLE_TIP, MIDDLE_PIP = 12, 10
RING_TIP, RING_PIP = 16, 14
PINKY_TIP, PINKY_PIP = 20, 18


class _P:
    __slots__ = ("x", "y", "z")

    def __init__(self, x: float, y: float, z: float = 0.0) -> None:
        self.x, self.y, self.z = x, y, z


def _lm(landmarks: Sequence, i: int) -> _P:
    p = landmarks[i]
    return _P(p.x, p.y, getattr(p, "z", 0.0))


def _finger_extended(tip: _P, pip: _P) -> bool:
    # In image coords, y grows downward. A finger pointing up has tip.y < pip.y.
    return tip.y < pip.y


def _thumb_extended(landmarks: Sequence) -> bool:
    # Angle at THUMB_IP: straight thumb => near 180°.
    a, b, c = _lm(landmarks, THUMB_MCP), _lm(landmarks, THUMB_IP), _lm(landmarks, THUMB_TIP)
    v1 = (a.x - b.x, a.y - b.y)
    v2 = (c.x - b.x, c.y - b.y)
    n1 = math.hypot(*v1) or 1e-6
    n2 = math.hypot(*v2) or 1e-6
    cos_t = (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)
    # Straight thumb → vectors anti-parallel at the hinge → cos near -1.
    # Any value below -0.3 means the joint is at least ~107° open.
    return cos_t < -0.3


def is_open_palm(landmarks: Sequence) -> bool:
    # The thumb-extended test is noisy at some hand angles (side view) and
    # a single-frame miss resets the activation timer. Require the four
    # non-thumb fingers; treat the thumb as a soft signal that only matters
    # if we can't count the others.
    non_thumb = [
        _finger_extended(_lm(landmarks, INDEX_TIP), _lm(landmarks, INDEX_PIP)),
        _finger_extended(_lm(landmarks, MIDDLE_TIP), _lm(landmarks, MIDDLE_PIP)),
        _finger_extended(_lm(landmarks, RING_TIP), _lm(landmarks, RING_PIP)),
        _finger_extended(_lm(landmarks, PINKY_TIP), _lm(landmarks, PINKY_PIP)),
    ]
    return all(non_thumb)


def is_open_palm_lenient(landmarks: Sequence) -> bool:
    """Looser palm test — 3 of 4 non-thumb fingers extended. Used by the
    mode switch, where a single-finger misclassification shouldn't reset
    the 400 ms hold timer.
    """
    non_thumb = [
        _finger_extended(_lm(landmarks, INDEX_TIP), _lm(landmarks, INDEX_PIP)),
        _finger_extended(_lm(landmarks, MIDDLE_TIP), _lm(landmarks, MIDDLE_PIP)),
        _finger_extended(_lm(landmarks, RING_TIP), _lm(landmarks, RING_PIP)),
        _finger_extended(_lm(landmarks, PINKY_TIP), _lm(landmarks, PINKY_PIP)),
    ]
    return sum(non_thumb) >= 3


def swipe_fingers_together(landmarks: Sequence) -> bool:
    """Index, middle, ring, pinky all extended AND tips bunched together."""
    return swipe_fingers_metrics(landmarks)["ok"]


def swipe_fingers_metrics(landmarks: Sequence) -> dict:
    """Diagnostic variant. Returns the raw tip-distance ratios + which
    sub-check failed so we can see why a gesture isn't detecting as
    a swipe posture.
    """
    index_ext = _finger_extended(_lm(landmarks, INDEX_TIP), _lm(landmarks, INDEX_PIP))
    mid_ext = _finger_extended(_lm(landmarks, MIDDLE_TIP), _lm(landmarks, MIDDLE_PIP))
    ring_ext = _finger_extended(_lm(landmarks, RING_TIP), _lm(landmarks, RING_PIP))
    pinky_ext = _finger_extended(_lm(landmarks, PINKY_TIP), _lm(landmarks, PINKY_PIP))
    extended = {"index": index_ext, "middle": mid_ext,
                "ring": ring_ext, "pinky": pinky_ext}
    if not (index_ext and mid_ext and ring_ext and pinky_ext):
        return {"ok": False, "reason": "finger_not_extended",
                "extended": extended,
                "d_im": None, "d_mr": None, "d_rp": None}
    a, b = _lm(landmarks, WRIST), _lm(landmarks, INDEX_MCP)
    hand_size = math.hypot(a.x - b.x, a.y - b.y) or 1e-6
    i = _lm(landmarks, INDEX_TIP)
    m = _lm(landmarks, MIDDLE_TIP)
    r = _lm(landmarks, RING_TIP)
    pk = _lm(landmarks, PINKY_TIP)
    d_im = math.hypot(i.x - m.x, i.y - m.y) / hand_size
    d_mr = math.hypot(m.x - r.x, m.y - r.y) / hand_size
    d_rp = math.hypot(r.x - pk.x, r.y - pk.y) / hand_size
    # d_rp tolerance is wider than d_im/d_mr because the pinky splays
    # naturally even on a "fingers together" swipe posture.
    ok = d_im < 0.22 and d_mr < 0.22 and d_rp < 0.32
    return {"ok": ok,
            "reason": None if ok else "tips_not_bunched",
            "extended": extended,
            "d_im": d_im, "d_mr": d_mr, "d_rp": d_rp}


def swipe_fingers_centroid(landmarks: Sequence) -> tuple[float, float]:
    i = _lm(landmarks, INDEX_TIP)
    m = _lm(landmarks, MIDDLE_TIP)
    r = _lm(landmarks, RING_TIP)
    pk = _lm(landmarks, PINKY_TIP)
    return (i.x + m.x + r.x + pk.x) / 4.0, (i.y + m.y + r.y + pk.y) / 4.0


def is_fist(landmarks: Sequence) -> bool:
    checks = [
        not _finger_extended(_lm(landmarks, INDEX_TIP), _lm(landmarks, INDEX_PIP)),
        not _finger_extended(_lm(landmarks, MIDDLE_TIP), _lm(landmarks, MIDDLE_PIP)),
        not _finger_extended(_lm(landmarks, RING_TIP), _lm(landmarks, RING_PIP)),
        not _finger_extended(_lm(landmarks, PINKY_TIP), _lm(landmarks, PINKY_PIP)),
    ]
    return all(checks)
