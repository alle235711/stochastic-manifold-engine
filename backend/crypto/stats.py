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


def cluster_bootstrap_means(
    columns: Dict[str, Sequence[float]],
    clusters: Sequence[Any],
    *,
    B: int = 2000,
    seed: int = 20261111,
    level: float = 0.95,
    max_cells: int = 4_000_000,
) -> Dict[str, Dict[str, Optional[float]]]:
    """
    Vectorised cluster bootstrap of the MEAN for several columns that share the clusters (e.g. price leg, carry, net of the
    same events), using the SAME resampled clusters for every column. Each column ignores its own non-finite values.
    Mean only (the median needs a per-replicate concatenation and is what made `cluster_bootstrap_ci` slow on 100 groups).
    Deterministic given `seed`. Returns {column: {n, n_clusters, mean, lo, hi, share_positive}}.
    """
    cl_all = np.asarray(list(clusters), dtype=object).astype(str)
    labels, inv = np.unique(cl_all, return_inverse=True)
    k = labels.size
    rng = np.random.default_rng(seed)
    out: Dict[str, Dict[str, Optional[float]]] = {}
    sums, cnts = {}, {}
    for name, vals in columns.items():
        v = np.asarray(vals, dtype=float)
        fin = np.isfinite(v)
        n = int(fin.sum())
        res: Dict[str, Optional[float]] = {
            "n": float(n),
            "n_clusters": None,
            "mean": None,
            "lo": None,
            "hi": None,
            "share_positive": None,
        }
        out[name] = res
        if n == 0:
            continue
        res["n_clusters"] = float(np.unique(inv[fin]).size)
        res["mean"] = float(v[fin].mean())
        res["share_positive"] = float((v[fin] > 0).mean())
        sums[name] = np.bincount(inv[fin], weights=v[fin], minlength=k)
        cnts[name] = np.bincount(inv[fin], minlength=k).astype(float)
    if k < 2 or not sums:
        return out
    a = (1 - level) / 2 * 100
    chunk = max(1, int(max_cells // k))
    reps = {name: np.empty(B) for name in sums}
    for lo in range(0, B, chunk):
        hi = min(B, lo + chunk)
        pick = rng.integers(0, k, size=(hi - lo, k))
        for name in sums:
            den = cnts[name][pick].sum(axis=1)
            with np.errstate(invalid="ignore", divide="ignore"):
                reps[name][lo:hi] = sums[name][pick].sum(axis=1) / den
    for name, r in reps.items():
        r = r[np.isfinite(r)]
        if r.size:
            out[name]["lo"], out[name]["hi"] = (float(x) for x in np.percentile(r, [a, 100 - a]))
    return out
