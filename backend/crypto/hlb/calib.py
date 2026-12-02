"""
crypto/hlb/calib.py — pure execution-cost calibration functions (numpy only, no I/O). Costs only: no return, no drift.

Times are epoch milliseconds (int64). Prices float. Notional = price * size (USD).
"""

from __future__ import annotations

from datetime import date
from typing import Dict, Optional

import numpy as np

from crypto.hlb.cutoff import HoldoutViolation, assert_date_allowed

CALIB_LAST_DATE = date(2025, 12, 1)  # discovery calibration: first-of-month days up to here
CALIB_END = date(2026, 1, 1)


def assert_calib_date(d: date) -> None:
    """Discovery-only guard: refuse >= 2026-01-01 (and, via assert_date_allowed, anything >= 2026-08-01)."""
    assert_date_allowed(d, "tardis file")
    if d >= CALIB_END:
        raise HoldoutViolation(f"{d.isoformat()} is not discovery (>= {CALIB_END.isoformat()})")


def half_spread_bp(bid, ask):
    """(ask - bid) / (2 mid) in bp, for valid (bid > 0, ask >= bid) rows."""
    bid, ask = np.asarray(bid, float), np.asarray(ask, float)
    ok = (bid > 0) & (ask >= bid)
    mid = (bid + ask) / 2.0
    return ((ask - bid) / (2.0 * mid) * 1e4)[ok]


def top_depth_usd(bid, bid_sz, ask, ask_sz):
    """Top-of-book depth in USD: mean of the two sides' price*size."""
    b = np.asarray(bid, float) * np.asarray(bid_sz, float)
    return (b + np.asarray(ask, float) * np.asarray(ask_sz, float)) / 2.0


def latency_move_bp(ts_ms, mid, lam_s: float, t_ms) -> np.ndarray:
    """|mid(t+lam) - mid(t)| / mid(t) in bp, mid taken as the last quote at or before the instant. Instants whose
    t+lam falls past the last quote or before the first are dropped."""
    ts, mid, t = np.asarray(ts_ms, np.int64), np.asarray(mid, float), np.asarray(t_ms, np.int64)
    t2 = t + int(round(lam_s * 1000))
    i0, i1 = np.searchsorted(ts, t, "right") - 1, np.searchsorted(ts, t2, "right") - 1
    ok = (i0 >= 0) & (t2 <= ts[-1])
    return np.abs(mid[i1[ok]] - mid[i0[ok]]) / mid[i0[ok]] * 1e4


def quantiles(x, qs=(0.5, 0.75, 0.9)) -> Dict[str, Optional[float]]:
    x = np.asarray(x, float)
    return {f"p{int(q * 100)}": (float(np.quantile(x, q)) if x.size else None) for q in qs}


def bar_beyond_stats(ts_ms, px, sz, bar_start_ms: int, bar_end_ms: int, d: float, side: str) -> Optional[dict]:
    """Fill-rule check for one bar. Reference = price of the bar's first trade. side 'below': level = ref*(1-d), a
    print is beyond if px < level (strict); 'above': px > ref*(1+d). Returns None if the bar has no trades; else
    {hit, first_s, sweep_n, sweep_notional, beyond_notional, ref}: first_s = seconds from bar start of the first
    beyond print; sweep = all prints at the same ms as it, strictly beyond; beyond_notional = all notional strictly
    beyond the level in the whole bar from the first beyond print on (= every beyond print)."""
    ts, px, sz = np.asarray(ts_ms, np.int64), np.asarray(px, float), np.asarray(sz, float)
    m = (ts >= bar_start_ms) & (ts < bar_end_ms)
    if not m.any():
        return None
    t, p, q = ts[m], px[m], sz[m]
    o = np.argsort(t, kind="stable")
    t, p, q = t[o], p[o], q[o]
    ref = float(p[0])
    if side == "below":
        b = p < ref * (1 - d)
    elif side == "above":
        b = p > ref * (1 + d)
    else:
        raise ValueError(side)
    if not b.any():
        return {"hit": False, "ref": ref}
    t0 = t[b][0]
    sweep = b & (t == t0)
    return {"hit": True, "ref": ref, "first_s": float((t0 - bar_start_ms) / 1000.0), "sweep_n": int(sweep.sum()),
            "sweep_notional": float((p[sweep] * q[sweep]).sum()), "beyond_notional": float((p[b] * q[b]).sum())}


def share_within(first_s, windows=(0.1, 0.5, 1.0, 2.0)) -> Dict[str, float]:
    """Share of beyond-events whose first beyond print is within w seconds of the bar start."""
    f = np.asarray(first_s, float)
    return {f"le_{w}s": (float((f <= w).mean()) if f.size else float("nan")) for w in windows}


def notional_summary(notional, thresholds=(100.0, 250.0, 1000.0)) -> dict:
    x = np.asarray(notional, float)
    if not x.size:
        return {"n": 0}
    out = {"n": int(x.size), "median": float(np.median(x)), "p25": float(np.quantile(x, 0.25)),
           "p10": float(np.quantile(x, 0.10))}
    out.update({f"share_lt_{int(th)}": float((x < th).mean()) for th in thresholds})
    return out
