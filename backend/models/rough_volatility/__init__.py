"""
rough_volatility — Hurst exponents of returns and of log-volatility via the
Morlet CWT of models.wavelet_transform. Pure math, no I/O; the OHLCV
plumbing lives in services/rough_volatility_service.py.

Prices are NEVER modelled as fBM (Rogers 1997): both exponents are estimated
on INCREMENTS — H_ret on log-returns, H_vol on first differences of the
estimated log-volatility (range-based proxy, see proxies.py).

run_rough_volatility() is the JSON-serialisable entry point: global and
trailing H_ret / H_vol (three proxy-noise variants for H_vol), causal regime
alarms with their minimum detectable deviation, fractional metrics,
diagnostics, caveats and warnings.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np

from .proxies import (
    PROXIES, PARKINSON, GARMAN_KLASS, ROGERS_SATCHELL, proxy_variance,
    log_vol_proxy, proxy_increments, proxy_noise, proxy_noise_sd,
    ewma_standardize, EWMA_BURN_IN,
)
from .fgn import (
    fft_grid, fgn_spectrum, fgn_spectrum_on_grid, fgn_autocov,
    circulant_eigenvalues, davies_harte,
)
from .response import H_GRID, response_tables
from .estimators import (
    NOISE_NONE, NOISE_THEORETICAL, NOISE_FREE, MODE_TRAILING, MODE_CENTERED,
    DEFAULT_DJ, estimate_hurst, estimate_hurst_local,
)
from .regimes import (
    ALARM_CALIBRATION, H_REF_RET, M_DEFAULT, Z_IN_DEFAULT, Z_OUT_DEFAULT,
    calibrate_alarm, detect_regimes, h_vol_reference,
    minimum_detectable_deviation, z_scores,
)
from .metrics import horizon_factors, vol_of_vol

__all__ = [
    "PROXIES", "PARKINSON", "GARMAN_KLASS", "ROGERS_SATCHELL",
    "proxy_variance", "log_vol_proxy", "proxy_increments", "proxy_noise",
    "proxy_noise_sd", "ewma_standardize", "fft_grid", "fgn_spectrum",
    "fgn_spectrum_on_grid", "fgn_autocov", "circulant_eigenvalues",
    "davies_harte", "H_GRID", "response_tables", "estimate_hurst",
    "estimate_hurst_local", "calibrate_alarm", "detect_regimes",
    "horizon_factors", "vol_of_vol", "run_rough_volatility", "TOP_KEYS",
    "CAVEATS",
]

MIN_EXTRA_DAYS = 252
TOP_KEYS = ("status", "reason", "params", "n_days", "H_ret", "H_vol",
            "regimes", "mdd", "metrics", "diagnostics", "caveats",
            "warnings")

CAVEATS = [
    "Rough volatility concerns LOG-VOLATILITY, not prices: prices are never "
    "modelled as fBM; H_ret is estimated on log-returns and H_vol on the "
    "increments of the estimated log-volatility.",
    "The range proxy's measurement noise adds a differenced white noise to "
    "the log-volatility increments and produces spurious roughness; H_vol "
    "with noise='none' is therefore a diagnostic only.",
    "With daily data and a low signal-to-noise ratio H_vol is not "
    "identifiable (SE > 0.10 or sqrt(A)/sigma_eps < 0.5): such points never "
    "raise alarms and the vol-of-vol is null.",
    "Wavelet estimates refer to windows (trailing [t-W+1, t], or a Gaussian "
    "kernel of sd W/4 when centered), not to instants; a regime change is "
    "seen with a delay of up to ~W days.",
]

_DEFAULTS: Dict[str, Any] = {
    "proxy": PARKINSON,
    "nsteps_intraday": 390,
    "noise": NOISE_THEORETICAL,
    "window": 126,
    "mode": MODE_TRAILING,
    "standardize_returns": False,
    "z_in": Z_IN_DEFAULT,
    "m": M_DEFAULT,
    "z_out": Z_OUT_DEFAULT,
}


def _clean(obj: Any) -> Any:
    """JSON-safe recursion: numpy -> python, NaN/Inf -> None."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return _clean(obj.tolist())
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return f if np.isfinite(f) else None
    return obj


def _payload(status: str, reason: Optional[str], params: Dict[str, Any],
             n_days: int, warnings: List[str], **parts: Any) -> Dict[str, Any]:
    out = {k: None for k in TOP_KEYS}
    out.update({"status": status, "reason": reason, "params": params,
                "n_days": n_days, "caveats": list(CAVEATS),
                "warnings": warnings})
    out.update(parts)
    return _clean(out)


