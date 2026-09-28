"""
profile.py — intraday variance profile of the 60-minute bars (pure).
================================================================================
Bars of a regular session: k = 1..K (K = 7: six hours from 09:30 plus the
15:30-16:00 half hour). Bar 1 includes the overnight gap from C_{t-1}:
    r_{i,d,1} = ln(P_{i,d,1} / C_{i,d-1}),  r_{i,d,k} = ln(P_{i,d,k} /
    P_{i,d,k-1}) for k > 1 (P = close of the bar).
With x = r / sigma_hat_{1,i,d} (the daily sigma known before the session)
and x^2 winsorised at its pooled q-quantile (q = 0.995):
    v_k = sum_{i,d} x_{i,d,k}^2 / sum_{i,d} sum_j x_{i,d,j}^2,  sum_k v_k = 1,
    V_k = sum_{j <= k} v_j.
Only complete (i, d) rows (K finite bars, finite sigma) enter the profile,
so a half day or a missing bar never distorts the shares.
"""

from __future__ import annotations

import numpy as np


def bar_returns(closes, prev_close) -> np.ndarray:
    """(..., K) bar closes and (...) previous daily closes -> (..., K)."""
    p = np.asarray(closes, dtype=float)
    c = np.asarray(prev_close, dtype=float)[..., None]
    lp = np.log(p)
    first = lp[..., :1] - np.log(c)
    return np.concatenate([first, np.diff(lp, axis=-1)], axis=-1)


def estimate_profile(returns, sigma1, winsor_q: float = 0.995
                     ) -> np.ndarray:
    """v_k from bar returns (D, N, K) and daily sigmas (D, N)."""
    r = np.asarray(returns, dtype=float)
    s = np.asarray(sigma1, dtype=float)[..., None]
    x2 = (r / s) ** 2
    ok = np.all(np.isfinite(x2), axis=-1) & np.all(s > 0, axis=-1)
    x2 = x2[ok]                                   # (rows, K)
    if x2.size == 0:
        raise ValueError("no complete (ticker, session) row")
    cap = float(np.quantile(x2, winsor_q))
    x2 = np.minimum(x2, cap)
    tot = x2.sum(axis=0)
    return tot / tot.sum()


def cumulative_profile(v) -> np.ndarray:
    """V_k = sum_{j <= k} v_j (V_K = 1)."""
    return np.cumsum(np.asarray(v, dtype=float))
