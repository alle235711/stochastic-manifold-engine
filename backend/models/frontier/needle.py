"""
§3 of docs/research/DISCOVERY_FRONTIER.md — one real edge among K candidates ("needle").

Hypotheses P_1..P_K against a null P_0, uniform prior, likelihood ratios L_k = dP_k/dP_0, l = log L_J the log-wealth
of the oracle who knows the true index J, G = E l its mean (lifetime information). Under the orthogonality
hypothesis (O): E_j[L_k | L_j] = 1 for k != j (candidates living on independent components),

    Thm 3.1    max(G − log K, 0) <= D <= E log(1 − 1/K + e^(l − log K)) <= E (l − log K)^+ + E e^(−|l − log K|)
    Cor. 3.2   Gaussian needle (l ~ N(G, 2G)):  D <= (G − log K)^+ + (1 + sqrt(G/pi)) exp(−(G − log K)^2 / (4G))
               for G >= log K / 3, and D <= log(1 + (e^(2G) − 1)/K) always (second moment)
    Thm 3.1    product model, refined lower bound:  D >= E (l − log K)^+ − E_0 (log A)^-,
               A = (1/K) sum of the other K − 1 likelihood ratios  ("a call on the evidence struck at log K")
    Ex. 3.4    lottery family (evidence arrives in one lump with probability q):  D ~ (G − q log K)^+

D = KL(mixture || null) is the ceiling for every causal learner and controls every test (evidence.py, Thm 2.1–2.3).
Pure numpy/scipy: no I/O.
"""

from __future__ import annotations

import math
from typing import Dict

import numpy as np
from scipy import integrate
from scipy.stats import binom, norm


class NeedleInputError(ValueError):
    pass


def _check(information: float, n_candidates: float) -> None:
    if not (information >= 0) or not math.isfinite(information):
        raise NeedleInputError("information must be finite and >= 0")
    if n_candidates < 1:
        raise NeedleInputError("n_candidates must be >= 1")


def call_on_evidence(log_wealth_samples, n_candidates: float) -> float:
    """E (l − log K)^+ from draws of the oracle's log-wealth: the leading term of the learnable information."""
    ell = np.asarray(log_wealth_samples, dtype=float)
    if ell.size == 0 or n_candidates < 1:
        raise NeedleInputError("need samples and n_candidates >= 1")
    return float(np.mean(np.maximum(ell - math.log(n_candidates), 0.0)))


def lower(information: float, n_candidates: float) -> float:
    """(G − log K)^+: what the uniform mixture secures (Thm 3.1, left)."""
    _check(information, n_candidates)
    return max(information - math.log(n_candidates), 0.0)


def upper_from_log_wealth(log_wealth_samples, n_candidates: float) -> float:
    """
    Thm 3.1 (right) from draws of the oracle's log-wealth l under the truth:
    mean of log(1 − 1/K + exp(l − log K)). Valid under (O); no Gaussian assumption.
    """
    ell = np.asarray(log_wealth_samples, dtype=float)
    if ell.size == 0 or n_candidates < 1:
        raise NeedleInputError("need samples and n_candidates >= 1")
    k = float(n_candidates)
    base = -math.inf if k == 1.0 else math.log1p(-1.0 / k)
    return float(np.mean(np.logaddexp(base, ell - math.log(k))))


def gaussian_upper_integral(information: float, n_candidates: float) -> float:
    """E log(1 − 1/K + exp(G + sqrt(2G) xi − log K)), xi ~ N(0,1): Thm 3.1 for the Gaussian needle (quadrature)."""
    _check(information, n_candidates)
    g, k = float(information), float(n_candidates)
    if g == 0:
        return 0.0
    base = -math.inf if k == 1.0 else math.log1p(-1.0 / k)
    s = math.sqrt(2.0 * g)

    def f(x: float) -> float:
        return float(np.logaddexp(base, g + s * x - math.log(k))) * float(norm.pdf(x))

    val, _ = integrate.quad(f, -12.0, 12.0, limit=400, points=[(math.log(k) - g) / s] if abs((math.log(k) - g) / s) < 12
                            else None)
    return max(val, 0.0)


def gaussian_upper_closed(information: float, n_candidates: float) -> float:
    """
    Cor. 3.2: explicit upper bound of D for the Gaussian needle, the minimum of
      G,   log(1 + (e^(2G) − 1)/K)   (second moment),   and
      (G − l)^+ + (1 + sqrt(G/pi)) e^(−(G − l)^2/(4G))                   if G >= l/3,
      e^(2G − l) + (1/2 + sqrt(G/pi)) e^(−(l − G)^2/(4G))                if G <  l/3,      l = log K.
    """
    _check(information, n_candidates)
    g, ell = float(information), math.log(n_candidates)
    if g == 0:
        return 0.0
    tail = math.exp(-((g - ell) ** 2) / (4.0 * g))
    if g >= ell / 3.0:
        piece = max(g - ell, 0.0) + (1.0 + math.sqrt(g / math.pi)) * tail
    else:
        piece = math.exp(2.0 * g - ell) + (0.5 + math.sqrt(g / math.pi)) * tail
    second = math.log1p(math.expm1(min(2.0 * g, 700.0)) / n_candidates) if 2.0 * g < 700.0 else math.inf
    return min(g, second, piece)


