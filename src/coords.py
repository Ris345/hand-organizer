"""Pure coordinate mapping helpers. No Qt / CV imports."""
from __future__ import annotations

from .config import CFG


def flip_x(x: float) -> float:
    """Mirror for selfie camera."""
    return 1.0 - x


def dead_zone_map(nx: float, ny: float, screen_w: int, screen_h: int) -> tuple[float, float]:
    m = CFG.dead_zone_margin
    span = 1.0 - 2.0 * m
    cx = (nx - m) / span
    cy = (ny - m) / span
    cx = min(1.0, max(0.0, cx))
    cy = min(1.0, max(0.0, cy))
    return cx * screen_w, cy * screen_h
