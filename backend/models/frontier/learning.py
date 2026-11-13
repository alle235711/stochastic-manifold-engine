"""
§4–§5 of docs/research/DISCOVERY_FRONTIER.md — a Bayesian learner who pays a cost per bet.

Model (BL). Cumulative gross return of the candidate rule at unit leverage R_t = vartheta theta t + sigma B_t, with
vartheta in {0, 1} ("the edge is real") of prior probability p0; wealth dS/S = pi dR − c |pi| dt (c = cost per unit
of leverage per unit time: one round trip per bet). Information time u = theta^2 t / (2 sigma^2) (nats the
frictionless oracle earns), kappa = c / theta (cost per bet over gross edge per bet), posterior w = sigmoid(Lambda),
Lambda_u = logit(p0) ± u + sqrt(2) B_u (+ if real).

    Thm 4.2   optimal learner: pi = theta (w − kappa)^+ / sigma^2 — no trade while w <= kappa (dead zone);
              growth rate per unit u:  real  (w − kappa)^+ (2 − kappa − w),   not real  −(w − kappa)^+ (w + kappa)
    Thm 4.3   tuition          C1 = lim [(1 − kappa)^2 G − growth | real]   (closed form, two branches)
              false discovery  L0 = total expected loss | not real          (closed form, two branches)
    Thm 4.4   P(ever trades | not real) = min(1, e^(−d)),  d = logit(kappa) − logit(p0);
              P(trades by G | real) = Phi((G − d)/sqrt(2G)) + e^d Phi(−(G + d)/sqrt(2G));  E[first trade | real] = d
    Thm 4.5   K candidates, at most one real (prob. p0, uniform): no candidate is traded before its own log
              likelihood ratio reaches a_K = log K + logit(kappa) − logit(p0); expected number of false candidates
              ever traded <= e^(−d) (K − 1)/K (<= e^(−d) if none is real), d = logit(kappa) − logit(p0);
              growth | real <= (1 − kappa)^2 G
              exp(−(a_K − G)^2/(4G)) when G <= a_K
    Prop. 4.6 unknown sign (J = ±1, prior 1/2): cost of learning C(kappa), threshold log((1 + kappa)/(1 − kappa))
    Prop. 5.2 exponentially decaying edge: the oracle keeps the fraction 1 − 4k + 3k^2 + 2k^2 log(1/k) of G
All quantities are in nats. Pure numpy/scipy: no I/O.
"""

from __future__ import annotations

import math
from typing import Callable, Dict, Optional

import numpy as np
from scipy import integrate
from scipy.special import expit, log_ndtr
from scipy.stats import norm


class LearningInputError(ValueError):
    pass


def _logit(p: float) -> float:
    return math.log(p) - math.log1p(-p)


def _check(kappa: float, p0: float) -> None:
    if not (0.0 <= kappa < 1.0):
        raise LearningInputError("kappa (cost / gross edge per bet) must be in [0, 1)")
    if not (0.0 < p0 < 1.0):
        raise LearningInputError("p0 must be in (0, 1)")


def dead_zone_distance(kappa: float, p0: float) -> float:
    """d = logit(kappa) − logit(p0): nats of log-odds the evidence must add before the first trade (0 if p0 > kappa)."""
    _check(kappa, p0)
    if kappa == 0.0:
        return 0.0
    return max(_logit(kappa) - _logit(p0), 0.0)


def tuition(kappa: float, p0: float) -> float:
    """
    Thm 4.3: C1 = lim_{G→∞} [(1 − kappa)^2 G − E(log-wealth | real)], the nats a real edge costs to someone who starts
    with prior p0:   p0 >= kappa:  log(1/p0) − kappa^2 (1 − p0)/p0
                     p0 <= kappa:  (1 − kappa)^2 [1 + logit(kappa) − logit(p0)] + log(1/kappa) − (1 − kappa)
    """
    _check(kappa, p0)
    if p0 >= kappa:
        return math.log(1.0 / p0) - kappa * kappa * (1.0 - p0) / p0
    return (1.0 - kappa) ** 2 * (1.0 + _logit(kappa) - _logit(p0)) + math.log(1.0 / kappa) - (1.0 - kappa)


def false_discovery_loss(kappa: float, p0: float) -> float:
    """
    Thm 4.3: L0 = total expected log-wealth lost when the edge is NOT real:
        p0 <= kappa:  (p0/(1 − p0)) (1 − kappa)^2
        p0 >= kappa:  kappa (1 − kappa) − kappa^2 log(p0/kappa) + (1 − kappa^2) log((1 − kappa)/(1 − p0))
    """
    _check(kappa, p0)
    if p0 <= kappa:
        return p0 / (1.0 - p0) * (1.0 - kappa) ** 2
    extra = kappa * kappa * math.log(p0 / kappa) if kappa > 0 else 0.0
    return kappa * (1.0 - kappa) - extra + (1.0 - kappa * kappa) * math.log((1.0 - kappa) / (1.0 - p0))


