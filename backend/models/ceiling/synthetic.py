"""
Processes with KNOWN information and KNOWN costs, for the verification of the estimators and of the ceilings
(docs/research/CEILING_THEORY.md §6). Pure numpy/scipy, seeded.

  gaussian_pair / gaussian_tv     (X, Y) Gaussian with a constant or time-varying correlation rho(t):
                                  I(t) = −(1/2) log(1 − rho(t)^2)
  markov_channel                  X_t a finite-state Markov chain, Y_t drawn from a channel given X_t:
                                  I(X_t; Y_t) of the stationary law, serial dependence through the chain
  signal_market                   a one-asset market: r_{t+1} = sigma (rho s_t + sqrt(1 − rho^2) eps_{t+1}),
                                  the signal s_t observed (optionally through noisy features, optionally AR(1));
                                  known information, known optimal growth with a proportional cost
  simulate_round_trip / simulate_carried   log-growth of a position rule, costs paid on |pi| (open and close inside
                                  the period) or on |pi_t − pi_{t−1}| (carried positions)
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Sequence, Tuple

import numpy as np

from .bounds import info_gauss


class SyntheticInputError(ValueError):
    pass


def ar1(n: int, phi: float, rng: np.random.Generator, burn: int = 300) -> np.ndarray:
    """Stationary AR(1) with unit variance."""
    if not -1.0 < phi < 1.0:
        raise SyntheticInputError("|phi| must be < 1")
    e = rng.standard_normal(n + burn)
    x = np.empty(n + burn)
    x[0] = e[0]
    c = math.sqrt(1.0 - phi * phi)
    for t in range(1, n + burn):
        x[t] = phi * x[t - 1] + c * e[t]
    return x[burn:]


def gaussian_pair(n: int, rho: float, *, seed: int = 0, phi_x: float = 0.0, phi_noise: float = 0.0
                  ) -> Tuple[np.ndarray, np.ndarray, float]:
    """(x, y, true information): y = rho x + sqrt(1 − rho^2) e; x and e white or AR(1) (same marginal law)."""
    rng = np.random.default_rng(seed)
    x = ar1(n, phi_x, rng) if phi_x else rng.standard_normal(n)
    e = ar1(n, phi_noise, rng) if phi_noise else rng.standard_normal(n)
    return x, rho * x + math.sqrt(1.0 - rho * rho) * e, info_gauss(rho)


def gaussian_tv(rho_path: Sequence[float], *, seed: int = 0) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(x, y, I(t)) with a time-varying correlation: y_t = rho_t x_t + sqrt(1 − rho_t^2) e_t (unit marginals)."""
    rho = np.asarray(rho_path, dtype=float)
    if np.any(np.abs(rho) >= 1.0):
        raise SyntheticInputError("|rho| must be < 1")
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(rho.size)
    y = rho * x + np.sqrt(1.0 - rho * rho) * rng.standard_normal(rho.size)
    return x, y, -0.5 * np.log1p(-rho * rho)


def stationary_law(transition: np.ndarray) -> np.ndarray:
    """Stationary distribution of an irreducible transition matrix (left eigenvector of eigenvalue 1)."""
    p = np.asarray(transition, dtype=float)
    if p.ndim != 2 or p.shape[0] != p.shape[1] or np.any(p < 0) or np.any(np.abs(p.sum(axis=1) - 1.0) > 1e-9):
        raise SyntheticInputError("transition: a square stochastic matrix is required")
    w, v = np.linalg.eig(p.T)
    k = int(np.argmin(np.abs(w - 1.0)))
    pi = np.real(v[:, k])
    pi = np.abs(pi) / np.abs(pi).sum()
    return pi


def markov_channel(n: int, transition: Sequence[Sequence[float]], channel: Sequence[Sequence[float]], *,
                   seed: int = 0) -> Dict[str, object]:
    """
    X_t Markov with the given transition matrix (started from its stationary law), Y_t ~ channel[X_t].
    Returns x, y (integer codes), the joint law of (X_t, Y_t) and its mutual information.
    """
    p = np.asarray(transition, dtype=float)
    ch = np.asarray(channel, dtype=float)
    if ch.ndim != 2 or ch.shape[0] != p.shape[0] or np.any(ch < 0) or np.any(np.abs(ch.sum(axis=1) - 1.0) > 1e-9):
        raise SyntheticInputError("channel: one law per state is required")
    pi = stationary_law(p)
    rng = np.random.default_rng(seed)
    cum_p, cum_ch = np.cumsum(p, axis=1), np.cumsum(ch, axis=1)
    u, v = rng.random(n), rng.random(n)
    x = np.empty(n, dtype=np.int64)
    x[0] = int(np.searchsorted(np.cumsum(pi), u[0]))
    for t in range(1, n):
        x[t] = min(int(np.searchsorted(cum_p[x[t - 1]], u[t])), p.shape[0] - 1)
    x[0] = min(x[0], p.shape[0] - 1)
    y = np.minimum((v[:, None] > cum_ch[x]).sum(axis=1), ch.shape[1] - 1)
    joint = pi[:, None] * ch
    py = joint.sum(axis=0)
    m = joint > 0
    info = float(np.sum(joint[m] * np.log(joint[m] / np.outer(pi, py)[m])))
    return {"x": x, "y": y, "joint": joint, "information": info, "stationary": pi}


