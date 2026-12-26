"""Click-through translucent overlay — production-grade dark glass UI."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontDatabase, QLinearGradient, QPainter,
    QPainterPath, QPen,
)
from PySide6.QtWidgets import QApplication, QWidget

from .skeleton import paint_skeleton

# Palette — dark glass, muted highlights.
COL_PANEL_BG = QColor(18, 20, 26, 170)
COL_PANEL_BORDER = QColor(255, 255, 255, 28)
COL_TEXT_PRIMARY = QColor(235, 238, 245)
COL_TEXT_MUTED = QColor(160, 168, 180)
COL_TRACK = QColor(255, 255, 255, 30)
COL_ACCENT = QColor(88, 220, 160)
COL_WARN = QColor(240, 200, 100)
COL_ERR = QColor(240, 100, 110)
COL_INFO = QColor(120, 180, 255)

STATE_COLORS = {
    "IDLE": QColor(160, 168, 180),
    "ACTIVE": COL_ACCENT,
    "PINCH_PENDING": COL_WARN,
    "DRAGGING": COL_INFO,
    "PAUSED": COL_ERR,
}


def _system_font(size: int, weight: int = QFont.Normal) -> QFont:
    f = QFont(".AppleSystemUIFont", size)
    if f.family() == "":
        f = QFont("Helvetica Neue", size)
    f.setWeight(weight)
    f.setStyleStrategy(QFont.PreferAntialias)
    return f


class OverlayWindow(QWidget):
    PANEL_PAD = 24
    PANEL_RADIUS = 18

    def __init__(self, debug_hud: bool = False) -> None:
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

        self._landmarks_px: Optional[list[tuple[float, float]]] = None
        self._active = False
        self._debug_hud = debug_hud
        self._status_state = "IDLE"
        self._status_hand_present = False
        self._status_handedness: Optional[str] = None
        self._pinch_active = False
        self._activation_progress = 0.0
        self._pinch_ratio: float = float("nan")
        self._fps: float = 0.0
        self._prev_state: str = "IDLE"
        # Flash animation: counts up when a transition fires, decays in paint.
        self._engage_flash: float = 0.0  # 0..1, decays each frame
        import time as _t
        self._last_paint_s: float = _t.monotonic()

        screen = QApplication.primaryScreen().geometry()
        self.setGeometry(screen)

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self.update)
        self._timer.start()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self._apply_macos_window_tweaks)
        QTimer.singleShot(100, self._apply_macos_window_tweaks)
        # Fast poll — Space switches via Hammerspoon don't trigger any
        # Qt event, so without this the overlay lags the new Space by
        # up to one tick. 200ms is fast enough to feel instant.
        if not hasattr(self, "_space_fix_timer"):
            self._space_fix_timer = QTimer(self)
            self._space_fix_timer.setInterval(200)
            self._space_fix_timer.timeout.connect(self._apply_macos_window_tweaks)
            self._space_fix_timer.start()

    def window_number(self) -> int | None:
        """Return the CGWindowID of this overlay's NSWindow, if we can
        resolve it. This bypasses Accessibility and is what Hammerspoon's
        `hs.spaces.moveWindowToSpace` wants."""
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
        """Multi-mechanism pull onto the now-active Space.

        We can't trust any single approach on Sequoia, so we fire all of
        them and log what each returned:
          1. Qt-side: raise_() + repaint()
          2. Native per-widget NSWindow: re-apply tweaks + orderFront
          3. Every NSApp window: orderFrontRegardless
        """
        self.raise_()
        self.repaint()
        self._apply_macos_window_tweaks()
        n_front = 0
        try:
            from AppKit import NSApp  # type: ignore
            for w in NSApp.windows():
                try:
                    w.orderFrontRegardless()
                    n_front += 1
                except Exception:
                    pass
        except Exception as e:
            print(f"[overlay] follow NSApp walk failed: {e}", flush=True)
        print(f"[overlay] follow → raised Qt + ordered {n_front} NSApp windows",
              flush=True)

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
        # Resolve the one NSWindow that backs THIS widget — not every
        # Qt-internal window — via the NSView pointer from winId().
        try:
            view = objc.objc_object(c_void_p=int(self.winId()))
            ns_window = view.window()
        except Exception as e:
            print(f"[overlay] could not resolve NSWindow: {e}", flush=True)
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
                print(f"[overlay] cursor panel: level={ns_window.level()} "
                      f"behavior={ns_window.collectionBehavior()}",
                      flush=True)
        except Exception as e:
            print(f"[overlay] tweak failed: {e}", flush=True)

    # ----- setters -----
    def set_landmarks(self, landmarks_px: Optional[list[tuple[float, float]]]) -> None:
        self._landmarks_px = landmarks_px

    def set_active(self, active: bool) -> None:
        self._active = active

    def set_status(
        self,
        state: str,
        hand_present: bool,
        handedness: Optional[str],
        pinch_active: bool = False,
        activation_progress: float = 0.0,
    ) -> None:
        # Trigger engage flash on IDLE/PAUSED → ACTIVE transition.
        if state == "ACTIVE" and self._prev_state in ("IDLE", "PAUSED"):
            self._engage_flash = 1.0
        self._prev_state = state
        self._status_state = state
        self._status_hand_present = hand_present
        self._status_handedness = handedness
        self._pinch_active = pinch_active
        self._activation_progress = activation_progress

    def set_metrics(self, pinch_ratio: float, fps: float) -> None:
        self._pinch_ratio = pinch_ratio
        self._fps = fps

    # Back-compat shim (controller still calls set_hud when debug).
    def set_hud(self, text: str) -> None:
        pass

    # ----- paint -----
    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        w, h = self.width(), self.height()

        # Panel geometry — left-side, generous padding.
        panel_w = 460
        panel_h = min(640, int(h * 0.75))
        x0 = 32
        y0 = int((h - panel_h) / 2)
        # Decay engage flash based on real elapsed time (~500ms linear).
        import time as _t
        now = _t.monotonic()
        dt = max(0.0, now - self._last_paint_s)
        self._last_paint_s = now
        if self._engage_flash > 0:
            self._engage_flash = max(0.0, self._engage_flash - dt / 0.5)

        self._paint_glass_panel(p, x0, y0, panel_w, panel_h)
        if self._engage_flash > 0:
            self._paint_engage_flash(p, x0, y0, panel_w, panel_h)

        # Header: title + state pill.
        self._paint_header(p, x0, y0, panel_w)

        # Hand canvas region inside the panel.
        canvas_x = x0 + self.PANEL_PAD
        canvas_y = y0 + 88
        canvas_w = panel_w - 2 * self.PANEL_PAD
        canvas_h = panel_h - 88 - 140  # leave room for footer

        if self._landmarks_px is not None:
            mapped = [
                (canvas_x + lx * canvas_w, canvas_y + ly * canvas_h)
                for lx, ly in self._landmarks_px
            ]
            paint_skeleton(p, mapped, self._active, pinch_active=self._pinch_active)
            self._paint_activation_ring(p, mapped[0])
        else:
            self._paint_empty_state(p, canvas_x, canvas_y, canvas_w, canvas_h)

        # Footer: pinch bar + FPS.
        self._paint_footer(p, x0, y0 + panel_h - 120, panel_w)

    # ----- panels -----
    def _paint_glass_panel(self, p: QPainter, x: int, y: int, w: int, h: int) -> None:
        # Soft outer shadow (fake — Qt alone can't blur; stack three low-alpha strokes).
        for i, alpha in enumerate((8, 14, 22)):
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(0, 0, 0, alpha), 1 + i * 2))
            p.drawRoundedRect(QRectF(x - i, y - i, w + 2 * i, h + 2 * i),
                              self.PANEL_RADIUS + i, self.PANEL_RADIUS + i)
        # Panel body.
        grad = QLinearGradient(x, y, x, y + h)
        grad.setColorAt(0.0, QColor(28, 30, 38, 180))
        grad.setColorAt(1.0, QColor(16, 18, 24, 170))
        p.setBrush(QBrush(grad))
        p.setPen(QPen(COL_PANEL_BORDER, 1.0))
        p.drawRoundedRect(QRectF(x, y, w, h), self.PANEL_RADIUS, self.PANEL_RADIUS)

    def _paint_header(self, p: QPainter, x: int, y: int, w: int) -> None:
        # Title.
        p.setPen(COL_TEXT_PRIMARY)
        p.setFont(_system_font(15, QFont.DemiBold))
        p.drawText(x + self.PANEL_PAD, y + 36, "Hand Organizer")

        # State pill (top-right).
        pill_text = self._status_state.replace("_", " ").title()
        pill_color = STATE_COLORS.get(self._status_state, COL_TEXT_MUTED)
        p.setFont(_system_font(11, QFont.Medium))
        metrics = p.fontMetrics()
        tw = metrics.horizontalAdvance(pill_text)
        pill_w = tw + 28
        pill_h = 24
        pill_x = x + w - self.PANEL_PAD - pill_w
        pill_y = y + 24
        # pill background
        bg = QColor(pill_color)
        bg.setAlpha(45)
        p.setBrush(QBrush(bg))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(pill_x, pill_y, pill_w, pill_h), pill_h / 2, pill_h / 2)
        # pill dot
        p.setBrush(QBrush(pill_color))
        p.drawEllipse(QPointF(pill_x + 12, pill_y + pill_h / 2), 4.0, 4.0)
        # pill text
        p.setPen(pill_color)
        p.drawText(int(pill_x + 22), int(pill_y + pill_h / 2 + metrics.ascent() / 2 - 2), pill_text)

        # Subtitle: hand info.
        p.setPen(COL_TEXT_MUTED)
        p.setFont(_system_font(11))
        if not self._status_hand_present:
            sub = "no hand detected"
        elif self._status_handedness:
            sub = f"{self._status_handedness} hand · tracking"
        else:
            sub = "tracking"
        p.drawText(x + self.PANEL_PAD, y + 56, sub)

        # Divider.
        p.setPen(QPen(COL_PANEL_BORDER, 1.0))
        p.drawLine(x + self.PANEL_PAD, y + 72, x + w - self.PANEL_PAD, y + 72)

    def _paint_empty_state(self, p: QPainter, x: int, y: int, w: int, h: int) -> None:
        p.setPen(COL_TEXT_MUTED)
        p.setFont(_system_font(13))
        if not self._status_hand_present:
            msg = "Hold your hand up to the camera"
            sub = "You should see a skeleton here"
        elif self._status_state == "IDLE":
            msg = "Open palm, hold for ½ second"
            sub = "to activate cursor control"
        else:
            msg = ""; sub = ""
        p.drawText(int(x + w / 2 - p.fontMetrics().horizontalAdvance(msg) / 2),
                   int(y + h / 2 - 8), msg)
        p.setFont(_system_font(11))
        p.setPen(QColor(120, 128, 140))
        p.drawText(int(x + w / 2 - p.fontMetrics().horizontalAdvance(sub) / 2),
                   int(y + h / 2 + 14), sub)

    def _paint_engage_flash(self, p: QPainter, x: int, y: int, w: int, h: int) -> None:
        # Bright green pulse over the panel that fades out.
        a = int(120 * self._engage_flash)
        p.setBrush(QBrush(QColor(88, 220, 160, a)))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(x, y, w, h), self.PANEL_RADIUS, self.PANEL_RADIUS)
        # Inner stroke that grows outward.
        stroke_a = int(200 * self._engage_flash)
        grow = (1.0 - self._engage_flash) * 12
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(88, 220, 160, stroke_a), 2.0))
        p.drawRoundedRect(QRectF(x - grow, y - grow, w + 2 * grow, h + 2 * grow),
                          self.PANEL_RADIUS + grow, self.PANEL_RADIUS + grow)

    def _paint_activation_ring(self, p: QPainter, wrist_px: tuple[float, float]) -> None:
        if self._activation_progress <= 0.0 or self._activation_progress >= 1.0:
            return
        wx, wy = wrist_px
        r = 72.0
        rect = QRectF(wx - r, wy - r, 2 * r, 2 * r)
        p.setBrush(Qt.NoBrush)
        # Track (dim full circle).
        p.setPen(QPen(COL_TRACK, 6.0))
        p.drawEllipse(rect)
        # Progress arc with a bright glow halo.
        for w, alpha in ((14, 50), (8, 110), (6, 255)):
            c = QColor(COL_ACCENT)
            if w != 6:
                c.setAlpha(alpha)
            pen = QPen(c, w, Qt.SolidLine, Qt.RoundCap)
            p.setPen(pen)
            p.drawArc(rect, 90 * 16, int(-self._activation_progress * 360 * 16))
        # Center dot that grows as progress fills.
        dot_r = 4 + 6 * self._activation_progress
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(COL_ACCENT))
        p.drawEllipse(QPointF(wx, wy), dot_r, dot_r)

    def _paint_footer(self, p: QPainter, x: int, y: int, w: int) -> None:
        # Divider above footer.
        p.setPen(QPen(COL_PANEL_BORDER, 1.0))
        p.drawLine(x + self.PANEL_PAD, y, x + w - self.PANEL_PAD, y)

        # Pinch ratio bar.
        label_y = y + 28
        p.setPen(COL_TEXT_MUTED)
        p.setFont(_system_font(10, QFont.Medium))
        p.drawText(x + self.PANEL_PAD, label_y, "PINCH")

        bar_x = x + self.PANEL_PAD + 60
        bar_y = label_y - 10
        bar_w = w - 2 * self.PANEL_PAD - 60 - 70
        bar_h = 6
        # Track.
        p.setBrush(QBrush(COL_TRACK))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), bar_h / 2, bar_h / 2)
        # Fill — low ratio = pinched, so invert.
        ratio = self._pinch_ratio
        if ratio == ratio:  # not NaN
            fill = max(0.0, min(1.0, 1.0 - min(ratio, 1.0)))
            fill_color = COL_ERR if self._pinch_active else COL_INFO
            p.setBrush(QBrush(fill_color))
            p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w * fill, bar_h), bar_h / 2, bar_h / 2)
        # Numeric.
        p.setPen(COL_TEXT_PRIMARY)
        p.setFont(_system_font(11, QFont.Medium))
        txt = f"{ratio:.2f}" if ratio == ratio else "—"
        p.drawText(bar_x + bar_w + 12, label_y, txt)

        # FPS row.
        p.setPen(COL_TEXT_MUTED)
        p.setFont(_system_font(10, QFont.Medium))
        p.drawText(x + self.PANEL_PAD, label_y + 32, "FPS")
        p.setPen(COL_TEXT_PRIMARY)
        p.setFont(_system_font(11, QFont.Medium))
        p.drawText(x + self.PANEL_PAD + 60, label_y + 32, f"{self._fps:.0f}")

        # Hint line at very bottom.
        p.setPen(COL_TEXT_MUTED)
        p.setFont(_system_font(10))
        p.drawText(x + self.PANEL_PAD, label_y + 60,
                   "Esc to quit  ·  Open palm to engage  ·  Pinch to click")
