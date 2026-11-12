"""
§2 — the discrete base case (docs/research/CEILING_THEORY.md §2): repeated horse race with side information and a
proportional cost c per unit of rebalancing turnover.

Objects (finite alphabets; rows = side information x, columns = outcome y):
    P[x, y]      joint law, p_X = P.sum(1) > 0, p(y|x) = P[x] / p_X[x]
    beta[y] > 0  reference ("no trade") portfolio; b[x, y] the bets chosen after seeing x
    T(b)         = sum_x p_X(x) TV(b_x, beta),  TV = half the L1 distance = fraction of wealth moved
    J(b)         = sum_xy P log(b_x(y) / beta(y))            (gross growth extracted from the side information)
    g_c(b)       = g_0(beta) + J(b) − c T(b)                 (net growth rate, Lemma 2.1)
    I_beta       = sum_x p_X(x) D(p(.|x) || beta) = I(X;Y) + D(p_Y || beta)   (J(b) <= I_beta, Cor. 2.2)

Results implemented (numbers refer to the theory document):
    Thm 2.8   optimal bets = clipped likelihood ratio, `optimal_bets_state` / `optimal_strategy`
    Thm 2.5   ceiling Gamma(c) = max_b [J − cT], bounds `pinsker_huber_bound`, `linear_bound`, no trade iff c >= rho_bar
    Def 2.3   information–turnover function, traced parametrically by the cost: `info_turnover_curve`
    Thm 2.9   carried bets (dynamic baseline): `lambda_min`, `dynamic_value_binary` (relative value iteration),
              `huber_dynamic`
Pure numpy/scipy: no I/O, no state.
"""

from __future__ import annotations

from typing import Dict, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import brentq

_TINY = 1e-300


class CeilingInputError(ValueError):
    """An argument is not a probability law / portfolio of the required kind."""


def _law(p: Sequence[float], name: str, *, positive: bool = False, tol: float = 1e-9) -> np.ndarray:
    v = np.asarray(p, dtype=float)
    if v.ndim != 1 or v.size == 0 or not np.all(np.isfinite(v)):
        raise CeilingInputError(f"{name}: a finite one-dimensional law is required")
    if np.any(v < 0) or abs(float(v.sum()) - 1.0) > tol:
        raise CeilingInputError(f"{name}: entries must be >= 0 and sum to 1 (sum = {float(v.sum())!r})")
    if positive and np.any(v <= 0):
        raise CeilingInputError(f"{name}: every entry must be > 0")
    return v


def joint(P: Sequence[Sequence[float]], tol: float = 1e-9) -> np.ndarray:
    """Validated joint law with strictly positive row marginals."""
    a = np.asarray(P, dtype=float)
    if a.ndim != 2 or a.size == 0 or not np.all(np.isfinite(a)):
        raise CeilingInputError("P: a finite two-dimensional joint law is required")
    if np.any(a < 0) or abs(float(a.sum()) - 1.0) > tol:
        raise CeilingInputError(f"P: entries must be >= 0 and sum to 1 (sum = {float(a.sum())!r})")
    if np.any(a.sum(axis=1) <= 0):
        raise CeilingInputError("P: every value of the side information must have positive probability")
    return a


def kl(p: Sequence[float], q: Sequence[float]) -> float:
    """D(p || q) in nats, 0 log 0 = 0, +inf when p charges a point q does not."""
    p_, q_ = np.asarray(p, dtype=float), np.asarray(q, dtype=float)
    m = p_ > 0
    if np.any(q_[m] <= 0):
        return float("inf")
    return float(np.sum(p_[m] * np.log(p_[m] / q_[m])))


def tv(p: Sequence[float], q: Sequence[float]) -> float:
    """Total variation = half the L1 distance = fraction of wealth moved to go from q to p."""
    return 0.5 * float(np.abs(np.asarray(p, dtype=float) - np.asarray(q, dtype=float)).sum())


