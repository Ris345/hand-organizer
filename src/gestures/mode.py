"""Mode-switch FSM: toggle between cursor mode and keyboard mode.

Enter keyboard mode: both hands show an open palm continuously for
`enter_hold_ms`. Exit back to cursor mode: either hand shows a fist for
`exit_hold_ms`. The two modes are mutually exclusive.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


Mode = Literal["cursor", "keyboard"]


@dataclass
class ModeSwitch:
    enter_hold_ms: int
    exit_hold_ms: int
    # How long the "target" mode must persist before we switch.
    # Asymmetric so entering keyboard is snappy but a transient one-hand
    # loss (very common while typing) doesn't kick you back to cursor.
    flicker_grace_ms: int = 200          # back-compat default
    enter_debounce_ms: int | None = None  # falls back to flicker_grace_ms
    exit_debounce_ms: int | None = None   # falls back to flicker_grace_ms
    mode: Mode = "cursor"
    _enter_since_ms: float | None = None
    _enter_last_ok_ms: float | None = None
    _exit_since_ms: float | None = None
    _exit_last_ok_ms: float | None = None

    def step(self, *, now_ms: float, left_present: bool, right_present: bool
             ) -> Mode:
        """Two hands → keyboard; fewer → cursor.

        `flicker_grace_ms` applies to BOTH directions: a brief loss or
        appearance of a hand doesn't flap the mode.
        """
        two_hands = left_present and right_present
        target: Mode = "keyboard" if two_hands else "cursor"
        if target == self.mode:
            self._enter_since_ms = None
            self._exit_since_ms = None
            return self.mode

        # Transition pending: require `flicker_grace_ms` of consistent
        # target before switching, to absorb one-frame dropouts.
        enter_ms = self.enter_debounce_ms if self.enter_debounce_ms is not None else self.flicker_grace_ms
        exit_ms = self.exit_debounce_ms if self.exit_debounce_ms is not None else self.flicker_grace_ms
        if target == "keyboard":
            self._exit_since_ms = None
            if self._enter_since_ms is None:
                self._enter_since_ms = now_ms
            elif (now_ms - self._enter_since_ms) >= enter_ms:
                self.mode = "keyboard"
                self._enter_since_ms = None
        else:
            self._enter_since_ms = None
            if self._exit_since_ms is None:
                self._exit_since_ms = now_ms
            elif (now_ms - self._exit_since_ms) >= exit_ms:
                self.mode = "cursor"
                self._exit_since_ms = None
        return self.mode

    def progress(self, now_ms: float) -> float:
        """0..1 progress of the pending transition, for progress UI."""
        grace = max(1, self.flicker_grace_ms)
        if self.mode == "cursor" and self._enter_since_ms is not None:
            return min(1.0, (now_ms - self._enter_since_ms) / grace)
        if self.mode == "keyboard" and self._exit_since_ms is not None:
            return min(1.0, (now_ms - self._exit_since_ms) / grace)
        return 0.0