def prob_ever_trade_null(kappa: float, p0: float) -> float:
    """Thm 4.4: probability that a non-existent edge is ever traded = min(1, prior odds / threshold odds)."""
    _check(kappa, p0)
    return math.exp(-dead_zone_distance(kappa, p0))


def prob_trade_by(information: float, kappa: float, p0: float, real: bool = True) -> float:
    """Thm 4.4: probability that the first trade happens before information time G (inverse Gaussian law)."""
    _check(kappa, p0)
    if information < 0:
        raise LearningInputError("information must be >= 0")
    d = dead_zone_distance(kappa, p0)
    if d == 0.0:
        return 1.0
    if information == 0.0:
        return 0.0
    s = math.sqrt(2.0 * information)
    if real:
        return float(norm.cdf((information - d) / s) + math.exp(d + log_ndtr(-(information + d) / s)))
    return float(norm.cdf(-(information + d) / s) + math.exp(-d) * norm.cdf((information - d) / s))


def _occupation(y: np.ndarray, horizon: float) -> np.ndarray:
    """
    Expected occupation density up to time G of y_u = u + sqrt(2) B_u at the point y (Lemma 4.1):
        e^((y−|y|)/2) Phi((G − |y|)/sqrt(2G)) − e^((y+|y|)/2) Phi(−(G + |y|)/sqrt(2G));  G = inf: min(1, e^y).
    """
    y = np.asarray(y, dtype=float)
    ay = np.abs(y)
    if math.isinf(horizon):
        return np.exp(np.minimum(y, 0.0))
    s = math.sqrt(2.0 * horizon)
    first = np.exp(0.5 * (y - ay) + log_ndtr((horizon - ay) / s))
    second = np.exp(0.5 * (y + ay) + log_ndtr(-(horizon + ay) / s))
    return np.maximum(first - second, 0.0)


def _rate_real(x: np.ndarray, kappa: float) -> np.ndarray:
    w = expit(x)
    return np.maximum(w - kappa, 0.0) * (2.0 - kappa - w)


def _rate_null(x: np.ndarray, kappa: float) -> np.ndarray:
    w = expit(x)
    return np.maximum(w - kappa, 0.0) * (w + kappa)


def _threshold(kappa: float) -> float:
    return -math.inf if kappa == 0.0 else _logit(kappa)


def learner_growth_real(information: float, kappa: float, p0: float) -> float:
    """E[log-wealth of the optimal learner up to information time G | the edge is real] (Thm 4.2 + Lemma 4.1)."""
    _check(kappa, p0)
    if information <= 0:
        return 0.0
    x0, xs = _logit(p0), _threshold(kappa)
    lo = max(xs, x0 - 60.0)
    hi = x0 + information + 12.0 * math.sqrt(2.0 * information) + 40.0
    pts = [p for p in (x0,) if lo < p < hi]
    val, _ = integrate.quad(lambda x: float(_rate_real(x, kappa) * _occupation(x - x0, information)), lo, hi,
                            points=pts or None, limit=600)
    return val


def learner_loss_null(information: float, kappa: float, p0: float) -> float:
    """E[log-wealth LOST by the optimal learner up to information time G | the edge is not real] (>= 0)."""
    _check(kappa, p0)
    if information <= 0:
        return 0.0
    x0, xs = _logit(p0), _threshold(kappa)
    lo = max(xs, x0 - information - 12.0 * math.sqrt(2.0 * information) - 40.0)
    hi = x0 + 80.0
    pts = [p for p in (x0,) if lo < p < hi]
    val, _ = integrate.quad(lambda x: float(_rate_null(x, kappa) * _occupation(-(x - x0), information)), lo, hi,
                            points=pts or None, limit=600)
    return val


def bayes_value(information: float, kappa: float, p0: float) -> float:
    """p0 E[growth | real] − (1 − p0) E[loss | not real] >= 0: the value of the candidate to the learner (nats)."""
    return p0 * learner_growth_real(information, kappa, p0) - (1.0 - p0) * learner_loss_null(information, kappa, p0)


def oracle_growth(information: float, kappa: float) -> float:
    """(1 − kappa)^2 G: who knows that the edge is real."""
    if not (0.0 <= kappa) or information < 0:
        raise LearningInputError("kappa >= 0 and information >= 0")
    return max(1.0 - kappa, 0.0) ** 2 * information


