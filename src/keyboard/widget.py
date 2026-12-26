"""Click-through full-screen overlay that renders the virtual keyboard
across the bottom of the primary screen.

The widget is passive — the controller feeds it:
    * the layout (list[Key]) — static for the session
    * per-hand fingertip positions in bar-normalized coords (0..1)
    * currently-hovered key per hand (optional, for highlight)
    * the shift/layer state so labels render correctly
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

from .layout import Key, key_label


COL_BAR_BG = QColor(18, 20, 26, 210)
COL_BAR_BORDER = QColor(255, 255, 255, 36)
COL_KEY_BG = QColor(40, 44, 54, 220)
COL_KEY_BORDER = QColor(255, 255, 255, 30)
COL_KEY_HOVER = QColor(88, 220, 160, 90)
COL_KEY_SHIFTED = QColor(240, 200, 100, 80)
COL_KEY_CAPS = QColor(240, 200, 100, 150)
COL_KEY_LAYER_ACTIVE = QColor(120, 180, 255, 120)
COL_TEXT = QColor(235, 238, 245)
COL_TEXT_MUTED = QColor(160, 168, 180)
COL_FINGER_L = QColor(240, 100, 110, 220)
COL_FINGER_R = QColor(120, 180, 255, 220)


def _font(size: int, weight: int = QFont.Normal) -> QFont:
    f = QFont(".AppleSystemUIFont", size)
    if f.family() == "":
        f = QFont("Helvetica Neue", size)
    f.setWeight(weight)
    f.setStyleStrategy(QFont.PreferAntialias)
    return f


class KeyboardOverlay(QWidget):
    BAR_HEIGHT_FRAC = 0.32  # fraction of the screen height
    BAR_MARGIN_X = 60       # px from the left/right edges
    BAR_MARGIN_BOTTOM = 36  # px from the bottom

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowDoesNotAcceptFocus
            | Qt.NoDropShadowWindowHint,
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_ShowWithoutActivating)

        self._layout: list[Key] = []
        self._shift_active = False
        self._shift_mode = "off"
        self._layer = "alpha"
        self._fingers: dict[str, tuple[float, float]] = {}  # "Left"/"Right" → (nx, ny) in bar coords
        self._hover_keys: dict[str, Optional[str]] = {}     # "Left"/"Right" → key id or None
        self._pressed_key_id: Optional[str] = None          # momentary flash

        screen = QApplication.primaryScreen().geometry()
        self.setGeometry(screen)

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self.update)
        self._timer.start()

    # ----- Qt lifecycle -----
    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self._apply_macos_window_tweaks)
        QTimer.singleShot(100, self._apply_macos_window_tweaks)
        if not hasattr(self, "_space_fix_timer"):
            self._space_fix_timer = QTimer(self)
            self._space_fix_timer.setInterval(200)
            self._space_fix_timer.timeout.connect(self._apply_macos_window_tweaks)
            self._space_fix_timer.start()

    def window_number(self) -> int | None:
        """CGWindowID for hs.spaces.moveWindowToSpace."""
        try:
            import objc  # type: ignore
            view = objc.objc_object(c_void_p=int(self.winId()))
            nsw = view.window()
            if nsw is None:
                return None
            return int(nsw.windowNumber())
        except Exception:
            return None

    def follow_to_current_space(self) -> None:
        """Multi-mechanism pull — Qt raise+repaint, per-widget NSWindow
        tweaks, and orderFrontRegardless on every NSApp window."""
        self.raise_()
        self.repaint()
        self._apply_macos_window_tweaks()
        try:
            from AppKit import NSApp  # type: ignore
            for w in NSApp.windows():
                try:
                    w.orderFrontRegardless()
                except Exception:
                    pass
        except Exception as e:
            print(f"[kb-overlay] follow failed: {e}", flush=True)

    def _apply_macos_window_tweaks(self) -> None:
        try:
            from AppKit import (  # type: ignore
                NSScreenSaverWindowLevel,
                NSWindowCollectionBehaviorCanJoinAllSpaces,
                NSWindowCollectionBehaviorFullScreenAuxiliary,
                NSWindowCollectionBehaviorIgnoresCycle,
            )
            import objc  # type: ignore
        except Exception:
            return
        behavior = (
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
            | NSWindowCollectionBehaviorIgnoresCycle
        )
        try:
            view = objc.objc_object(c_void_p=int(self.winId()))
            ns_window = view.window()
        except Exception as e:
            print(f"[kb-overlay] could not resolve NSWindow: {e}", flush=True)
            return
        if ns_window is None:
            return
        try:
            ns_window.setIgnoresMouseEvents_(True)
            ns_window.setLevel_(NSScreenSaverWindowLevel)
            ns_window.setCollectionBehavior_(behavior)
            ns_window.setHidesOnDeactivate_(False)
            ns_window.orderFrontRegardless()
            if not getattr(self, "_logged_tweaks", False):
                self._logged_tweaks = True
                print(f"[kb-overlay] keyboard: level={ns_window.level()} "
                      f"behavior={ns_window.collectionBehavior()}",
                      flush=True)
        except Exception as e:
            print(f"[kb-overlay] tweak failed: {e}", flush=True)

    # ----- setters -----
    def set_layout(self, layout: list[Key]) -> None:
        self._layout = layout

    def set_state(self, shift_mode: str, layer: str) -> None:
        self._shift_mode = shift_mode
        self._shift_active = shift_mode in ("one_shot", "caps_lock")
        self._layer = layer

    def set_finger(self, hand: str, pos: Optional[tuple[float, float]]) -> None:
        if pos is None:
            self._fingers.pop(hand, None)
        else:
            self._fingers[hand] = pos

    def set_hover(self, hand: str, key_id: Optional[str]) -> None:
        self._hover_keys[hand] = key_id

    def flash_press(self, key_id: str) -> None:
        self._pressed_key_id = key_id
        QTimer.singleShot(120, self._clear_flash)

    def _clear_flash(self) -> None:
        self._pressed_key_id = None

    # ----- paint -----
    def _bar_rect(self) -> tuple[float, float, float, float]:
        w, h = self.width(), self.height()
        bar_h = h * self.BAR_HEIGHT_FRAC
        bar_w = w - 2 * self.BAR_MARGIN_X
        x = self.BAR_MARGIN_X
        y = h - self.BAR_MARGIN_BOTTOM - bar_h
        return x, y, bar_w, bar_h

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._layout:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        bx, by, bw, bh = self._bar_rect()

        # Bar panel background.
        p.setBrush(QBrush(COL_BAR_BG))
        p.setPen(QPen(COL_BAR_BORDER, 1.0))
        p.drawRoundedRect(QRectF(bx, by, bw, bh), 20, 20)

        # Midline separator between hands.
        mid_x = bx + bw / 2
        p.setPen(QPen(QColor(255, 255, 255, 18), 1.0))
        p.drawLine(QPointF(mid_x, by + 10), QPointF(mid_x, by + bh - 10))

        # Keys.
        for key in self._layout:
            kx = bx + key.x * bw
            ky = by + key.y * bh
            kw = key.w * bw
            kh = key.h * bh
            # Inset so we get gaps between keys.
            inset = 4
            rect = QRectF(kx + inset, ky + inset, kw - 2 * inset, kh - 2 * inset)

            bg = QColor(COL_KEY_BG)
            # Hover highlight per hand — brighter so aiming is obvious.
            hovered = any(v == key.id for v in self._hover_keys.values())
            if hovered:
                bg = QColor(120, 240, 180, 180)
            if self._pressed_key_id == key.id:
                bg = QColor(200, 255, 220, 255)
            # Mode indicators on modifier keys.
            if key.special == "shift":
                if self._shift_mode == "caps_lock":
                    bg = QColor(COL_KEY_CAPS)
                elif self._shift_mode == "one_shot":
                    bg = QColor(COL_KEY_SHIFTED)
            elif key.special == "layer" and self._layer == "symbols":
                bg = QColor(COL_KEY_LAYER_ACTIVE)

            p.setBrush(QBrush(bg))
            p.setPen(QPen(COL_KEY_BORDER, 1.0))
            p.drawRoundedRect(rect, 10, 10)

            # Label.
            label = key_label(key, self._layer, self._shift_active)
            if key.special == "space":
                label = "space"
            p.setPen(COL_TEXT)
            size = 20 if key.special == "" else 14
            p.setFont(_font(size, QFont.DemiBold if key.special == "" else QFont.Medium))
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(label)
            th = fm.ascent()
            p.drawText(QPointF(rect.x() + (rect.width() - tw) / 2,
                               rect.y() + (rect.height() + th) / 2 - 2),
                       label)

        # Fingertip dots per hand.
        for hand, (nx, ny) in self._fingers.items():
            fx = bx + max(0.0, min(1.0, nx)) * bw
            fy = by + max(0.0, min(1.0, ny)) * bh
            color = COL_FINGER_L if hand == "Left" else COL_FINGER_R
            # Halo — bigger / brighter so the user can see where they're aiming.
            halo = QColor(color)
            halo.setAlpha(70)
            p.setBrush(QBrush(halo))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(fx, fy), 28, 28)
            # Core
            p.setBrush(QBrush(color))
            p.drawEllipse(QPointF(fx, fy), 10, 10)
            # Crosshair tick mark — unambiguous aim point.
            pen = QPen(QColor(255, 255, 255, 230), 2)
            p.setPen(pen)
            p.drawLine(QPointF(fx - 14, fy), QPointF(fx + 14, fy))
            p.drawLine(QPointF(fx, fy - 14), QPointF(fx, fy + 14))

    # Mapping from the camera's normalized (x, y) directly onto bar-local
    # coordinates (0..1). The camera's full visible region is stretched to
    # the bar with a symmetric dead-zone margin so the user can reach every
    # key without pressing against the edge of the frame.
    #
    # In practice this means: left hand's horizontal range covers the left
    # half of the bar (x ≈ 0..0.5 of the flipped camera frame maps to the
    # left of the bar, which only exposes left-hand keys); vertical range
    # covers all rows.
    CAM_MARGIN_X = 0.08
    CAM_MARGIN_Y = 0.12

    def cam_to_bar(self, nx_cam: float, ny_cam: float
                   ) -> Optional[tuple[float, float]]:
        mx = self.CAM_MARGIN_X
        my = self.CAM_MARGIN_Y
        span_x = 1.0 - 2 * mx
        span_y = 1.0 - 2 * my
        if span_x <= 0 or span_y <= 0:
            return None
        nx = (nx_cam - mx) / span_x
        ny = (ny_cam - my) / span_y
        # Clamp — outside the active region still "hovers" at the nearest
        # edge, which feels better than the key just vanishing.
        nx = max(0.0, min(1.0, nx))
        ny = max(0.0, min(1.0, ny))
        return nx, ny
