"""
research/index_close/model.py — features, forecast, decision, stop, costs, trades (pure).
================================================================================
All constants come from rules.py. Decisions at 15:30 New York use only: the session's
bars that end by 15:30, earlier sessions, and FRED observations dated before the
session. The entry/exit/stop path is only used to compute the outcome.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import numpy as np

from research.index_close.instants import LATENCIES, Sessions

EWMA_ALPHA = 2.0 / 21.0
EWMA_MIN = 10
STOP_K = 1.5
SLIP_PTS = 1.0
L_MAX = 10.0
WARMUP = 250
MIN_STATE_FIT = 50


def c_base(p: np.ndarray) -> np.ndarray:
    return np.maximum(3e-4, 1e-4 + 0.5 / np.asarray(p, float))


def c_stress(p: np.ndarray) -> np.ndarray:
    return np.maximum(5e-4, 1e-4 + 1.0 / np.asarray(p, float))


def features(s: Sessions) -> Dict[str, np.ndarray]:
    rod = np.log(s.p1530) - np.log(s.c_prev)
    rlh = np.log(s.p_close) - np.log(s.p1530)
    S = rod.size
    sig = np.full(S, np.nan)
    v, n = 0.0, 0
    for i in range(S):
        if n >= EWMA_MIN:
            sig[i] = np.sqrt(v)
        x = rlh[i]
        if np.isfinite(x):
            v = x * x if n == 0 else (1 - EWMA_ALPHA) * v + EWMA_ALPHA * x * x
            n += 1
    return {"rod": rod, "rlh": rlh, "sigma": sig}


def regimes(day: np.ndarray, vix: Tuple[np.ndarray, np.ndarray], vxv: Tuple[np.ndarray, np.ndarray]) -> Dict[str, np.ndarray]:
    """state a / b per session (1, 0, or -1 if undefined), from observations dated strictly before the session."""
    vd, vv = vix
    ok = np.isfinite(vv)
    vd, vv = vd[ok], vv[ok]
    xd, xv = vxv
    common = np.intersect1d(xd[np.isfinite(xv)], vd)
    vxv_map = dict(zip(xd[np.isfinite(xv)].tolist(), xv[np.isfinite(xv)].tolist()))
    vix_map = dict(zip(vd.tolist(), vv.tolist()))
    ratio_d = common
    ratio_v = np.array([vxv_map[d] / vix_map[d] for d in common.tolist()], float)
    a = np.full(day.size, -1, np.int64)
    b = np.full(day.size, -1, np.int64)
    for i, d in enumerate(day):
        k = np.searchsorted(vd, d, "left") - 1          # last VIX obs dated < d
        if k >= 251:
            a[i] = int(vv[k] >= np.median(vv[k - 251:k + 1]))
        j = np.searchsorted(ratio_d, d, "left") - 1
        if j >= 0:
            b[i] = int(ratio_v[j] < 1.0)
    return {"a": a, "b": b, "vix_prev": np.array([vv[np.searchsorted(vd, d, 'left') - 1] if np.searchsorted(vd, d, 'left') > 0 else np.nan for d in day])}


def gross_window(s: Sessions, lat_j: int) -> np.ndarray:
    return np.log(s.exit_px) - np.log(s.entry_px[:, lat_j])


def fit_beta(rod: np.ndarray, g: np.ndarray, state: np.ndarray, mask: np.ndarray) -> Dict[int, float]:
    out = {}
    for st in (0, 1):
        m = mask & (state == st) & np.isfinite(rod) & np.isfinite(g)
        den = float(rod[m] @ rod[m])
        out[st] = float(rod[m] @ g[m]) / den if m.sum() >= MIN_STATE_FIT and den > 0 else np.nan
    return out


def expanding_beta(rod: np.ndarray, g: np.ndarray, state: np.ndarray, order_mask: np.ndarray) -> np.ndarray:
    """beta_{s_t} from fit sessions strictly before t (within order_mask), NaN until WARMUP sessions passed."""
    S = rod.size
    num = {0: 0.0, 1: 0.0}
    den = {0: 0.0, 1: 0.0}
    cnt = {0: 0, 1: 0}
    seen = 0
    out = np.full(S, np.nan)
    for i in range(S):
        if not order_mask[i]:
            continue
        st = int(state[i])
        if seen >= WARMUP and st in (0, 1) and cnt[st] >= MIN_STATE_FIT and den[st] > 0:
            out[i] = num[st] / den[st]
        seen += 1
        if st in (0, 1) and np.isfinite(rod[i]) and np.isfinite(g[i]):
            num[st] += rod[i] * g[i]
            den[st] += rod[i] * rod[i]
            cnt[st] += 1
    return out


@dataclass
class Trades:
    idx: np.ndarray            # session index
    side: np.ndarray           # +1 / -1
    rhat: np.ndarray
    entry: np.ndarray
    out: np.ndarray
    stopped: np.ndarray
    gross: np.ndarray
    net_base: np.ndarray
    net_stress: np.ndarray


def simulate(s: Sessions, px: np.ndarray, feats: Dict[str, np.ndarray], state: np.ndarray, beta: np.ndarray,
             lat_j: int, delta_bp: float, mask: np.ndarray) -> Trades:
    """Trades of one variant; beta is per session (expanding) or a constant array (frozen)."""
    rod, sig = feats["rod"], feats["sigma"]
    rhat = beta * rod
    thr = c_base(s.p1530) + delta_bp * 1e-4
    ok = (mask & np.isfinite(rhat) & np.isfinite(sig) & (state >= 0) & np.isfinite(s.entry_px[:, lat_j])
          & np.isfinite(s.exit_px) & (s.entry_idx[:, lat_j] >= 0) & (s.exit_idx > s.entry_idx[:, lat_j]))
    trade = ok & (np.abs(np.where(np.isfinite(rhat), rhat, 0.0)) > thr)
    ids = np.flatnonzero(trade)
    side = np.sign(rhat[ids]).astype(np.int64)
    entry = s.entry_px[ids, lat_j]
    outp = s.exit_px[ids].copy()
    stopped = np.zeros(ids.size, bool)
    for n, i in enumerate(ids):
        a, b = s.entry_idx[i, lat_j], s.exit_idx[i]
        if side[n] > 0:
            stop = entry[n] * (1 - STOP_K * sig[i])
            hit = np.flatnonzero(px[a:b, 2] <= stop)
            if hit.size:
                k = a + hit[0]
                outp[n] = min(px[k, 0], stop) - SLIP_PTS
                stopped[n] = True
        else:
            stop = entry[n] * (1 + STOP_K * sig[i])
            hit = np.flatnonzero(px[a:b, 1] >= stop)
            if hit.size:
                k = a + hit[0]
                outp[n] = max(px[k, 0], stop) + SLIP_PTS
                stopped[n] = True
    gross = side * (outp / entry - 1.0)
    return Trades(ids, side, rhat[ids], entry, outp, stopped, gross, gross - c_base(entry), gross - c_stress(entry))


def lat_index(latency_min: int) -> int:
    return LATENCIES.index(latency_min)
