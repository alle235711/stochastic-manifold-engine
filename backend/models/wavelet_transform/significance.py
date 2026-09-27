"""
significance.py — AR(1) null, exact filter-response background, chi-square.
================================================================================
The pointwise wavelet power |W|^2/sigma^2 is chi-square (2 dof) distributed
with per-scale mean E_j (the "background"). Two backgrounds are provided:

  * EXACT (default): E_j = (1/N_pad) sum_k |psihat(s_j w_k)|^2 * S_k, the true
    response of the wavelet filter to the AR(1) spectrum S_k on the FFT grid.
    For white noise E_j ~ 1 in the interior but E0 ~ 0.55, E1 ~ 0.82, E2 ~ 0.96
    at the smallest scales (Nyquist truncation).
  * CLASSIC (T&C eq. 16, cross-check):
    B_j = (1-a^2)/(1+a^2-2a cos(2 pi dt/P_j)).

CAVEATS (returned in the payload): the test is POINTWISE (~5% / ~1% false
positives by construction, no multiple-testing correction), and the Gaussian
AR(1) null ignores volatility clustering, so "significant" means a local excess
of variance, not a genuine oscillation.
"""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
from scipy.stats import chi2

from .cwt import _angular_frequencies
from .morlet import GAMMA, DELTA_J0, c_energy, morlet_ft

POINTWISE_CAVEAT = (
    "Significance is POINTWISE: ~5% (95%) / ~1% (99%) of valid cells exceed "
    "the threshold by construction, with no correction for multiple testing "
    "across the ~J*N cells."
)
AR1_CAVEAT = (
    "The null is a Gaussian AR(1) process; it ignores volatility clustering, "
    "so 'significant' means a local excess of variance, not necessarily a "
    "genuine oscillation."
)


def estimate_ar1(x) -> float:
    """Torrence & Compo AR(1) coefficient a = (a1 + sqrt(a2))/2, clipped.

    a1, a2 are the lag-1 and lag-2 autocorrelations of the demeaned series. If
    a2 < 0 use a1 alone. a is clipped to [-0.95, 0.95].
    """
    x = np.asarray(x, dtype=np.float64)
    xd = x - x.mean()
    denom = np.sum(xd * xd)
    if denom <= 0:
        return 0.0
    a1 = np.sum(xd[1:] * xd[:-1]) / denom
    a2 = np.sum(xd[2:] * xd[:-2]) / denom
    alpha = a1 if a2 < 0 else 0.5 * (a1 + np.sqrt(a2))
    return float(np.clip(alpha, -0.95, 0.95))


def ar1_spectrum(alpha: float, omega, dt: float = 1.0) -> np.ndarray:
    """AR(1) power spectrum S_k = (1-a^2)/(1+a^2-2a cos(w_k dt))."""
    omega = np.asarray(omega, dtype=np.float64)
    return (1.0 - alpha ** 2) / (
        1.0 + alpha ** 2 - 2.0 * alpha * np.cos(omega * dt))


def expected_power(scales, n_pad: int, spectrum_on_grid, dt: float = 1.0,
                   omega0: float = 6.0) -> np.ndarray:
    """Exact filter response E_j = (1/N_pad) sum_k |psihat(s_j w_k)|^2 S_k.

    E_j is the expected |W_n(s_j)|^2 of the cwt() of a stationary series
    with spectrum S_k (variance = mean of S_k over the grid), at interior
    cells. The grid is the one cwt() uses: w_k = _angular_frequencies(N_pad,
    dt), N_pad = meta["N_pad"]. spectrum_on_grid is used as given, either
    one spectrum (N_pad,) -> E (J,) or a stack (M, N_pad) -> E (M, J).
    """
    scales = np.asarray(scales, dtype=np.float64)
    s_k = np.asarray(spectrum_on_grid, dtype=np.float64)
    if s_k.shape[-1] != n_pad:
        raise ValueError(f"spectrum has {s_k.shape[-1]} points, grid has "
                         f"N_pad={n_pad}")
    omega = _angular_frequencies(n_pad, dt)
    e = np.empty(s_k.shape[:-1] + (scales.size,))
    for j, s in enumerate(scales):
        psi2 = (2.0 * np.pi * s / dt) * morlet_ft(s * omega, omega0) ** 2
        e[..., j] = np.sum(psi2 * s_k, axis=-1) / n_pad
    return e


def background_exact(scales, omega, alpha: float, dt: float = 1.0,
                     omega0: float = 6.0) -> np.ndarray:
    """E_j = (1/N_pad) sum_k |psihat(s_j w_k)|^2 S_k (S_k mean-1)."""
    omega = np.asarray(omega, dtype=np.float64)
    s_k = ar1_spectrum(alpha, omega, dt)
    s_k = s_k / np.mean(s_k)
    return expected_power(scales, omega.size, s_k, dt=dt, omega0=omega0)


