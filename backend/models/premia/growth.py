"""
growth.py — growth, Kelly, halving probability and Sharpe inference for docs/research/PREMIA_X2.md.

Conventions. An account with collateral yield r_c (per year) holds k units of an excess-return stream with annual
mean mu and volatility sigma (Sharpe S = mu / sigma), rebalanced continuously. Its log growth per year is

    g(k) = r_c + k mu - k^2 sigma^2 / 2,          Kelly k* = mu / sigma^2,   g(k*) = r_c + S^2 / 2,
    k = f k*  =>  g = r_c + S^2 (f - f^2 / 2),     log-wealth volatility f S.

Required Sharpe for a target growth g_T at the fraction f of Kelly:  S*(f) = sqrt((g_T - r_c) / (f - f^2/2)).
Probability that wealth EVER falls to a fraction x < 1 of its start (Brownian log-wealth, drift g, vol s):
x^(2 g / s^2); at the fraction f of Kelly 2 g / s^2 = 2/f - 1 (for r_c = 0), so P(ever halve) = (1/2)^(2/f - 1).

Pure numpy/scipy: no I/O.
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.stats import norm

LN2 = math.log(2.0)


class PremiaInputError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------------------------
# closed forms (continuous rebalancing, Gaussian log-wealth)
# ---------------------------------------------------------------------------------------------------------------


def growth_at_fraction(sharpe: float, f: float, r_c: float = 0.0) -> float:
    """Annual log growth r_c + S^2 (f - f^2/2) at the fraction f of Kelly."""
    return r_c + sharpe * sharpe * (f - 0.5 * f * f)


def required_sharpe(g_target: float = LN2, f: float = 1.0, r_c: float = 0.0) -> float:
    """S*(f) = sqrt((g_T - r_c) / (f - f^2/2)); 0 if the cash yield alone reaches the target."""
    if not (0.0 < f < 2.0):
        raise PremiaInputError("f must be in (0, 2)")
    need = g_target - r_c
    return 0.0 if need <= 0 else math.sqrt(need / (f - 0.5 * f * f))


def leverage_for_growth(mu: float, sigma: float, g_target: float = LN2, r_c: float = 0.0) -> Optional[float]:
    """Smallest k >= 0 with r_c + k mu - k^2 sigma^2/2 = g_T; None if unreachable at any leverage."""
    if sigma <= 0:
        raise PremiaInputError("sigma must be > 0")
    need = g_target - r_c
    if need <= 0:
        return 0.0
    disc = mu * mu - 2.0 * sigma * sigma * need
    if mu <= 0 or disc < 0:
        return None
    return (mu - math.sqrt(disc)) / (sigma * sigma)


def p_ever_below(x: float, drift: float, vol: float) -> float:
    """P(min_t log W_t <= log x) for Brownian log-wealth with drift > 0 (else 1): x^(2 drift / vol^2)."""
    if not (0 < x < 1):
        raise PremiaInputError("x must be in (0, 1)")
    if vol <= 0:
        return 0.0 if drift >= 0 else 1.0
    if drift <= 0:
        return 1.0
    return float(x ** (2.0 * drift / (vol * vol)))


def p_below_within(x: float, drift: float, vol: float, horizon: float) -> float:
    """P(min_{t<=T} log W_t <= log x), reflection formula for Brownian motion with drift (T in years)."""
    if not (0 < x < 1):
        raise PremiaInputError("x must be in (0, 1)")
    if horizon <= 0:
        return 0.0
    a = -math.log(x)  # > 0, the distance to the barrier
    if vol <= 0:
        return 1.0 if drift * horizon <= -a else 0.0
    s = vol * math.sqrt(horizon)
    t1 = norm.cdf((-a - drift * horizon) / s)
    expo = -2.0 * drift * a / (vol * vol)
    t2 = math.exp(expo) * norm.cdf((-a + drift * horizon) / s) if expo < 700 else 0.0
    return float(min(1.0, t1 + t2))


def p_halving_kelly_fraction(f: float) -> float:
    """(1/2)^(2/f - 1): probability of ever halving at the fraction f of Kelly (r_c = 0, continuous)."""
    return float(0.5 ** (2.0 / f - 1.0))


def years_to_show(true_sharpe: float, threshold: float, alpha: float = 0.05, power: float = 0.80) -> float:
    """Years of data for a one-sided test of S <= threshold to reject with the given power when S = true_sharpe
    (annual Sharpe, SE ~ 1/sqrt(years), iid to first order). inf if true_sharpe <= threshold."""
    gap = true_sharpe - threshold
    if gap <= 0:
        return float("inf")
    z = norm.ppf(1 - alpha) + norm.ppf(power)
    return float((z / gap) ** 2 * (1.0 + true_sharpe ** 2 / 2.0 / 252.0))


# ---------------------------------------------------------------------------------------------------------------
# Sharpe inference
# ---------------------------------------------------------------------------------------------------------------


def nw_lag(n: int) -> int:
    return int(np.floor(4.0 * (max(n, 1) / 100.0) ** (2.0 / 9.0)))


def hac_var_mean(x: np.ndarray, lag: Optional[int] = None) -> float:
    """Newey-West (Bartlett) variance of the sample mean."""
    n = x.size
    L = nw_lag(n) if lag is None else int(lag)
    e = x - x.mean()
    s = float(e @ e) / n
    for ell in range(1, min(L, n - 1) + 1):
        s += 2.0 * (1.0 - ell / (L + 1.0)) * float(e[ell:] @ e[:-ell]) / n
    return max(s, 0.0) / n


def sharpe_stats(x: Sequence[float], periods_per_year: float, k_trials: int = 1) -> Dict[str, float]:
    """Annualised Sharpe of per-period excess returns with HAC delta-method SE and one-sided 95 % bounds
    (uncorrected and Bonferroni over k_trials)."""
    v = np.asarray(x, dtype=float)
    v = v[np.isfinite(v)]
    n = v.size
    if n < 10:
        raise PremiaInputError("need at least 10 finite returns")
    m, sd = float(v.mean()), float(v.std(ddof=1))
    if sd <= 0:
        raise PremiaInputError("zero variance")
    sp = m / sd
    var_sp = hac_var_mean(v) / (sd * sd) + sp * sp / (2.0 * n)
    q = math.sqrt(periods_per_year)
    S, se = sp * q, math.sqrt(var_sp) * q
    z1 = norm.ppf(0.95)
    zk = norm.ppf(1 - 0.05 / max(1, k_trials))
    return {
        "n": int(n),
        "years": n / periods_per_year,
        "mean_ann": m * periods_per_year,
        "vol_ann": sd * q,
        "sharpe": S,
        "se": se,
        "lb95": S - z1 * se,
        "ub95": S + z1 * se,
        "lb95_bonf": S - zk * se,
        "t": S / se if se > 0 else float("nan"),
        "z_bonf": float(zk),
    }


def stationary_bootstrap_indices(n: int, mean_block: float, rng: np.random.Generator, length: Optional[int] = None
                                 ) -> np.ndarray:
    """Politis-Romano stationary bootstrap: indices of one resample of `length` (default n) from a series of n."""
    length = n if length is None else int(length)
    p = 1.0 / max(1.0, float(mean_block))
    out = np.empty(length, dtype=np.int64)
    starts = rng.random(length) < p
    starts[0] = True
    new_pos = rng.integers(0, n, size=length)
    pos = 0
    for t in range(length):
        pos = new_pos[t] if starts[t] else (pos + 1) % n
        out[t] = pos
    return out


def bootstrap_sharpe_ci(x: Sequence[float], periods_per_year: float, mean_block: float, reps: int = 2000,
                        seed: int = 20261118) -> Dict[str, float]:
    v = np.asarray(x, dtype=float)
    v = v[np.isfinite(v)]
    rng = np.random.default_rng(seed)
    q = math.sqrt(periods_per_year)
    s = np.empty(reps)
    for r in range(reps):
        b = v[stationary_bootstrap_indices(v.size, mean_block, rng)]
        sd = b.std(ddof=1)
        s[r] = b.mean() / sd * q if sd > 0 else 0.0
    return {"p05": float(np.quantile(s, 0.05)), "p50": float(np.quantile(s, 0.5)), "p95": float(np.quantile(s, 0.95))}


# ---------------------------------------------------------------------------------------------------------------
# realised paths
# ---------------------------------------------------------------------------------------------------------------


def path_log_growth(x: np.ndarray, k: float, cash: Optional[np.ndarray] = None, periods_per_year: float = 252.0
                    ) -> float:
    """Annualised realised log growth of an account earning `cash` per period plus k x per period.
    -inf if the account is ruined (1 + cash + k x <= 0 in some period)."""
    c = 0.0 if cash is None else cash
    a = 1.0 + c + k * x
    if np.any(a <= 0):
        return float("-inf")
    return float(np.mean(np.log(a)) * periods_per_year)


def ruin_leverage(x: np.ndarray, cash: Optional[np.ndarray] = None) -> float:
    """Largest k with 1 + cash + k x > 0 in every period (inf if no period has x < 0)."""
    c = np.zeros_like(x) if cash is None else np.broadcast_to(cash, x.shape)
    neg = x < 0
    if not np.any(neg):
        return float("inf")
    return float(np.min((1.0 + c[neg]) / (-x[neg])))


def kelly_leverage(x: np.ndarray, cash: Optional[np.ndarray] = None, periods_per_year: float = 252.0,
                   k_max: float = 100.0) -> float:
    """argmax_k of the realised log growth on [0, min(k_max, ruin leverage)) (concave: bounded scalar search)."""
    hi = min(float(k_max), 0.999999 * ruin_leverage(x, cash))
    res = minimize_scalar(lambda k: -path_log_growth(x, k, cash, periods_per_year), bounds=(0.0, hi),
                          method="bounded", options={"xatol": 1e-5})
    return float(res.x)


def max_drawdown(log_wealth: np.ndarray) -> float:
    """Maximum drawdown as a fraction (0..1) of a log-wealth path."""
    lw = np.concatenate([[0.0], np.asarray(log_wealth, dtype=float)])
    peak = np.maximum.accumulate(lw)
    return float(1.0 - np.exp(np.min(lw - peak)))


def wealth_path(x: np.ndarray, k: float, cash: Optional[np.ndarray] = None) -> np.ndarray:
    c = 0.0 if cash is None else cash
    a = np.maximum(1.0 + c + k * x, 1e-300)
    return np.cumsum(np.log(a))


def bootstrap_halving(x: np.ndarray, k: float, periods_per_year: float, horizons_years: Sequence[float],
                      mean_block: float, reps: int = 2000, seed: int = 20261118,
                      cash_per_period: float = 0.0) -> Dict[str, float]:
    """P(wealth touches 1/2 of the start within each horizon), P(x2 at the horizon) and the median growth,
    from stationary-block resamples of the per-period excess returns x."""
    rng = np.random.default_rng(seed)
    v = np.asarray(x, dtype=float)
    v = v[np.isfinite(v)]
    out: Dict[str, float] = {}
    for h in horizons_years:
        L = int(round(h * periods_per_year))
        halved = 0
        doubled = 0
        g = np.empty(reps)
        for r in range(reps):
            b = v[stationary_bootstrap_indices(v.size, mean_block, rng, L)]
            lw = wealth_path(b, k, cash_per_period)
            if lw.min() <= -LN2:
                halved += 1
            if lw[-1] >= LN2 * h:
                doubled += 1
            g[r] = lw[-1] / h
        out[f"p_halve_{h:g}y"] = halved / reps
        out[f"p_x2peryear_at_{h:g}y"] = doubled / reps
        out[f"median_growth_{h:g}y"] = float(np.median(g))
        out[f"p05_growth_{h:g}y"] = float(np.quantile(g, 0.05))
    return out


def after_tax_growth(yearly_gross_returns: Sequence[float], tax: float = 0.26, carry_years: int = 4) -> float:
    """Annualised log growth after a yearly tax on positive P&L with loss carry-forward (FIFO, expiry after
    `carry_years` years), wealth reinvested. Returns are simple yearly returns of the account."""
    w = 1.0
    losses = []  # [amount, expiry_year_index]
    R = list(yearly_gross_returns)
    for y, r in enumerate(R):
        pnl = w * r
        losses = [[a, e] for a, e in losses if e >= y and a > 0]
        if pnl < 0:
            losses.append([-pnl, y + carry_years])
            w += pnl
        else:
            taxable = pnl
            for item in losses:
                use = min(item[0], taxable)
                item[0] -= use
                taxable -= use
                if taxable <= 0:
                    break
            w += pnl - tax * taxable
        if w <= 0:
            return float("-inf")
    return math.log(w) / len(R) if R else 0.0


# ---------------------------------------------------------------------------------------------------------------
# combination
# ---------------------------------------------------------------------------------------------------------------


def combined_sharpe(sharpes: Sequence[float], corr: np.ndarray) -> float:
    """sqrt(s' R^-1 s): Sharpe of the tangency combination of streams with Sharpe s and correlation R."""
    s = np.asarray(sharpes, dtype=float)
    R = np.asarray(corr, dtype=float)
    return float(math.sqrt(max(0.0, s @ np.linalg.solve(R, s))))


def tangency_sharpe(X: np.ndarray, periods_per_year: float) -> Dict[str, object]:
    """In-sample tangency of the columns of X (T x N excess returns): weights (sum |w| = 1) and annual Sharpe."""
    mu = X.mean(axis=0)
    S = np.cov(X, rowvar=False)
    w = np.linalg.solve(S, mu)
    w = w / np.sum(np.abs(w))
    p = X @ w
    return {"weights": w.tolist(), "sharpe": float(p.mean() / p.std(ddof=1) * math.sqrt(periods_per_year))}
