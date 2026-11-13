"""
§7 of docs/research/DISCOVERY_FRONTIER.md — a signal observed on instrument A and executed on instrument B.

Over a horizon h, for a long position: total return R = r + k (log price return + cash flows: funding received,
dividends, roll), log basis b_t = log P^A_t − log P^B_t, so r^A − r^B = b_{t+h} − b_t (exact).

    Prop. 7.1  E[R^B | x] = E[R^A | x] − E[k^A | x] − E[b_{t+h} − b_t | x] + E[k^B | x]      (exact identity)
    Thm 7.2    common factor: r^B = beta_B F + e_B with E[e_B | F, X] = 0  ⇒  E[r^B | X] = beta_B E[F | X] and
               eta^2(r^B | X) = rho^2(F, r^B) eta^2(F | X)        (eta^2 = Var(E[. | X]) / Var(.), exact)
    Cor. 7.4   mean-reverting basis E[b_{t+h} | F_t] = bbar + phi^h (b_t − bbar):
               E[r^B | x] = E[r^A | x] + (1 − phi^h)(b_t − bbar)
    Prop. 7.5  E(mu_A − mu_B − E db)^2 <= 2 v_b I(X; db)      (v_b = sub-Gaussian proxy of the basis change)
Growth in the quadratic regime (CEILING_THEORY Prop. 4.6): E(|mu| − c)^{+2} / (2 sigma^2).
Pure numpy: no I/O.
"""

from __future__ import annotations

from typing import Dict, Optional

import numpy as np


class TransferInputError(ValueError):
    pass


def _vec(a, name: str) -> np.ndarray:
    v = np.asarray(a, dtype=float)
    if v.ndim != 1 or v.size == 0:
        raise TransferInputError(f"{name} must be a non-empty 1-d array")
    return v


def eta_squared(y, states) -> float:
    """Correlation ratio Var(E[y | state]) / Var(y) for a discrete state (plug-in; 0 if y is constant)."""
    y = _vec(y, "y")
    s = np.asarray(states)
    if s.shape != y.shape:
        raise TransferInputError("states must align with y")
    tot = float(y.var())
    if tot == 0:
        return 0.0
    _, inv = np.unique(s, return_inverse=True)
    cnt = np.bincount(inv)
    mean = np.bincount(inv, weights=y) / cnt
    return float(np.sum(cnt * (mean - y.mean()) ** 2) / y.size / tot)


def factor_transfer(eta2_factor: float, corr_factor_instrument: float) -> float:
    """Thm 7.2: predictable share of the variance of the executable instrument = rho^2 * eta^2(F | X)."""
    if not (0 <= eta2_factor <= 1) or not (-1 <= corr_factor_instrument <= 1):
        raise TransferInputError("eta2 in [0,1], correlation in [−1,1]")
    return corr_factor_instrument ** 2 * eta2_factor


def soft_threshold_growth(cond_mean, sd: float, cost: float, weights=None) -> float:
    """E(|mu(X)| − c)^{+2} / (2 sd^2): growth ceiling of round-trip bets in the quadratic regime."""
    mu = _vec(cond_mean, "cond_mean")
    if sd <= 0 or cost < 0:
        raise TransferInputError("sd > 0, cost >= 0")
    w = np.full(mu.size, 1.0 / mu.size) if weights is None else _vec(weights, "weights")
    if w.shape != mu.shape or np.any(w < 0) or abs(w.sum() - 1.0) > 1e-9:
        raise TransferInputError("weights must be a probability vector aligned with cond_mean")
    return float(np.sum(w * np.maximum(np.abs(mu) - cost, 0.0) ** 2) / (2.0 * sd * sd))


def basis_shift(basis_now, basis_mean: float, phi: float, horizon: float):
    """Cor. 7.4: E[r^B − r^A | x] = (1 − phi^h)(b_t − bbar) for a basis whose conditional mean reverts at rate phi."""
    if not (0 <= phi <= 1) or horizon < 0:
        raise TransferInputError("phi in [0,1], horizon >= 0")
    return (1.0 - phi ** horizon) * (np.asarray(basis_now, dtype=float) - basis_mean)