def signal_market(
    n: int,
    rho: float,
    sigma: float,
    *,
    seed: int = 0,
    phi: float = 0.0,
    n_features: int = 1,
    feature_noise: float = 0.0,
) -> Dict[str, object]:
    """
    One asset, one latent signal. s_t ~ N(0,1) (AR(1) with coefficient phi if phi != 0),
    r_{t+1} = sigma (rho s_t + sqrt(1 − rho^2) eps_{t+1}); `returns[t]` is the return of the period that FOLLOWS the
    observation `features[t]` (no look-ahead by construction). Features: n_features noisy copies
    x_j = s + feature_noise * noise_j (feature_noise = 0: the signal itself).

    Known truth: information of the signal I = −(1/2) log(1 − rho^2); of the features: the Gaussian information with
    rho_feat^2 = rho^2 / (1 + feature_noise^2 / n_features).
    """
    if not 0.0 <= abs(rho) < 1.0 or sigma <= 0 or n_features < 1 or feature_noise < 0:
        raise SyntheticInputError("need |rho| < 1, sigma > 0, n_features >= 1, feature_noise >= 0")
    rng = np.random.default_rng(seed)
    s = ar1(n, phi, rng) if phi else rng.standard_normal(n)
    r = sigma * (rho * s + math.sqrt(1.0 - rho * rho) * rng.standard_normal(n))
    feats = s[:, None] + feature_noise * rng.standard_normal((n, n_features))
    rho_feat = abs(rho) / math.sqrt(1.0 + feature_noise**2 / n_features)
    return {"signal": s, "features": feats, "returns": r, "information": info_gauss(rho),
            "information_features": info_gauss(rho_feat), "rho_features": rho_feat, "sigma": sigma}


def soft_threshold_position(mu: np.ndarray, var: float, c: float, leverage: Optional[float] = None) -> np.ndarray:
    """pi = sign(mu) (|mu| − c)^+ / var (Prop. 4.6), optionally clipped at +- leverage."""
    if var <= 0 or c < 0:
        raise SyntheticInputError("need var > 0, c >= 0")
    pi = np.sign(mu) * np.maximum(np.abs(mu) - c, 0.0) / var
    return pi if leverage is None else np.clip(pi, -leverage, leverage)


def simulate_round_trip(returns: Sequence[float], position: Sequence[float], c_round_trip: float) -> Dict[str, float]:
    """
    Class S_h: the position is opened and closed inside each period; wealth factor 1 + pi r − c |pi|.
    Returns the mean log-growth per period, its standard error, the mean turnover |pi| and the minimum factor.
    """
    r, pi = np.asarray(returns, dtype=float), np.asarray(position, dtype=float)
    if r.shape != pi.shape:
        raise SyntheticInputError("returns and position must have the same shape")
    w = 1.0 + pi * r - c_round_trip * np.abs(pi)
    if np.any(w <= 0):
        return {"growth": float("-inf"), "se": float("nan"), "turnover": float(np.abs(pi).mean()),
                "min_factor": float(w.min())}
    lg = np.log(w)
    return {"growth": float(lg.mean()), "se": float(lg.std(ddof=1) / math.sqrt(lg.size)),
            "turnover": float(np.abs(pi).mean()), "min_factor": float(w.min())}


def simulate_carried(returns: Sequence[float], position: Sequence[float], c_one_way: float) -> Dict[str, float]:
    """
    Carried positions (fraction of capital pi_t held over period t, starting flat): wealth factor
    1 + pi_t r_t − c |pi_t − pi_{t−1}|. Turnover = mean |pi_t − pi_{t−1}|.
    """
    r, pi = np.asarray(returns, dtype=float), np.asarray(position, dtype=float)
    if r.shape != pi.shape:
        raise SyntheticInputError("returns and position must have the same shape")
    dpi = np.abs(np.diff(np.concatenate([[0.0], pi])))
    w = 1.0 + pi * r - c_one_way * dpi
    if np.any(w <= 0):
        return {"growth": float("-inf"), "se": float("nan"), "turnover": float(dpi.mean()),
                "min_factor": float(w.min())}
    lg = np.log(w)
    return {"growth": float(lg.mean()), "se": float(lg.std(ddof=1) / math.sqrt(lg.size)),
            "turnover": float(dpi.mean()), "min_factor": float(w.min())}


