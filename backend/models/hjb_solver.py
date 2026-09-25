"""
hjb_solver.py — Module 2: Hamilton-Jacobi-Bellman Value Function
================================================================================
Solves the HJB equation for the optimal holding policy of a single risky asset
whose drift / volatility are conditioned on the geometry engine:

  -∂V/∂t = max_{a∈{-1,0,1}} [ a·μ(x,t)·x - ½·γ·a²·σ²(x,t)·x² ]
           + ½·σ²(x,t)·x²·∂²V/∂x²

  V(x, T) = 0           (no terminal reward — pure holding value)
  a ∈ {-1, 0, +1}       short / flat / long
  γ                     risk aversion (user-configurable, default 2.0)

Numerical scheme
----------------
We solve BACKWARD in time from T to 0.  The Hamiltonian term H(x) does not
depend on V, so the PDE is linear in V:

    ∂V/∂t = -( ½σ²x²·V_xx + H(x) )

Because the diffusion ½σ²x²·V_xx is extremely stiff on a fine price grid,
the spec's plain explicit backward Euler is unstable.  We therefore treat the
diffusion term IMPLICITLY (backward Euler in the backward marching direction),
which is unconditionally stable, while H(x) is an explicit source:

    (I - dt·G) V^{n-1} = V^n + dt·H,     G = ½σ²x²·∂²_x  (tridiagonal)

The optimal action is read off the (time-invariant, for constant params)
Hamiltonian argmax at the current price.
"""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
from scipy.linalg import solve_banded

from models.parameter_field import ParameterField

TRADING_DAYS = 252
DT_YEAR = 1.0 / TRADING_DAYS
DEFAULT_N = 400
TOTAL_DAYS = 21

_ACTION_LABEL = {-1: "SHORT", 0: "FLAT", 1: "LONG"}


def _hamiltonian_and_policy(x: np.ndarray, field: ParameterField, gamma: float):
    """
    H(x) = max(0, |μ(x)·x| - ½·γ·σ²·x²)   and   a*(x) ∈ {-1, 0, +1}.
    """
    mu = field.kappa * (field.theta - x)         # OU drift
    sig2 = field.sigma_const ** 2
    reward = mu * x                              # a=+1 reward (sign flips for a=-1)
    risk = 0.5 * gamma * sig2 * (x ** 2)         # quadratic risk penalty
    net = np.abs(reward) - risk                  # best of long/short vs flat(0)
    H = np.maximum(0.0, net)
    policy = np.where(net > 0.0, np.sign(reward), 0.0).astype(np.int64)
    return H, policy


def solve_hjb(
    field: ParameterField,
    *,
    gamma: float = 2.0,
    horizon: str = "medium",
    N: int = DEFAULT_N,
    total_days: int = TOTAL_DAYS,
    downsample: int = 1,
) -> Dict[str, Any]:
    """Solve the HJB value function; return action, value/policy grids, confidence."""
    price = float(field.current_price)
    gamma = float(max(0.05, min(50.0, gamma)))
    N = int(max(64, N))

    # grid aligned with the Fokker-Planck horizon volatility
    T_years = total_days * DT_YEAR
    half_width = float(np.clip(6.0 * field.sigma_const * np.sqrt(T_years), 0.08, 0.50))
    x = np.linspace(price * (1.0 - half_width), price * (1.0 + half_width), N)
    dx = float(x[1] - x[0])

    H, policy = _hamiltonian_and_policy(x, field, gamma)

    # diffusion operator G = ½σ²x²·∂²_x  (tridiagonal, Neumann/zero-curvature ends)
    coef = 0.5 * (field.sigma_const ** 2) * (x ** 2) / (dx ** 2)
    sub = np.zeros(N)
    diag = np.zeros(N)
    sup = np.zeros(N)
    sub[1:-1] = coef[1:-1]
    diag[1:-1] = -2.0 * coef[1:-1]
    sup[1:-1] = coef[1:-1]
    # boundaries: V_xx = 0 (rows already zero)

    dt = DT_YEAR
    # LHS  M = I - dt*G  (banded)
    ab = np.zeros((3, N))
    ab[0, 1:] = -dt * sup[:-1]
    ab[1, :] = 1.0 - dt * diag
    ab[2, :-1] = -dt * sub[1:]

    V = np.zeros(N)  # terminal condition V(x,T)=0
    src = dt * H
    for _ in range(total_days):
        V = solve_banded((1, 1), ab, V + src)

    if not np.all(np.isfinite(V)):
        V = np.nan_to_num(V, nan=0.0, posinf=0.0, neginf=0.0)

    # action / value at current price (interpolated)
    value_now = float(np.interp(price, x, V))
    a_now = int(np.sign(np.interp(price, x, policy.astype(float))))
    a_now = int(np.clip(round(np.interp(price, x, policy.astype(float))), -1, 1))
    optimal_action = _ACTION_LABEL[a_now]

    vmax = float(np.max(np.abs(V))) if V.size else 0.0
    confidence = float(np.clip(abs(value_now) / vmax, 0.0, 1.0)) if vmax > 1e-12 else 0.0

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
        "parameter_field": field.to_dict(),
        "degraded": bool(field.degraded),
    }
    if field.warnings:
        result["warnings"] = list(field.warnings)
    return result