def _degraded(reason: str, params: Dict[str, Any],
              n_days: int) -> Dict[str, Any]:
    return _payload("degraded", reason, params, n_days, [reason])


def _on_days(values, days, n: int, dtype=np.float64) -> np.ndarray:
    """Scatter per-increment values onto the day axis (length n)."""
    out = (np.zeros(n, dtype=bool) if dtype is bool
           else np.full(n, np.nan, dtype=dtype))
    out[days] = values
    return out


def _local_block(loc: Dict[str, Any], days, n: int,
                 with_ident: bool) -> Dict[str, Any]:
    block = {"H": _on_days(loc["H"], days, n),
             "se": _on_days(loc["se"], days, n),
             "window": loc["window"], "mode": loc["mode"],
             "noise": loc["noise"], "scales": loc["scales"]}
    if with_ident:
        block["identifiable"] = _on_days(loc["identifiable"], days, n, bool)
        block["snr"] = _on_days(loc["snr"], days, n)
    return block


def _regime_block(z, h, h_ref, params, extra=None) -> Dict[str, Any]:
    reg = detect_regimes(z, params["z_in"], params["m"], params["z_out"], h)
    out = {"h_ref": h_ref, "z": z, "state": reg["state"],
           "alarms": reg["alarms"], "segments": reg["segments"],
           "open_regime": reg["open_regime"]}
    out.update(extra or {})
    return out


