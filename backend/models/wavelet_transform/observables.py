"""
observables.py — scalogram, global spectrum, band variance, slope, shock index.
================================================================================
All statistics use ONLY COI-valid cells. Power is normalised P = |W|^2/sigma^2;
the ridge uses the Liu (2007) rectified power R = P/s_j.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from .significance import band_average, global_spectrum, pointwise_thresholds


def scalogram(big_w, sigma2: float, scales) -> Tuple[np.ndarray, np.ndarray]:
    """(P, R): normalised power |W|^2/sigma^2 and rectified R = P/s_j."""
    big_w = np.asarray(big_w, dtype=np.complex128)
    scales = np.asarray(scales, dtype=np.float64)
    power = np.abs(big_w) ** 2 / sigma2
    rectified = power / scales[:, None]
    return power, rectified


def local_slope(power, valid, scales,
                min_scales: int = 8) -> List[Optional[float]]:
    """beta(n): OLS slope of ln P_{j,n} vs log2 s_j over valid scales.

    Descriptive only (CWT scales are correlated, so no standard errors). None
    when fewer than `min_scales` (one octave) valid scales at time n.
    """
    power = np.asarray(power, dtype=np.float64)
    valid = np.asarray(valid, dtype=bool)
    log2s = np.log2(np.asarray(scales, dtype=np.float64))
    n = power.shape[1]
    out: List[Optional[float]] = []
    for i in range(n):
        sel = valid[:, i] & (power[:, i] > 0)
        if int(sel.sum()) < min_scales:
            out.append(None)
            continue
        y = np.log(power[sel, i])
        xk = log2s[sel]
        slope = np.polyfit(xk, y, 1)[0]
        out.append(float(slope))
    return out


def shock_index(power, valid, thresholds95, band_2_8_series) -> Dict[str, Any]:
    """Per-time shock diagnostics.

    - significant_fraction(n): fraction of VALID scales significant at 95% at
      time n (spec definition; coarse — it plateaus under a strong shock).
    - intensity(n): sum over valid scales of the significance excess
      max(0, P_{j,n}/thr95_j - 1). Continuous and dominated by significant
      scales, it locates the shock sharply (unique argmax).
    - band_2_8_zscore(n): robust z-score (median / MAD over valid times) of the
      2-8 day band variance.
    """
    power = np.asarray(power, dtype=np.float64)
    valid = np.asarray(valid, dtype=bool)
    thr = np.asarray(thresholds95, dtype=np.float64)
    n = power.shape[1]
    frac: List[Optional[float]] = []
    intensity: List[Optional[float]] = []
    for i in range(n):
        sel = valid[:, i]
        n_v = int(sel.sum())
        if n_v == 0:
            frac.append(None)
            intensity.append(None)
            continue
        ratio = power[sel, i] / thr[sel]
        frac.append(float(np.mean(ratio >= 1.0)))
        intensity.append(float(np.sum(np.maximum(0.0, ratio - 1.0))))

    band = np.array([np.nan if v is None else v for v in band_2_8_series])
    finite = np.isfinite(band)
    z = [None] * n
    if finite.sum() >= 2:
        med = float(np.median(band[finite]))
        mad = float(np.median(np.abs(band[finite] - med)))
        if mad > 0:
            scale = 1.4826 * mad
            for i in range(n):
                if finite[i]:
                    z[i] = float((band[i] - med) / scale)
    return {"significant_fraction": frac, "intensity": intensity,
            "band_2_8_zscore": z}


def band_variances(big_w, scales, periods, valid, background, sigma2: float,
                   bands, dt: float = 1.0, dj: float = 0.125,
                   omega0: float = 6.0) -> Dict[str, Any]:
    """Scale-averaged variance in time for each (lo, hi)-day period band."""
    out: Dict[str, Any] = {}
    for lo, hi in bands:
        out[f"{int(lo)}-{int(hi)}"] = band_average(
            big_w, scales, valid, background, periods, (lo, hi),
            sigma2, dt, dj, omega0)
    return out


def global_spectrum_observable(power, valid, background, scales,
                               dt: float = 1.0):
    """Time-averaged spectrum with 95/99 significance (see significance.py)."""
    return global_spectrum(power, valid, background, scales, dt)


def pointwise_significance_thresholds(background) -> Dict[str, np.ndarray]:
    """Per-scale 95/99 thresholds on |W|^2/sigma^2 (chi-square, 2 dof)."""
    return pointwise_thresholds(background)
