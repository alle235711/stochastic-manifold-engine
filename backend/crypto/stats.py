"""crypto/stats.py — small, dependency-light inference helpers for the event studies."""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

import numpy as np


def cluster_bootstrap_ci(
    values: Sequence[float], clusters: Sequence[Any], *, B: int = 2000, seed: int = 20261108, level: float = 0.95
) -> Dict[str, Optional[float]]:
    """
    Percentile CI of the mean and the median, resampling whole CLUSTERS with replacement
    (events on the same UTC day share market-wide shocks, so treating them as independent
    would make the interval far too narrow). Deterministic given `seed`.
    """
    v = np.asarray(values, dtype=float)
    keep = np.isfinite(v)
    v = v[keep]
    cl = np.asarray(list(clusters), dtype=object)[keep]
    n = v.size
    out: Dict[str, Optional[float]] = {
        "n": float(n),
        "n_clusters": None,
        "mean": None,
        "median": None,
        "mean_lo": None,
        "mean_hi": None,
        "median_lo": None,
        "median_hi": None,
        "share_positive": None,
    }
    if n == 0:
        return out
    labels, inv = np.unique(cl.astype(str), return_inverse=True)
    k = labels.size
    out.update(
        n_clusters=float(k), mean=float(v.mean()), median=float(np.median(v)), share_positive=float((v > 0).mean())
    )
    if k < 2:
        return out
    sums = np.bincount(inv, weights=v, minlength=k)
    cnts = np.bincount(inv, minlength=k).astype(float)
    by_cluster = [v[inv == j] for j in range(k)]
    rng = np.random.default_rng(seed)
    means = np.empty(B)
    meds = np.empty(B)
    for b in range(B):
        pick = rng.integers(0, k, size=k)
        means[b] = sums[pick].sum() / cnts[pick].sum()
        meds[b] = np.median(np.concatenate([by_cluster[j] for j in pick]))
    a = (1 - level) / 2 * 100
    out["mean_lo"], out["mean_hi"] = (float(x) for x in np.percentile(means, [a, 100 - a]))
    out["median_lo"], out["median_hi"] = (float(x) for x in np.percentile(meds, [a, 100 - a]))
    return out
