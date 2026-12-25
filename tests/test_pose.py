"""Shape classifier sanity. We synthesize landmark lists by index."""
from types import SimpleNamespace

from src.gestures import pose
from src.gestures.pose import (
    INDEX_MCP, INDEX_PIP, INDEX_TIP, MIDDLE_PIP, MIDDLE_TIP,
    PINKY_PIP, PINKY_TIP, RING_PIP, RING_TIP, THUMB_IP, THUMB_MCP, THUMB_TIP, WRIST,
)


def _lm(coords: dict[int, tuple[float, float]]) -> list:
    out = [SimpleNamespace(x=0.0, y=0.0, z=0.0) for _ in range(21)]
    for i, (x, y) in coords.items():
        out[i] = SimpleNamespace(x=x, y=y, z=0.0)
    return out


def test_open_palm_detected():
    lms = _lm({
        WRIST: (0.5, 0.9), INDEX_MCP: (0.5, 0.7),
        INDEX_TIP: (0.5, 0.1), INDEX_PIP: (0.5, 0.3),
        MIDDLE_TIP: (0.55, 0.1), MIDDLE_PIP: (0.55, 0.3),
        RING_TIP: (0.6, 0.1), RING_PIP: (0.6, 0.3),
        PINKY_TIP: (0.65, 0.1), PINKY_PIP: (0.65, 0.3),
        THUMB_MCP: (0.3, 0.8), THUMB_IP: (0.25, 0.7), THUMB_TIP: (0.2, 0.6),
    })
    assert pose.is_open_palm(lms)
    assert not pose.is_fist(lms)


def test_fist_detected():
    lms = _lm({
        INDEX_TIP: (0.5, 0.5), INDEX_PIP: (0.5, 0.3),
        MIDDLE_TIP: (0.55, 0.5), MIDDLE_PIP: (0.55, 0.3),
        RING_TIP: (0.6, 0.5), RING_PIP: (0.6, 0.3),
        PINKY_TIP: (0.65, 0.5), PINKY_PIP: (0.65, 0.3),
    })
    assert pose.is_fist(lms)
    assert not pose.is_open_palm(lms)
