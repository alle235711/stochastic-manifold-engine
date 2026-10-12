"""
regimes.py — two-sided Hurst regime alarms with hysteresis, on the TRAILING
(causal) estimates only.
================================================================================
    z(t) = (H_hat(t) - H_ref) / SE(t)

H_ref = 0.5 for H_ret. For H_vol, H_ref is the median of the identifiable
trailing H_vol over the first 252 available days; z is left undefined during
that reference period, so z(t) only uses data up to t. Points with
identifiable = False (H_vol) or a missing estimate have no z and NEVER
generate or sustain an alarm.

Hysteresis (sign s = +1 / -1): an alarm fires when s*z >= z_in for m
consecutive days (same sign); the regime lasts until s*z <= z_out, or until
z is undefined. Output: per-day state (-1/0/+1), alarm days and regime
segments (start, end, sign, mean H_hat).

Minimum detectable deviation: MDD = z_in * median(SE). Always reported.

Calibration (calibrate_alarm, run ONCE for the defaults): Monte Carlo under
the null, fGn H = 0.5 (iid N(0,1) increments), H_ret trailing estimator with
W = 126 and noise = "none". Each replica's H_hat(t), SE(t) is computed once
and the grid z_in in {2.0, 2.25, ..., 3.5} x m in {1, 3, 5, 10} x z_out in
{0.5, 1.0} is evaluated on it. ARL0 = in-control monitored days (state 0,
z defined) / number of alarm episodes. Rule: among sets with ARL0 >= 252
trading days, the smallest z_in (smallest MDD), then the largest ARL0 (the
longest persistence m at that z_in).

    seed = 20260928, n_series = 20, series_len = 2520, W = 126
    -> z_in = 2.0, m = 10, z_out = 1.0
       ARL0 = 692.0 days (63 alarms in 43,595 in-control days)
       median SE = 0.0923 -> MDD(W=126) = 0.185

The constraint is not binding at the grid floor z_in = 2.0 (ARL0 >= 252
holds down to z_in ~ 1.75): the trailing statistic is strongly
autocorrelated, so false alarms come as rare, long episodes. The
per-signal-day rate of the rule (arl0_signal_days, 23 days here) is only a
diagnostic: requiring it >= 252 would need z_in >= 3.0, m = 10, which
detects a switch H_ret 0.5 -> 0.85 within W + m days in only ~65% of cases.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from .estimators import DEFAULT_WINDOW, estimate_hurst_local
from .fgn import davies_harte

H_REF_RET = 0.5
H_VOL_REF_DAYS = 252
TARGET_ARL0 = 252

Z_IN_DEFAULT = 2.0
M_DEFAULT = 10
Z_OUT_DEFAULT = 1.0
ALARM_CALIBRATION: Dict[str, Any] = {
    "seed": 20260928, "n_series": 20, "series_len": 2520, "window": 126,
    "null": "fGn H=0.5, H_ret trailing, noise=none", "target_arl0": 252,
    "z_in": Z_IN_DEFAULT, "m": M_DEFAULT, "z_out": Z_OUT_DEFAULT,
    "arl0_days": 692.0, "n_alarms": 63, "monitored_days": 43595,
    "median_se": 0.0923, "mdd": 0.185,
}

CALIBRATION_Z_IN = (2.0, 2.25, 2.5, 2.75, 3.0, 3.25, 3.5)
CALIBRATION_M = (1, 3, 5, 10)
CALIBRATION_Z_OUT = (0.5, 1.0)


def z_scores(h, se, h_ref: Optional[float],
             identifiable=None) -> np.ndarray:
    """(H - H_ref)/SE; NaN where undefined or not identifiable."""
    h = np.asarray(h, dtype=np.float64)
    se = np.asarray(se, dtype=np.float64)
    z = np.full(h.shape, np.nan)
    if h_ref is None or not np.isfinite(h_ref):
        return z
    ok = np.isfinite(h) & np.isfinite(se) & (se > 0)
    if identifiable is not None:
        ok &= np.asarray(identifiable, dtype=bool)
    z[ok] = (h[ok] - h_ref) / se[ok]
    return z


def h_vol_reference(h, identifiable,
                    n_days: int = H_VOL_REF_DAYS) -> Dict[str, Any]:
    """Median of the identifiable H_vol over the first n_days estimates.

    Returns h_ref (None if no identifiable point) and ref_end, the last day
    of the reference period (z must stay undefined up to it).
    """
    h = np.asarray(h, dtype=np.float64)
    avail = np.flatnonzero(np.isfinite(h))
    if avail.size == 0:
        return {"h_ref": None, "ref_end": None, "n_ref": 0}
    ref = avail[:n_days]
    ident = np.asarray(identifiable, dtype=bool)[ref]
    ref_end = int(ref[-1])
    if not ident.any():
        return {"h_ref": None, "ref_end": ref_end, "n_ref": 0}
    return {"h_ref": float(np.median(h[ref][ident])), "ref_end": ref_end,
            "n_ref": int(ident.sum())}


def detect_regimes(z, z_in: float = Z_IN_DEFAULT, m: int = M_DEFAULT,
                   z_out: float = Z_OUT_DEFAULT, h=None) -> Dict[str, Any]:
    """Two-sided hysteresis alarm on z (NaN = undefined, never alarms)."""
    z = np.asarray(z, dtype=np.float64)
    n = z.size
    state = np.zeros(n, dtype=np.int64)
    alarms: List[int] = []
    segments: List[Dict[str, Any]] = []
    cur, run_sign, run_len, start = 0, 0, 0, -1

    def close(end: int) -> None:
        seg = {"start": start, "end": end, "sign": cur,
               "n_days": end - start + 1, "mean_H": None}
        if h is not None:
            hv = np.asarray(h, dtype=np.float64)[start:end + 1]
            hv = hv[np.isfinite(hv)]
            seg["mean_H"] = float(hv.mean()) if hv.size else None
        segments.append(seg)

    for t in range(n):
        zt = z[t]
        if not np.isfinite(zt):
            if cur != 0:
                close(t - 1)
            cur, run_sign, run_len = 0, 0, 0
            continue
        if cur != 0:
            if cur * zt <= z_out:
                close(t - 1)
                cur = 0
                run_sign, run_len = 0, 0
            else:
                state[t] = cur
                continue
        sign = 1 if zt > 0 else -1
        if abs(zt) >= z_in:
            run_len = run_len + 1 if sign == run_sign else 1
            run_sign = sign
        else:
            run_sign, run_len = 0, 0
        if run_len >= m:
            cur, start = run_sign, t
            state[t] = cur
            alarms.append(t)
            run_sign, run_len = 0, 0
    if cur != 0:
        close(n - 1)
    return {"state": state, "alarms": alarms, "segments": segments,
            "open_regime": bool(cur != 0)}


def _signal_days(z, z_in: float, m: int) -> int:
    """Days on which the entry rule holds (|z| >= z_in, m days, one sign)."""
    zz = np.nan_to_num(np.asarray(z, dtype=np.float64), nan=0.0)
    count = 0
    for hit in (zz >= z_in, zz <= -z_in):
        run = np.convolve(hit.astype(np.int64), np.ones(m, dtype=np.int64),
                          mode="full")[:zz.size]
        count += int(np.sum(run >= m))
    return count


def arl0_estimate(z_series: Sequence[np.ndarray], z_in: float, m: int,
                  z_out: float) -> Dict[str, Any]:
    """ARL0 pooled over null series.

    arl0_days (the calibration constraint): in-control monitored days /
    alarm episodes. arl0_signal_days (diagnostic): monitored days / days on
    which the entry rule holds, i.e. the stationary signal rate of the rule
    without hysteresis; it is far lower because the trailing statistic is
    strongly autocorrelated and a false episode spans many signal days.
    """
    days, alarms, sig, mon = 0, 0, 0, 0
    for z in z_series:
        out = detect_regimes(z, z_in, m, z_out)
        days += int(np.sum((out["state"] == 0) & np.isfinite(z)))
        alarms += len(out["alarms"])
        sig += _signal_days(z, z_in, m)
        mon += int(np.sum(np.isfinite(z)))
    arl0 = days / alarms if alarms else float(days)
    return {"arl0_days": float(arl0), "n_alarms": alarms,
            "monitored_days": days, "lower_bound": alarms == 0,
            "arl0_signal_days": float(mon / sig) if sig else float(mon)}


def minimum_detectable_deviation(se, z_in: float = Z_IN_DEFAULT,
                                 identifiable=None) -> Optional[float]:
    """MDD = z_in * median(SE) over the defined (identifiable) points."""
    se = np.asarray(se, dtype=np.float64)
    ok = np.isfinite(se)
    if identifiable is not None:
        ok &= np.asarray(identifiable, dtype=bool)
    return float(z_in * np.median(se[ok])) if ok.any() else None


def calibrate_alarm(window: int = DEFAULT_WINDOW,
                    target_arl0: float = TARGET_ARL0, n_series: int = 20,
                    series_len: int = 2520, seed: int = 20260928,
                    z_in_grid=CALIBRATION_Z_IN, m_grid=CALIBRATION_M,
                    z_out_grid=CALIBRATION_Z_OUT) -> Dict[str, Any]:
    """Monte Carlo ARL0 of every (z_in, m, z_out) under fGn H = 0.5."""
    rng = np.random.default_rng(seed)
    zs, ses = [], []
    for _ in range(n_series):
        x = davies_harte(series_len, 0.5, rng=rng)
        loc = estimate_hurst_local(x, window)
        zs.append(z_scores(loc["H"], loc["se"], H_REF_RET))
        ses.append(loc["se"][np.isfinite(loc["se"])])
    med_se = float(np.median(np.concatenate(ses)))
    table = []
    for z_in in z_in_grid:
        for m in m_grid:
            for z_out in z_out_grid:
                a = arl0_estimate(zs, z_in, m, z_out)
                table.append({"z_in": z_in, "m": m, "z_out": z_out, **a,
                              "mdd": z_in * med_se})
    ok = [r for r in table if r["arl0_days"] >= target_arl0]
    best = (min(ok, key=lambda r: (r["z_in"], -r["arl0_days"]))
            if ok else None)
    return {"window": window, "target_arl0": target_arl0,
            "n_series": n_series, "series_len": series_len, "seed": seed,
            "median_se": med_se, "table": table, "selected": best}