def marginals(P: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    return P.sum(axis=1), P.sum(axis=0)


def conditional(P: np.ndarray) -> np.ndarray:
    """p(y|x), one row per x (the frictionless Kelly bets, Cor. 2.2)."""
    return P / P.sum(axis=1, keepdims=True)


def mutual_information(P: Sequence[Sequence[float]]) -> float:
    a = joint(P)
    px, py = marginals(a)
    m = a > 0
    return float(np.sum(a[m] * np.log(a[m] / np.outer(px, py)[m])))


def info_beta(P: Sequence[Sequence[float]], beta: Sequence[float]) -> float:
    """I_beta = sum_x p_X(x) D(p(.|x) || beta) = I(X;Y) + D(p_Y || beta): the most the side information can add."""
    a, be = joint(P), _law(beta, "beta", positive=True)
    px = a.sum(axis=1)
    cond = conditional(a)
    return float(sum(px[i] * kl(cond[i], be) for i in range(a.shape[0])))


def baseline_growth(P: Sequence[Sequence[float]], odds: Sequence[float], beta: Sequence[float]) -> float:
    """g_0(beta) = sum_y p_Y(y) log(beta(y) o(y)): growth of never trading."""
    a, be = joint(P), _law(beta, "beta", positive=True)
    o = np.asarray(odds, dtype=float)
    if o.shape != be.shape or np.any(o <= 0):
        raise CeilingInputError("odds: one strictly positive number per outcome")
    return float(a.sum(axis=0) @ np.log(be * o))


def _strategy(b: Sequence[Sequence[float]], shape: Tuple[int, int], tol: float = 1e-8) -> np.ndarray:
    s = np.asarray(b, dtype=float)
    if s.shape != shape or np.any(s < -tol) or np.any(np.abs(s.sum(axis=1) - 1.0) > tol):
        raise CeilingInputError("b: one portfolio (>= 0, sum 1) per value of the side information")
    return np.clip(s, 0.0, None)


def extracted_information(P: Sequence[Sequence[float]], b: Sequence[Sequence[float]], beta: Sequence[float]) -> float:
    """J(b) = sum_xy P log(b_x(y)/beta(y)); −inf if b puts zero on an outcome that can happen."""
    a, be = joint(P), _law(beta, "beta", positive=True)
    s = _strategy(b, a.shape)
    m = a > 0
    if np.any(s[m] <= 0):
        return float("-inf")
    ratio = s / be[None, :]
    return float(np.sum(a[m] * np.log(ratio[m])))


def turnover(P: Sequence[Sequence[float]], b: Sequence[Sequence[float]], beta: Sequence[float]) -> float:
    """T(b) = sum_x p_X(x) TV(b_x, beta)."""
    a, be = joint(P), _law(beta, "beta", positive=True)
    s = _strategy(b, a.shape)
    return float(a.sum(axis=1) @ (0.5 * np.abs(s - be[None, :]).sum(axis=1)))


def growth_rate(
    P: Sequence[Sequence[float]],
    odds: Sequence[float],
    b: Sequence[Sequence[float]],
    beta: Sequence[float],
    c: float,
) -> float:
    """Net growth rate g_c(b) = sum_xy P log(b o) − c T(b) (Lemma 2.1: = g_0(beta) + J(b) − c T(b))."""
    if c < 0:
        raise CeilingInputError("c must be >= 0")
    return baseline_growth(P, odds, beta) + extracted_information(P, b, beta) - c * turnover(P, b, beta)


def kelly_turnover(P: Sequence[Sequence[float]], beta: Sequence[float]) -> float:
    """T_K = sum_x p_X(x) TV(p(.|x), beta): turnover of the frictionless optimum (the only b with J = I_beta)."""
    a = joint(P)
    return turnover(a, conditional(a), beta)


def lr_oscillation(P: Sequence[Sequence[float]], beta: Sequence[float]) -> np.ndarray:
    """rho_x = max_y r_x(y) − min_y r_x(y), r_x = p(.|x)/beta: the most information one unit of turnover buys in x."""
    a, be = joint(P), _law(beta, "beta", positive=True)
    r = conditional(a) / be[None, :]
    return r.max(axis=1) - r.min(axis=1)


def no_trade_cost(P: Sequence[Sequence[float]], beta: Sequence[float]) -> float:
    """rho_bar = max_x rho_x: not trading is optimal if and only if c >= rho_bar (Thm 2.5 (ii))."""
    return float(lr_oscillation(P, beta).max())


# ── Theorem 2.8: the optimal bets are a clipped likelihood ratio ────────────────────────────────────
def _bets_at(lam: float, q: np.ndarray, beta: np.ndarray, c: float) -> np.ndarray:
    """b_lam(y) = median{ q/(lam + c/2), beta, q/(lam − c/2) } (the last one is +inf when lam <= c/2)."""
    low = q / (lam + 0.5 * c)
    if lam > 0.5 * c:
        high = q / (lam - 0.5 * c)
        return np.minimum(np.maximum(beta, low), np.maximum(high, low))
    return np.maximum(beta, low)


def optimal_bets_state(q: Sequence[float], beta: Sequence[float], c: float) -> np.ndarray:
    """
    argmax_b  sum_y q(y) log b(y) − c TV(b, beta)   over the simplex (Thm 2.8).

    KKT: q/b = clip(q/beta; lam − c/2, lam + c/2) — outcomes whose likelihood ratio is above the band are bought
    until the ratio reaches lam + c/2, those below are sold until lam − c/2, the others are held. `lam` solves
    sum_y b = 1 (continuous and non-increasing in lam; bracketed explicitly).
    """
    q_ = _law(q, "q")
    be = _law(beta, "beta", positive=True)
    if q_.shape != be.shape:
        raise CeilingInputError("q and beta must have the same length")
    if c < 0:
        raise CeilingInputError("c must be >= 0")
    if c == 0.0:
        return q_.copy()
    r = q_ / be
    if r.max() - r.min() <= c:  # the posterior is inside the no-trade region of beta
        return be.copy()

    def excess(lam: float) -> float:
        return float(_bets_at(lam, q_, be, c).sum()) - 1.0

    lo = -0.5 * c + 1e-12 * max(1.0, c)
    hi = 0.5 * c + max(1.0, float(r.max())) + 1.0
    lam = brentq(excess, lo, hi, xtol=1e-15, rtol=1e-14, maxiter=500)
    b = _bets_at(lam, q_, be, c)
    return b / b.sum()


def optimal_strategy(P: Sequence[Sequence[float]], beta: Sequence[float], c: float) -> np.ndarray:
    """b*_c: the clipped-likelihood-ratio bets, one row per x (maximiser of J − cT; unique where p(y|x) > 0)."""
    a = joint(P)
    cond = conditional(a)
    return np.vstack([optimal_bets_state(cond[i], beta, c) for i in range(a.shape[0])])


def ceiling(P: Sequence[Sequence[float]], beta: Sequence[float], c: float) -> Dict[str, float]:
    """
    Gamma(c) = max_b [J(b) − c T(b)] and the point (J, T) of the information–turnover curve where it is attained,
    together with the closed-form bounds of Theorem 2.5.
    """
    a = joint(P)
    b = optimal_strategy(a, beta, c)
    J = extracted_information(a, b, beta)
    T = turnover(a, b, beta)
    ib = info_beta(a, beta)
    tk = kelly_turnover(a, beta)
    return {
        "c": float(c),
        "gamma": J - c * T,
        "J": J,
        "T": T,
        "I_beta": ib,
        "T_kelly": tk,
        "kelly_net": ib - c * tk,
        "pinsker_huber": pinsker_huber_bound(a, beta, c),
        "linear": linear_bound(a, beta, c),
        "rho_bar": no_trade_cost(a, beta),
    }


def info_turnover_curve(
    P: Sequence[Sequence[float]], beta: Sequence[float], costs: Sequence[float]
) -> Dict[str, np.ndarray]:
    """
    The information–turnover function traced by its supporting lines (Def. 2.3, Prop. 2.4): for each cost c the
    optimal strategy gives a point (T(c), J(c)) with slope dJ/dT = c. T is non-increasing in c, J − cT = Gamma(c).
    """
    cs = np.asarray(list(costs), dtype=float)
    J, T, G = np.empty(cs.size), np.empty(cs.size), np.empty(cs.size)
    for i, c in enumerate(cs):
        r = ceiling(P, beta, float(c))
        J[i], T[i], G[i] = r["J"], r["T"], r["gamma"]
    return {"c": cs, "J": J, "T": T, "gamma": G}


# ── Theorem 2.5: closed-form bounds ─────────────────────────────────────────────────────────────────
def huber_static(t: float, c: float) -> float:
    """h_c(t) = min_{e >= 0} [2 e^2 + c (t − e)^+] = 2 t^2 (t <= c/4), c t − c^2/8 (t >= c/4)."""
    if t < 0 or c < 0:
        raise CeilingInputError("t and c must be >= 0")
    return 2.0 * t * t if t <= 0.25 * c else c * t - c * c / 8.0


def pinsker_huber_bound(P: Sequence[Sequence[float]], beta: Sequence[float], c: float) -> float:
    """Gamma(c) <= I_beta − sum_x p_X(x) h_c(TV(p(.|x), beta))   (Thm 2.5 (iii); Pinsker + triangle inequality)."""
    a, be = joint(P), _law(beta, "beta", positive=True)
    px = a.sum(axis=1)
    cond = conditional(a)
    loss = sum(px[i] * huber_static(tv(cond[i], be), c) for i in range(a.shape[0]))
    return info_beta(a, be) - float(loss)


def linear_bound(P: Sequence[Sequence[float]], beta: Sequence[float], c: float) -> float:
    """Gamma(c) <= I_beta (1 − c/rho_bar)^+   (Thm 2.5 (iv): at most rho_bar nats per unit of turnover)."""
    rho = no_trade_cost(P, beta)
    if rho <= 0:
        return 0.0
    return info_beta(P, beta) * max(0.0, 1.0 - c / rho)


def information_threshold(P: Sequence[Sequence[float]], c: float) -> float:
    """
    Cor. 2.7 with beta = p_Y: if I(X;Y) < c^2 min_x p_X(x) min_y p_Y(y)^2 / 2 then not trading is optimal.
    Returns that threshold (nats).
    """
    a = joint(P)
    px, py = marginals(a)
    if np.any(py <= 0):
        raise CeilingInputError("every outcome must have positive probability")
    return 0.5 * c * c * float(px.min()) * float(py.min()) ** 2


# ── Theorem 2.9: bets carried from one round to the next ────────────────────────────────────────────
def huber_dynamic(T: float, c: float) -> float:
    """H_c(T) = max_{0 <= l <= c} [l T − l^2/2] = T^2/2 (T <= c), c T − c^2/2 (T >= c)."""
    if T < 0 or c < 0:
        raise CeilingInputError("T and c must be >= 0")
    return 0.5 * T * T if T <= c else c * T - 0.5 * c * c


def pairwise_kelly_turnover(P: Sequence[Sequence[float]]) -> float:
    """T_2 = sum_{x,x'} p_X(x) p_X(x') TV(p(.|x), p(.|x')): turnover of carried Kelly bets with i.i.d. signals."""
    a = joint(P)
    px = a.sum(axis=1)
    cond = conditional(a)
    d = 0.5 * np.abs(cond[:, None, :] - cond[None, :, :]).sum(axis=2)
    return float(px @ d @ px)


def static_loss(P: Sequence[Sequence[float]], beta: Sequence[float], c: float) -> float:
    """L_beta(c) = min_b sum_x p_X(x) [D(p(.|x) || b_x) + c TV(b_x, beta)] = I_beta − Gamma(c)."""
    r = ceiling(P, beta, c)
    return r["I_beta"] - r["gamma"]


def lambda_min(P: Sequence[Sequence[float]], c: float, *, grid: int = 2001) -> Dict[str, float]:
    """
    Lambda(c) = min_beta L_beta(c) for a BINARY outcome (Thm 2.9 (a)); beta is searched on a grid of the open
    unit interval and refined by a bounded scalar minimisation around the best grid point.
    """
    from scipy.optimize import minimize_scalar

    a = joint(P)
    if a.shape[1] != 2:
        raise CeilingInputError("lambda_min: binary outcome only")
    eps = 1.0 / (grid + 1)

    def f(b1: float) -> float:
        return static_loss(a, [b1, 1.0 - b1], c)

    xs = np.linspace(eps, 1.0 - eps, grid)
    vals = np.array([f(float(x)) for x in xs])
    k = int(np.argmin(vals))
    lo, hi = xs[max(k - 1, 0)], xs[min(k + 1, grid - 1)]
    res = minimize_scalar(f, bounds=(float(lo), float(hi)), method="bounded", options={"xatol": 1e-12})
    best = float(res.x) if res.fun <= vals[k] else float(xs[k])
    return {"beta1": best, "loss": float(min(res.fun, vals[k]))}


def dynamic_value_binary(
    P: Sequence[Sequence[float]],
    c: float,
    *,
    grid: int = 401,
    tol: float = 1e-12,
    max_iter: int = 200_000,
) -> Dict[str, float]:
    """
    Optimal long-run LOSS of the carried-bets problem for a binary outcome and i.i.d. rounds (Thm 2.9):

        loss* = lim (1/n) min E sum_t [ D(p(.|X_t) || b_t) + c |b_t − b_{t−1}| ],

    by relative value iteration on a grid of bets (state = previous bet). The optimal growth rate is
    W*(Y|X) − loss*. The grid restricts the policy, so the returned value is an UPPER bound of the true optimal
    loss, converging from above as the grid is refined.
    """
    a = joint(P)
    if a.shape[1] != 2:
        raise CeilingInputError("dynamic_value_binary: binary outcome only")
    if c < 0:
        raise CeilingInputError("c must be >= 0")
    px = a.sum(axis=1)
    q = conditional(a)[:, 0]  # posterior probability of outcome 0, one per x
    eps = 1.0 / (grid + 1)
    g = np.unique(np.concatenate([np.linspace(eps, 1.0 - eps, grid), q[(q > 0) & (q < 1)]]))
    # stage loss D(q_x || b) for every x and every grid bet b
    with np.errstate(divide="ignore", invalid="ignore"):
        d = np.where(q[:, None] > 0, q[:, None] * np.log(q[:, None] / g[None, :]), 0.0) + np.where(
            q[:, None] < 1, (1 - q[:, None]) * np.log((1 - q[:, None]) / (1 - g[None, :])), 0.0
        )
    move = c * np.abs(g[:, None] - g[None, :])  # move[prev, new]
    h = np.zeros(g.size)
    gain = 0.0
    for it in range(max_iter):
        # for each x: best new bet from each previous bet
        best = np.empty((a.shape[0], g.size))
        for i in range(a.shape[0]):
            best[i] = np.min(move + (d[i] + h)[None, :], axis=1)
        new = px @ best
        gain_new = float(new[0])
        new = new - gain_new
        if np.max(np.abs(new - h)) < tol and abs(gain_new - gain) < tol:
            h, gain = new, gain_new
            break
        h, gain = new, gain_new
    return {"loss": gain, "iterations": float(it + 1), "grid": float(g.size)}


def simulate_growth(
    P: Sequence[Sequence[float]],
    odds: Sequence[float],
    b: Sequence[Sequence[float]],
    beta: Sequence[float],
    c: float,
    n: int,
    *,
    carried: bool = False,
    seed: int = 0,
    b0: Optional[Sequence[float]] = None,
) -> Dict[str, float]:
    """
    Monte Carlo of the wealth process for the memoryless strategy b: (1/n) log S_n.
    carried=False: static baseline (turnover TV(b_{X_t}, beta) every round, §2.1);
    carried=True : bets carried over (turnover TV(b_{X_t}, b_{X_{t−1}}), first round from b0 or beta, §2.6).
    """
    a = joint(P)
    be = _law(beta, "beta", positive=True)
    s = _strategy(b, a.shape)
    o = np.asarray(odds, dtype=float)
    rng = np.random.default_rng(seed)
    flat = rng.choice(a.size, size=int(n), p=a.ravel() / a.sum())
    xs, ys = np.divmod(flat, a.shape[1])
    with np.errstate(divide="ignore"):
        gross = np.log(np.maximum(s[xs, ys], _TINY) * o[ys])
    if carried:
        prev = np.vstack([np.asarray(b0 if b0 is not None else be, dtype=float)[None, :], s[xs[:-1]]])
        moved = 0.5 * np.abs(s[xs] - prev).sum(axis=1)
    else:
        moved = 0.5 * np.abs(s[xs] - be[None, :]).sum(axis=1)
    net = gross - c * moved
    return {"growth": float(net.mean()), "gross": float(gross.mean()), "turnover": float(moved.mean()), "n": float(n)}
