"""
scales.py — dyadic scale grid and scale ↔ period ↔ frequency conversions.
================================================================================
    s₀    = 2δt/λ_F
    s_max = N δt/(2√2)
    δj    = 1/8   (default)
    J     = ⌊log₂(s_max/s₀)/δj⌋,   s_j = s₀·2^{j δj},  j = 0…J

With N = 504, δj = 1/8 this yields 53 scales (j = 0…52). Period P = λ_F·s.
"""

from __future__ import annotations

import numpy as np

from .morlet import OMEGA0_DEFAULT, fourier_factor


def smallest_scale(dt: float = 1.0, omega0: float = OMEGA0_DEFAULT) -> float:
    return 2.0 * dt / fourier_factor(omega0)


def largest_scale(n: int, dt: float = 1.0) -> float:
    return n * dt / (2.0 * np.sqrt(2.0))


def make_scales(n: int, dt: float = 1.0, dj: float = 0.125,
                omega0: float = OMEGA0_DEFAULT) -> np.ndarray:
    """Dyadic scale vector s_j = s₀·2^{j δj}, j = 0…J."""
    s0 = smallest_scale(dt, omega0)
    s_max = largest_scale(n, dt)
    if s_max <= s0:
        return np.array([s0])
    big_j = int(np.floor(np.log2(s_max / s0) / dj))
    j = np.arange(big_j + 1)
    return s0 * 2.0 ** (j * dj)


def scale_to_period(scales, omega0: float = OMEGA0_DEFAULT) -> np.ndarray:
    return fourier_factor(omega0) * np.asarray(scales, dtype=np.float64)


def period_to_scale(periods, omega0: float = OMEGA0_DEFAULT) -> np.ndarray:
    return np.asarray(periods, dtype=np.float64) / fourier_factor(omega0)


def scale_to_frequency(scales, omega0: float = OMEGA0_DEFAULT) -> np.ndarray:
    return 1.0 / scale_to_period(scales, omega0)