def dead_time_periods(kappa: float, p0: float, sharpe_per_bet: float, bets_per_period: float = 1.0) -> float:
    """Expected calendar periods before the first trade when the edge is real: d / (n s^2 / 2)."""
    if sharpe_per_bet <= 0 or bets_per_period <= 0:
        raise LearningInputError("sharpe_per_bet > 0 and bets_per_period > 0")
    return dead_zone_distance(kappa, p0) / (0.5 * bets_per_period * sharpe_per_bet ** 2)


# ── K candidates with a cost per bet (Thm 4.5) and edges too short-lived to be learnt (Cor. 5.3) ─────
def needle_dead_zone(kappa: float, p0: float, n_candidates: float) -> float:
    """
    Thm 4.5(ii): a_K = log K + logit(kappa) − logit(p0), the log-likelihood ratio a candidate must reach before the
    optimal learner trades it (prior p0 that one of the K candidates is real, uniform over which). May be <= 0.
    """
    _check(kappa, p0)
    if kappa <= 0.0 or n_candidates < 1:
        raise LearningInputError("kappa must be in (0, 1) and n_candidates >= 1")
    return math.log(n_candidates) + _logit(kappa) - _logit(p0)


def false_candidates_bound(kappa: float, p0: float, n_candidates: float, real: bool = True) -> float:
    """
    Thm 4.5(iii): E[number of false candidates ever traded] <= e^(−d) (K − 1)/K when one candidate is real and
    <= e^(−d) when none is (then all K are false), d = logit(kappa) − logit(p0): in both cases at most
    (prior odds)/(threshold odds), whatever K.
    """
    _check(kappa, p0)
    if kappa <= 0.0 or n_candidates < 1:
        raise LearningInputError("kappa must be in (0, 1) and n_candidates >= 1")
    base = math.exp(-(_logit(kappa) - _logit(p0)))
    return base * (n_candidates - 1.0) / n_candidates if real else base


def late_learning_fraction(information: float, distance: float) -> float:
    """
    Cor. 5.3 / Thm 4.5(iv): if the log-likelihood ratio must travel `distance` before the first trade and the edge
    carries only G = `information` nats in its whole life, the learner keeps at most the fraction
    P(first passage <= G) <= exp(−(distance − G)^2 / (4G)) of the oracle's growth (1 when G >= distance).
    """
    if information < 0:
        raise LearningInputError("information must be >= 0")
    if distance <= information:
        return 1.0
    if information == 0:
        return 0.0
    return math.exp(-((distance - information) ** 2) / (4.0 * information))


def first_passage_prob(information: float, distance: float) -> float:
    """P(sup_{u <= G} (u + sqrt(2) B_u) >= distance): the exact probability bounded by late_learning_fraction."""
    if information < 0:
        raise LearningInputError("information must be >= 0")
    if distance <= 0:
        return 1.0
    if information == 0:
        return 0.0
    s = math.sqrt(2.0 * information)
    return float(norm.cdf((information - distance) / s) + math.exp(distance + log_ndtr(-(information + distance) / s)))


