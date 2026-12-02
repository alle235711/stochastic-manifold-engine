"""
crypto/hlb/stats.py — inference and growth for a daily return series (pure).

  hac_summary        mean, Newey-West SE (lag floor(4 (T/100)^(2/9))), one-sided t and p, MDE, annualised Sharpe
  block_ci           circular block bootstrap CIs (block 10 days, seed 20261128) of the mean and the Sharpe
  deflated_sharpe    Bailey & Lopez de Prado (2014): P(true SR > SR0) with SR0 the expected maximum of N null
                     trial Sharpe ratios, V the cross-trial variance of the per-period Sharpe (or 1/T)
  kelly_growth       leverage m on the unit series with cross-margin liquidation (equity -> 0 when the pessimistic
                     intraday worst mark crosses the maintenance requirement); m* maximises the empirical mean log
                     growth; f m* paths of 365 days by circular block bootstrap: P(x2), median log growth, P(<1/2),
                     median max drawdown — with the point mean and with the mean shifted to its lower 95% bound
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np
from scipy import stats as sps

from models.market_making.stats import mde, newey_west_se, nw_lag

EULER = 0.5772156649015329
SEED = 20261128
BLOCK = 10


def hac_summary(x: Sequence[float], periods_per_year: float = 365.0) -> Dict[str, float]:
    x = np.asarray(x, dtype=np.float64)
    T = x.size
    if T < 3:
        return dict(T=T, mean=float("nan"))
    mu = float(x.mean())
    sd = float(x.std(ddof=1))
    se = float(newey_west_se(x))
    tstat = mu / se if se > 0 else float("nan")
    return dict(T=T, mean=mu, sd=sd, se_hac=se, lag=nw_lag(T), t_hac=tstat,
                p_one_sided=float(1.0 - sps.norm.cdf(tstat)) if np.isfinite(tstat) else float("nan"),
                mde=float(mde(se)), sharpe_ann=mu / sd * math.sqrt(periods_per_year) if sd > 0 else float("nan"),
                skew=float(sps.skew(x)), kurt=float(sps.kurtosis(x, fisher=False)),
                ci95_lo=mu - 1.959964 * se, ci95_hi=mu + 1.959964 * se, lb95_one_sided=mu - 1.644854 * se)


def _cbb_index(T: int, n: int, block: int, rng) -> np.ndarray:
    nb = -(-n // block)
    starts = rng.integers(0, T, size=nb)
    idx = (starts[:, None] + np.arange(block)[None, :]) % T
    return idx.ravel()[:n]


def block_ci(x: Sequence[float], reps: int = 10000, block: int = BLOCK, seed: int = SEED,
             periods_per_year: float = 365.0) -> Dict[str, float]:
    x = np.asarray(x, dtype=np.float64)
    T = x.size
    rng = np.random.default_rng(seed)
    mus = np.empty(reps)
    shs = np.empty(reps)
    for r in range(reps):
        y = x[_cbb_index(T, T, block, rng)]
        mus[r] = y.mean()
        s = y.std(ddof=1)
        shs[r] = y.mean() / s * math.sqrt(periods_per_year) if s > 0 else np.nan
    q = lambda a, p: float(np.nanquantile(a, p))  # noqa: E731
    return dict(mean_lo=q(mus, 0.025), mean_hi=q(mus, 0.975), sharpe_lo=q(shs, 0.025), sharpe_hi=q(shs, 0.975),
                sharpe_lb95_one_sided=q(shs, 0.05), block=block, reps=reps, seed=seed)


def expected_max_sharpe(n_trials: float, var_sr: float) -> float:
    n = max(float(n_trials), 1.0)
    if n <= 1:
        return 0.0
    return math.sqrt(var_sr) * ((1 - EULER) * sps.norm.ppf(1 - 1 / n) + EULER * sps.norm.ppf(1 - 1 / (n * math.e)))


def deflated_sharpe(x: Sequence[float], n_trials: float, var_sr: Optional[float] = None) -> Dict[str, float]:
    """Per-period Sharpe; var_sr = cross-trial variance of per-period Sharpe ratios (None -> 1/T)."""
    x = np.asarray(x, dtype=np.float64)
    T = x.size
    sd = x.std(ddof=1)
    sr = x.mean() / sd if sd > 0 else 0.0
    g3 = float(sps.skew(x))
    g4 = float(sps.kurtosis(x, fisher=False))
    v = (1.0 / T) if var_sr is None or not np.isfinite(var_sr) or var_sr <= 0 else float(var_sr)
    sr0 = expected_max_sharpe(n_trials, v)
    den = math.sqrt(max(1 - g3 * sr + (g4 - 1) / 4 * sr * sr, 1e-12))
    z = (sr - sr0) * math.sqrt(T - 1) / den
    return dict(sr_period=float(sr), sr0_period=float(sr0), n_trials=float(n_trials), var_sr=v,
                dsr=float(sps.norm.cdf(z)), sr0_ann=float(sr0 * math.sqrt(365.0)))


def _log1p_lev(r: np.ndarray, worst: np.ndarray, mm: np.ndarray, m: float) -> np.ndarray:
    liq = (1.0 + m * worst) <= m * mm
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.log(np.maximum(1.0 + m * r, 1e-300))
    out[liq | (1.0 + m * r <= 0)] = -np.inf
    return out


def kelly_m(r, worst, mm, m_cap: float, grid: Optional[np.ndarray] = None) -> float:
    grid = np.linspace(0.0, m_cap, 401) if grid is None else grid
    best, best_m = 0.0, 0.0
    for m in grid[1:]:
        g = _log1p_lev(r, worst, mm, m)
        val = float(np.mean(g)) if np.all(np.isfinite(g)) else -np.inf
        if val > best:
            best, best_m = val, float(m)
    return best_m


def growth_paths(r, worst, mm, m: float, days: int = 365, paths: int = 10000, block: int = BLOCK,
                 seed: int = SEED) -> Dict[str, float]:
    r = np.asarray(r, float)
    worst = np.asarray(worst, float)
    mm = np.asarray(mm, float)
    T = r.size
    rng = np.random.default_rng(seed)
    lg = _log1p_lev(r, worst, mm, m) if m > 0 else np.zeros(T)
    final = np.empty(paths)
    mdd = np.empty(paths)
    for k in range(paths):
        idx = _cbb_index(T, days, block, rng)
        path = np.cumsum(lg[idx])
        if not np.all(np.isfinite(path)):
            final[k] = -np.inf
            mdd[k] = 1.0
            continue
        final[k] = path[-1]
        peak = np.maximum.accumulate(np.concatenate([[0.0], path]))
        mdd[k] = float(1 - np.exp(np.min(np.concatenate([[0.0], path]) - peak)))
    fin = np.where(np.isfinite(final), final, -1e9)
    return dict(m=float(m), p_x2=float(np.mean(fin >= math.log(2))), p_below_half=float(np.mean(fin < math.log(0.5))),
                p_ruin=float(np.mean(~np.isfinite(final))), median_log_growth=float(np.median(fin)),
                mean_log_growth_per_day=float(np.mean(lg)) if np.all(np.isfinite(lg)) else float("-inf"),
                median_max_drawdown=float(np.median(mdd)), paths=paths, days=days, block=block, seed=seed)


def kelly_report(r, worst, mm, m_cap: float, lb_shift: float, fractions=(0.25, 0.5)) -> Dict[str, Dict]:
    """Point: the empirical series. LB: the series shifted down by lb_shift (= mean - one-sided 95% lower bound)."""
    out = {}
    for label, rr in (("point", np.asarray(r, float)), ("lower_bound", np.asarray(r, float) - lb_shift)):
        ms = kelly_m(rr, worst, mm, m_cap)
        out[label] = dict(m_star=ms, m_cap=m_cap,
                          **{f"f{f}": growth_paths(rr, worst, mm, f * ms) for f in fractions})
    return out
