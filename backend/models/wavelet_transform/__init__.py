"""
wavelet_transform — Morlet CWT via FFT (Torrence & Compo 1998). Pure math, no
I/O; the OHLCV plumbing lives in services/wavelet_service.py.

Block 1 exposes the FFT core (morlet/scales/cwt); COI/significance/observables
(block 2) and ridge + run_wavelet_analysis (block 3) are layered on top.
"""

from .morlet import (
    OMEGA0_DEFAULT,
    PSI0_ZERO,
    c_delta,
    c_energy,
    fourier_factor,
    morlet_ft,
    morlet_time,
)
from .scales import (
    make_scales, scale_to_period, period_to_scale, scale_to_frequency,
)
from .cwt import cwt, icwt, wavelet_variance, next_pow2_pad

__all__ = [
    "OMEGA0_DEFAULT", "PSI0_ZERO", "c_delta", "c_energy", "fourier_factor",
    "morlet_ft", "morlet_time", "make_scales", "scale_to_period",
    "period_to_scale", "scale_to_frequency", "cwt", "icwt", "wavelet_variance",
    "next_pow2_pad",
]
