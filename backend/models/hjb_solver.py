"""
hjb_solver.py — Module 2: Hamilton-Jacobi-Bellman Value Function (jump-diffusion)
================================================================================
Optimal holding policy a ∈ {-1, 0, +1} (short / flat / long) for a single risky
asset whose dynamics are the geometry(+sentiment)-conditioned Merton
jump-diffusion of the ParameterField:

    dX = κ(θ − X) dt + σ X dW + X (e^Y − 1) dN,   N ~ Poisson(λ_j),  Y ~ N(μ_J, σ_J²)

Integro-differential HJB (backward, V(x, T) = 0)
------------------------------------------------
    −∂V/∂t = 𝓛V + H(x)

    𝓛V = μ(x) V_x + ½ σ² x² V_xx + λ_j ∫ [V(x e^y) − V(x)] ν(dy)     (generator of X)

    H(x) = x² · max_{a∈{-1,0,1}} CE(a; x)

    CE(a; x) = a·r(x) − ½ γ a² σ² − (λ_j/γ) · E[ e^{−γ a J} − 1 ],   J = e^Y − 1,
    r(x) = μ(x)/x = κ(θ − x)/x

CE is the certainty-equivalent return rate of holding a unit of notional in
direction a for an exponential (CARA, coefficient γ in return units) investor.
Its jump part contains *every* cumulant of J with the correct sign for each
side of the book: expanding,
    −(λ/γ)E[e^{−γaJ} − 1] = λ a E[J] − ½γλ E[J²] + (γ²/6) λ a³ E[J³] − (γ³/24) λ E[J⁴] + …
so negative skew penalizes LONG and rewards SHORT, while excess kurtosis
penalizes both. With λ_j = 0 the Hamiltonian reduces exactly to the original
spec  x²·max(0, |r| − ½γσ²) = max(0, |μ x| − ½γσ²x²).

The expectation is taken under the SAME grid-restricted multiplicative jump law
used by the generator (models/merton_jump.py, boundary lumping). This is not
only a matter of internal consistency: under the continuous log-normal law
E[e^{γ(e^Y − 1)}] = +∞ (the double-exponential right tail), so the short-side
CE would be −∞ for every γ > 0; on the admissible price domain of the solver
it is finite and grid-converged (see tests).

Why the jump integral alone would not change the action: the control does not
enter the state dynamics (price-taker), hence the maximizer of the Hamiltonian
is pointwise and independent of V. The jump integral in 𝓛 is required for the
correct value function; the jump-risk-aware *policy* comes from the jump term
in CE.

Numerical scheme (monotone IMEX, Strang splitting)
--------------------------------------------------
Backward in time with sub-step h = dt / n_substeps:

    V ← J(h/2) V;   (I − h A) V ← V + h H;   V ← J(h/2) V

  * A: local part μ∂_x + ½σ²x²∂_xx. Diffusion central; drift central where the
    cell Péclet condition |μ_i| dx ≤ σ²x_i² holds (second order, monotone),
    first-order upwind otherwise ("hybrid" differencing). A has non-negative
    off-diagonals and zero row sums ⇒ I − hA is an M-matrix whose inverse is
    non-negative with unit row sums. Boundaries: V_xx = 0; drift kept only if
    it points into the domain.
  * J(τ) = exp(λ_j τ (Tᵀ − I)): exact jump sub-flow (uniformization),
    non-negative with unit row sums.
  ⇒ discrete maximum principle:  0 ≤ V ≤ (T − t)·max H  for every step size
    (unconditional L∞ stability, monotone scheme).
"""

from __future__ import annotations

from typing import Any, Dict

import numpy as np
from scipy.linalg import solve_banded

from models.merton_jump import horizon_half_width, jump_propagator, jump_transition_matrix
from models.parameter_field import ParameterField

TRADING_DAYS = 252
DT_YEAR = 1.0 / TRADING_DAYS
DEFAULT_N = 400
TOTAL_DAYS = 21
N_SUBSTEPS = 16          # backward-Euler local step is O(h): 16 sub-steps/day ⇒ ~1e-4 rel. time error

_ACTION_LABEL = {-1: "SHORT", 0: "FLAT", 1: "LONG"}


