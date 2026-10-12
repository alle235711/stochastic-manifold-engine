"""
coi.py — cone of influence (edge-effect mask) for the Morlet CWT.
================================================================================
Edge effects contaminate a cell (j, n) when the wavelet at scale s_j, centred
at time n, reaches a boundary. Torrence & Compo use the e-folding time
sqrt(2)*s of the wavelet power:

    d_n       = dt * min(n, N-1-n)          (distance to the nearest border)
    s_COI(n)  = d_n / sqrt(2)
    P_COI(n)  = lam_F * s_COI(n)

A cell is VALID iff s_j <= s_COI(n). Values inside the COI are NOT zeroed; they
are flagged invalid and excluded from every statistic (global spectrum, bands,
aggregated significance, ridge, slope). For each scale the valid set is one
contiguous interval [n_start, n_end] (or None if empty).
"""

from __future__ import annotations

from typing import List, Optional

import numpy as np

from .morlet import fourier_factor


def coi_scale(n_times: int, dt: float = 1.0) -> np.ndarray:
    """s_COI(n) = dt*min(n, N-1-n)/sqrt(2) for n = 0..N-1."""
    n = np.arange(n_times)
    d = dt * np.minimum(n, n_times - 1 - n)
    return d / np.sqrt(2.0)


def coi_period(n_times: int, dt: float = 1.0,
               omega0: float = 6.0) -> np.ndarray:
    """P_COI(n) = lam_F * s_COI(n)."""
    return fourier_factor(omega0) * coi_scale(n_times, dt)


def valid_mask(scales, n_times: int, dt: float = 1.0) -> np.ndarray:
    """Boolean [J, N] mask: True where s_j <= s_COI(n) (outside the COI)."""
    scales = np.asarray(scales, dtype=np.float64)
    s_coi = coi_scale(n_times, dt)
    return scales[:, None] <= s_coi[None, :]


def valid_ranges(scales, n_times: int,
                 dt: float = 1.0) -> List[Optional[List[int]]]:
    """Per scale, the contiguous [n_start, n_end] of valid times (or None).

    Valid requires min(n, N-1-n) >= sqrt(2)*s_j/dt, i.e.
    n in [ceil(sqrt(2) s_j/dt), floor(N-1 - sqrt(2) s_j/dt)].
    """
    scales = np.asarray(scales, dtype=np.float64)
    out: List[Optional[List[int]]] = []
    for s in scales:
        half = np.sqrt(2.0) * s / dt
        n_start = int(np.ceil(half))
        n_end = int(np.floor(n_times - 1 - half))
        out.append([n_start, n_end] if n_start <= n_end else None)
    return out


def n_valid_per_scale(scales, n_times: int, dt: float = 1.0) -> np.ndarray:
    """Number of valid time points per scale (n_a(j) in the dof formulas)."""
    return valid_mask(scales, n_times, dt).sum(axis=1).astype(np.int64)
