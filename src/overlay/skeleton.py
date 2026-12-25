"""Anatomically-shaped hand renderer.

Builds a proper hand silhouette from the 21 MediaPipe landmarks — tapered
fingers (wider at knuckles, narrower at tips), rounded palm, soft gradient
fill. Bones and joints are rendered as subtle highlights inside the shape.
No extra deps.
"""
from __future__ import annotations

import math
from typing import Sequence

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen,
    QPolygonF, QRadialGradient,
)

# Landmark indices.
WRIST = 0
THUMB_CMC, THUMB_MCP, THUMB_IP, THUMB_TIP = 1, 2, 3, 4
INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP = 5, 6, 7, 8
MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP = 9, 10, 11, 12
RING_MCP, RING_PIP, RING_DIP, RING_TIP = 13, 14, 15, 16
PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP = 17, 18, 19, 20

# Finger chains (base → tip). Tuples: (chain, base_width_factor, tip_width_factor)
FINGERS = [
    # Thumb is shorter + thicker proportionally.
    ((THUMB_CMC, THUMB_MCP, THUMB_IP, THUMB_TIP), 0.42, 0.26),
    ((INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP), 0.26, 0.17),
    ((MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP), 0.28, 0.17),
    ((RING_MCP, RING_PIP, RING_DIP, RING_TIP), 0.26, 0.16),
    ((PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP), 0.22, 0.13),
]

PALM_CHAIN = [WRIST, THUMB_CMC, THUMB_MCP, INDEX_MCP, MIDDLE_MCP, RING_MCP, PINKY_MCP, WRIST]

BONES = [
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20),
    (0, 17),
]

# Palette.
_SKIN_ACTIVE_HI = QColor(140, 230, 190)
_SKIN_ACTIVE_LO = QColor(40, 140, 110)
_SKIN_IDLE_HI = QColor(210, 220, 232)
_SKIN_IDLE_LO = QColor(90, 100, 118)
_OUTLINE = QColor(255, 255, 255, 110)
_PINCH = QColor(240, 90, 95)


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _hand_scale(lms: Sequence[tuple[float, float]]) -> float:
    """Reference length used to compute finger thicknesses."""
    return _dist(lms[WRIST], lms[MIDDLE_MCP]) or 1.0


def _tapered_finger_path(
    pts: list[tuple[float, float]], base_w: float, tip_w: float,
) -> QPainterPath:
    """Build a closed path along `pts` with width interpolated base→tip.

    For each pair of consecutive joints, we compute perpendicular normals,
    offset by half-width at each end, and build a smooth polygon by walking
    the right side forward and the left side backward. A half-disc cap at
    the tip hides the seam.
    """
    n = len(pts)
    widths = [base_w + (tip_w - base_w) * (i / (n - 1)) for i in range(n)]

    right: list[QPointF] = []
    left: list[QPointF] = []
    for i, (x, y) in enumerate(pts):
        if i < n - 1:
            nx = pts[i + 1][0] - x
            ny = pts[i + 1][1] - y
        else:
            nx = x - pts[i - 1][0]
            ny = y - pts[i - 1][1]
        L = math.hypot(nx, ny) or 1.0
        px, py = -ny / L, nx / L
        hw = widths[i] * 0.5
        right.append(QPointF(x + px * hw, y + py * hw))
        left.append(QPointF(x - px * hw, y - py * hw))

    path = QPainterPath()
    path.moveTo(right[0])
    for pt in right[1:]:
        path.lineTo(pt)
    # Round cap at the tip.
    tip = QPointF(pts[-1][0], pts[-1][1])
    tip_hw = widths[-1] * 0.5
    path.arcTo(tip.x() - tip_hw, tip.y() - tip_hw, 2 * tip_hw, 2 * tip_hw, 0, -180)
    for pt in reversed(left[:-1]):
        path.lineTo(pt)
    path.closeSubpath()
    return path


def _palm_path(lms: Sequence[tuple[float, float]], inflate: float) -> QPainterPath:
    """Convex-ish palm polygon, pushed outward from the palm centroid."""
    idx = PALM_CHAIN
    cx = sum(lms[i][0] for i in idx) / len(idx)
    cy = sum(lms[i][1] for i in idx) / len(idx)
    pts: list[QPointF] = []
    for i in idx:
        x, y = lms[i]
        dx, dy = x - cx, y - cy
        L = math.hypot(dx, dy) or 1.0
        pts.append(QPointF(x + dx / L * inflate, y + dy / L * inflate))

    path = QPainterPath()
    path.moveTo(pts[0])
    # Smooth with quadratics through each successive midpoint.
    for i in range(1, len(pts)):
        mid = QPointF((pts[i - 1].x() + pts[i].x()) / 2, (pts[i - 1].y() + pts[i].y()) / 2)
        path.quadTo(pts[i - 1], mid)
    path.lineTo(pts[0])
    path.closeSubpath()
    return path