def _jump_ce(x: np.ndarray, T: np.ndarray, lambda_j: float, gamma: float):
    """
    Jump part of CE for a = +1 and a = −1 at every grid node, under the discrete
    jump law T[j, i] = P(x_i → x_j):

        CEJ_±(x_i) = −(λ/γ) Σ_j T[j, i] · expm1(∓γ (x_j/x_i − 1))

    Also returns the first two moments of J per node (for the decomposition).
    """
    R = x[:, None] / x[None, :] - 1.0                     # R[j, i] = x_j / x_i − 1
    m1 = np.sum(T * R, axis=0)
    m2 = np.sum(T * R * R, axis=0)
    phi_long = np.sum(T * np.expm1(-gamma * R), axis=0)   # E[e^{−γJ} − 1]
    phi_short = np.sum(T * np.expm1(gamma * R), axis=0)   # E[e^{+γJ} − 1]
    return -(lambda_j / gamma) * phi_long, -(lambda_j / gamma) * phi_short, m1, m2


def _hamiltonian_and_policy(x: np.ndarray, field: ParameterField, gamma: float, T: np.ndarray):
    """
    H(x) = x²·max(0, CE(+1), CE(−1))  and  a*(x) ∈ {−1, 0, +1}  (ties → 0).
    Returns (H, policy, parts) with the per-node CE components.
    """
    r = field.kappa * (field.theta - x) / x              # drift as a return rate
    sig2 = field.sigma_const ** 2
    lam = max(float(field.lambda_j), 0.0)
    if lam > 0.0:
        cej_long, cej_short, m1, m2 = _jump_ce(x, T, lam, gamma)
    else:
        cej_long = cej_short = m1 = m2 = np.zeros_like(x)
    ce_long = r - 0.5 * gamma * sig2 + cej_long
    ce_short = -r - 0.5 * gamma * sig2 + cej_short
    best = np.maximum(ce_long, ce_short)
    H = (x ** 2) * np.maximum(0.0, best)
    policy = np.where(best > 0.0, np.where(ce_long >= ce_short, 1, -1), 0).astype(np.int64)
    parts = {"r": r, "sig2": sig2, "lam": lam, "m1": m1, "m2": m2,
             "cej_long": cej_long, "cej_short": cej_short,
             "ce_long": ce_long, "ce_short": ce_short}
    return H, policy, parts


def _local_generator(x: np.ndarray, field: ParameterField):
    """
    Tridiagonal A = μ∂_x + ½σ²x²∂_xx (hybrid central/upwind drift) as (sub, diag, sup),
    row i:  (A V)_i = sub_i V_{i-1} + diag_i V_i + sup_i V_{i+1}.
    """
    N = x.size
    dx = float(x[1] - x[0])
    mu = field.kappa * (field.theta - x)
    c = 0.5 * (field.sigma_const ** 2) * (x ** 2) / (dx ** 2)

    sub = np.zeros(N)
    diag = np.zeros(N)
    sup = np.zeros(N)

    i = np.arange(1, N - 1)
    central = np.abs(mu[i]) * dx <= 2.0 * c[i] * dx ** 2      # |μ| dx ≤ σ²x²  ⇔ off-diagonals ≥ 0
    # diffusion (central)
    sub[i] += c[i]
    diag[i] -= 2.0 * c[i]
    sup[i] += c[i]
    # drift: central where monotone, upwind elsewhere
    ic, iu = i[central], i[~central]
    sub[ic] -= mu[ic] / (2.0 * dx)
    sup[ic] += mu[ic] / (2.0 * dx)
    pos, neg = iu[mu[iu] > 0], iu[mu[iu] <= 0]
    diag[pos] -= mu[pos] / dx
    sup[pos] += mu[pos] / dx
    diag[neg] += mu[neg] / dx
    sub[neg] -= mu[neg] / dx
    # boundaries: V_xx = 0, one-sided drift only when it points into the domain
    if mu[0] > 0:
        diag[0] -= mu[0] / dx
        sup[0] += mu[0] / dx
    if mu[-1] < 0:
        diag[-1] += mu[-1] / dx
        sub[-1] -= mu[-1] / dx
    return sub, diag, sup


