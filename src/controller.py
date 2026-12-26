"""Glue: tracker results → FSM → MouseAdapter + overlay updates.

Thread safety:
    - `on_hand_result` is called from MediaPipe's worker thread.
    - It updates smoothed state + enqueues a snapshot for the Qt timer.
    - Qt timer drains the queue on the main thread and talks to MouseAdapter.
"""
from __future__ import annotations

import os
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Optional

from PySide6.QtCore import QObject, QTimer

from .config import CFG
from .coords import dead_zone_map, flip_x
from .gestures.filters import OneEuro2D
from .gestures.fsm import FSM, Intent, Observation, State
from .gestures.pinch import DualPinch, PinchLatch, middle_pinch_ratio, pinch_ratio
from .gestures.mode import ModeSwitch
from .gestures.pose import (
    INDEX_MCP, INDEX_TIP, is_fist, is_open_palm, is_open_palm_lenient,
    swipe_fingers_centroid, swipe_fingers_metrics, swipe_fingers_together,
)
from .gestures.swipe import SwipeTracker
from .input.macos_gesture import swipe as swipe_gesture
from .input.macos_hammerspoon import (
    move_window_ids_to_current_space as hs_move_window_ids,
    switch_space as hs_switch_space,
    switch_space_and_move_windows as hs_switch_and_move,
)
from .input.macos_hotkey import send_hotkey
from .input.macos_keyboard import KeyboardAdapter
from .input.macos_mouse import MouseAdapter
from .input.macos_spaces import switch_space
from .keyboard.layout import Key, build_layout, hit_test, resolve_press
from .keyboard.state import ModifierState
from .tracker import HandResult


@dataclass
class KeyPress:
    """One key tap resolved from a pinch-down in keyboard mode."""
    kind: str   # "char" | "special"
    value: str  # char to type, or special name


@dataclass
class Snapshot:
    intents: list[Intent]
    landmarks_norm: Optional[list[tuple[float, float]]]
    state: str
    pinch_r: float
    fps: float
    handedness: Optional[str] = None
    hand_present: bool = False
    pinch_active: bool = False
    activation_progress: float = 0.0  # 0..1, open-palm hold completion
    # Keyboard mode fields.
    mode: str = "cursor"
    kb_fingers_screen: dict = field(default_factory=dict)  # "Left"/"Right" → (nx, ny) in screen-normalized coords
    kb_presses: list = field(default_factory=list)  # list[KeyPress]