def gaussian_exact_mc(information: float, n_candidates: int, n_draws: int = 20000, seed: int = 0,
                      chunk: int = 2_000_000) -> Dict[str, float]:
    """
    Monte Carlo of D = E_M log((1/K) sum_k exp(a Z_k − a^2/2)), a = sqrt(2G), with Z_J ~ N(a, 1) and the others N(0, 1).
    The oracle's log-wealth l = a Z_J − a^2/2 has known mean G and is used as a control variate with the
    regression coefficient (bias O(1/n)). Returns the estimate and its standard error (verification only).
    """
    _check(information, n_candidates)
    if n_candidates < 1 or n_draws < 2:
        raise NeedleInputError("n_candidates >= 1 and n_draws >= 2")
    rng = np.random.default_rng(seed)
    g, k = float(information), int(n_candidates)
    a = math.sqrt(2.0 * g)
    tot = np.empty(n_draws)
    own_all = np.empty(n_draws)
    per = max(1, chunk // max(k, 1))
    done = 0
    while done < n_draws:
        m = min(per, n_draws - done)
        own = g + a * rng.standard_normal(m)  # a Z_J − a^2/2 under the truth
        if k > 1:
            others = a * rng.standard_normal((m, k - 1)) - g
            tot[done:done + m] = np.logaddexp(own, np.logaddexp.reduce(others, axis=1))
        else:
            tot[done:done + m] = own
        own_all[done:done + m] = own
        done += m
    var_own = float(own_all.var())
    coef = float(np.cov(tot, own_all)[0, 1] / var_own) if var_own > 0 else 0.0
    adj = tot - coef * (own_all - g)
    return {"value": float(adj.mean()) - math.log(k), "se": float(adj.std(ddof=1) / math.sqrt(n_draws)),
            "control_coefficient": coef}


def phase(information: float, n_candidates: float) -> str:
    """Coarse reading of Cor. 3.2: 'below' (closed bound <= 0.05 nat), 'above' (G − log K >= 1), else 'critical'."""
    _check(information, n_candidates)
    if gaussian_upper_closed(information, n_candidates) <= 0.05:
        return "below"
    if information - math.log(n_candidates) >= 1.0:
        return "above"
    return "critical"


# ── the lottery family (Ex. 3.4): exact finite computation ──────────────────────────────────────────
def lottery(q_true: float, q_null: float, n_candidates: int) -> Dict[str, float]:
    """
    K independent events. Null: each has probability q_null. Hypothesis j: event j has probability q_true, the others
    q_null. Returns the oracle information G = KL(Bern(q_true) || Bern(q_null)), the exact learnable information
    D = KL(M || P_0), and the two sides of Thm 3.1. (O) holds: the components are independent.
    """
    if not (0 < q_null < 1) or not (0 < q_true < 1) or n_candidates < 1:
        raise NeedleInputError("probabilities in (0,1), n_candidates >= 1")
    k = int(n_candidates)
    hi = q_true / q_null  # likelihood ratio when the event happens
    lo = (1.0 - q_true) / (1.0 - q_null)  # ... when it does not
    g = q_true * math.log(hi) + (1.0 - q_true) * math.log(lo)
    n_other = np.arange(0, k)  # number of the K − 1 other events that happen
    pmf = binom.pmf(n_other, k - 1, q_null)
    keep = pmf > 0
    n_other, pmf = n_other[keep], pmf[keep]
    rest = n_other * hi + (k - 1 - n_other) * lo
    d = float(q_true * np.sum(pmf * np.log((hi + rest) / k)) + (1.0 - q_true) * np.sum(pmf * np.log((lo + rest) / k)))
    base = 1.0 - 1.0 / k
    up = q_true * math.log(base + hi / k) + (1.0 - q_true) * math.log(base + lo / k)
    call = q_true * max(math.log(hi) - math.log(k), 0.0) + (1.0 - q_true) * max(math.log(lo) - math.log(k), 0.0)
    drag = 0.0
    if k > 1:
        log_a = np.log(rest / k)  # A = (1/K) sum of the K − 1 other likelihood ratios, under the null
        drag = float(np.sum(pmf * np.maximum(-log_a, 0.0)))
    return {"oracle": g, "learnable": d, "lower": max(g - math.log(k), 0.0), "upper": up,
            "lump": math.log(hi), "penalty": g - d, "call": call, "others_drag": drag,
            "lower_refined": max(g - math.log(k), call - drag, 0.0)}