def paint_skeleton(
    painter: QPainter,
    landmarks_px: Sequence[tuple[float, float]],
    active: bool,
    pinch_active: bool = False,
) -> None:
    p = painter
    p.setRenderHint(QPainter.Antialiasing, True)

    skin_hi = _SKIN_ACTIVE_HI if active else _SKIN_IDLE_HI
    skin_lo = _SKIN_ACTIVE_LO if active else _SKIN_IDLE_LO

    hs = _hand_scale(landmarks_px)
    palm_inflate = hs * 0.12

    # Compose the hand silhouette by unioning the palm and all five fingers.
    hand_path = _palm_path(landmarks_px, palm_inflate)
    for chain, bw, tw in FINGERS:
        pts = [landmarks_px[i] for i in chain]
        hand_path.addPath(_tapered_finger_path(pts, hs * bw, hs * tw))
    hand_path.setFillRule(Qt.WindingFill)

    # Soft drop-shadow (fake — two offset silhouettes at low alpha).
    for off, alpha in ((6, 24), (12, 14)):
        p.save()
        p.translate(0, off)
        p.setBrush(QBrush(QColor(0, 0, 0, alpha)))
        p.setPen(Qt.NoPen)
        p.drawPath(hand_path)
        p.restore()

    # Main fill: radial gradient centered on palm.
    cx = sum(landmarks_px[i][0] for i in PALM_CHAIN) / len(PALM_CHAIN)
    cy = sum(landmarks_px[i][1] for i in PALM_CHAIN) / len(PALM_CHAIN)
    grad = QRadialGradient(QPointF(cx, cy), hs * 1.8)
    grad.setColorAt(0.0, QColor(skin_hi.red(), skin_hi.green(), skin_hi.blue(), 230))
    grad.setColorAt(0.7, QColor(skin_lo.red(), skin_lo.green(), skin_lo.blue(), 180))
    grad.setColorAt(1.0, QColor(skin_lo.red(), skin_lo.green(), skin_lo.blue(), 110))
    p.setBrush(QBrush(grad))
    p.setPen(QPen(_OUTLINE, 1.2))
    p.drawPath(hand_path)

    # Inner shading pass — darker edges using a subtractive stroke along bones.
    for a, b in BONES:
        ax, ay = landmarks_px[a]
        bx, by = landmarks_px[b]
        bone_pen = QPen(QColor(255, 255, 255, 28), 2.0)
        bone_pen.setCapStyle(Qt.RoundCap)
        p.setPen(bone_pen)
        p.drawLine(QPointF(ax, ay), QPointF(bx, by))

    # Knuckle highlights — small soft circles on the MCP/PIP/DIP joints.
    joint_indices = (
        INDEX_MCP, INDEX_PIP, INDEX_DIP,
        MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP,
        RING_MCP, RING_PIP, RING_DIP,
        PINKY_MCP, PINKY_PIP, PINKY_DIP,
        THUMB_MCP, THUMB_IP,
    )
    for i in joint_indices:
        x, y = landmarks_px[i]
        radius = hs * 0.035
        hl = QRadialGradient(QPointF(x, y), radius * 2.2)
        hl.setColorAt(0.0, QColor(255, 255, 255, 70))
        hl.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(QBrush(hl))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(x, y), radius * 2.2, radius * 2.2)

    # Fingernails — tiny lighter ovals at each fingertip.
    for i in (THUMB_TIP, INDEX_TIP, MIDDLE_TIP, RING_TIP, PINKY_TIP):
        x, y = landmarks_px[i]
        if i == THUMB_TIP:
            px, py = landmarks_px[THUMB_IP]
        elif i == INDEX_TIP:
            px, py = landmarks_px[INDEX_DIP]
        elif i == MIDDLE_TIP:
            px, py = landmarks_px[MIDDLE_DIP]
        elif i == RING_TIP:
            px, py = landmarks_px[RING_DIP]
        else:
            px, py = landmarks_px[PINKY_DIP]
        # Direction from DIP to TIP.
        dx, dy = x - px, y - py
        L = math.hypot(dx, dy) or 1.0
        nx, ny = dx / L, dy / L
        # Nail center slightly inset from tip.
        inset = hs * 0.02
        ncx, ncy = x - nx * inset, y - ny * inset
        p.save()
        p.translate(ncx, ncy)
        p.rotate(math.degrees(math.atan2(dy, dx)) - 90)
        nail_w = hs * 0.035
        nail_h = hs * 0.025
        nail_grad = QLinearGradient(0, -nail_h / 2, 0, nail_h / 2)
        nail_grad.setColorAt(0.0, QColor(255, 255, 255, 180))
        nail_grad.setColorAt(1.0, QColor(255, 255, 255, 60))
        p.setBrush(QBrush(nail_grad))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(0, 0), nail_w / 2, nail_h / 2)
        p.restore()

    # Pinch indicator.
    tx, ty = landmarks_px[THUMB_TIP]
    ix, iy = landmarks_px[INDEX_TIP]
    if pinch_active:
        # Pulsing red glow between thumb and index tips.
        for w, alpha in ((14, 32), (8, 70), (4, 230)):
            pen = QPen(QColor(_PINCH.red(), _PINCH.green(), _PINCH.blue(), alpha), w)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawLine(QPointF(tx, ty), QPointF(ix, iy))
        # Flash both fingertips.
        for (x, y) in ((tx, ty), (ix, iy)):
            halo = QRadialGradient(QPointF(x, y), hs * 0.12)
            halo.setColorAt(0.0, QColor(_PINCH.red(), _PINCH.green(), _PINCH.blue(), 220))
            halo.setColorAt(1.0, QColor(_PINCH.red(), _PINCH.green(), _PINCH.blue(), 0))
            p.setBrush(QBrush(halo))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(x, y), hs * 0.12, hs * 0.12)
