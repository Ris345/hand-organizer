"""Gesture state machine. Pure logic — no CV, no OS calls.

Inputs are `Observation`s (what we see this frame). Outputs are `Intent`s
(what the controller should do). Easy to unit-test with synthetic sequences.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Literal, Optional


class State(Enum):
    IDLE = auto()
    ACTIVE = auto()
    PINCH_PENDING = auto()
    DRAGGING = auto()
    PAUSED = auto()


@dataclass
class Observation:
    now_ms: float
    hand_present: bool
    open_palm: bool = False
    fist: bool = False
    pinch_event: Optional[Literal["down", "up"]] = None
    cursor_px: Optional[tuple[float, float]] = None  # already-smoothed, screen coords


@dataclass
class Intent:
    kind: Literal[
        "activate", "deactivate",
        "move", "click", "double_click", "right_click",
        "drag_start", "drag_move", "drag_end", "drag_cancel",
        "switch_space",
    ]
    pos: Optional[tuple[float, float]] = None


@dataclass
class _Pending:
    t_down_ms: float
    pos_down: tuple[float, float]
    pending_click: Optional[tuple[float, float]] = None  # pos of a click awaiting double-click promotion
    pending_click_t_ms: Optional[float] = None


@dataclass
class FSM:
    open_palm_hold_ms: int
    pinch_pending_window_ms: int
    click_double_window_ms: int
    drag_min_px: float
    tracking_lost_ms: int
    state: State = State.IDLE
    _palm_since_ms: Optional[float] = None
    _last_seen_ms: Optional[float] = None
    _pending: Optional[_Pending] = None
    _last_click: Optional[tuple[float, tuple[float, float]]] = None  # (t_ms, pos)
    _drag_origin: Optional[tuple[float, float]] = None
    out: list[Intent] = field(default_factory=list)

    # ----- helpers -----
    def _emit(self, kind: str, pos: Optional[tuple[float, float]] = None) -> None:
        self.out.append(Intent(kind=kind, pos=pos))  # type: ignore[arg-type]

    def _lost(self, obs: Observation) -> bool:
        if obs.hand_present:
            return False
        if self._last_seen_ms is None:
            return True
        return (obs.now_ms - self._last_seen_ms) > self.tracking_lost_ms

    # ----- entry point -----
    def step(self, obs: Observation) -> list[Intent]:
        self.out = []
        if obs.hand_present:
            self._last_seen_ms = obs.now_ms

        # Promote queued single click to real click if the double-click window expired.
        if self._pending and self._pending.pending_click is not None:
            if (obs.now_ms - (self._pending.pending_click_t_ms or 0)) > self.click_double_window_ms:
                self._emit("click", self._pending.pending_click)
                self._pending.pending_click = None
                self._pending.pending_click_t_ms = None

        handler = {
            State.IDLE: self._in_idle,
            State.ACTIVE: self._in_active,
            State.PINCH_PENDING: self._in_pinch_pending,
            State.DRAGGING: self._in_dragging,
            State.PAUSED: self._in_paused,
        }[self.state]
        handler(obs)
        return self.out

    # ----- states -----
    def _in_idle(self, obs: Observation) -> None:
        if obs.open_palm and obs.hand_present:
            if self._palm_since_ms is None:
                self._palm_since_ms = obs.now_ms
            elif (obs.now_ms - self._palm_since_ms) >= self.open_palm_hold_ms:
                self.state = State.ACTIVE
                self._palm_since_ms = None
                self._emit("activate")
        else:
            self._palm_since_ms = None

    def _in_active(self, obs: Observation) -> None:
        if self._lost(obs) or obs.fist:
            self.state = State.PAUSED
            self._emit("deactivate")
            return
        if obs.cursor_px is not None:
            self._emit("move", obs.cursor_px)
        if obs.pinch_event == "down" and obs.cursor_px is not None:
            self._pending = _Pending(t_down_ms=obs.now_ms, pos_down=obs.cursor_px,
                                     pending_click=(self._pending.pending_click if self._pending else None),
                                     pending_click_t_ms=(self._pending.pending_click_t_ms if self._pending else None))
            self.state = State.PINCH_PENDING

    def _in_pinch_pending(self, obs: Observation) -> None:
        assert self._pending is not None
        if self._lost(obs):
            # Discard pending pinch cleanly.
            self._pending = None
            self.state = State.ACTIVE
            return
        if obs.pinch_event == "up":
            # Any pinch-release that didn't become a drag is a click. The
            # 180ms window only decides pinch-vs-drag, not click-vs-nothing.
            moved = self._moved_since_down(obs.cursor_px)
            if not moved:
                pos = obs.cursor_px or self._pending.pos_down
                if self._pending.pending_click is not None:
                    self._emit("double_click", pos)
                    self._pending.pending_click = None
                    self._pending.pending_click_t_ms = None
                else:
                    self._pending.pending_click = pos
                    self._pending.pending_click_t_ms = obs.now_ms
            self.state = State.ACTIVE
            return
        # Still pinching...
        if obs.cursor_px is not None:
            self._emit("move", obs.cursor_px)
        # Promote to DRAGGING as soon as motion exceeds the threshold, even
        # within the 180ms window. Waiting for the window to expire just
        # makes dragging feel laggy.
        if self._moved_since_down(obs.cursor_px):
            origin = self._pending.pos_down
            self._drag_origin = origin
            self._emit("drag_start", origin)
            self.state = State.DRAGGING

    def _in_dragging(self, obs: Observation) -> None:
        if obs.fist or self._lost(obs):
            # Cancel: return to origin.
            origin = self._drag_origin or (self._pending.pos_down if self._pending else (0.0, 0.0))
            self._emit("drag_cancel", origin)
            self._cleanup_after_drag()
            self.state = State.PAUSED if obs.fist or not obs.hand_present else State.ACTIVE
            return
        if obs.pinch_event == "up":
            pos = obs.cursor_px or (self._drag_origin or (0.0, 0.0))
            self._emit("drag_end", pos)
            self._cleanup_after_drag()
            self.state = State.ACTIVE
            return
        if obs.cursor_px is not None:
            self._emit("drag_move", obs.cursor_px)

    def _in_paused(self, obs: Observation) -> None:
        if obs.open_palm and obs.hand_present:
            if self._palm_since_ms is None:
                self._palm_since_ms = obs.now_ms
            elif (obs.now_ms - self._palm_since_ms) >= self.open_palm_hold_ms:
                self.state = State.ACTIVE
                self._palm_since_ms = None
                self._emit("activate")
        else:
            self._palm_since_ms = None

    # ----- utils -----
    def _moved_since_down(self, cur: Optional[tuple[float, float]]) -> bool:
        if cur is None or self._pending is None:
            return False
        dx = cur[0] - self._pending.pos_down[0]
        dy = cur[1] - self._pending.pos_down[1]
        return (dx * dx + dy * dy) ** 0.5 > self.drag_min_px

    def _cleanup_after_drag(self) -> None:
        self._pending = None
        self._drag_origin = None
