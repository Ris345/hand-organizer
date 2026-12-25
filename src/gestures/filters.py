"""One Euro filter — low-lag smoothing for a noisy 2D signal.

Reference: Casiez, Roussel, Vogel, "1€ Filter" (CHI 2012).
We adapt the cutoff by signal speed: still → heavy smoothing, moving → light.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


def _alpha(cutoff_hz: float, dt_s: float) -> float:
    tau = 1.0 / (2.0 * math.pi * cutoff_hz)
    return 1.0 / (1.0 + tau / dt_s)


class _LowPass:
    def __init__(self) -> None:
        self.y: float | None = None

    def filter(self, x: float, alpha: float) -> float:
        if self.y is None:
            self.y = x
        else:
            self.y = alpha * x + (1.0 - alpha) * self.y
        return self.y


@dataclass
class OneEuro:
    min_cutoff: float = 1.0
    beta: float = 0.0
    d_cutoff: float = 1.0

    def __post_init__(self) -> None:
        self._x = _LowPass()
        self._dx = _LowPass()
        self._t_prev: float | None = None
        self._x_prev: float | None = None

    def __call__(self, x: float, t_s: float) -> float:
        if self._t_prev is None:
            self._t_prev = t_s
            self._x_prev = x
            self._x.filter(x, 1.0)
            return x
        dt = max(t_s - self._t_prev, 1e-6)
        dx = (x - (self._x_prev or x)) / dt
        edx = self._dx.filter(dx, _alpha(self.d_cutoff, dt))
        cutoff = self.min_cutoff + self.beta * abs(edx)
        y = self._x.filter(x, _alpha(cutoff, dt))
        self._t_prev = t_s
        self._x_prev = x
        return y


class OneEuro2D:
    def __init__(self, min_cutoff: float, beta: float) -> None:
        self._fx = OneEuro(min_cutoff=min_cutoff, beta=beta)
        self._fy = OneEuro(min_cutoff=min_cutoff, beta=beta)

    def __call__(self, x: float, y: float, t_s: float) -> tuple[float, float]:
        return self._fx(x, t_s), self._fy(y, t_s)