def background_classic(scales, alpha: float, periods,
                       dt: float = 1.0) -> np.ndarray:
    """Torrence & Compo eq. 16: B_j = (1-a^2)/(1+a^2-2a cos(2 pi dt/P_j))."""
    periods = np.asarray(periods, dtype=np.float64)
    return (1.0 - alpha ** 2) / (
        1.0 + alpha ** 2 - 2.0 * alpha * np.cos(2.0 * np.pi * dt / periods))


def pointwise_thresholds(background: np.ndarray) -> Dict[str, np.ndarray]:
    """Per-scale 95%/99% thresholds on |W|^2/sigma^2 (chi-square, 2 dof)."""
    bg = np.asarray(background, dtype=np.float64)
    return {
        "threshold95": bg * chi2.ppf(0.95, 2) / 2.0,
        "threshold99": bg * chi2.ppf(0.99, 2) / 2.0,
    }


def global_spectrum(power_norm, valid, background, scales, dt: float = 1.0):
    """Time-averaged (global) spectrum over valid cells, with 95/99 thresholds.

    power_norm = |W|^2/sigma^2 (J x N). Returns the mean over valid times per
    scale, the dof nu_j = 2 sqrt(1 + (n_a dt/(gamma s_j))^2), and thresholds
    E_j * chi2_{nu,p}/nu.
    """
    power_norm = np.asarray(power_norm, dtype=np.float64)
    valid = np.asarray(valid, dtype=bool)
    bg = np.asarray(background, dtype=np.float64)
    scales = np.asarray(scales, dtype=np.float64)
    j1 = scales.size
    gws = np.full(j1, np.nan)
    nu = np.zeros(j1)
    thr95 = np.full(j1, np.nan)
    thr99 = np.full(j1, np.nan)
    for j in range(j1):
        sel = valid[j]
        n_a = int(sel.sum())
        if n_a == 0:
            continue
        gws[j] = float(np.mean(power_norm[j, sel]))
        nu[j] = 2.0 * np.sqrt(1.0 + (n_a * dt / (GAMMA * scales[j])) ** 2)
        thr95[j] = bg[j] * chi2.ppf(0.95, nu[j]) / nu[j]
        thr99[j] = bg[j] * chi2.ppf(0.99, nu[j]) / nu[j]
    return {"global_power": gws, "dof": nu,
            "threshold95": thr95, "threshold99": thr99}


def _band_indices(periods, p_lo: float, p_hi: float) -> np.ndarray:
    periods = np.asarray(periods, dtype=np.float64)
    return np.where((periods >= p_lo) & (periods <= p_hi))[0]


def band_average(big_w, scales, valid, background, periods, band,
                 sigma2: float, dt: float = 1.0, dj: float = 0.125,
                 omega0: float = 6.0) -> Dict[str, Any]:
    """Scale-averaged power over a period band (T&C eq. 24-26 with C_energy).

    W_bar^2_n = (dj dt / C_energy) sum_{j in band} |W_n(s_j)|^2/s_j, valid at
    n only if EVERY band scale is valid at n. dof (eq. 25):
        nu = 2 navg (S_avg/S_mid) sqrt(1 + (navg dj/dj0)^2),
        S_avg = 1/sum(1/s_j),  S_mid = sqrt(s_j1 s_j2).
    Background P_bar = S_avg sum_j E_j/s_j; threshold at level p:
        sigma^2 (dj dt/C_energy) sum_j E_j/s_j * chi2_{nu,p}/nu.
    """
    big_w = np.asarray(big_w, dtype=np.complex128)
    scales = np.asarray(scales, dtype=np.float64)
    valid = np.asarray(valid, dtype=bool)
    bg = np.asarray(background, dtype=np.float64)
    idx = _band_indices(periods, band[0], band[1])
    n = big_w.shape[1]
    if idx.size == 0:
        return {"scales_index": [], "series": [None] * n,
                "threshold95": None, "threshold99": None, "n_scales": 0}

    ce = c_energy(omega0)
    s_band = scales[idx]
    all_valid_n = np.all(valid[idx], axis=0)          # every band scale valid
    power = (np.abs(big_w[idx]) ** 2) / s_band[:, None]
    w_bar = (dj * dt / ce) * power.sum(axis=0)        # physical variance units

    navg = idx.size
    s_avg = 1.0 / np.sum(1.0 / s_band)
    s_mid = np.sqrt(s_band[0] * s_band[-1])
    nu = 2.0 * navg * (s_avg / s_mid) * np.sqrt(
        1.0 + (navg * dj / DELTA_J0) ** 2)
    p_bar_phys = (dj * dt / ce) * np.sum(bg[idx] / s_band)
    thr95 = sigma2 * p_bar_phys * chi2.ppf(0.95, nu) / nu
    thr99 = sigma2 * p_bar_phys * chi2.ppf(0.99, nu) / nu

    series: List[Any] = []
    for i in range(n):
        series.append(float(w_bar[i]) if all_valid_n[i] else None)
    return {
        "scales_index": idx.tolist(),
        "series": series,
        "dof": float(nu),
        "threshold95": float(thr95),
        "threshold99": float(thr99),
        "n_scales": int(navg),
    }