def decomposition(states, price_a, price_b, carry_a, carry_b=None, cost_a: Optional[float] = None,
                  cost_b: Optional[float] = None) -> Dict[str, np.ndarray]:
    """
    Prop. 7.1 per state (sample means): total_a = price_a + carry_a, basis_change = price_a − price_b,
    total_b = total_a − carry_a − basis_change + carry_b. `identity_gap` is the numerical residual of the identity
    (zero up to rounding: a non-zero value means misaligned legs). Net edges are |total| − cost when a cost is given
    (round trip, same units as the returns); None costs give no net figure.
    """
    s = np.asarray(states)
    ra, rb, ka = _vec(price_a, "price_a"), _vec(price_b, "price_b"), _vec(carry_a, "carry_a")
    kb = np.zeros_like(ra) if carry_b is None else _vec(carry_b, "carry_b")
    if not (s.shape == ra.shape == rb.shape == ka.shape == kb.shape):
        raise TransferInputError("all inputs must have the same length")
    lab, inv = np.unique(s, return_inverse=True)
    cnt = np.bincount(inv).astype(float)

    def m(v: np.ndarray) -> np.ndarray:
        return np.bincount(inv, weights=v) / cnt

    out = {"state": lab, "n": cnt, "price_a": m(ra), "carry_a": m(ka), "total_a": m(ra + ka),
           "basis_change": m(ra - rb), "price_b": m(rb), "carry_b": m(kb), "total_b": m(rb + kb)}
    out["identity_gap"] = out["total_b"] - (out["total_a"] - out["carry_a"] - out["basis_change"] + out["carry_b"])
    out["transfer_ratio"] = np.divide(out["total_b"], out["total_a"], out=np.full(lab.size, np.nan),
                                      where=out["total_a"] != 0)
    if cost_a is not None:
        out["net_a"] = np.abs(out["total_a"]) - cost_a
    if cost_b is not None:
        out["net_b"] = np.abs(out["total_b"]) - cost_b
    return out


def simulate_two_leg_market(n: int, phi: float = 0.9, sd_factor: float = 0.012, sd_basis_shock: float = 0.0008,
                            basis_mean: float = 0.0, spot_loading: float = 0.0, funding_gain: float = 0.125,
                            seed: int = 0) -> Dict[str, np.ndarray]:
    """
    Synthetic perp (A) / spot (B) pair with a known answer (verification of §7, not a market model):
      basis             b_{t+1} = bbar + phi (b_t − bbar) + shock            (AR(1): conditional mean reverts)
      spot log return   r^B_t = spot_loading * (b_t − bbar) + factor shock
      perp log return   r^A_t = r^B_t + b_{t+1} − b_t                        (exact identity)
      carry of a long   k^A_t = −funding_gain * b_t                          (longs receive when the perp is cheap)
    so E[r^A | b] = (spot_loading − (1 − phi)) (b − bbar):
      spot_loading = 1 − phi   the perp price leg is unpredictable ("the edge is all carry"): the spot falls when
                               the perp is cheap, by (1 − phi)(b − bbar);
      spot_loading = 0         the spot is unpredictable and the perp price earns the whole convergence.
    Returns arrays aligned on the decision time t: basis b_t, one-step returns, carry.
    """
    if n < 10 or not (0 <= phi < 1) or sd_factor <= 0 or sd_basis_shock <= 0:
        raise TransferInputError("invalid simulation parameters")
    rng = np.random.default_rng(seed)
    b = np.empty(n + 1)
    b[0] = basis_mean
    shocks = sd_basis_shock * rng.standard_normal(n)
    for t in range(n):
        b[t + 1] = basis_mean + phi * (b[t] - basis_mean) + shocks[t]
    f = sd_factor * rng.standard_normal(n)
    r_b = spot_loading * (b[:-1] - basis_mean) + f
    r_a = r_b + np.diff(b)
    return {"basis": b[:-1], "r_spot": r_b, "r_perp": r_a, "carry_perp": -funding_gain * b[:-1],
            "basis_change": np.diff(b)}
