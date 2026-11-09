"""
§4 — adverse selection (C1_THEORY.md §4).

Markout of fill j at horizon tau (relative, sign such that POSITIVE = favourable to us):
    mk_j(tau) = s_j (m(t_j + tau) − m_j) / m_j,     m_j = pre-trade mid, m(.) = last mid at or before.
The markout curve mu(tau) = E[mk(tau)]; adverse selection is mu(tau) < 0. Fills are ordered in time and
overlap in their horizons, so errors are HAC (Newey–West in event time) and circular block bootstrap.

Depth-conditional markout of the strict rule: a bid resting at depth delta is filled exactly by the sell
sweeps with depth > delta, so the markout a fill at delta experiences is
    mu(delta, tau) = E[ s (m(t + tau) − m_t)/m_t | sweep, D > delta ],
estimable from history without simulating any order (Prop. 4.2). Net edge per fill at delta:
    e(delta, tau) = delta + mu(delta, tau) − f.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence

import numpy as np

from .pnl import mid_at_or_before
from .stats import circular_block_bootstrap_ci, mean_hac


def markout_matrix(
    fill_ts: Sequence[int],
    side: Sequence[float],
    mid_fill: Sequence[float],
    mid_ts: Sequence[int],
    mid_val: Sequence[float],
    horizons: Sequence[int],
    *,
    end_ts: Optional[int] = None,
) -> np.ndarray:
    """(n_fills, n_horizons) relative markouts; NaN when t_j + tau > end_ts (incomplete window, never filled)."""
    t = np.asarray(fill_ts, dtype=np.int64)
    s = np.asarray(side, dtype=float)
    m0 = np.asarray(mid_fill, dtype=float)
    mt = np.asarray(mid_ts, dtype=np.int64)
    end = int(mt[-1]) if end_ts is None and mt.size else end_ts
    out = np.full((t.size, len(horizons)), np.nan)
    for j, tau in enumerate(horizons):
        u = t + int(tau)
        mu = mid_at_or_before(u, mt, mid_val)
        val = s * (mu - m0) / m0
        if end is not None:
            val[u > end] = np.nan
        out[:, j] = val
    return out


def markout_curve(
    M: np.ndarray, horizons: Sequence[int], *, B: int = 1000, seed: int = 20261109
) -> List[Dict[str, float]]:
    """Per horizon: n, mean, Newey–West SE and CI, circular-block-bootstrap CI (fills in time order)."""
    rows = []
    for j, tau in enumerate(horizons):
        col = M[:, j]
        h = mean_hac(col)
        bb = circular_block_bootstrap_ci(col, B=B, seed=seed)
        rows.append(
            {
                "tau": float(tau),
                "n": h["n"],
                "mean": h["mean"],
                "se_hac": h["se"],
                "lo_hac": h["lo"],
                "hi_hac": h["hi"],
                "lo_boot": bb["lo"],
                "hi_boot": bb["hi"],
            }
        )
    return rows


def depth_conditional_markout(
    sweep_depth: Sequence[float], sweep_markout: Sequence[float], grid: Sequence[float], *, min_n: int = 30
) -> Dict[str, np.ndarray]:
    """mu(delta) = mean markout of sweeps with depth > delta, with HAC SE (sweeps in time order); NaN if n < min_n."""
    d = np.asarray(sweep_depth, dtype=float)
    mk = np.asarray(sweep_markout, dtype=float)
    g = np.asarray(grid, dtype=float)
    mean = np.full(g.size, np.nan)
    se = np.full(g.size, np.nan)
    n = np.zeros(g.size)
    for i, delta in enumerate(g):
        sel = (d > delta) & np.isfinite(mk)
        n[i] = sel.sum()
        if n[i] >= min_n:
            h = mean_hac(mk[sel])
            mean[i], se[i] = h["mean"], h["se"]
    return {"grid": g, "mean": mean, "se": se, "n": n}


def net_edge(grid: Sequence[float], markout_mean: Sequence[float], fee: Optional[float]) -> Optional[np.ndarray]:
    """e(delta) = delta + mu(delta) − f (relative). None when the fee is unknown (no net figure, ever)."""
    if fee is None:
        return None
    return np.asarray(grid, dtype=float) + np.asarray(markout_mean, dtype=float) - float(fee)


def gross_edge(grid: Sequence[float], markout_mean: Sequence[float]) -> np.ndarray:
    return np.asarray(grid, dtype=float) + np.asarray(markout_mean, dtype=float)


def no_quote_condition(edge: Sequence[float], lam_through: Sequence[float], threshold: float = 0.0) -> bool:
    """
    Prop. 4.4: in the theta-form the bid Hamiltonian at inventory q is zero (best response: do not quote) iff
    e(delta) <= threshold := theta_q − theta_{q+1} at every depth that can be filled at all (lambda_through > 0);
    the ask uses theta_q − theta_{q−1}. In the symmetric problem the threshold is >= 0 at q = 0, so
    `edge <= 0` on the support (threshold = 0) is SUFFICIENT for not quoting at zero inventory. Depths with a NaN
    edge are unknown and are not counted as evidence for quoting.
    """
    e = np.asarray(edge, dtype=float)
    lam = np.asarray(lam_through, dtype=float)
    support = (lam > 0) & np.isfinite(e)
    if not support.any():
        return True
    return bool(np.all(e[support] <= threshold))
