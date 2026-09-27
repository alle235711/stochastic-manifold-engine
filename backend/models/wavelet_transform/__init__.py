"""
wavelet_transform — Morlet CWT via FFT (Torrence & Compo 1998). Pure math, no
I/O; the OHLCV plumbing lives in services/wavelet_service.py.

run_wavelet_analysis() is the JSON-serialisable entry point (scalogram, COI,
significance, global/band spectra, slope, shock index, ridges + diagnostics).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np

from .morlet import (
    OMEGA0_DEFAULT, PSI0_ZERO, CDELTA_TC, c_delta, c_energy, fourier_factor,
    morlet_ft, morlet_time,
)
from .scales import (
    make_scales, scale_to_period, period_to_scale, scale_to_frequency,
)
from .cwt import cwt, icwt, wavelet_variance, next_pow2_pad
from .coi import valid_mask, valid_ranges, coi_period, n_valid_per_scale
from .significance import (
    estimate_ar1, background_exact, expected_power, pointwise_thresholds,
    global_spectrum, POINTWISE_CAVEAT, AR1_CAVEAT,
)
from .observables import scalogram, local_slope, shock_index, band_variances
from .ridge import extract_ridges, RIDGE_CAVEAT

__all__ = [
    "OMEGA0_DEFAULT", "PSI0_ZERO", "CDELTA_TC", "c_delta", "c_energy",
    "fourier_factor", "morlet_ft", "morlet_time", "make_scales",
    "scale_to_period", "period_to_scale", "scale_to_frequency", "cwt", "icwt",
    "wavelet_variance", "next_pow2_pad", "expected_power",
    "run_wavelet_analysis",
]

MIN_POINTS = 128
DEFAULT_BANDS = [(2, 8), (8, 32), (32, 128)]

_DEFAULTS = {
    "series_mode": "returns",
    "dj": 0.125,
    "omega0": 6.0,
    "n_ridges": 1,
    "kappa": 1.0,
    "bands": DEFAULT_BANDS,
}


def _sig6(v: float) -> Optional[float]:
    """Round to 6 significant figures; non-finite -> None."""
    f = float(v)
    if not np.isfinite(f):
        return None
    if f == 0.0:
        return 0.0
    from math import floor, log10
    digits = 6 - int(floor(log10(abs(f)))) - 1
    return round(f, digits)


def _clean(obj: Any) -> Any:
    """JSON-safe recursion: numpy -> python, NaN/Inf -> None."""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return None if not np.isfinite(f) else f
    if isinstance(obj, np.ndarray):
        return _clean(obj.tolist())
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    return obj


def _degraded(reason: str) -> Dict[str, Any]:
    return {"status": "degraded", "reason": reason, "warnings": [reason],
            "scales": None, "periods": None, "power": None, "ridges": [],
            "diagnostics": None, "caveats": []}


def run_wavelet_analysis(
    series, dt: float = 1.0,
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Full Morlet-CWT analysis of a 1-D series. Pure and JSON-serialisable.

    params: series_mode ("returns"|"abs_returns"), dj, omega0 (must be 6),
    n_ridges (<=3), kappa, bands. Returns a degraded payload if N < 128 or the
    series is not finite.
    """
    p = dict(_DEFAULTS)
    if params:
        p.update({k: v for k, v in params.items() if v is not None})
    if float(p["omega0"]) != 6.0:
        return _degraded("omega0 must be 6 (only omega0=6 is supported)")

    x = np.asarray(series, dtype=np.float64).ravel()
    if x.size < MIN_POINTS:
        return _degraded(f"insufficient data: N={x.size} < {MIN_POINTS}")
    if not np.all(np.isfinite(x)):
        return _degraded("series contains non-finite values")

    omega0 = 6.0
    dj = float(p["dj"])
    mode = p["series_mode"]
    x_used = np.abs(x) if mode == "abs_returns" else x

    big_w, scales, periods, meta = cwt(x_used, dt=dt, dj=dj,
                                       series_mode="returns", omega0=omega0)
    n = meta["N"]
    sigma2 = meta["sigma2"]
    alpha = estimate_ar1(x_used)
    warnings: List[str] = []
    if abs(alpha) >= 0.9499:
        warnings.append(f"AR(1) alpha clipped to {alpha:.2f}")

    e_j = background_exact(scales, meta["omega"], alpha, dt=dt, omega0=omega0)
    thr = pointwise_thresholds(e_j)
    vm = valid_mask(scales, n, dt)
    power, _rect = scalogram(big_w, sigma2, scales)

    gs = global_spectrum(power, vm, e_j, scales, dt=dt)
    bv = band_variances(big_w, scales, periods, vm, e_j, sigma2,
                        p["bands"], dt=dt, dj=dj, omega0=omega0)
    slope = local_slope(power, vm, scales)
    band28_key = f"{int(DEFAULT_BANDS[0][0])}-{int(DEFAULT_BANDS[0][1])}"
    band28_series = bv.get(band28_key, {}).get("series", [None] * n)
    shock = shock_index(power, vm, thr["threshold95"], band28_series)
    ridges = extract_ridges(big_w, scales, vm, sigma2,
                            thr["threshold95"], thr["threshold99"],
                            n_ridges=int(p["n_ridges"]),
                            kappa=float(p["kappa"]), dt=dt, omega0=omega0)

    # diagnostics
    var_window = wavelet_variance(big_w, scales, dt=dt, dj=dj) / sigma2
    ce = c_energy(omega0)
    var_ext = (dj * dt / (ce * n)) * np.sum(
        np.abs(meta["W_ext"]) ** 2 / scales[:, None]) / sigma2
    xr = icwt(big_w, scales, dt=dt, dj=dj)
    xd = x_used - x_used.mean()
    recon_err = float(np.sqrt(np.sum((xr - xd) ** 2) / np.sum(xd ** 2)))

    result = {
        "status": "ok",
        "series_mode": mode,
        "scales": scales.tolist(),
        "periods": periods.tolist(),
        "power": [[_sig6(v) for v in row] for row in power],
        "coi_period": coi_period(n, dt, omega0).tolist(),
        "valid_range": valid_ranges(scales, n, dt),
        "threshold95": thr["threshold95"].tolist(),
        "threshold99": thr["threshold99"].tolist(),
        "global_spectrum": {
            "power": gs["global_power"],
            "dof": gs["dof"],
            "threshold95": gs["threshold95"],
            "threshold99": gs["threshold99"],
        },
        "band_variance": bv,
        "local_slope": slope,
        "shock_index": shock,
        "ridges": ridges,
        "diagnostics": {
            "N": int(n),
            "N_pad": int(meta["N_pad"]),
            "J": int(scales.size),
            "s0": float(scales[0]),
            "s_max": float(scales[-1]),
            "C_delta": c_delta(omega0),
            "C_energy": ce,
            "C_delta_TC_reference": CDELTA_TC,
            "alpha": alpha,
            "variance_captured_window": var_window,
            "variance_captured_extended": var_ext,
            "reconstruction_error": recon_err,
            "n_valid_per_scale": n_valid_per_scale(scales, n, dt).tolist(),
        },
        "caveats": [POINTWISE_CAVEAT, AR1_CAVEAT, RIDGE_CAVEAT],
        "warnings": warnings,
    }
    return _clean(result)