def simulate_needle_learner(edge_per_bet: float, sd_per_bet: float, cost_per_bet: float, p0: float,
                            n_candidates: int, n_bets: int, n_paths: int, real: bool, seed: int = 0
                            ) -> Dict[str, float]:
    """
    Thm 4.5 away from the diffusion limit: K independent Gaussian return streams, at most one with a drift
    (candidate 0 when `real`). The learner holds the exact posterior w_k = (p0/K) L_k / (1 − p0 + (p0/K) sum_j L_j)
    and bets pi_k = (edge w_k − cost)^+ / sd^2 on each; wealth is multiplied by 1 + sum_k pi_k (r_k − cost).
    Returns mean log-wealth with its standard error, the mean number of false candidates ever traded, the fraction
    of paths on which the real one was traded, and the smallest log-likelihood ratio at which any candidate was
    traded (never below a_K, by algebra).
    """
    if (sd_per_bet <= 0 or edge_per_bet <= 0 or cost_per_bet <= 0 or n_bets < 1 or n_paths < 2 or n_candidates < 1
            or not (0 < p0 < 1)):
        raise LearningInputError("invalid simulation parameters")
    rng = np.random.default_rng(seed)
    k = int(n_candidates)
    ll = np.zeros((n_paths, k))
    logw = np.zeros(n_paths)
    ever = np.zeros((n_paths, k), dtype=bool)
    min_ll_traded = math.inf
    drift = np.zeros(k)
    if real:
        drift[0] = edge_per_bet
    step = edge_per_bet / sd_per_bet ** 2
    half = 0.5 * edge_per_bet ** 2 / sd_per_bet ** 2
    for _ in range(n_bets):
        m = ll.max(axis=1, keepdims=True)
        lik = np.exp(ll - m)
        denom = (1.0 - p0) * np.exp(-m) + (p0 / k) * lik.sum(axis=1, keepdims=True)
        w = (p0 / k) * lik / denom
        pi = np.maximum(edge_per_bet * w - cost_per_bet, 0.0) / sd_per_bet ** 2
        traded = pi > 0
        if traded.any():
            min_ll_traded = min(min_ll_traded, float(ll[traded].min()))
            ever |= traded
        r = drift + sd_per_bet * rng.standard_normal((n_paths, k))
        logw += np.log(np.maximum(1.0 + (pi * (r - cost_per_bet)).sum(axis=1), 1e-300))
        ll += step * r - half
    false_ever = ever[:, 1:] if real else ever
    return {"mean_log_wealth": float(logw.mean()), "se": float(logw.std(ddof=1) / math.sqrt(n_paths)),
            "mean_false_ever_traded": float(false_ever.sum(axis=1).mean()),
            "frac_real_traded": float(ever[:, 0].mean()) if real else math.nan,
            "min_loglr_when_traded": min_ll_traded,
            "information": 0.5 * n_bets * (edge_per_bet / sd_per_bet) ** 2, "kappa": cost_per_bet / edge_per_bet}


# ── unknown sign (Prop. 4.6) and Gaussian prior (Oss. 4.7) ──────────────────────────────────────────
def sign_threshold(kappa: float) -> float:
    """|log-odds| needed before trading when only the sign is unknown: log((1 + kappa)/(1 − kappa))."""
    if not (0.0 <= kappa < 1.0):
        raise LearningInputError("kappa in [0, 1)")
    return math.log1p(kappa) - math.log1p(-kappa)


def sign_learning_cost(kappa: float) -> float:
    """
    Prop. 4.6: C(kappa) = lim [(1 − kappa)^2 G − growth] for J = ±1 with prior 1/2:
    (1 − k)^2 [log((1 + k)/(1 − k))/4 + k/(2(1 + k))] + log(2/(1 + k)) − k(1 − k)/(1 + k);  C(0) = log 2.
    """
    if not (0.0 <= kappa < 1.0):
        raise LearningInputError("kappa in [0, 1)")
    k = kappa
    return ((1 - k) ** 2 * (0.25 * sign_threshold(k) + k / (2 * (1 + k))) + math.log(2 / (1 + k))
            - k * (1 - k) / (1 + k))


def sign_learner_growth(information: float, kappa: float) -> float:
    """E[log-wealth] up to G when the sign is unknown: integral of E(|tanh(L/2)| − kappa)^{+2}, L ~ N(4u, 8u)."""
    if not (0.0 <= kappa < 1.0) or information < 0:
        raise LearningInputError("kappa in [0, 1), information >= 0")
    if information == 0:
        return 0.0

    def inner(u: float) -> float:
        s = math.sqrt(8.0 * u)
        xs = sign_threshold(kappa)
        pts = [p for p in (-xs, xs) if abs(p - 4.0 * u) < 10.0 * s]

        def f(x: float) -> float:
            return max(abs(math.tanh(0.5 * x)) - kappa, 0.0) ** 2 * float(norm.pdf(x, 4.0 * u, s))

        return integrate.quad(f, 4.0 * u - 10.0 * s, 4.0 * u + 10.0 * s, points=pts or None, limit=300)[0]

    return integrate.quad(inner, 0.0, information, limit=300)[0]


def gaussian_prior_growth(information: float) -> float:
    """Oss. 4.7: drift ~ N(0, v0), no cost: learner's growth = G − log(1 + 2G)/2 (G = mean oracle growth)."""
    if information < 0:
        raise LearningInputError("information >= 0")
    return information - 0.5 * math.log1p(2.0 * information)


# ── edges that fade (§5) ────────────────────────────────────────────────────────────────────────────
def decaying_oracle_fraction(kappa0: float) -> float:
    """
    Prop. 5.2: theta_t = theta_0 exp(−t/tau), cost ratio kappa0 at t = 0. The oracle trades while kappa_t < 1 and keeps
    the fraction 1 − 4k + 3k^2 + 2k^2 log(1/k) of the lifetime information G_inf = theta_0^2 tau / (4 sigma^2).
    """
    if not (0.0 <= kappa0):
        raise LearningInputError("kappa0 >= 0")
    if kappa0 >= 1.0:
        return 0.0
    if kappa0 == 0.0:
        return 1.0
    k = kappa0
    return 1.0 - 4.0 * k + 3.0 * k * k + 2.0 * k * k * math.log(1.0 / k)