def binary_market(
    n: int, p_x: Sequence[float], edges: Sequence[float], sigma: float, *, seed: int = 0,
    transition: Optional[Sequence[Sequence[float]]] = None,
) -> Dict[str, object]:
    """
    A market where everything is known in closed form. The observation X takes finitely many values (law p_x, i.i.d.,
    or a Markov chain with the given transition matrix whose stationary law must be p_x); the return of the next
    period is +sigma with probability (1 + e_x)/2 and −sigma otherwise, so E[r | x] = sigma e_x and
    Var(r | x) = sigma^2 (1 − e_x^2). The return is bounded, hence sub-Gaussian with proxy v = sigma^2 (Hoeffding).

    Returned: x (codes), returns, and the exact quantities of `binary_market_truth`.
    """
    px = np.asarray(p_x, dtype=float)
    e = np.asarray(edges, dtype=float)
    if px.ndim != 1 or px.shape != e.shape or np.any(px <= 0) or abs(float(px.sum()) - 1.0) > 1e-9:
        raise SyntheticInputError("p_x: a strictly positive law, one edge per value")
    if np.any(np.abs(e) >= 1.0) or not 0.0 < sigma < 1.0:
        raise SyntheticInputError("need |edge| < 1 and 0 < sigma < 1")
    rng = np.random.default_rng(seed)
    if transition is None:
        x = rng.choice(px.size, size=n, p=px)
    else:
        tr = np.asarray(transition, dtype=float)
        if np.max(np.abs(stationary_law(tr) - px)) > 1e-8:
            raise SyntheticInputError("the stationary law of the transition matrix must equal p_x")
        cum = np.cumsum(tr, axis=1)
        u = rng.random(n)
        x = np.empty(n, dtype=np.int64)
        x[0] = min(int(np.searchsorted(np.cumsum(px), u[0])), px.size - 1)
        for t in range(1, n):
            x[t] = min(int(np.searchsorted(cum[x[t - 1]], u[t])), px.size - 1)
    up = rng.random(n) < (1.0 + e[x]) / 2.0
    out: Dict[str, object] = {"x": x, "returns": np.where(up, sigma, -sigma)}
    out.update(binary_market_truth(px, e, sigma))
    return out


def binary_market_truth(p_x: Sequence[float], edges: Sequence[float], sigma: float) -> Dict[str, object]:
    """
    Exact quantities of the binary market: joint law of (X, sign r), information I(X; r) in nats, conditional means
    mu_x = sigma e_x, the pointwise information D_x = D(P_{r|x} || P_r), and the sub-Gaussian proxy v = sigma^2.
    """
    px = np.asarray(p_x, dtype=float)
    e = np.asarray(edges, dtype=float)
    q = (1.0 + e) / 2.0
    joint = np.column_stack([px * q, px * (1.0 - q)])  # columns: r = +sigma, r = −sigma
    pr = joint.sum(axis=0)
    cond = np.column_stack([q, 1.0 - q])
    with np.errstate(divide="ignore", invalid="ignore"):
        d = np.where(cond > 0, cond * np.log(cond / pr[None, :]), 0.0).sum(axis=1)
    return {"joint": joint, "values": np.array([sigma, -sigma]), "information": float(px @ d), "mu": sigma * e,
            "pointwise": d, "variance_proxy": sigma * sigma, "sigma": sigma}


def binary_optimal_position(edge: float, sigma: float, c_round_trip: float) -> float:
    """
    Log-optimal position of the binary market in a state with edge e (round-trip cost c per unit of |pi|):
    pi* = sign(mu) (|mu| − c)^+ / (sigma^2 − c^2), mu = sigma e (Kelly for the payoffs sigma − c and −(sigma + c)).
    """
    if not abs(edge) < 1.0 or sigma <= 0 or not 0.0 <= c_round_trip < sigma:
        raise SyntheticInputError("need |edge| < 1, sigma > 0, 0 <= c < sigma")
    mu = sigma * edge
    return math.copysign(max(abs(mu) - c_round_trip, 0.0) / (sigma * sigma - c_round_trip**2), mu) if mu else 0.0


def binary_optimal_growth(p_x: Sequence[float], edges: Sequence[float], sigma: float, c_round_trip: float) -> float:
    """
    Exact optimal growth per period of the binary market in the round-trip class: sum_x p_x E log(1 + pi*_x r −
    c |pi*_x|). With c = 0 and a martingale price (sum_x p_x e_x = 0) it equals the information I(X; r): the
    ceiling of Cor. 5.1 is attained (a symmetric binary asset is a two-horse race at fair odds).
    """
    px = np.asarray(p_x, dtype=float)
    e = np.asarray(edges, dtype=float)
    total = 0.0
    for pxi, ei in zip(px, e):
        pi = binary_optimal_position(float(ei), sigma, c_round_trip)
        if pi == 0.0:
            continue
        q = (1.0 + ei) / 2.0
        total += pxi * (q * math.log1p(pi * sigma - c_round_trip * abs(pi))
                        + (1.0 - q) * math.log1p(-pi * sigma - c_round_trip * abs(pi)))
    return total
