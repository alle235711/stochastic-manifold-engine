"""
§2 and §6 of docs/research/DISCOVERY_FRONTIER.md — growth, evidence and the minimum provable edge.

Finite alphabets (arrays indexed by the outcome of the whole data set) unless stated otherwise.

    Thm 2.1    any wealth ratio R >= 0 with E_0[R] <= 1:  E_P log R <= KL(P || P_0)
               prior pi on hypotheses P_k, mixture M:    sum_k pi_k E_k log R <= D := KL(M || P_0)
               D = sum_k pi_k KL(P_k || P_0) − I(theta; data)          ("learnable information")
    Thm 2.3    any test A of P_0 against M:  P_0(A) + M(A^c) >= 1 − TV >= max(1 − sqrt(D/2), exp(−D)/2),
               and size alpha with power 1 − beta needs D >= d(1 − beta || alpha)   (binary divergence)
    Cor. 3.3   K orthogonal Gaussian candidates:  SR_eff^2 = (SR^2 − 2 log K / T)^+   (growth-equivalent Sharpe)
    Prop. 6.1  Gaussian shift:  errors (alpha, beta) need information G >= (z_{1−alpha} + z_{1−beta})^2 / 2
    Prop. 6.3  panel of N assets: information per period = mu' Sigma^-1 mu / 2; effective breadth tr(R^-1 R_z);
               one P&L stream w carries the fraction TC^2 = (w'mu)^2 / (w'Sigma w  mu'Sigma^-1 mu)
Pure numpy/scipy: no I/O.
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np
from scipy.stats import norm

EULER_GAMMA = 0.5772156649015329


class EvidenceInputError(ValueError):
    pass


def _law(p, name: str) -> np.ndarray:
    a = np.asarray(p, dtype=float)
    if a.ndim != 1 or a.size == 0 or np.any(~np.isfinite(a)) or np.any(a < 0) or abs(a.sum() - 1.0) > 1e-9:
        raise EvidenceInputError(f"{name} must be a probability vector")
    return a


def kl(p, q) -> float:
    """D(p || q) in nats; +inf if p is not absolutely continuous with respect to q."""
    p, q = _law(p, "p"), _law(q, "q")
    if p.shape != q.shape:
        raise EvidenceInputError("p and q must have the same shape")
    m = p > 0
    if np.any(q[m] <= 0):
        return math.inf
    return float(np.sum(p[m] * np.log(p[m] / q[m])))


def tv(p, q) -> float:
    return 0.5 * float(np.abs(_law(p, "p") - _law(q, "q")).sum())


def mixture(hypotheses, prior) -> np.ndarray:
    P = np.asarray(hypotheses, dtype=float)
    w = _law(prior, "prior")
    if P.ndim != 2 or P.shape[0] != w.size:
        raise EvidenceInputError("hypotheses must be a (K, n) array, one law per row")
    for row in P:
        _law(row, "hypothesis")
    return w @ P


def information_budget(hypotheses, null, prior) -> Dict[str, float]:
    """
    The three quantities of Thm 2.1 for laws P_k (rows), a null P_0 and a prior:
      oracle     = sum_k pi_k KL(P_k || P_0)   (mean frictionless excess growth of who knows k)
      identify   = I(theta; data) = sum_k pi_k KL(P_k || M)
      learnable  = KL(M || P_0) = oracle − identify   (ceiling for every causal learner and every test)
    """
    P = np.asarray(hypotheses, dtype=float)
    w = _law(prior, "prior")
    m = mixture(P, w)
    oracle = float(sum(w[k] * kl(P[k], null) for k in range(w.size) if w[k] > 0))
    identify = float(sum(w[k] * kl(P[k], m) for k in range(w.size) if w[k] > 0))
    return {"oracle": oracle, "identify": identify, "learnable": kl(m, null)}


def expected_log_wealth(law, wealth_ratio) -> float:
    """E_P log R for a wealth ratio R >= 0 given as a function of the outcome (−inf if R = 0 where P > 0)."""
    p = _law(law, "law")
    r = np.asarray(wealth_ratio, dtype=float)
    if r.shape != p.shape or np.any(r < 0):
        raise EvidenceInputError("wealth_ratio must be >= 0 and aligned with the law")
    m = p > 0
    if np.any(r[m] == 0):
        return -math.inf
    return float(np.sum(p[m] * np.log(r[m])))


def is_supermartingale_under(null, wealth_ratio, tol: float = 1e-12) -> bool:
    """E_0[R] <= 1: the hypothesis of Thm 2.1 (the benchmark is the numéraire under the null)."""
    return float(_law(null, "null") @ np.asarray(wealth_ratio, dtype=float)) <= 1.0 + tol


def testing_lower_bound(learnable: float) -> float:
    """Thm 2.3: for every test, type-I + (prior-averaged) type-II error >= max(1 − sqrt(D/2), exp(−D)/2)."""
    if not (learnable >= 0):
        raise EvidenceInputError("learnable information must be >= 0")
    return max(1.0 - math.sqrt(learnable / 2.0), 0.5 * math.exp(-learnable))


def best_test_error_sum(null, alternative) -> float:
    """min over tests of P_0(A) + P_1(A^c) = 1 − TV(P_0, P_1) (Neyman–Pearson / Le Cam)."""
    return 1.0 - tv(null, alternative)


def binary_kl(a: float, b: float) -> float:
    """d(a || b) = a log(a/b) + (1 − a) log((1 − a)/(1 − b)) with 0 log 0 = 0 (+inf if not absolutely continuous)."""
    if not (0 <= a <= 1) or not (0 <= b <= 1):
        raise EvidenceInputError("a and b must be in [0, 1]")
    out = 0.0
    for x, y in ((a, b), (1.0 - a, 1.0 - b)):
        if x > 0:
            if y <= 0:
                return math.inf
            out += x * math.log(x / y)
    return out


def evidence_needed(alpha: float, beta: float) -> float:
    """
    Thm 2.3(c), model-free: a test of size alpha whose (prior-averaged) power is 1 − beta exists only if the
    learnable information D is at least d(1 − beta || alpha) >= (1 − beta) log(1/alpha) − log 2.
    """
    if not (0 < alpha < 1) or not (0 <= beta < 1) or 1.0 - beta < alpha:
        raise EvidenceInputError("need 0 < alpha <= 1 − beta <= 1")
    return binary_kl(1.0 - beta, alpha)


def size_and_power(null, alternative, reject) -> Dict[str, float]:
    """Size and power of the test that rejects on the boolean mask `reject` (finite alphabet)."""
    p0, p1 = _law(null, "null"), _law(alternative, "alternative")
    r = np.asarray(reject, dtype=bool)
    if r.shape != p0.shape:
        raise EvidenceInputError("reject must align with the laws")
    if r.all():  # the trivial tests are exact (no rounding of a sum of probabilities to 1 − 2e-16)
        return {"size": 1.0, "power": 1.0}
    if not r.any():
        return {"size": 0.0, "power": 0.0}
    return {"size": min(float(p0[r].sum()), 1.0), "power": min(float(p1[r].sum()), 1.0)}


# ── Gaussian shift experiments (Prop. 6.1) ──────────────────────────────────────────────────────────
def _z_level(alpha: float, n_trials: float, two_sided: bool) -> float:
    if not (0 < alpha < 1) or n_trials < 1:
        raise EvidenceInputError("alpha in (0,1), n_trials >= 1")
    return float(norm.isf(alpha / n_trials / (2.0 if two_sided else 1.0)))


def required_information(alpha: float = 0.05, beta: float = 0.20, n_trials: float = 1.0, two_sided: bool = True
                         ) -> float:
    """
    Nats of information G = KL(P_1 || P_0) = (sum of squared Sharpe ratios)/2 needed to reach size alpha
    (Bonferroni over n_trials) and power 1 − beta in a Gaussian shift experiment: (z_{1−alpha'} + z_{1−beta})^2 / 2.
    For one trial this is necessary and sufficient (Neyman–Pearson); for K trials it is what the max test achieves.
    """
    if not (0 < beta < 1):
        raise EvidenceInputError("beta in (0,1)")
    z = _z_level(alpha, n_trials, two_sided) + float(norm.isf(beta))
    return 0.5 * z * z


def power(information: float, alpha: float = 0.05, n_trials: float = 1.0, two_sided: bool = True) -> float:
    """Power of the (Bonferroni) z-test when the information is G (the far tail of a two-sided test is ignored)."""
    if information < 0:
        raise EvidenceInputError("information must be >= 0")
    return float(norm.sf(_z_level(alpha, n_trials, two_sided) - math.sqrt(2.0 * information)))


def min_provable_sharpe(n_periods: float, alpha: float = 0.05, beta: float = 0.20, n_trials: float = 1.0,
                        two_sided: bool = True) -> float:
    """Smallest per-period Sharpe ratio provable in n_periods: sqrt(2 G_min / T)."""
    if n_periods <= 0:
        raise EvidenceInputError("n_periods must be > 0")
    return math.sqrt(2.0 * required_information(alpha, beta, n_trials, two_sided) / n_periods)


def expected_max_null_sharpe(n_trials: float, n_periods: float) -> float:
    """
    Benchmark of the deflated Sharpe ratio (Bailey–López de Prado 2014, eq. for SR_0 with V[SR] = 1/T under the
    null of i.i.d. normal returns): sqrt(1/T) [(1 − g) Phi^-1(1 − 1/K) + g Phi^-1(1 − 1/(K e))], g = Euler's constant.
    Per-period units. To leading order sqrt(2 log K / T): the needle boundary G = log K (Thm 3.1, §6.2).
    """
    if n_trials < 2 or n_periods <= 0:
        raise EvidenceInputError("n_trials >= 2, n_periods > 0")
    k = float(n_trials)
    return math.sqrt(1.0 / n_periods) * ((1 - EULER_GAMMA) * float(norm.isf(1.0 / k))
                                         + EULER_GAMMA * float(norm.isf(1.0 / (k * math.e))))


# ── panels: breadth with cross-sectional dependence (Prop. 6.3) ─────────────────────────────────────
def _spd(a, name: str) -> np.ndarray:
    m = np.asarray(a, dtype=float)
    if m.ndim != 2 or m.shape[0] != m.shape[1] or not np.allclose(m, m.T, atol=1e-10):
        raise EvidenceInputError(f"{name} must be a symmetric matrix")
    return m


def information_rate(alpha_second_moment, residual_cov) -> float:
    """Nats per period of a Gaussian panel: E[mu' Sigma^-1 mu]/2 = tr(Sigma^-1 E[mu mu'])/2."""
    a, s = _spd(alpha_second_moment, "alpha_second_moment"), _spd(residual_cov, "residual_cov")
    return 0.5 * float(np.trace(np.linalg.solve(s, a)))


def effective_breadth(residual_corr, signal_corr) -> float:
    """BR_eff = tr(R^-1 R_z): information per period = (iota^2 / 2) BR_eff when every asset has the same iota."""
    return float(np.trace(np.linalg.solve(_spd(residual_corr, "residual_corr"), _spd(signal_corr, "signal_corr"))))


def equicorrelated(n: int, rho: float) -> np.ndarray:
    if n < 1 or not (-1.0 / max(n - 1, 1) < rho < 1.0):
        raise EvidenceInputError("need n >= 1 and −1/(n−1) < rho < 1")
    return (1.0 - rho) * np.eye(n) + rho * np.ones((n, n))


def breadth_common_signal(n: int, rho: float) -> float:
    """Common signal (R_z = 11'), equicorrelated residuals: N / (1 + (N − 1) rho) <= 1/rho."""
    return n / (1.0 + (n - 1) * rho)


def breadth_idiosyncratic_signal(n: int, rho: float) -> float:
    """Independent signals (R_z = I), equicorrelated residuals: tr(R^-1) = (N−1)/(1−rho) + 1/(1+(N−1)rho) >= N."""
    return (n - 1) / (1.0 - rho) + 1.0 / (1.0 + (n - 1) * rho)


def transfer_coefficient_sq(weights, alpha, residual_cov) -> float:
    """
    Fraction of the information mu'Sigma^-1 mu carried by the P&L of the portfolio w (Prop. 6.3(d)):
    TC^2 = (w'mu)^2 / (w'Sigma w  mu'Sigma^-1 mu) in [0, 1], = 1 iff w is proportional to Sigma^-1 mu.
    """
    w, mu = np.asarray(weights, dtype=float), np.asarray(alpha, dtype=float)
    s = _spd(residual_cov, "residual_cov")
    den = float(w @ s @ w) * float(mu @ np.linalg.solve(s, mu))
    if den <= 0:
        raise EvidenceInputError("degenerate portfolio or alpha")
    return float((w @ mu) ** 2 / den)


def design_effect(cluster_sizes: Sequence[float], within_corr: float) -> float:
    """
    Variance inflation of an equal-weight mean of n = sum(m_d) outcomes that are equicorrelated (rho) inside
    clusters (days) and independent across: 1 + rho (sum m_d^2 / n − 1). Effective sample size = n / design effect.
    """
    m = np.asarray(cluster_sizes, dtype=float)
    if m.size == 0 or np.any(m <= 0) or not (0 <= within_corr <= 1):
        raise EvidenceInputError("cluster sizes > 0 and 0 <= rho <= 1")
    return 1.0 + within_corr * (float(np.sum(m * m)) / float(m.sum()) - 1.0)


def information_from_events(n_events: float, mean: float, sd: float, design: float = 1.0) -> float:
    """Nats carried by n event outcomes of mean `mean` and sd `sd` with a design effect: n (mean/sd)^2 / (2 deff)."""
    if n_events < 0 or sd <= 0 or design < 1:
        raise EvidenceInputError("n_events >= 0, sd > 0, design >= 1")
    return 0.5 * n_events * (mean / sd) ** 2 / design


def lifetime_needed(sharpe_per_period: float, alpha: float = 0.05, beta: float = 0.20, n_trials: float = 1.0,
                    two_sided: bool = True) -> Optional[float]:
    """Periods needed to prove a per-period Sharpe ratio: 2 G_min / SR^2 (None if SR = 0)."""
    if sharpe_per_period == 0:
        return None
    return 2.0 * required_information(alpha, beta, n_trials, two_sided) / sharpe_per_period ** 2


# ── the needle in Sharpe units and the a-priori gate of a design (Cor. 3.3, §6.5) ───────────────────
def deflated_sharpe_sq(sharpe_per_period: float, n_periods: float, n_trials: float) -> float:
    """
    Cor. 3.3: with K orthogonal diffuse candidates the learnable share of the lifetime information G = T SR^2 / 2
    is (1 − log K / G)^+, i.e. the growth-equivalent squared Sharpe ratio is (SR^2 − 2 log K / T)^+ per period.
    This deflates the TRUE Sharpe ratio of the real candidate (what a learner can keep), not an observed maximum.
    """
    if n_periods <= 0 or n_trials < 1:
        raise EvidenceInputError("n_periods > 0, n_trials >= 1")
    return max(sharpe_per_period ** 2 - 2.0 * math.log(n_trials) / n_periods, 0.0)


def design_gate(information: float, alpha: float = 0.05, beta: float = 0.20, n_trials: float = 1.0,
                two_sided: bool = False) -> Dict[str, object]:
    """
    A-priori gate of a study design (§6.5): given the information G the design would carry IF the claimed effect
    were real (information_from_events, or T SR^2 / 2), return the information required for (alpha, beta) with
    n_trials (Bonferroni), the power, the needle boundary log K and a verdict:
      "PROVABILE"      G >= required,
      "NON PROVABILE"  G < required: even a real effect of the claimed size would be missed with probability > beta.
    """
    need = required_information(alpha, beta, n_trials, two_sided)
    pw = power(information, alpha, n_trials, two_sided)
    return {"information": float(information), "required": need, "power": pw, "log_trials": math.log(n_trials),
            "verdict": "PROVABILE" if information >= need else "NON PROVABILE"}
