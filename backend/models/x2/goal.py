"""
models/x2/goal.py — closed forms for P(W_T >= b) in a lognormal market (docs/research/X2_2027.md §1).

Notation (all annual, continuous compounding): W_0 = 1, target multiple b > e^{rT}, horizon T, collateral rate r,
Sharpe ratio s of the traded excess return, x = volatility of log-wealth (x = k sigma at leverage k on an asset of
volatility sigma). Under P the account is dW/W = (r + x s) dt + x dB.

Four strategy classes, each with its closed form:
  * constant volatility x, judged at T                     p_terminal_constant     (the user's formula, r = 0)
  * constant volatility x, stop in cash once W hits b       p_hit_constant          (first passage, continuous)
  * every admissible strategy (W >= 0): the ceiling         p_ceiling               (Neyman-Pearson / Browne 1999)
  * ceiling with a floor h on a share of the paths           three_level             (W_T in {0, h, b})

Pure functions, no I/O. Vectorised where cheap.
"""

from __future__ import annotations

import math
from typing import Dict

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.stats import norm


class GoalInputError(ValueError):
    """Out-of-domain input (non-positive horizon, b not above the growth of cash, ...)."""


def _check(b: float, r: float, T: float) -> float:
    if T <= 0:
        raise GoalInputError("T must be > 0")
    if b <= 0:
        raise GoalInputError("b must be > 0")
    a = math.log(b) - r * T
    return a


def target_after_tax(tax: float) -> float:
    """Gross multiple needed for x2 after a proportional tax on the year's net gain: 1 + 1/(1 - tax)."""
    if not 0.0 <= tax < 1.0:
        raise GoalInputError("tax in [0, 1)")
    return 1.0 + 1.0 / (1.0 - tax)


# ---------------------------------------------------------------------------------------------------------------
# 1. constant volatility, judged at T
# ---------------------------------------------------------------------------------------------------------------


def p_terminal_constant(s, x, b: float, r: float = 0.0, T: float = 1.0):
    """P(W_T >= b) for log W_T ~ N((r + s x - x^2/2) T, x^2 T):
    Phi(s sqrt T - x sqrt T / 2 - (ln b - rT)/(x sqrt T))."""
    a = _check(b, r, T)
    s = np.asarray(s, dtype=float)
    x = np.asarray(x, dtype=float)
    rt = math.sqrt(T)
    return norm.cdf(s * rt - x * rt / 2.0 - a / (x * rt))


def x_star_terminal(b: float, r: float = 0.0, T: float = 1.0) -> float:
    """argmax_x of p_terminal_constant: x* = sqrt(2 (ln b - rT) / T), independent of s."""
    a = _check(b, r, T)
    if a <= 0:
        raise GoalInputError("target already reached by cash")
    return math.sqrt(2.0 * a / T)


def p_terminal_max_constant(s, b: float, r: float = 0.0, T: float = 1.0):
    """max_x p_terminal_constant = Phi(s sqrt T - sqrt(2 (ln b - rT)))."""
    a = _check(b, r, T)
    return norm.cdf(np.asarray(s, dtype=float) * math.sqrt(T) - math.sqrt(2.0 * a))


def terminal_quantities_constant(s: float, x: float, b: float, h: float = 0.5, r: float = 0.0, T: float = 1.0
                                 ) -> Dict[str, float]:
    """P(W_T >= b), P(W_T < h) and median W_T at constant volatility x (no stop)."""
    g = r + s * x - 0.5 * x * x
    sd = x * math.sqrt(T)
    return {
        "p_target": float(norm.cdf((g * T - math.log(b)) / sd)),
        "p_below_h": float(norm.cdf((math.log(h) - g * T) / sd)),
        "median": float(math.exp(g * T)),
        "log_growth": float(g),
    }


# ---------------------------------------------------------------------------------------------------------------
# 2. constant volatility with a stop at the target (first passage of a drifted Brownian motion)
# ---------------------------------------------------------------------------------------------------------------


