"""
§6 — inference helpers (pure numpy/scipy). Same conventions as the Elfo v4 measurement layer
(lag floor(4 (T/100)^(2/9)), BH at q = 0.10, MDE = (z_0.975 + z_0.80) * SE), re-implemented here because
`models/` must not import `agent/`.
"""

from __future__ import annotations

from typing import Dict, Optional, Sequence

import numpy as np
from scipy import stats as sps


def nw_lag(n: int) -> int:
    return int(np.floor(4.0 * (max(n, 1) / 100.0) ** (2.0 / 9.0)))


def newey_west_se(x: Sequence[float], lag: Optional[int] = None) -> float:
    """HAC standard error of the sample mean (Bartlett kernel). NaN for fewer than 2 finite values."""
    v = np.asarray(x, dtype=float)
    v = v[np.isfinite(v)]
    n = v.size
    if n < 2:
        return float("nan")
    L = nw_lag(n) if lag is None else int(lag)
    e = v - v.mean()
    s = float(e @ e) / n
    for ell in range(1, min(L, n - 1) + 1):
        w = 1.0 - ell / (L + 1.0)
        s += 2.0 * w * float(e[ell:] @ e[:-ell]) / n
    return float(np.sqrt(max(s, 0.0) / n))


def mean_hac(x: Sequence[float], lag: Optional[int] = None, level: float = 0.95) -> Dict[str, float]:
    v = np.asarray(x, dtype=float)
    v = v[np.isfinite(v)]
    n = v.size
    if n == 0:
        return {
            "n": 0,
            "mean": float("nan"),
            "se": float("nan"),
            "lo": float("nan"),
            "hi": float("nan"),
            "t": float("nan"),
            "p": float("nan"),
            "mde": float("nan"),
        }
    m = float(v.mean())
    se = newey_west_se(v, lag)
    z = sps.norm.ppf(0.5 + level / 2)
    t = m / se if se and np.isfinite(se) and se > 0 else float("nan")
    p = float(2 * sps.norm.sf(abs(t))) if np.isfinite(t) else float("nan")
    return {"n": int(n), "mean": m, "se": se, "lo": m - z * se, "hi": m + z * se, "t": t, "p": p, "mde": mde(se)}


def mde(se: float, alpha: float = 0.05, power: float = 0.80) -> float:
    """Minimum detectable effect of a two-sided z test: (z_{1−alpha/2} + z_power) * SE."""
    return float((sps.norm.ppf(1 - alpha / 2) + sps.norm.ppf(power)) * se)


def circular_block_bootstrap_ci(
    x: Sequence[float], *, block: Optional[int] = None, B: int = 2000, seed: int = 20261109, level: float = 0.95
) -> Dict[str, float]:
    """Percentile CI of the mean by the circular block bootstrap (Politis–Romano), deterministic given seed."""
    v = np.asarray(x, dtype=float)
    v = v[np.isfinite(v)]
    n = v.size
    if n < 2:
        return {"n": int(n), "lo": float("nan"), "hi": float("nan"), "block": 0}
    b = int(block) if block else max(1, int(round(n ** (1.0 / 3.0))))
    b = min(b, n)
    rng = np.random.default_rng(seed)
    k = int(np.ceil(n / b))
    ext = np.concatenate([v, v[: b - 1]]) if b > 1 else v
    # block sums via a cumulative sum: a replicate is k block starts, its sum = sum of k block sums (no B x n array)
    cs = np.concatenate([[0.0], np.cumsum(ext)])
    block_sum = cs[np.arange(n) + b] - cs[np.arange(n)]  # sum of the block starting at i (circular)
    last_len = n - (k - 1) * b  # the last block is truncated so that every replicate has exactly n values
    last_sum = cs[np.arange(n) + last_len] - cs[np.arange(n)]
    means = np.empty(B)
    chunk = max(1, int(2_000_000 // max(k, 1)))  # bounded memory: <= ~2e6 starts per batch
    for lo in range(0, B, chunk):
        hi = min(B, lo + chunk)
        starts = rng.integers(0, n, size=(hi - lo, k))
        tot = block_sum[starts[:, :-1]].sum(axis=1) + last_sum[starts[:, -1]]
        means[lo:hi] = tot / n
    a = (1 - level) / 2
    lo, hi = np.quantile(means, [a, 1 - a])
    return {"n": int(n), "lo": float(lo), "hi": float(hi), "block": b}


def benjamini_hochberg(pvals: Sequence[float], q: float = 0.10) -> np.ndarray:
    """Boolean mask of discoveries at FDR level q (NaN p-values are never discoveries)."""
    p = np.asarray(pvals, dtype=float)
    out = np.zeros(p.shape, dtype=bool)
    ok = np.isfinite(p)
    m = int(ok.sum())
    if m == 0:
        return out
    pv = p[ok]
    order = np.argsort(pv)
    thr = q * (np.arange(1, m + 1) / m)
    passed = pv[order] <= thr
    if passed.any():
        kmax = int(np.max(np.nonzero(passed)[0]))
        sel = np.zeros(m, dtype=bool)
        sel[order[: kmax + 1]] = True
        out[np.nonzero(ok)[0]] = sel
    return out
