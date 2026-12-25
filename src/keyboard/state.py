"""Shift / caps-lock / layer state machine for the virtual keyboard.

Pure logic, no UI. Three concerns:

* Layer: "alpha" or "symbols" — toggled by the "123" key.
* Shift: three states — off, one-shot (next char uppercase), caps-lock.
  - Tap shift once: off → one_shot (or one_shot → off, or caps_lock → off).
  - Tap shift twice within `double_tap_window_ms`: promote one_shot → caps_lock.
  - Any character press while in one_shot consumes the shift and returns to off.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


ShiftMode = Literal["off", "one_shot", "caps_lock"]
Layer = Literal["alpha", "symbols"]


@dataclass
class ModifierState:
    double_tap_window_ms: int
    shift: ShiftMode = "off"
    layer: Layer = "alpha"
    _last_shift_tap_ms: float | None = None

    # ----- queries -----
    @property
    def shift_active(self) -> bool:
        return self.shift in ("one_shot", "caps_lock")

    # ----- commands -----
    def tap_shift(self, now_ms: float) -> None:
        last = self._last_shift_tap_ms
        self._last_shift_tap_ms = now_ms
        if self.shift == "caps_lock":
            # Any tap exits caps lock.
            self.shift = "off"
            return
        if self.shift == "one_shot":
            # Double-tap? → caps lock. Otherwise toggle off.
            if last is not None and (now_ms - last) <= self.double_tap_window_ms:
                self.shift = "caps_lock"
            else:
                self.shift = "off"
            return
        # off → one_shot
        self.shift = "one_shot"

    def toggle_layer(self) -> None:
        self.layer = "symbols" if self.layer == "alpha" else "alpha"

    def consume_shift_after_char(self) -> None:
        """Call after typing a character. One-shot shift decays; caps stays."""
        if self.shift == "one_shot":
            self.shift = "off"
