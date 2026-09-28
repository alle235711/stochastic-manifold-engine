"""
calibration.py — multiple-look thresholds of the Fast-Pulse (pure).
================================================================================
On the calibration window (the `n_sessions` sessions strictly BEFORE the
calibration date, pooled over the tickers):
  * profile v, V from the last `profile_sessions` of the window;
  * M_{i,d} = max_k |z_{i,d,k}| over the bars of the session;
    z* = empirical (1 - alpha_td) quantile of M (the per-day maximum
    corrects for the K looks at the same ticker);
  * B_{d,k} = fraction of the tickers with |z| >= 2 at bar k;
    B* = empirical (1 - alpha_sys) quantile of max_k B_{d,k}.
With alpha_td = 0.005 and 100 tickers about 0.5 false alarms per day are
expected in normal conditions. The version string is the SHA-256 of the
parameters, the window dates and the input arrays, so a calibration is
reproducible and identified.

Inputs (D sessions, N tickers, K bars): closes (D, N, K) (NaN = missing
bar), prev_close (D, N), sigma1 (D, N) (the EOD sigma known before each
session), dates (D,) ISO strings.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Sequence

import numpy as np

from .detectors import BREADTH_Z
from .profile import bar_returns, cumulative_profile, estimate_profile


def calibration_version(params: Dict[str, Any], dates: Sequence[str],
                        arrays: Sequence[np.ndarray]) -> str:
    h = hashlib.sha256()
    h.update(json.dumps(params, sort_keys=True).encode())
    h.update(json.dumps(list(dates)).encode())
    for a in arrays:
        x = np.ascontiguousarray(np.asarray(a, dtype=np.float64))
        h.update(str(x.shape).encode())
        h.update(x.tobytes())
    return h.hexdigest()[:16]


def scores(closes, prev_close, sigma1, v_cum) -> np.ndarray:
    """z for every (d, i, k): (D, N, K)."""
    p = np.asarray(closes, dtype=float)
    c = np.asarray(prev_close, dtype=float)[..., None]
    s = np.asarray(sigma1, dtype=float)[..., None]
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.log(p / c) / (s * np.sqrt(np.asarray(v_cum))[None, None, :])
    z[~np.isfinite(z)] = np.nan
    return z


def calibrate(closes, prev_close, sigma1, dates: Sequence[str],
              calibration_date: str, alpha_td: float = 0.005,
              alpha_sys: float = 0.02, profile_sessions: int = 60,
              winsor_q: float = 0.995, breadth_z: float = BREADTH_Z
              ) -> Dict[str, Any]:
    """z*, B* and the profile from sessions strictly before the date."""
    dates = [str(d) for d in dates]
    if any(d >= calibration_date for d in dates):
        raise ValueError("calibration window must end before "
                         f"{calibration_date} (anti look-ahead)")
    p = np.asarray(closes, dtype=float)
    c = np.asarray(prev_close, dtype=float)
    s = np.asarray(sigma1, dtype=float)
    ret = bar_returns(p[-profile_sessions:], c[-profile_sessions:])
    v = estimate_profile(ret, s[-profile_sessions:], winsor_q)
    v_cum = cumulative_profile(v)
    z = scores(p, c, s, v_cum)
    scored = np.isfinite(z).any(axis=-1)              # (D, N)
    m = np.nanmax(np.abs(z[scored]), axis=-1)         # M_{i,d}
    ok = np.isfinite(z)
    cnt = ok.sum(axis=1)                              # (D, K) scored
    hits = (np.abs(np.where(ok, z, 0.0)) >= breadth_z).sum(axis=1)
    b = np.where(cnt > 0, hits / np.maximum(cnt, 1), -1.0)
    b_max = b.max(axis=-1)                            # (D,)
    b_max = b_max[b_max >= 0]
    params = {"alpha_td": alpha_td, "alpha_sys": alpha_sys,
              "profile_sessions": profile_sessions, "winsor_q": winsor_q,
              "breadth_z": breadth_z}
    return {
        "calibration_date": calibration_date,
        "window": [dates[0], dates[-1]] if dates else None,
        "n_sessions": len(dates), "n_tickers": int(p.shape[1]),
        "profile": v.tolist(), "profile_cum": v_cum.tolist(),
        "z_star": float(np.quantile(m, 1.0 - alpha_td)),
        "b_star": float(np.quantile(b_max, 1.0 - alpha_sys)),
        "n_obs_z": int(m.size), "n_obs_b": int(b_max.size),
        "params": params,
        "version": calibration_version(params, dates, [p, c, s]),
    }