def solve_hjb(
    field: ParameterField,
    *,
    gamma: float = 2.0,
    horizon: str = "medium",
    N: int = DEFAULT_N,
    total_days: int = TOTAL_DAYS,
    n_substeps: int = N_SUBSTEPS,
    downsample: int = 1,
) -> Dict[str, Any]:
    """Solve the integro-differential HJB; return action, value/policy grids, confidence, CE decomposition."""
    price = float(field.current_price)
    gamma = float(max(0.05, min(50.0, gamma)))
    N = int(max(64, N))

    # grid aligned with the Fokker-Planck horizon spread (diffusion + jumps)
    T_years = total_days * DT_YEAR
    half_width = horizon_half_width(field.sigma_const, field.lambda_j,
                                    field.jump_moments()["second_moment"], T_years)
    x = np.linspace(price * (1.0 - half_width), price * (1.0 + half_width), N)

    T_jump = jump_transition_matrix(x, field.jump_mu, field.jump_sigma)
    H, policy, parts = _hamiltonian_and_policy(x, field, gamma, T_jump)

    sub, diag, sup = _local_generator(x, field)
    n_sub = int(max(1, n_substeps))
    h = DT_YEAR / n_sub
    ab = np.zeros((3, N))                 # M = I − h·A  (banded)
    ab[0, 1:] = -h * sup[:-1]
    ab[1, :] = 1.0 - h * diag
    ab[2, :-1] = -h * sub[1:]

    jump_half = jump_propagator(T_jump.T, parts["lam"] * 0.5 * h)
    V = np.zeros(N)                       # terminal condition V(x, T) = 0
    src = h * H
    for _ in range(total_days * n_sub):
        V = jump_half(V)
        V = solve_banded((1, 1), ab, V + src)
        V = jump_half(V)

    if not np.all(np.isfinite(V)):
        V = np.nan_to_num(V, nan=0.0, posinf=0.0, neginf=0.0)

    # action / value at current price (interpolated)
    value_now = float(np.interp(price, x, V))
    a_now = int(np.clip(round(np.interp(price, x, policy.astype(float))), -1, 1))
    optimal_action = _ACTION_LABEL[a_now]

    vmax = float(np.max(np.abs(V))) if V.size else 0.0
    confidence = float(np.clip(abs(value_now) / vmax, 0.0, 1.0)) if vmax > 1e-12 else 0.0

    # CE decomposition at the current price (annualized return units)
    def _at(v):
        return float(np.interp(price, x, v)) if np.ndim(v) else float(v)

    lam, sig2 = parts["lam"], parts["sig2"]
    m1, m2 = _at(parts["m1"]), _at(parts["m2"])

    def _side(a: int, cej: np.ndarray, ce: np.ndarray) -> Dict[str, float]:
        cej_now = _at(cej)
        jump_mean = a * lam * m1
        jump_var = -0.5 * gamma * lam * m2
        return {
            "certainty_equivalent": round(_at(ce), 8),
            "drift": round(a * _at(parts["r"]), 8),
            "diffusion_variance": round(-0.5 * gamma * sig2, 8),
            "jump_mean": round(jump_mean, 8),
            "jump_variance": round(jump_var, 8),
            "jump_higher_order": round(cej_now - jump_mean - jump_var, 8),   # skewness, kurtosis, …
        }

    x_out = x[::downsample] if downsample > 1 else x
    V_out = V[::downsample] if downsample > 1 else V
    pol_out = policy[::downsample] if downsample > 1 else policy

    result: Dict[str, Any] = {
        "optimal_action": optimal_action,
        "value_at_current_price": round(value_now, 6),
        "x_grid": [round(float(v), 6) for v in x_out],
        "value_grid": [round(float(v), 8) for v in V_out],
        "policy_grid": [int(v) for v in pol_out],
        "risk_aversion_used": round(gamma, 4),
        "confidence": round(confidence, 6),
        "current_price": round(price, 6),
        "horizon": horizon,
        "grid_half_width": round(half_width, 4),
        "hamiltonian": {
            "long": _side(1, parts["cej_long"], parts["ce_long"]),
            "short": _side(-1, parts["cej_short"], parts["ce_short"]),
        },
        "generator": "drift + diffusion + multiplicative jump integral (monotone IMEX, Strang)",
        "parameter_field": field.to_dict(),
        "degraded": bool(field.degraded),
    }
    if field.warnings:
        result["warnings"] = list(field.warnings)
    return result