def p_hit_constant(s, x, b: float, r: float = 0.0, T: float = 1.0):
    """P(max_{t<=T} W_t >= b) at constant volatility x, continuous monitoring (then the account stops in cash).

    With log W_t = g t + x B_t, g = r + s x - x^2/2, a = ln b > 0:
        Phi((g T - a)/(x sqrt T)) + exp(2 g a / x^2) Phi((-g T - a)/(x sqrt T)).
    (Here r enters the drift; after the stop cash keeps growing, so W_T >= b on the event.)
    """
    if T <= 0 or b <= 1.0:
        raise GoalInputError("need T > 0 and b > 1")
    a = math.log(b)
    s = np.asarray(s, dtype=float)
    x = np.asarray(x, dtype=float)
    g = r + s * x - 0.5 * x * x
    sd = x * math.sqrt(T)
    # exp(2ga/x^2) * Phi(.) computed in log space to stay finite for large |g|
    log_second = 2.0 * g * a / (x * x) + norm.logcdf((-g * T - a) / sd)
    return norm.cdf((g * T - a) / sd) + np.exp(log_second)


def x_star_hit(s: float, b: float, r: float = 0.0, T: float = 1.0, x_max: float = 30.0) -> Dict[str, float]:
    """argmax over x in (0, x_max] of p_hit_constant (bounded scalar search on a unimodal-in-practice curve,
    preceded by a grid scan so a boundary maximum is not missed)."""
    grid = np.linspace(0.02, x_max, 1500)
    vals = p_hit_constant(s, grid, b, r, T)
    i = int(np.argmax(vals))
    lo = grid[max(i - 1, 0)]
    hi = grid[min(i + 1, grid.size - 1)]
    res = minimize_scalar(lambda v: -float(p_hit_constant(s, v, b, r, T)), bounds=(lo, hi), method="bounded",
                          options={"xatol": 1e-6})
    return {"x": float(res.x), "p": float(-res.fun), "at_boundary": bool(i == grid.size - 1)}


# ---------------------------------------------------------------------------------------------------------------
# 3. the ceiling over all strategies (Neyman-Pearson; Browne 1999; Follmer-Leukert 1999)
# ---------------------------------------------------------------------------------------------------------------


def p_ceiling(s, b: float, r: float = 0.0, T: float = 1.0):
    """sup over admissible strategies (W >= 0) of P(W_T >= b) = Phi(Phi^{-1}(e^{rT}/b) + s sqrt T).

    Valid as an UPPER bound whenever there is a martingale measure Q with dQ/dP = exp(-s B_T - s^2 T/2) (s = the
    largest Sharpe ratio available, constant); attained in a complete market by replicating b * 1{B_T >= c}. On the
    complement the terminal wealth is 0, so P(W_T < h) = 1 - p_ceiling for every h in (0, b].
    """
    a = _check(b, r, T)
    q = math.exp(-a)  # = e^{rT}/b
    if q >= 1.0:
        return np.ones_like(np.asarray(s, dtype=float))
    # |s|: with a negative Sharpe the optimal claim is written on the short side (the bound depends on theta'theta)
    return norm.cdf(norm.ppf(q) + np.abs(np.asarray(s, dtype=float)) * math.sqrt(T))


def sharpe_for_ceiling(p: float, b: float, r: float = 0.0, T: float = 1.0) -> float:
    """Smallest s with p_ceiling(s) >= p."""
    a = _check(b, r, T)
    return float((norm.ppf(p) - norm.ppf(math.exp(-a))) / math.sqrt(T))


def martingale_bound(b: float, r: float = 0.0, T: float = 1.0) -> float:
    """p_ceiling at s = 0: e^{rT}/b (optional stopping: a fair game cannot multiply by b with probability > 1/b)."""
    return float(min(1.0, math.exp(r * T) / b))


# ---------------------------------------------------------------------------------------------------------------
# 4. three-level target: W_T = b on A, h on B, 0 on C (the frontier P(x2) vs P(W_T < h))
# ---------------------------------------------------------------------------------------------------------------


