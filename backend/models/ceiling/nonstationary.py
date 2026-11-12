"""
§3 — slowly varying laws (docs/research/CEILING_THEORY.md §3): the cost of tracking a law that changes by at most
eps per round is Theta(eps^(2/3)) per round (Thm 3.2 lower bound eps^(2/3)/384, Thm 3.3 upper bound for the
window bet), and pooled information is not the average local information (Prop. 3.6).

Test class C(eps): binary outcome, theta_t = P(Y_t = 1) in [1/4, 3/4], |theta_{t+1} − theta_t| <= eps/2.
Pure numpy: no I/O.
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np

LOWER_CONSTANT = 1.0 / 384.0  # Thm 3.2
UPPER_CONSTANT = 32.0 / 7.0  # Thm 3.3


class NonStationaryInputError(ValueError):
    pass


def block_length(eps: float) -> int:
    """m of the proof of Thm 3.2: the largest even integer with m^3 <= eps^-2."""
    if not 0.0 < eps <= 0.125:
        raise NonStationaryInputError("Thm 3.2 needs 0 < eps <= 1/8")
    m = int(math.floor(eps ** (-2.0 / 3.0) + 1e-9))
    m -= m % 2
    return max(m, 2)


def tent(m: int) -> np.ndarray:
    """phi(u) = (2/m) min(u, m − u), u = 1..m (phi(m) = 0, max 1)."""
    u = np.arange(1, m + 1)
    return (2.0 / m) * np.minimum(u, m - u)


def tent_path(n: int, eps: float, signs: Sequence[int]) -> np.ndarray:
    """
    The hard path of Thm 3.2: theta_t = 1/2 + a s_j phi(u) on block j (a = eps m / 4), 1/2 after the last block.
    `signs` supplies s_j in {−1, +1} for the floor(n/m) blocks (cycled if shorter).
    """
    m = block_length(eps)
    a = eps * m / 4.0
    blocks = n // m
    s = np.resize(np.asarray(signs, dtype=float), blocks) if blocks else np.zeros(0)
    if np.any(np.abs(s) != 1.0):
        raise NonStationaryInputError("signs must be +1 or −1")
    theta = np.full(n, 0.5)
    if blocks:
        theta[: blocks * m] = 0.5 + a * np.repeat(s, m) * np.tile(tent(m), blocks)
    return theta


def sawtooth_path(n: int, eps: float, lo: float = 0.25, hi: float = 0.75, start: float = 0.5) -> np.ndarray:
    """A full-amplitude member of C(eps): theta moves between lo and hi at the maximal speed eps/2 per round."""
    if not (0.25 <= lo < hi <= 0.75) or not lo <= start <= hi or eps <= 0:
        raise NonStationaryInputError("need 1/4 <= lo < hi <= 3/4, lo <= start <= hi, eps > 0")
    step, width = eps / 2.0, hi - lo
    pos = (start - lo) + step * np.arange(n)  # unfolded position, reflected at the two walls
    folded = np.mod(pos, 2.0 * width)
    return lo + np.where(folded <= width, folded, 2.0 * width - folded)


def in_class(theta: Sequence[float], eps: float, tol: float = 1e-12) -> bool:
    """theta in C(eps)?"""
    th = np.asarray(theta, dtype=float)
    return bool(
        np.all(th >= 0.25 - tol) and np.all(th <= 0.75 + tol) and np.all(np.abs(np.diff(th)) <= eps / 2.0 + tol)
    )


def optimal_window(eps: float) -> int:
    """m = ceil(eps^(-2/3)) (Thm 3.3)."""
    if eps <= 0:
        raise NonStationaryInputError("eps must be > 0")
    return int(math.ceil(eps ** (-2.0 / 3.0)))


def window_bets(y: np.ndarray, m: int, lo: float = 0.125, hi: float = 0.875) -> np.ndarray:
    """
    Causal window bet: hat theta_t = clip(mean(y[t−m:t]), lo, hi) for t >= m, 1/2 before (uses outcomes strictly
    before t). `y` may be (n,) or (reps, n).
    """
    if m < 1:
        raise NonStationaryInputError("window must be >= 1")
    yy = np.atleast_2d(np.asarray(y, dtype=float))
    n = yy.shape[1]
    cs = np.concatenate([np.zeros((yy.shape[0], 1)), np.cumsum(yy, axis=1)], axis=1)
    out = np.full(yy.shape, 0.5)
    if n > m:
        out[:, m:] = np.clip((cs[:, m:n] - cs[:, : n - m]) / m, lo, hi)
    return out if np.ndim(y) == 2 else out[0]


def ewma_bets(y: np.ndarray, m: float, lo: float = 0.125, hi: float = 0.875) -> np.ndarray:
    """Causal exponentially weighted bet with time constant m rounds, started at 1/2."""
    yy = np.atleast_2d(np.asarray(y, dtype=float))
    a = 1.0 / float(m)
    out = np.empty(yy.shape)
    est = np.full(yy.shape[0], 0.5)
    for t in range(yy.shape[1]):
        out[:, t] = est
        est = (1.0 - a) * est + a * yy[:, t]
    out = np.clip(out, lo, hi)
    return out if np.ndim(y) == 2 else out[0]


def bernoulli_kl(theta: np.ndarray, b: np.ndarray) -> np.ndarray:
    """D(Bern(theta) || Bern(b)) elementwise (theta in (0,1), b in (0,1))."""
    th, bb = np.asarray(theta, dtype=float), np.asarray(b, dtype=float)
    return th * np.log(th / bb) + (1.0 - th) * np.log((1.0 - th) / (1.0 - bb))


def tracking_regret(
    theta: Sequence[float],
    *,
    window: Optional[int] = None,
    ewma: Optional[float] = None,
    reps: int = 200,
    seed: int = 0,
) -> Dict[str, float]:
    """
    Monte Carlo regret (1/n) sum_t E D(theta_t || b_t) of a causal bet against the oracle that knows theta_t
    (= growth lost per round, eq. (2.1) with c = 0). Exactly one of `window`, `ewma` must be given.
    """
    if (window is None) == (ewma is None):
        raise NonStationaryInputError("give exactly one of window, ewma")
    th = np.asarray(theta, dtype=float)
    rng = np.random.default_rng(seed)
    y = (rng.random((reps, th.size)) < th[None, :]).astype(float)
    b = window_bets(y, int(window)) if window is not None else ewma_bets(y, float(ewma))
    per_rep = bernoulli_kl(th[None, :], b).mean(axis=1)
    return {"regret": float(per_rep.mean()), "se": float(per_rep.std(ddof=1) / math.sqrt(reps)), "n": float(th.size)}


def tracking_bounds(eps: float, n: Optional[int] = None) -> Dict[str, float]:
    """Thm 3.2 / 3.3: eps^(2/3)/384 <= minimax regret <= (32/7) eps^(2/3) + m/(4n)."""
    r = eps ** (2.0 / 3.0)
    up = UPPER_CONSTANT * r + (optimal_window(eps) / (4.0 * n) if n else 0.0)
    return {"lower": LOWER_CONSTANT * r, "upper": up}


def pooled_vs_local_information(laws: Sequence[Sequence[Sequence[float]]]) -> Dict[str, float]:
    """
    Prop. 3.6 for a list of joint laws p_t(x, y) (time index tau uniform on the list):
        I_pooled(X;Y) = mean_t I_t + I(X; tau) − I(X; tau | Y).
    Returns the four quantities and the residual of the identity.
    """
    arr = np.asarray(laws, dtype=float)  # (n_t, nx, ny)
    if arr.ndim != 3 or np.any(arr < 0) or np.any(np.abs(arr.sum(axis=(1, 2)) - 1.0) > 1e-9):
        raise NonStationaryInputError("laws: a list of joint laws of the same shape")
    nt = arr.shape[0]
    joint = arr / nt  # p(tau, x, y)

    def mi(a: np.ndarray) -> float:
        px, py = a.sum(axis=1, keepdims=True), a.sum(axis=0, keepdims=True)
        m = a > 0
        return float(np.sum(a[m] * np.log(a[m] / (px @ py)[m])))

    local = float(np.mean([mi(arr[t]) for t in range(nt)]))
    pooled = mi(joint.sum(axis=0))
    i_x_tau = mi(joint.sum(axis=2).T)  # rows x, columns tau
    py = joint.sum(axis=(0, 1))
    i_x_tau_given_y = 0.0
    for j in range(arr.shape[2]):
        if py[j] > 0:
            i_x_tau_given_y += py[j] * mi((joint[:, :, j] / py[j]).T)
    return {
        "pooled": pooled,
        "local_mean": local,
        "I_x_tau": i_x_tau,
        "I_x_tau_given_y": float(i_x_tau_given_y),
        "residual": pooled - (local + i_x_tau - float(i_x_tau_given_y)),
    }
