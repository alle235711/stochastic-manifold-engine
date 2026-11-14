"""
crypto/thinbook/stats.py — inference helpers of the thin-book study (pure numpy; fixed seeds).

Newey–West, MDE and the lag rule come from `models.market_making.stats` (the project's convention); here are the
two resampling schemes the pre-registration names (7-day calendar blocks) and the Kaplan–Meier fill probability.
"""

from __future__ import annotations

from typing import Dict, Sequence, Tuple

import numpy as np

from models.market_making.stats import mde, newey_west_se

DAY_MS = 86_400_000


def block_ids(ts_ms: Sequence[int], origin_ms: int, block_days: int = 7) -> np.ndarray:
    """Index of the `block_days` calendar block (from `origin_ms`) each timestamp falls in."""
    return ((np.asarray(ts_ms, np.int64) - origin_ms) // (block_days * DAY_MS)).astype(np.int64)


def bootstrap_ratio(
    num: Sequence[float], den: Sequence[float], blocks: Sequence[int], *, n_blocks: int, draws: int, seed: int
) -> np.ndarray:
    """Bootstrap distribution of Σnum / Σden when whole blocks are resampled with replacement.

    `n_blocks` is the number of blocks of the WINDOW (empty blocks are resampled too: a week without events is
    part of the sampling variability). Draws whose denominator is zero are NaN."""
    num, den, blocks = np.asarray(num, float), np.asarray(den, float), np.asarray(blocks, np.int64)
    bn = np.bincount(blocks, weights=num, minlength=n_blocks)[:n_blocks]
    bd = np.bincount(blocks, weights=den, minlength=n_blocks)[:n_blocks]
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, n_blocks, size=(draws, n_blocks))
    sn, sd = bn[pick].sum(axis=1), bd[pick].sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(sd != 0, sn / sd, np.nan)


def ratio_summary(
    num: Sequence[float],
    den: Sequence[float],
    blocks: Sequence[int],
    *,
    n_blocks: int,
    draws: int,
    seed: int,
    lower_level: float = 0.90,
) -> Dict[str, float]:
    """Point ratio, bootstrap SE, one-sided lower bound at `lower_level`, and the central 90 % interval."""
    num, den = np.asarray(num, float), np.asarray(den, float)
    point = float(num.sum() / den.sum()) if den.sum() != 0 else float("nan")
    dist = bootstrap_ratio(num, den, blocks, n_blocks=n_blocks, draws=draws, seed=seed)
    dist = dist[np.isfinite(dist)]
    if dist.size == 0:
        return {"point": point, "se": float("nan"), "lower": float("nan"), "lo90": float("nan"), "hi90": float("nan")}
    return {
        "point": point,
        "se": float(dist.std(ddof=1)) if dist.size > 1 else float("nan"),
        "lower": float(np.quantile(dist, 1.0 - lower_level)),
        "lo90": float(np.quantile(dist, 0.05)),
        "hi90": float(np.quantile(dist, 0.95)),
    }


def daily_summary(r: Sequence[float], *, draws: int, seed: int, block_days: int = 7) -> Dict[str, float]:
    """Mean of a daily series with Newey–West SE, MDE, t, and a 90 % interval from non-overlapping 7-day blocks."""
    x = np.asarray(r, float)
    x = x[np.isfinite(x)]
    n = x.size
    if n < 2:
        return {"n": int(n), "mean": float("nan"), "se_nw": float("nan"), "t": float("nan"), "mde": float("nan"),
                "lo90": float("nan"), "hi90": float("nan"), "geo": float("nan")}
    se = newey_west_se(x)
    nb = n // block_days
    if nb >= 2:
        b = x[: nb * block_days].reshape(nb, block_days).mean(axis=1)
        rng = np.random.default_rng(seed)
        dist = b[rng.integers(0, nb, size=(draws, nb))].mean(axis=1)
        lo, hi = float(np.quantile(dist, 0.05)), float(np.quantile(dist, 0.95))
    else:
        lo = hi = float("nan")
    geo = float(np.expm1(np.log1p(x).mean())) if np.all(x > -1) else float("nan")
    return {
        "n": int(n),
        "mean": float(x.mean()),
        "se_nw": float(se),
        "t": float(x.mean() / se) if se > 0 else float("nan"),
        "mde": mde(se),
        "lo90": lo,
        "hi90": hi,
        "geo": geo,
    }


def max_drawdown(nav: Sequence[float]) -> float:
    """Largest peak-to-trough loss as a positive fraction of the peak."""
    v = np.asarray(nav, float)
    if v.size == 0:
        return float("nan")
    peak = np.maximum.accumulate(v)
    return float(np.max(1.0 - v / peak))


def km_prob_within(durations: Sequence[float], observed: Sequence[bool], horizon: float) -> Tuple[float, int]:
    """Kaplan–Meier estimate of P(T <= horizon) with right censoring; returns (probability, number of episodes).

    `durations` are times to the event (observed) or to censoring; ties: events before censorings."""
    d = np.asarray(durations, float)
    e = np.asarray(observed, bool)
    n = d.size
    if n == 0:
        return float("nan"), 0
    order = np.lexsort((~e, d))
    d, e = d[order], e[order]
    surv = 1.0
    at_risk = n
    i = 0
    while i < n and d[i] <= horizon:
        j = i
        deaths = 0
        while j < n and d[j] == d[i]:
            deaths += int(e[j])
            j += 1
        if deaths:
            surv *= 1.0 - deaths / at_risk
        at_risk -= j - i
        i = j
    return float(1.0 - surv), int(n)
