"""
research/index_close/stats.py — inference helpers (pure numpy/scipy).
================================================================================
Newey–West HAC standard error of a mean with the project lag rule
floor(4 (T/100)^(2/9)) (Bartlett kernel), power and MDE of a one-sided test, the
selection shrinkage of DISCOVERY_FRONTIER Cor. 3.3 / §8.6, and a stationary block
bootstrap for path statistics.
"""

from __future__ import annotations

import math
from typing import Dict, Optional

import numpy as np
from scipy.stats import norm

Z95 = float(norm.ppf(0.95))
Z80 = float(norm.ppf(0.80))


def nw_lag(T: int) -> int:
    return int(math.floor(4.0 * (T / 100.0) ** (2.0 / 9.0))) if T > 0 else 0


def nw_se_mean(x: np.ndarray, lag: Optional[int] = None) -> float:
    """HAC (Bartlett) standard error of the sample mean of x."""
    x = np.asarray(x, float)
    T = x.size
    if T < 2:
        return float("nan")
    L = nw_lag(T) if lag is None else int(lag)
    e = x - x.mean()
    s = float(e @ e) / T
    for k in range(1, min(L, T - 1) + 1):
        w = 1.0 - k / (L + 1.0)
        s += 2.0 * w * float(e[k:] @ e[:-k]) / T
    return math.sqrt(max(s, 0.0) / T)


def summarize(x: np.ndarray) -> Dict[str, float]:
    x = np.asarray(x, float)
    n = int(x.size)
    nan = float("nan")
    if n == 0:
        return {"n": 0, "mean": nan, "sd": nan, "se_iid": nan, "se_hac": nan, "t_hac": nan, "mde": nan,
                "lo90": nan, "hi90": nan}
    m = float(x.mean())
    sd = float(x.std(ddof=1)) if n > 1 else nan
    se_iid = sd / math.sqrt(n) if n > 1 else nan
    se = nw_se_mean(x)
    ok = se == se and se > 0
    return {"n": n, "mean": m, "sd": sd, "se_iid": se_iid, "se_hac": se, "t_hac": m / se if ok else nan,
            "mde": (Z95 + Z80) * se if ok else nan, "lo90": m - Z95 * se if ok else nan,
            "hi90": m + Z95 * se if ok else nan}


def power_one_sided(effect: float, se: float, alpha: float = 0.05) -> float:
    if not (se > 0) or not math.isfinite(effect):
        return float("nan")
    return float(norm.cdf(effect / se - norm.ppf(1.0 - alpha)))


def mde(se: float, alpha: float = 0.05, power: float = 0.80) -> float:
    return float((norm.ppf(1.0 - alpha) + norm.ppf(power)) * se)


def shrunk_sharpe(s_hat: float, n_eff: float, K: int) -> float:
    """sign(s) * sqrt(max(0, s^2 - 2 ln K / n_eff))  (DISCOVERY_FRONTIER Cor. 3.3, §8.6)."""
    if not (n_eff > 0) or not math.isfinite(s_hat):
        return float("nan")
    v = s_hat * s_hat - 2.0 * math.log(K) / n_eff
    return math.copysign(math.sqrt(v), s_hat) if v > 0 else 0.0


def stationary_bootstrap_paths(x: np.ndarray, horizon: int, B: int, block: float, seed: int) -> np.ndarray:
    """B resampled paths of length `horizon` (Politis–Romano, mean block length `block`)."""
    x = np.asarray(x, float)
    n = x.size
    rng = np.random.default_rng(seed)
    p = 1.0 / block
    starts = rng.integers(n, size=(B, horizon))
    jump = rng.random((B, horizon)) < p
    idx = np.empty((B, horizon), np.int64)
    idx[:, 0] = starts[:, 0]
    for t in range(1, horizon):
        idx[:, t] = np.where(jump[:, t], starts[:, t], (idx[:, t - 1] + 1) % n)
    return x[idx]
