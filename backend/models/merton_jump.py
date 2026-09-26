"""
merton_jump.py — Exact multiplicative Merton jump operator on a linear price grid
================================================================================
Shared by the forward (Fokker-Planck) and backward (HJB) solvers.

Jump law
--------
A jump maps the price x ↦ x·e^Y with Y ~ N(μ_J, σ_J²), arriving at Poisson
rate λ_j. The generator of the pure-jump part acts as

    backward (on test functions V):   (𝒥 − I)V(x) = E[V(x e^Y)] − V(x)
    forward  (on densities p):        (𝒥* − I)p(x) = ∫ p(x e^{−y}) e^{−y} ν(y) dy − p(x)

Discretization (finite volumes, cell-integrated transition probabilities)
------------------------------------------------------------------------
Cells C_j = [x_{j−½}, x_{j+½}) with x_{j±½} the face midpoints; the two edge
cells are extended to (0, x_{½}) and [x_{N−3/2}, ∞) so that mass a jump would
carry off the grid is deposited in the edge cell (boundary lumping, the jump
analogue of the reflecting boundaries of the diffusion). With the mass of
cell i concentrated at its node x_i (midpoint rule, O(dx²)):

    T[j, i] = P(x_i e^Y ∈ C_j)
            = Φ((ln(x_{j+½}/x_i) − μ_J)/σ_J) − Φ((ln(x_{j−½}/x_i) − μ_J)/σ_J)

T is column-stochastic and entrywise non-negative, i.e. the exact Markov
transition of a single multiplicative jump restricted to the grid — no
translation-invariance approximation. The forward operator is T, the
backward one is Tᵀ (row-stochastic).

Time integration of the jump sub-flow
-------------------------------------
The sub-problem ∂p/∂t = λ(T − I)p has the exact solution
exp(λh(T − I)) p = e^{−λh} Σ_k (λh)^k/k! T^k p   (uniformization),
a Poisson mixture of k-fold jumps. The series is truncated at the smallest K
with Poisson tail P(N > K) < UNIFORMIZATION_TOL; every retained term is
non-negative, so positivity is preserved unconditionally and the mass defect
equals the (sub-1e-15) truncated tail.
"""

from __future__ import annotations

import math
from typing import Callable

import numpy as np
from scipy.special import ndtr

UNIFORMIZATION_TOL = 1e-15
UNIFORMIZATION_KMAX = 64


def jump_transition_matrix(x: np.ndarray, jump_mu: float, jump_sigma: float) -> np.ndarray:
    """
    Column-stochastic T ∈ ℝ^{N×N}, T[j, i] = P(x_i·e^Y ∈ C_j), Y ~ N(jump_mu, jump_sigma²).

    Requires a strictly increasing, strictly positive grid ``x``. Interval
    probabilities are evaluated in the numerically favourable tail (Φ for the
    lower tail, the survival function Φ(−z) for the upper tail) to avoid the
    cancellation of Φ(z₂) − Φ(z₁) when both are close to 1.
    """
    x = np.asarray(x, dtype=np.float64)
    if x.ndim != 1 or x.size < 2 or not np.all(np.diff(x) > 0) or x[0] <= 0:
        raise ValueError("x must be a strictly increasing, strictly positive 1-D grid")
    if not (math.isfinite(jump_mu) and math.isfinite(jump_sigma) and jump_sigma > 0):
        raise ValueError("jump_mu must be finite and jump_sigma > 0")

    faces = 0.5 * (x[:-1] + x[1:])                                         # (N-1,)
    z = (np.log(faces[:, None] / x[None, :]) - jump_mu) / jump_sigma      # (N-1, N)
    z_lo, z_hi = z[:-1], z[1:]                                             # interior cells 1..N-2
    upper = z_lo > 0.0
    inner = np.where(upper, ndtr(-z_lo) - ndtr(-z_hi), ndtr(z_hi) - ndtr(z_lo))

    N = x.size
    T = np.empty((N, N), dtype=np.float64)
    T[0] = ndtr(z[0])            # (0, x_{1/2})
    T[1:-1] = inner
    T[-1] = ndtr(-z[-1])         # [x_{N-3/2}, ∞)
    np.clip(T, 0.0, None, out=T)
    # Column sums telescope to 1 analytically; remove the O(1e-16) residue of
    # mixing lower/upper-tail evaluations.
    T /= T.sum(axis=0, keepdims=True)
    return T


def uniformization_order(a: float, tol: float = UNIFORMIZATION_TOL) -> int:
    """Smallest K with P(Poisson(a) > K) < tol."""
    if a <= 0.0:
        return 0
    term = math.exp(-a)
    cdf = term
    k = 0
    while 1.0 - cdf >= tol and k < UNIFORMIZATION_KMAX:
        k += 1
        term *= a / k
        cdf += term
    return k


def jump_propagator(T: np.ndarray, a: float) -> Callable[[np.ndarray], np.ndarray]:
    """
    Return v ↦ exp(a(T − I)) v via truncated uniformization (Horner form):

        e^{−a} (v + aT(v + (a/2)T(v + (a/3)T(v + …))))

    ``a = λ_j·h`` is the expected number of jumps in the step. Works for either
    orientation (pass T for densities, Tᵀ for value functions).
    """
    a = float(max(a, 0.0))
    K = uniformization_order(a)
    if K == 0:
        return lambda v: v
    scale = math.exp(-a)

    def apply(v: np.ndarray) -> np.ndarray:
        acc = v
        for k in range(K, 0, -1):
            acc = v + (a / k) * (T @ acc)
        return scale * acc

    return apply


def horizon_half_width(sigma: float, lambda_j: float, jump_second_moment: float,
                       T_years: float, n_std: float = 6.0,
                       lo: float = 0.08, hi: float = 0.50) -> float:
    """
    Fractional grid half-width  n_std·√(σ²T + λ_j T·E[(e^Y − 1)²])  clipped to [lo, hi]:
    diffusion spread plus the compound-Poisson spread (including the jump mean).
    """
    diff_var = sigma ** 2 * T_years
    jump_var = max(lambda_j, 0.0) * T_years * max(jump_second_moment, 0.0)
    return float(np.clip(n_std * math.sqrt(diff_var + jump_var), lo, hi))
