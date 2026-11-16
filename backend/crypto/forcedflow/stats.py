"""
crypto/forcedflow/stats.py — statistics of the study (pure; numpy/pandas/scipy only, no I/O).

* event-bar aggregation: all symbols firing at the same T, equal weight;
* cluster bootstrap by UTC day of the mean per event-bar (ratio of sums, as V1's `_boot_mean`), 2000 draws, seed
  20261114; one-sided lower bounds as quantiles; MDE = (z_0.95 + z_0.80) * SE_boot;
* the "without the 5 best days" mean;
* daily-series statistics for the portfolio: Newey–West SE with lag floor(4 (T/100)^(2/9)), MDE, drawdown.
"""

from __future__ import annotations

import math
from typing import Dict, Optional

import numpy as np
import pandas as pd
from scipy.stats import norm

from .rules import SEED, StatsRule

Z_MDE = float(norm.ppf(0.95) + norm.ppf(0.80))


def bar_values(events: pd.DataFrame, col: str, time_col: str = "T") -> pd.Series:
    """Mean of `col` over the symbols of each event-bar (finite values only); index = T (sorted)."""
    e = events.loc[np.isfinite(events[col].to_numpy(dtype=float)), [time_col, col]]
    if e.empty:
        return pd.Series(dtype=float)
    s = e.groupby(time_col)[col].mean().sort_index()
    s.index = pd.DatetimeIndex(s.index)
    return s


def cluster_bootstrap(bars: pd.Series, draws: int = StatsRule().draws, seed: int = SEED) -> Dict[str, Optional[float]]:
    """Cluster bootstrap by UTC day of the mean per event-bar."""
    n = int(len(bars))
    if n == 0:
        return {"n_bars": 0, "n_days": 0, "mean": None, "se": None, "lb95": None, "lb90": None, "ub95": None,
                "q05": None, "q10": None, "q95": None, "mde": None, "sd_bar": None}
    day = bars.index.floor("D")
    g = pd.DataFrame({"v": bars.to_numpy(dtype=float), "d": day}).groupby("d")["v"]
    sums, cnts = g.sum().to_numpy(), g.count().to_numpy()
    rng = np.random.default_rng(seed)
    nd = len(sums)
    means = np.empty(draws)
    for b in range(draws):
        k = rng.integers(0, nd, nd)
        means[b] = sums[k].sum() / max(cnts[k].sum(), 1)
    se = float(np.std(means))
    return {"n_bars": n, "n_days": int(nd), "mean": float(bars.mean()), "se": se,
            "q05": float(np.quantile(means, 0.05)), "q10": float(np.quantile(means, 0.10)),
            "q95": float(np.quantile(means, 0.95)),
            "lb95": float(np.quantile(means, 0.05)), "lb90": float(np.quantile(means, 0.10)),
            "ub95": float(np.quantile(means, 0.95)), "mde": Z_MDE * se,
            "sd_bar": float(bars.std()) if n > 1 else None, "t": float(bars.mean() / se) if se > 0 else None}


def without_best_days(bars: pd.Series, k: int = StatsRule().best_days) -> Dict[str, Optional[float]]:
    """Remove the k UTC days with the largest SUM of event-bar values; mean of the remaining event-bars."""
    if len(bars) == 0:
        return {"mean": None, "removed_days": [], "n_bars": 0, "share_of_total_from_best": None}
    day = bars.index.floor("D")
    ds = bars.groupby(day).sum().sort_values(ascending=False)
    best = list(ds.index[:k])
    keep = bars[~day.isin(best)]
    tot = float(bars.sum())
    return {"mean": float(keep.mean()) if len(keep) else None, "n_bars": int(len(keep)),
            "removed_days": [d.date().isoformat() for d in best],
            "share_of_total_from_best": float(ds.iloc[:k].sum() / tot) if tot != 0 else None}


def nw_lag(T: int) -> int:
    return int(math.floor(4 * (T / 100.0) ** (2.0 / 9.0)))


def newey_west_se(x: np.ndarray, lag: Optional[int] = None) -> float:
    """HAC standard error of the mean (Bartlett kernel)."""
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    T = len(x)
    if T < 2:
        return float("nan")
    L = nw_lag(T) if lag is None else lag
    u = x - x.mean()
    s = float(u @ u) / T
    for j in range(1, min(L, T - 1) + 1):
        s += 2 * (1 - j / (L + 1)) * float(u[j:] @ u[:-j]) / T
    return math.sqrt(max(s, 0.0) / T)


def daily_stats(ret: pd.Series, nav: Optional[pd.Series] = None, k_best: int = StatsRule().best_days) -> Dict[str, object]:
    """Mean daily simple return, NW SE, MDE, mean without the k best days, drawdown of the NAV path."""
    x = ret.to_numpy(dtype=float)
    se = newey_west_se(x)
    srt = np.sort(x)[::-1]
    out = {"days": int(len(x)), "mean": float(np.mean(x)) if len(x) else None, "se_nw": se, "nw_lag": nw_lag(len(x)),
           "mde": Z_MDE * se if np.isfinite(se) else None, "t": float(np.mean(x) / se) if se and se > 0 else None,
           "mean_without_best": float(np.mean(srt[k_best:])) if len(x) > k_best else None,
           "best_days": [(d.date().isoformat(), float(v)) for d, v in ret.sort_values(ascending=False).iloc[:k_best].items()],
           "worst_day": float(np.min(x)) if len(x) else None, "active_days": int(np.sum(x != 0))}
    if nav is not None and len(nav):
        v = nav.to_numpy(dtype=float)
        peak = np.maximum.accumulate(v)
        out["max_drawdown"] = float(np.max(1 - v / peak))
    return out