def three_level(s: float, b: float, h: float, q_loss: float, r: float = 0.0, T: float = 1.0) -> Dict[str, float]:
    """Optimal claim with Q(C) = q_loss of total loss, a floor h elsewhere and b on the best paths.

    Budget: e^{-rT} [b Q(A) + h (1 - Q(A) - q_loss)] = 1  =>  Q(A) = (e^{rT} - h (1 - q_loss)) / (b - h).
    The sets are ordered by the likelihood ratio dP/dQ (Neyman-Pearson): A = {B_T high}, C = {B_T low}. Then
        P(A) = Phi(Phi^{-1}(Q(A)) + s sqrt T),   P(C) = Phi(Phi^{-1}(q_loss) - s sqrt T).
    q_loss = 1 - e^{rT}/b gives back the ceiling (no floor). Returns c_A, c_C: thresholds on the Q-Brownian state
    y_T (the policy in models.x2.policies uses them).
    """
    _check(b, r, T)
    if not 0.0 < h < b:
        raise GoalInputError("need 0 < h < b")
    growth = math.exp(r * T)
    q_a = (growth - h * (1.0 - q_loss)) / (b - h)
    if not 0.0 < q_loss < 1.0:
        raise GoalInputError("q_loss in (0, 1)")
    if q_a <= 0.0:
        raise GoalInputError("floor too high for the budget: q_A <= 0")
    if q_a + q_loss > 1.0 + 1e-12:
        raise GoalInputError("q_A + q_loss > 1: use p_ceiling (no floor)")
    rt = math.sqrt(T)
    s = abs(s)  # sets ordered by the likelihood ratio: a negative Sharpe flips the side, not the value
    p_a = float(norm.cdf(norm.ppf(q_a) + s * rt))
    p_c = float(norm.cdf(norm.ppf(q_loss) - s * rt))
    return {
        "q_A": float(q_a), "q_C": float(q_loss),
        "p_target": p_a, "p_zero": p_c, "p_floor": float(1.0 - p_a - p_c),
        # thresholds on the Q-Brownian state y_T ~ N(0, T) under Q: A = {y_T >= c_A}, C = {y_T < c_C}
        "c_A": float(-rt * norm.ppf(q_a)), "c_C": float(rt * norm.ppf(q_loss)),
    }


def frontier_given_loss(s: float, b: float, h: float, beta: float, r: float = 0.0, T: float = 1.0
                        ) -> Dict[str, float]:
    """max P(W_T >= b) subject to P(W_T < h) <= beta (W_T >= 0). If the ceiling already satisfies it, returns it."""
    pc = float(p_ceiling(s, b, r, T))
    if 1.0 - pc <= beta:
        return {"p_target": pc, "p_below_h": 1.0 - pc, "binding": False}
    rt = math.sqrt(T)
    q_loss = float(norm.cdf(norm.ppf(beta) + abs(s) * rt))
    out = three_level(s, b, h, q_loss, r, T)
    return {"p_target": out["p_target"], "p_below_h": out["p_zero"], "binding": True, "q_loss": q_loss}


# ---------------------------------------------------------------------------------------------------------------
# one-shot digital bought from a dealer (call spread), Black-Scholes pricing with an implied-vol premium and skew
# ---------------------------------------------------------------------------------------------------------------


def digital_call_probability(s: float, sigma: float, b: float, r: float = 0.0, T: float = 1.0,
                             sigma_implied: float | None = None, skew: float = 0.0, cost: float = 0.0
                             ) -> Dict[str, float]:
    """Buy digitals (narrow call spreads) paying b' per unit with the whole budget, hold to T.

    Physical: log S_T/S_0 ~ N((r + s sigma - sigma^2/2) T, sigma^2 T). Dealer price of the digital at log-moneyness
    m = ln(K/F): e^{-rT} [N(d2(sigma_i(m))) - vega_F(m) * skew], sigma_i(m) = sigma_implied + skew * m
    (skew < 0 for equity indices: the upside digital costs MORE than N(d2)). `cost` = proportional round-trip cost
    on the premium. The payoff ratio is b' = b (the whole budget buys b of payoff), so the strike solves
    price(m) * (1 + cost) = 1/b. Returns the strike m and P(S_T >= K).
    """
    si = sigma if sigma_implied is None else sigma_implied
    rt = math.sqrt(T)
    target_price = 1.0 / (b * (1.0 + cost))

    def price(m: float) -> float:
        sv = max(1e-4, si + skew * m)
        d2 = (-m - 0.5 * sv * sv * T) / (sv * rt)
        d1 = d2 + sv * rt
        vega_f = norm.pdf(d1) * rt  # dC/dsigma per unit forward (undiscounted)
        # digital = -dC/dK = e^{-rT}[N(d2) - F * vega' * dsigma/dK], dsigma/dK = skew / K
        dig = norm.cdf(d2) - vega_f * skew / math.exp(m)
        return math.exp(-r * T) * dig

    lo, hi = -3.0, 3.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if price(mid) > target_price:
            lo = mid
        else:
            hi = mid
    m = 0.5 * (lo + hi)
    # P(ln S_T/F >= m), ln F/S0 = rT
    mu = (s * sigma - 0.5 * sigma * sigma) * T
    p = float(norm.sf((m - mu) / (sigma * rt)))
    return {"log_moneyness_vs_forward": m, "p_target": p, "price_per_unit": price(m)}
