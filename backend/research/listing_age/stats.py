"""
research/listing_age/stats.py — statistics of a daily return series (pure; numpy only + the project's Newey–West).

* mean, Newey–West SE (crypto.forcedflow.stats.newey_west_se, lag floor(4 (T/100)^(2/9))), t, MDE = 2.486 SE;
* circular block bootstrap (block 10 days, 2000 draws, seed 20261118) of the mean and of the growth
  mean log(1 + lambda r);
* annualised Sharpe (x sqrt 365), max drawdown of the compounded NAV, share of the total from the 5 best days and the
  mean without them;
* lambda* = clip(kelly_fraction * mu / var, lo, hi).
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np

from crypto.forcedflow.stats import newey_west_se, nw_lag

from .rules import GATES, Gates


def circular_block_indices(T: int, block: int, draws: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    nb = int(math.ceil(T / block))
    starts = rng.integers(0, T, size=(draws, nb))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]) % T
    return idx.reshape(draws, nb * block)[:, :T]


def growth(r: np.ndarray, lam: float) -> float:
    x = 1.0 + lam * np.asarray(r, float)
    if np.any(x <= 0):
        return float("-inf")
    return float(np.mean(np.log(x)))


def max_drawdown(r: np.ndarray, lam: float = 1.0) -> float:
    x = np.maximum(1.0 + lam * np.asarray(r, float), 1e-12)
    nav = np.cumprod(x)
    peak = np.maximum.accumulate(np.concatenate([[1.0], nav]))[1:]
    return float(np.max(1.0 - nav / peak)) if nav.size else 0.0


def kelly_lambda(mu: float, var: float, g: Gates = GATES) -> float:
    if not (np.isfinite(mu) and np.isfinite(var)) or var <= 0:
        return g.lambda_lo
    return float(np.clip(g.kelly_fraction * mu / var, g.lambda_lo, g.lambda_hi))


def summarize(
    r: Sequence[float],
    *,
    lambdas: Sequence[float] = (1.0,),
    g: Gates = GATES,
    boot: bool = True,
) -> Dict[str, object]:
    r = np.asarray(r, float)
    T = int(r.size)
    out: Dict[str, object] = {"T": T}
    if T < 2:
        return out
    mu = float(r.mean())
    sd = float(r.std(ddof=1))
    se = newey_west_se(r)
    order = np.argsort(r)[::-1]
    best = order[: g.best_days]
    tot = float(r.sum())
    out.update(
        mean=mu,
        sd=sd,
        nw_lag=nw_lag(T),
        se_nw=se,
        t_nw=mu / se if se > 0 else float("nan"),
        mde=g.mde_factor * se,
        sharpe_annual=mu / sd * math.sqrt(365.0) if sd > 0 else float("nan"),
        share_positive=float(np.mean(r > 0)),
        share_zero=float(np.mean(r == 0)),
        best_days_share_of_total=float(r[best].sum() / tot) if tot != 0 else float("nan"),
        mean_without_best_days=float(np.delete(r, best).mean()),
        worst_day=float(r.min()),
        best_day=float(r.max()),
        max_drawdown_lambda1=max_drawdown(r, 1.0),
    )
    gr = {}
    for lam in lambdas:
        gr[f"{lam:g}"] = {"growth_per_day": growth(r, lam), "max_drawdown": max_drawdown(r, lam)}
    out["growth"] = gr
    if boot:
        idx = circular_block_indices(T, g.bootstrap_block_days, g.bootstrap_draws, g.seed)
        bm = r[idx].mean(axis=1)
        out["boot_mean_q05_q95"] = [float(np.quantile(bm, 0.05)), float(np.quantile(bm, 0.95))]
        out["boot_share_mean_le_0"] = float(np.mean(bm <= 0))
        for lam in lambdas:
            x = 1.0 + lam * r[idx]
            with np.errstate(invalid="ignore", divide="ignore"):
                gb = np.where(np.all(x > 0, axis=1), np.log(np.maximum(x, 1e-300)).mean(axis=1), -np.inf)
            gr[f"{lam:g}"]["boot_q05_q95"] = [float(np.quantile(gb, 0.05)), float(np.quantile(gb, 0.95))]
    return out


def regress_on(r: np.ndarray, x: np.ndarray) -> Dict[str, Optional[float]]:
    """OLS r = a + b x; alpha t-stat with Newey–West on the residual-adjusted alpha series."""
    r, x = np.asarray(r, float), np.asarray(x, float)
    if r.size < 3 or np.var(x) == 0:
        return {"alpha": None, "beta": None, "t_alpha_nw": None}
    b = float(np.cov(r, x, ddof=1)[0, 1] / np.var(x, ddof=1))
    a_series = r - b * x
    a = float(a_series.mean())
    se = newey_west_se(a_series)
    return {"alpha": a, "beta": b, "t_alpha_nw": a / se if se > 0 else None}