def profile_growth_real(total_information: float, kappa_of_u: Callable[[float], float], p0: float,
                        n_nodes: int = 96) -> float:
    """
    E[log-wealth | real] when the cost ratio depends on information time (known profile of the edge):
    integral over u in (0, G) of E[(w − kappa(u))^+ (2 − kappa(u) − w)], Lambda_u ~ N(logit p0 + u, 2u).
    """
    if not (0.0 < p0 < 1.0) or total_information < 0:
        raise LearningInputError("p0 in (0,1), total_information >= 0")
    if total_information == 0:
        return 0.0
    x0 = _logit(p0)
    nodes, weights = np.polynomial.legendre.leggauss(n_nodes)
    us = 0.5 * total_information * (nodes + 1.0)
    ws = 0.5 * total_information * weights
    total = 0.0
    for u, wgt in zip(us, ws):
        k = float(kappa_of_u(float(u)))
        if not (k < 1.0):
            continue
        k = max(k, 0.0)
        s = math.sqrt(2.0 * u)
        lo = max(_threshold(k), x0 + u - 12 * s)
        hi = x0 + u + 12 * s
        if hi <= lo:
            continue
        val = integrate.quad(lambda x: float(_rate_real(x, k)) * norm.pdf(x, x0 + u, s), lo, hi, limit=200)[0]
        total += wgt * val
    return total


def decaying_kappa(kappa0: float, total_information: float) -> Callable[[float], float]:
    """kappa(u) = kappa0 / sqrt(1 − u/G_inf) for an exponentially decaying edge (Prop. 5.2)."""
    def k(u: float) -> float:
        rem = 1.0 - u / total_information
        return math.inf if rem <= 0 else kappa0 / math.sqrt(rem)
    return k


# ── discrete simulator (verification of Thm 4.2–4.4 away from the diffusion limit) ──────────────────
def simulate_learner(edge_per_bet: float, sd_per_bet: float, cost_per_bet: float, p0: float, n_bets: int,
                     n_paths: int, real: bool, seed: int = 0, exact_log: bool = True,
                     believed_edge: Optional[float] = None) -> Dict[str, float]:
    """
    n_paths independent learners, n_bets Gaussian bets r = vartheta*edge + sd*eps each. Before each bet the learner
    holds the posterior w (exact Bayes for the two-point prior {0, believed_edge}) and bets
    pi = (believed_edge*w − cost)^+ / sd^2; wealth is multiplied by 1 + pi r − cost pi (exact_log) or grows by the
    quadratic approximation. Returns mean log-wealth, its standard error, the fraction of paths that ever traded
    and the mean number of bets before the first trade (among those that traded).
    """
    if sd_per_bet <= 0 or edge_per_bet <= 0 or cost_per_bet < 0 or n_bets < 1 or n_paths < 2 or not (0 < p0 < 1):
        raise LearningInputError("invalid simulation parameters")
    th = edge_per_bet if believed_edge is None else believed_edge
    rng = np.random.default_rng(seed)
    lam = np.full(n_paths, _logit(p0))
    logw = np.zeros(n_paths)
    first = np.full(n_paths, -1)
    drift = edge_per_bet if real else 0.0
    for t in range(n_bets):
        w = expit(lam)
        pi = np.maximum(th * w - cost_per_bet, 0.0) / sd_per_bet ** 2
        r = drift + sd_per_bet * rng.standard_normal(n_paths)
        newly = (pi > 0) & (first < 0)
        first[newly] = t
        if exact_log:
            logw += np.log(np.maximum(1.0 + pi * r - cost_per_bet * pi, 1e-300))
        else:
            logw += pi * r - cost_per_bet * pi - 0.5 * (pi * sd_per_bet) ** 2
        lam += th * r / sd_per_bet ** 2 - 0.5 * th * th / sd_per_bet ** 2
    traded = first >= 0
    return {"mean_log_wealth": float(logw.mean()), "se": float(logw.std(ddof=1) / math.sqrt(n_paths)),
            "frac_traded": float(traded.mean()),
            "mean_first_trade": float(first[traded].mean()) if traded.any() else math.nan,
            "information": 0.5 * n_bets * (edge_per_bet / sd_per_bet) ** 2, "kappa": cost_per_bet / edge_per_bet}