def run_rough_volatility(open_, high, low, close,
                         params: Optional[Dict[str, Any]] = None
                         ) -> Dict[str, Any]:
    """Rough-volatility analysis of daily OHLC. Pure and JSON-serialisable.

    params: proxy ("parkinson" | "garman_klass" | "rogers_satchell"),
    nsteps_intraday (390), noise for the local H_vol ("theoretical" |
    "none"), window (126), mode ("trailing" | "centered"; regimes always use
    the causal trailing estimates), standardize_returns (EWMA, causal),
    z_in / m / z_out (alarm thresholds; calibrated defaults).
    Degraded payload (same keys) with fewer than 252 + W valid days or
    non-finite input.
    """
    p = dict(_DEFAULTS)
    if params:
        p.update({k: v for k, v in params.items() if v is not None})
    p["window"] = int(p["window"])
    p["m"] = int(p["m"])
    p["nsteps_intraday"] = int(p["nsteps_intraday"])
    p["standardize_returns"] = bool(p["standardize_returns"])
    arrays = [np.asarray(v, dtype=np.float64).ravel()
              for v in (open_, high, low, close)]
    n = int(arrays[3].size)
    if p["proxy"] not in PROXIES:
        return _degraded(f"unknown proxy {p['proxy']!r}", p, n)
    if p["noise"] not in (NOISE_THEORETICAL, NOISE_NONE):
        return _degraded("noise must be 'theoretical' or 'none' for the "
                         "local H_vol ('free' is a global diagnostic)", p, n)
    if p["mode"] not in (MODE_TRAILING, MODE_CENTERED):
        return _degraded(f"unknown mode {p['mode']!r}", p, n)
    if any(a.size != n for a in arrays):
        return _degraded("open/high/low/close lengths differ", p, n)
    if not all(np.all(np.isfinite(a)) for a in arrays):
        return _degraded("input contains non-finite values", p, n)
    if np.any(arrays[3] <= 0):
        return _degraded("close prices must be positive", p, n)

    w = p["window"]
    need = MIN_EXTRA_DAYS + w
    pr = log_vol_proxy(*arrays, proxy=p["proxy"])
    inc = proxy_increments(pr["y"], pr["valid"])
    n_valid = int(pr["valid"].sum())
    r = np.diff(np.log(arrays[3]))
    ret_days = np.arange(1, n)
    if p["standardize_returns"]:
        r = ewma_standardize(r)[EWMA_BURN_IN:]
        ret_days = ret_days[EWMA_BURN_IN:]
    if n_valid < need or min(r.size, inc["dy"].size) < need - 1:
        return _degraded(
            f"insufficient data: {n_valid} valid days, {r.size} returns, "
            f"{inc['dy'].size} increments (need {need} valid days)", p, n)

    warnings: List[str] = []
    noise_mean, sigma_eps = proxy_noise(p["proxy"], p["nsteps_intraday"])
    sig_local = sigma_eps if p["noise"] == NOISE_THEORETICAL else None
    dy, vol_days = inc["dy"], inc["t_index"]

    ret_global = estimate_hurst(r, NOISE_NONE)
    ret_tr = estimate_hurst_local(r, w, MODE_TRAILING, NOISE_NONE)
    vol_global = {
        NOISE_THEORETICAL: estimate_hurst(dy, NOISE_THEORETICAL, sigma_eps),
        NOISE_FREE: estimate_hurst(dy, NOISE_FREE),
        NOISE_NONE: estimate_hurst(dy, NOISE_NONE),
    }
    vol_tr = estimate_hurst_local(dy, w, MODE_TRAILING, p["noise"],
                                  sig_local)
    ret_c = vol_c = None
    if p["mode"] == MODE_CENTERED:
        ret_c = _local_block(estimate_hurst_local(r, w, MODE_CENTERED),
                             ret_days, n, False)
        vol_c = _local_block(
            estimate_hurst_local(dy, w, MODE_CENTERED, p["noise"],
                                 sig_local), vol_days, n, True)

    ret_block = _local_block(ret_tr, ret_days, n, False)
    vol_block = _local_block(vol_tr, vol_days, n, True)

    # regimes (trailing only, causal)
    z_ret = z_scores(ret_block["H"], ret_block["se"], H_REF_RET)
    ref = h_vol_reference(vol_block["H"], vol_block["identifiable"])
    z_vol = z_scores(vol_block["H"], vol_block["se"], ref["h_ref"],
                     vol_block["identifiable"])
    if ref["ref_end"] is not None:
        z_vol[:ref["ref_end"] + 1] = np.nan
    if ref["h_ref"] is None:
        warnings.append("H_vol alarms disabled: no identifiable trailing "
                        "estimate in the 252-day reference period")
    regimes = {
        "thresholds": {"z_in": p["z_in"], "m": p["m"], "z_out": p["z_out"]},
        "calibration": dict(ALARM_CALIBRATION),
        "H_ret": _regime_block(z_ret, ret_block["H"], H_REF_RET, p),
        "H_vol": _regime_block(z_vol, vol_block["H"], ref["h_ref"], p,
                               {"ref_end": ref["ref_end"],
                                "n_ref": ref["n_ref"]}),
    }
    mdd = {
        "window": w, "z_in": p["z_in"],
        "H_ret": minimum_detectable_deviation(ret_block["se"], p["z_in"]),
        "H_vol": minimum_detectable_deviation(
            vol_block["se"], p["z_in"], vol_block["identifiable"]),
    }
    vt = vol_global[NOISE_THEORETICAL]
    metrics = {
        "horizon_factor": horizon_factors(ret_global["H"], ret_global["se"]),
        "vol_of_vol": vol_of_vol(vt["A"], vt["H"], vt["identifiable"]),
    }

    if pr["invalid_days"]:
        warnings.append(f"{len(pr['invalid_days'])} invalid proxy day(s) "
                        "excluded (no interpolation)")
    if inc["breaks"]:
        warnings.append(f"log-volatility increments skip {len(inc['breaks'])}"
                        " break(s) around invalid days")
    if not vt["identifiable"]:
        warnings.append(
            f"H_vol (theoretical) not identifiable: SE={vt['se']:.3f}, "
            f"SNR={vt['snr']:.2f}; vol-of-vol is null")
    for name, est in (("H_ret", ret_global), ("H_vol (theoretical)", vt)):
        if est.get("at_boundary"):
            warnings.append(f"{name} global estimate at the H-grid boundary")
    frac_id = float(np.mean(vol_tr["identifiable"][w - 1:]))
    if frac_id < 0.5:
        warnings.append(f"only {100 * frac_id:.0f}% of trailing H_vol "
                        "points are identifiable")

    diagnostics = {
        "dj": DEFAULT_DJ, "n_valid_days": n_valid,
        "n_returns": int(r.size), "n_increments": int(dy.size),
        "excluded_days": pr["invalid_days"],
        "increment_breaks": inc["breaks"],
        "sigma_eps": sigma_eps, "proxy_noise_mean": noise_mean,
        "scales_H_ret_global": {"n_scales": ret_global.get("n_scales"),
                                "range": ret_global.get("scale_range"),
                                "n_cells": ret_global.get("n_cells")},
        "scales_H_vol_global": {"n_scales": vt.get("n_scales"),
                                "range": vt.get("scale_range"),
                                "n_cells": vt.get("n_cells")},
        "scales_trailing": ret_tr["scales"],
        "trailing_identifiable_fraction_H_vol": frac_id,
    }
    return _payload(
        "ok", None, p, n, warnings,
        H_ret={"global": ret_global, "trailing": ret_block,
               "centered": ret_c, "standardized": p["standardize_returns"],
               "noise": NOISE_NONE},
        H_vol={"global": vol_global, "trailing": vol_block,
               "centered": vol_c, "proxy": p["proxy"]},
        regimes=regimes, mdd=mdd, metrics=metrics, diagnostics=diagnostics)