class Controller(QObject):
    def __init__(self, screen_w: int, screen_h: int, overlay=None, debug: bool = False,
                 keyboard_overlay=None) -> None:
        super().__init__()
        self._screen_w = screen_w
        self._screen_h = screen_h
        self._overlay = overlay
        self._keyboard_overlay = keyboard_overlay
        self._debug = debug

        self._mouse = MouseAdapter()
        self._keyboard_adapter = KeyboardAdapter()
        self._swipe = SwipeTracker(allowed_directions="both")
        self._pending_swipe_dir: Optional[str] = None
        self._mode_change_pinch_mute_until_ms: float = 0.0
        self._pending_double_click: Optional[tuple[float, float]] = None
        self._filter = OneEuro2D(CFG.one_euro_min_cutoff, CFG.one_euro_beta)
        # Mutually-exclusive detector for thumb+index (left-click/drag) and
        # thumb+middle (right-click). The lockout prevents spurious index
        # triggers when the user intends a middle-finger pinch.
        self._dual_pinch = DualPinch(
            CFG.pinch_down_ratio, CFG.pinch_up_ratio, CFG.pinch_debounce_ms)
        # Per-hand pinch latches for keyboard mode.
        self._kb_pinch: dict[str, PinchLatch] = {
            "Left": PinchLatch(CFG.pinch_down_ratio, CFG.pinch_up_ratio, CFG.pinch_debounce_ms),
            "Right": PinchLatch(CFG.pinch_down_ratio, CFG.pinch_up_ratio, CFG.pinch_debounce_ms),
        }
        self._mode_switch = ModeSwitch(
            enter_hold_ms=CFG.keyboard_enter_palms_hold_ms,
            exit_hold_ms=CFG.keyboard_exit_fist_hold_ms,
            enter_debounce_ms=CFG.mode_enter_debounce_ms,
            exit_debounce_ms=CFG.mode_exit_debounce_ms,
        )
        self._kb_layout: list[Key] = build_layout()
        self._kb_state = ModifierState(double_tap_window_ms=CFG.shift_double_tap_window_ms)
        self._last_mode: str = "cursor"
        self._fsm = FSM(
            open_palm_hold_ms=CFG.open_palm_hold_ms,
            pinch_pending_window_ms=CFG.pinch_pending_window_ms,
            click_double_window_ms=CFG.click_double_window_ms,
            drag_min_px=CFG.drag_min_px,
            tracking_lost_ms=CFG.tracking_lost_ms,
        )

        self._q: "queue.Queue[Snapshot]" = queue.Queue(maxsize=4)
        self._lock = threading.Lock()
        self._freeze_until_ms: float = 0.0
        self._last_frame_t: float = time.monotonic()
        self._fps: float = 0.0

        self._pump = QTimer(self)
        self._pump.setInterval(8)  # ~125 Hz
        self._pump.timeout.connect(self._drain)
        self._pump.start()

    # ----- MediaPipe thread -----
    def on_hand_result(self, res: HandResult) -> None:
        now_ms = res.now_ms
        hands_by_label: dict = res.hands or ({} if not res.landmarks
                                             else {res.handedness or "Right": res.landmarks})

        # Per-hand pose summary (used by the mode switch and keyboard mode).
        pose: dict[str, dict] = {}
        for label in ("Left", "Right"):
            lms = hands_by_label.get(label)
            if lms is None:
                pose[label] = {"present": False, "palm": False,
                               "palm_lenient": False, "fist": False}
                continue
            pose[label] = {
                "present": True,
                "palm": is_open_palm(lms),
                # Lenient variant drives the mode-switch (tolerates one
                # finger misclassification per frame). Strict `palm` stays
                # for cursor activation.
                "palm_lenient": is_open_palm_lenient(lms),
                "fist": is_fist(lms),
                "lms": lms,
            }

        # Throttled "what MediaPipe sees" log so we can tell apart "no hand
        # in frame" vs "hand there but pose not matching".
        _last = getattr(self, "_last_hand_seen_log_ms", 0.0)
        if now_ms - _last > 500:
            self._last_hand_seen_log_ms = now_ms
            l = pose["Left"]
            r = pose["Right"]
            if l["present"] or r["present"]:
                def _summ(p):
                    return f"palm={p['palm']} palm_len={p['palm_lenient']} fist={p['fist']}"
                print(f"[hand] L(present={l['present']}) R(present={r['present']}) "
                      f"L:{_summ(l) if l['present'] else '-'} "
                      f"R:{_summ(r) if r['present'] else '-'}",
                      flush=True)
            else:
                print("[hand] no hand detected", flush=True)

        new_mode = self._mode_switch.step(
            now_ms=now_ms,
            left_present=pose["Left"]["present"],
            right_present=pose["Right"]["present"],
        )
        mode_changed = new_mode != self._last_mode
        self._last_mode = new_mode
        if mode_changed:
            self._mode_change_pinch_mute_until_ms = now_ms + CFG.mode_change_pinch_mute_ms


        kb_fingers_screen: dict[str, tuple[float, float]] = {}
        kb_presses: list[KeyPress] = []

        if new_mode == "keyboard":
            # Keyboard mode: observe both hands, do NOT drive the cursor FSM.
            # Reset any cursor/drag state cleanly on the transition.
            if mode_changed:
                # Also reset per-hand latches so a stale "down" doesn't fire.
                self._kb_pinch["Left"] = PinchLatch(
                    CFG.pinch_down_ratio, CFG.pinch_up_ratio, CFG.pinch_debounce_ms)
                self._kb_pinch["Right"] = PinchLatch(
                    CFG.pinch_down_ratio, CFG.pinch_up_ratio, CFG.pinch_debounce_ms)

            for label in ("Left", "Right"):
                info = pose[label]
                if not info["present"]:
                    continue
                lms = info["lms"]
                # INDEX_MCP (knuckle) — stable during a pinch, unlike the tip.
                mcp = lms[INDEX_MCP]
                nx = flip_x(mcp.x)
                ny = mcp.y
                kb_fingers_screen[label] = (nx, ny)
                pr = pinch_ratio(lms)
                # Throttled visibility into what the pinch latch is seeing.
                last_key = f"_last_kb_log_{label}"
                last = getattr(self, last_key, 0.0)
                if now_ms - last > 400:
                    setattr(self, last_key, now_ms)
                    print(f"[kb-pinch] {label} r={pr:.2f} "
                          f"active={self._kb_pinch[label].active} "
                          f"(down<{CFG.pinch_down_ratio}, up>{CFG.pinch_up_ratio})",
                          flush=True)
                event = self._kb_pinch[label].update(pr, now_ms)
                if event is not None:
                    print(f"[kb] {label} pinch {event} r={pr:.2f} "
                          f"cam=({nx:.2f},{ny:.2f})", flush=True)
                if event == "down":
                    press = self._resolve_keyboard_press(label, nx, ny, now_ms)
                    if press is not None:
                        kb_presses.append(press)
                        print(f"[kb]   → press {press.kind}={press.value!r}",
                              flush=True)
                    else:
                        print(f"[kb]   → miss (no key at cam {nx:.2f},{ny:.2f})",
                              flush=True)

            # Build an empty intent snapshot for the cursor path.
            # Still refresh FPS and push a snapshot so the overlay updates.
            handedness_for_snap: Optional[str] = None
            hand_present = any(pose[l]["present"] for l in ("Left", "Right"))
            intents: list[Intent] = []
            landmarks_norm = None
            pinch_r_snap = float("nan")
            state_name = "KEYBOARD"
            pinch_active_snap = any(self._kb_pinch[l].active for l in ("Left", "Right"))
            activation_progress = self._mode_switch.progress(now_ms)
        else:
            # Cursor mode — existing behavior with the configured hand only.
            if mode_changed:
                # Ensure no stuck mouse button when exiting keyboard mode.
                self._mouse.release_if_held()
            intents, landmarks_norm, pinch_r_snap, state_name, pinch_active_snap, \
                activation_progress, handedness_for_snap, hand_present = \
                self._run_cursor_mode(res, now_ms, pose)

        # Refresh FPS estimate.
        now_s = time.monotonic()
        dt = now_s - self._last_frame_t
        if dt > 0:
            self._fps = 0.9 * self._fps + 0.1 * (1.0 / dt) if self._fps else 1.0 / dt
        self._last_frame_t = now_s

        snap = Snapshot(
            intents=intents,
            landmarks_norm=landmarks_norm,
            state=state_name,
            pinch_r=pinch_r_snap,
            fps=self._fps,
            handedness=handedness_for_snap,
            hand_present=hand_present,
            pinch_active=pinch_active_snap,
            activation_progress=activation_progress,
            mode=new_mode,
            kb_fingers_screen=kb_fingers_screen,
            kb_presses=kb_presses,
        )
        try:
            self._q.put_nowait(snap)
        except queue.Full:
            try:
                self._q.get_nowait()
            except queue.Empty:
                pass
            self._q.put_nowait(snap)

    def _resolve_keyboard_press(self, hand_label: str, nx_screen: float,
                                ny_screen: float, now_ms: float
                                ) -> Optional[KeyPress]:
        """Map a pinch-down at screen-normalized (nx, ny) to a KeyPress."""
        if self._keyboard_overlay is None:
            return None
        bar = self._keyboard_overlay.cam_to_bar(nx_screen, ny_screen)
        if bar is None:
            return None
        key = hit_test(self._kb_layout, bar[0], bar[1], hand_label)
        if key is None:
            return None
        kind, value = resolve_press(key, self._kb_state.layer, self._kb_state.shift_active)
        return KeyPress(kind=kind, value=value)

    def _run_cursor_mode(self, res: HandResult, now_ms: float, pose: dict):
        handedness = res.handedness
        # Select the configured hand from the per-hand map.
        lms = None
        if res.hands:
            lms = res.hands.get(CFG.which_hand)
            if lms is not None:
                handedness = CFG.which_hand
        if lms is None and res.handedness == CFG.which_hand:
            lms = res.landmarks
        hand_present = lms is not None
        obs_kwargs: dict = {"now_ms": now_ms, "hand_present": hand_present}
        landmarks_norm: Optional[list[tuple[float, float]]] = None
        pinch_r = float("nan")

        swipe_dir: Optional[str] = None
        three_active = False
        if hand_present:
            landmarks_norm = [(flip_x(lm.x), lm.y) for lm in lms]
            pinch_r = pinch_ratio(lms)
            obs_kwargs["open_palm"] = is_open_palm(lms)
            obs_kwargs["fist"] = is_fist(lms)

            # Three-finger swipe runs in parallel with the pinch FSM. Only
            # arm it when we're already engaged (ACTIVE / DRAGGING would be
            # weird mid-drag, so gate on ACTIVE only).
            # Also: if the OTHER hand is visible, the user is likely setting
            # up the two-hand keyboard-mode gesture — disable swipes so the
            # open palm doesn't fire Ctrl+Arrow repeatedly.
            other_hand = "Left" if CFG.which_hand == "Right" else "Right"
            other_present = pose.get(other_hand, {}).get("present", False)
            # Metrics variant so we can log WHY the posture isn't matching.
            metrics = swipe_fingers_metrics(lms)
            three_active = (
                metrics["ok"]
                and self._fsm.state.name == "ACTIVE"
                and not other_present
            )
            if three_active:
                tcx, _tcy = swipe_fingers_centroid(lms)
                flipped = flip_x(tcx)
                swipe_dir = self._swipe.update(now_ms, True, flipped)
                # Per-frame rich log: raw cx, smoothed sx, stroke state,
                # current travel-from-start. Lets you see at a glance
                # what the tracker is thinking without decoding behavior
                # from fire events alone.
                sx = self._swipe._smoothed_cx
                sdir = self._swipe._stroke_dir
                sstart = self._swipe._stroke_start
                speak = self._swipe._stroke_peak
                travel = None
                if sdir == "right" and sstart is not None and speak is not None:
                    travel = speak - sstart
                elif sdir == "left" and sstart is not None and speak is not None:
                    travel = sstart - speak
                sx_s = f"{sx:.3f}" if sx is not None else "-"
                st_s = f"{sstart:.3f}" if sstart is not None else "-"
                pk_s = f"{speak:.3f}" if speak is not None else "-"
                tr_s = f"{travel:.3f}" if travel is not None else "-"
                print(f"[swipe] cx={flipped:.3f} sx={sx_s} dir={sdir} "
                      f"start={st_s} peak={pk_s} travel={tr_s}",
                      flush=True)
                if self._swipe._reversal_this_frame:
                    print(f"[swipe-reversal] now={sdir} new_start={st_s} "
                          f"sx={sx_s}", flush=True)
            else:
                self._swipe.update(now_ms, False, None)
                # Diagnostic for why the swipe posture isn't matching —
                # deduped: re-log only when the failure reason or key
                # metric changes, instead of printing every ~400ms.
                if self._fsm.state.name == "ACTIVE" and not other_present:
                    reason = metrics["reason"]
                    d_im = metrics["d_im"]
                    d_mr = metrics["d_mr"]
                    d_rp = metrics["d_rp"]
                    # Bucket distances to 0.05 so tiny drift doesn't
                    # retrigger the log.
                    sig = (reason,
                           None if d_im is None else round(d_im * 20) / 20,
                           None if d_mr is None else round(d_mr * 20) / 20,
                           None if d_rp is None else round(d_rp * 20) / 20)
                    if sig != getattr(self, "_last_swipe_fail_sig", None):
                        self._last_swipe_fail_sig = sig
                        dists = (f"d_im={d_im:.2f} d_mr={d_mr:.2f} d_rp={d_rp:.2f}"
                                 if d_im is not None else "(fingers not all extended)")
                        ext = metrics["extended"]
                        print(f"[swipe-fail] reason={reason} "
                              f"ext={ext} {dists}", flush=True)

            nx, ny = landmarks_norm[INDEX_MCP]
            t_s = now_ms / 1000.0
            sx, sy = self._filter(nx, ny, t_s)
            # Suppress cursor updates while three-finger gesture is active so
            # the hand sweep doesn't drag the pointer along for the ride.
            if now_ms >= self._freeze_until_ms and not three_active:
                cx, cy = dead_zone_map(sx, sy, self._screen_w, self._screen_h)
                obs_kwargs["cursor_px"] = (cx, cy)
            # Index+thumb → FSM (single-click / drag / consecutive = dbl-click).
            # Middle+thumb → immediate double-click (open folder, open link).
            mr = middle_pinch_ratio(lms)
            event, kind = self._dual_pinch.update(pinch_r, mr, now_ms)
            if three_active:
                event, kind = None, None
            # Swallow stray pinches right after a mode transition so a hand
            # that just re-entered frame can't register a click.
            if now_ms < self._mode_change_pinch_mute_until_ms:
                event, kind = None, None
            pe = event if kind == "index" else None
            obs_kwargs["pinch_event"] = pe
            if pe == "down":
                self._freeze_until_ms = now_ms + CFG.post_pinch_pointer_freeze_ms
            if (event == "down" and kind == "middle"
                    and self._fsm.state.name == "ACTIVE"
                    and obs_kwargs.get("cursor_px") is not None):
                self._pending_double_click = obs_kwargs["cursor_px"]

        with self._lock:
            intents = self._fsm.step(Observation(**obs_kwargs))
            if swipe_dir is not None:
                intents.append(Intent(kind="switch_space", pos=None))  # type: ignore[arg-type]
                self._pending_swipe_dir = swipe_dir
                print(f"[swipe] firing Ctrl+{swipe_dir.upper()}", flush=True)
            if self._pending_double_click is not None:
                intents.append(Intent(kind="double_click",
                                      pos=self._pending_double_click))
                self._pending_double_click = None
            if self._fsm.state.name in ("IDLE", "PAUSED") and self._fsm._palm_since_ms is not None:
                progress = min(1.0, (now_ms - self._fsm._palm_since_ms) / CFG.open_palm_hold_ms)
            elif self._fsm.state.name in ("ACTIVE", "PINCH_PENDING", "DRAGGING"):
                progress = 1.0
            else:
                progress = 0.0
        return (intents, landmarks_norm, pinch_r, self._fsm.state.name,
                (self._dual_pinch.active and self._dual_pinch.kind == "index"),
                progress, handedness, hand_present)

    # ----- Qt main thread -----
    def _drain(self) -> None:
        latest: Optional[Snapshot] = None
        while True:
            try:
                latest = self._q.get_nowait()
            except queue.Empty:
                break
            self._apply_intents(latest.intents)
            for press in latest.kb_presses:
                self._apply_key_press(press)
        if latest is None:
            return

        # Mode-exclusive overlay visibility.
        if latest.mode == "keyboard":
            if self._overlay is not None and self._overlay.isVisible():
                self._overlay.hide()
            if self._keyboard_overlay is not None:
                if not self._keyboard_overlay.isVisible():
                    self._keyboard_overlay.set_layout(self._kb_layout)
                    self._keyboard_overlay.show()
                self._keyboard_overlay.set_state(
                    shift_mode=self._kb_state.shift,
                    layer=self._kb_state.layer,
                )
                # Feed fingertip positions (converted to bar-local coords) +
                # hovered key id per hand.
                for hand in ("Left", "Right"):
                    pos_screen = latest.kb_fingers_screen.get(hand)
                    if pos_screen is None:
                        self._keyboard_overlay.set_finger(hand, None)
                        self._keyboard_overlay.set_hover(hand, None)
                        continue
                    bar = self._keyboard_overlay.cam_to_bar(*pos_screen)
                    self._keyboard_overlay.set_finger(hand, bar)
                    if bar is not None:
                        key = hit_test(self._kb_layout, bar[0], bar[1], hand)
                        self._keyboard_overlay.set_hover(hand, key.id if key else None)
                    else:
                        self._keyboard_overlay.set_hover(hand, None)
        else:
            if self._keyboard_overlay is not None and self._keyboard_overlay.isVisible():
                self._keyboard_overlay.hide()
            if self._overlay is not None:
                if not self._overlay.isVisible():
                    self._overlay.show()
                self._overlay.set_landmarks(latest.landmarks_norm)
                self._overlay.set_active(latest.state in ("ACTIVE", "DRAGGING"))
                self._overlay.set_status(
                    state=latest.state,
                    hand_present=latest.hand_present,
                    handedness=latest.handedness,
                    pinch_active=latest.pinch_active,
                    activation_progress=latest.activation_progress,
                )
                self._overlay.set_metrics(pinch_ratio=latest.pinch_r, fps=latest.fps)

    def _apply_key_press(self, press: "KeyPress") -> None:
        if press.kind == "special":
            if press.value == "shift":
                # Use monotonic now_ms so the double-tap window matches the
                # tracker's clock axis.
                self._kb_state.tap_shift(time.monotonic() * 1000.0)
            elif press.value == "layer":
                self._kb_state.toggle_layer()
            elif press.value == "backspace":
                self._keyboard_adapter.backspace()
            elif press.value == "return":
                self._keyboard_adapter.enter()
            return
        # char
        self._keyboard_adapter.type_char(press.value)
        self._kb_state.consume_shift_after_char()
        if self._keyboard_overlay is not None:
            # Visual confirmation — flash whichever key maps to this char.
            # Cheap: just try to find a key that resolves to this value.
            for key in self._kb_layout:
                _, v = resolve_press(key, self._kb_state.layer,
                                     self._kb_state.shift_active)
                if v == press.value:
                    self._keyboard_overlay.flash_press(key.id)
                    break

    def _apply_intents(self, intents: list[Intent]) -> None:
        for i in intents:
            if i.kind == "activate":
                pass
            elif i.kind == "deactivate":
                # Safety: if somehow mid-drag, release.
                self._mouse.release_if_held()
            elif i.kind == "move" and i.pos is not None:
                self._mouse.move_to(*i.pos)
            elif i.kind == "click" and i.pos is not None:
                self._mouse.click(*i.pos)
            elif i.kind == "double_click" and i.pos is not None:
                self._mouse.double_click(*i.pos)
            elif i.kind == "right_click" and i.pos is not None:
                self._mouse.right_click(*i.pos)
            elif i.kind == "drag_start" and i.pos is not None:
                self._mouse.start_drag(*i.pos)
            elif i.kind == "drag_move" and i.pos is not None:
                self._mouse.move_to(*i.pos)
            elif i.kind == "drag_end" and i.pos is not None:
                self._mouse.end_drag(*i.pos)
            elif i.kind == "drag_cancel" and i.pos is not None:
                # Move back to origin, then release.
                self._mouse.move_to(*i.pos)
                self._mouse.end_drag(*i.pos)
            elif i.kind == "switch_space":
                direction = self._pending_swipe_dir or "right"
                self._pending_swipe_dir = None
                method = CFG.space_switch_method
                if method == "hammerspoon":
                    # Collect visible-overlay CGWindowIDs to move in the
                    # same Lua call as the Space switch (avoids racing
                    # activeSpaceOnScreen during the transition).
                    wids: list[int] = []
                    for widget in (self._overlay, self._keyboard_overlay):
                        if widget is None or not widget.isVisible():
                            continue
                        wid = getattr(widget, "window_number",
                                      lambda: None)()
                        if wid is not None:
                            wids.append(wid)
                    ok = hs_switch_and_move(direction, wids)
                    print(f"[spaces] hammerspoon {direction} → "
                          f"{'ok' if ok else 'FAILED'}", flush=True)
                elif method == "gesture":
                    ok = swipe_gesture(direction)
                    print(f"[spaces] gesture swipe {direction} → "
                          f"{'sent' if ok else 'FAILED'}", flush=True)
                elif method == "private":
                    switch_space(direction)
                else:
                    combo = (CFG.space_switch_hotkey_right if direction == "right"
                             else CFG.space_switch_hotkey_left)
                    ok = send_hotkey(combo)
                    print(f"[spaces] {combo} → {'sent' if ok else 'FAILED'}",
                          flush=True)

    def _follow_overlays_to_current_space(self) -> None:
        """After a Space switch, pull both overlays onto the now-active
        Space. If the immediate attempt gets every window across, skip
        the follow-up retry. Otherwise retry after 500ms to survive
        the Space-switch animation."""
        complete = self._follow_overlays_now()
        if not complete:
            QTimer.singleShot(500, self._follow_overlays_now)

    def _follow_overlays_now(self) -> bool:
        """Only move the currently-visible overlay — moving a hidden
        overlay via hs.spaces.moveWindowToSpace seems to yank the
        active Space back on Sequoia."""
        wids: list[int] = []
        for widget in (self._overlay, self._keyboard_overlay):
            if widget is None or not widget.isVisible():
                continue
            wid = getattr(widget, "window_number", lambda: None)()
            if wid is not None:
                wids.append(wid)
        complete = False
        if wids:
            complete = hs_move_window_ids(wids)
        # Qt-side only on the visible overlay too.
        for widget in (self._overlay, self._keyboard_overlay):
            if widget is None or not widget.isVisible():
                continue
            try:
                widget.follow_to_current_space()
            except Exception as e:
                print(f"[overlay] follow failed: {e}", flush=True)
        return complete

    def shutdown(self) -> None:
        self._mouse.release_if_held()
