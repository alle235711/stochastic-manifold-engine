"""
fokker_planck.py — Module 1: Fokker-Planck PDE Solver
================================================================================
Solves the Fokker-Planck (forward Kolmogorov) equation with geometry-conditioned
coefficients to produce forward-looking probability densities of price.

    ∂p/∂t = -∂/∂x[ μ(x,t) p ] + ½ ∂²/∂x²[ σ²(x,t) p ]
            + λ_j ∫ [ p(x-y,t) ν(y) - p(x,t) ] dy        (Merton jump term)

Numerical scheme (per Gemini addendum)
--------------------------------------
HYBRID scheme:
  * Spatial:  Chang-Cooper finite-volume flux (mass-conserving + positivity).
  * Time:     Crank-Nicolson  (½ implicit / ½ explicit) — unconditionally stable.
  * Jumps:    Merton jump term applied as a SEPARATE convolution AFTER each CN
              step (operator splitting), using a log-normal jump kernel ν(y).

We use a proportional (GBM-like) diffusion  D(x) = ½ σ² x²  and an
Ornstein-Uhlenbeck drift  μ(x) = κ(θ - x).  Reflecting (zero-flux) boundaries
make total probability mass exactly conserved by the conservative flux
differencing; Crank-Nicolson preserves that mass because the discrete operator
has zero column sums.  A per-step clip-to-nonnegative + renormalize guards
against the small dispersive ripples Crank-Nicolson can produce on sharp
gradients (standard positivity post-processing).

Time convention: rate params are annualized; we integrate with dt = 1/252 yr per
trading day, evolving 21 trading days and snapshotting at t = 1, 5, 21 days.

Jump law: the log jump size Y ~ N(μ_J, σ_J²) is read from the ParameterField
(``field.jump_mu``, ``field.jump_sigma``), so the behavioral channel can deform
location and scale of ν as well as its intensity λ_j. The kernel support and
the spatial grid are sized from (μ_J, σ_J) so that a shifted/widened ν is never
truncated by a support chosen for the base law.
"""

from __future__ import annotations

import math
import warnings as _warnings
from typing import Any, Dict, List, Optional

import numpy as np
from scipy.linalg import solve_banded
from scipy.signal import fftconvolve

from models.parameter_field import ParameterField

# ── defaults ─────────────────────────────────────────────────────────────────
DEFAULT_N = 500          # spatial grid points
TRADING_DAYS = 252
DT_YEAR = 1.0 / TRADING_DAYS
N_SUBSTEPS = 4           # CN substeps per trading day (positivity + jump accuracy)
SNAPSHOT_DAYS = (1, 5, 21)
TOTAL_DAYS = 21
JUMP_SUPPORT_NSIGMA = 6.0   # kernel covers Y ∈ [μ_J − 6σ_J, μ_J + 6σ_J]


# ─────────────────────────────────────────────────────────────────────────────
# Chang-Cooper weighting
# ─────────────────────────────────────────────────────────────────────────────
def _cc_delta(w: np.ndarray) -> np.ndarray:
    """
    Chang-Cooper exponential-fitting weight δ(w) = 1/w - 1/(e^w - 1).

    δ → 1/2 as w → 0,  δ ∈ (0, 1) for all real w. Robust to overflow.
    """
    w = np.asarray(w, dtype=np.float64)
    out = np.full_like(w, 0.5)
    small = np.abs(w) < 1e-8
    ws = w[~small]
    if ws.size:
        with _warnings.catch_warnings():
            _warnings.simplefilter("ignore")
            em1 = np.expm1(ws)                      # e^w - 1 (inf for large w -> 1/inf = 0)
            out[~small] = 1.0 / ws - 1.0 / em1
    return np.clip(out, 0.0, 1.0)


# ─────────────────────────────────────────────────────────────────────────────
# Spatial operator  L  (∂p/∂t = L p) as tridiagonal arrays
# ─────────────────────────────────────────────────────────────────────────────
def _build_operator(x: np.ndarray, field: ParameterField):
    """
    Assemble the Chang-Cooper conservative finite-volume operator with reflecting
    (zero-flux) boundaries.  Returns (sub, diag, sup) tridiagonal arrays s.t.
    dp_i/dt = sub_i p_{i-1} + diag_i p_i + sup_i p_{i+1}.  Column sums are zero
    (exact mass conservation).
    """
    N = x.size
    dx = float(x[1] - x[0])

    D = field.diffusion(x)                          # D_i = ½ σ² x_i²   (length N)
    x_face = 0.5 * (x[:-1] + x[1:])                 # faces i+½, length N-1
    B_face = field.kappa * (field.theta - x_face)   # drift at faces
    D_face = 0.5 * (D[:-1] + D[1:])                 # diffusion at faces
    D_face = np.maximum(D_face, 1e-30)

    w_face = B_face * dx / D_face                   # local Péclet number
    delta = _cc_delta(w_face)

    # J_{i+½} = a_face * p_i + b_face * p_{i+1}
    a_face = B_face * delta + D[:-1] / dx           # coeff of p_i
    b_face = B_face * (1.0 - delta) - D[1:] / dx    # coeff of p_{i+1}

    sub = np.zeros(N)
    diag = np.zeros(N)
    sup = np.zeros(N)

    # interior cells  i = 1 .. N-2
    #   p_i' = ( a_face[i-1] p_{i-1} + (b_face[i-1] - a_face[i]) p_i - b_face[i] p_{i+1} ) / dx
    sub[1:] = a_face / dx                            # sub[i] uses face[i-1]
    sup[:-1] = -b_face / dx                          # sup[i] uses face[i]
    diag[1:-1] = (b_face[:-1] - a_face[1:]) / dx

    # boundary cell 0  (zero flux on its left outer face)
    diag[0] = -a_face[0] / dx
    # boundary cell N-1 (zero flux on its right outer face)
    diag[-1] = b_face[-1] / dx

    return sub, diag, sup, dx


# ─────────────────────────────────────────────────────────────────────────────
# Merton jump kernel  ν  (log-normal, discretized on the price grid)
# ─────────────────────────────────────────────────────────────────────────────
def _jump_kernel(x: np.ndarray, price: float, jump_mu: float, jump_sigma: float) -> np.ndarray:
    """
    Discretize the log-normal jump-size density into a translation-invariant
    kernel over price displacements (units of dx), centered for use with
    ``fftconvolve(..., mode='same')``.

    A jump multiplies price by f = e^Y, Y ~ N(μ_J, σ_J²). Near the central
    price the displacement Δ = price·(f-1) is approximately translation-invariant.

    Support: Y ∈ [μ_J − kσ_J, μ_J + kσ_J] maps to Δ ∈ price·[e^{μ_J−kσ_J} − 1,
    e^{μ_J+kσ_J} − 1], which is asymmetric; the (symmetric, centered) kernel
    half-width is the larger of the two endpoint magnitudes, so a shifted μ_J
    is never cut off by a window centered on Δ = 0.
    """
    dx = float(x[1] - x[0])
    k = JUMP_SUPPORT_NSIGMA
    reach = max(abs(math.expm1(jump_mu - k * jump_sigma)), abs(math.expm1(jump_mu + k * jump_sigma)))
    half_px = max(reach * price, 3.0 * dx)
    M = int(np.ceil(half_px / dx))
    M = max(M, 2)
    offsets = np.arange(-M, M + 1) * dx              # price displacements
    f = 1.0 + offsets / price                        # jump factor for each offset
    nu = np.zeros_like(offsets)
    valid = f > 1e-9
    y = np.log(f[valid])
    # log-normal density in displacement space (Jacobian dY/dΔ = 1/(price·f))
    nu[valid] = (
        np.exp(-0.5 * ((y - jump_mu) / jump_sigma) ** 2)
        / (jump_sigma * np.sqrt(2.0 * np.pi) * price * f[valid])
    )
    s = nu.sum()
    if s <= 0 or not np.isfinite(s):
        # degenerate -> identity kernel (no jump displacement)
        nu = np.zeros_like(offsets)
        nu[M] = 1.0
        return nu
    return nu / s


def _apply_jump(p: np.ndarray, nu: np.ndarray, intensity_dt: float, dx: float) -> np.ndarray:
    """
    One operator-split jump step (convex combination — mass & positivity safe):
        p ← (1 - λ·dt) p + (λ·dt) (ν * p)
    """
    inten = float(np.clip(intensity_dt, 0.0, 1.0))
    if inten <= 0.0:
        return p
    jumped = fftconvolve(p, nu, mode="same")
    jumped = np.clip(jumped, 0.0, None)
    out = (1.0 - inten) * p + inten * jumped
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Statistics from a density snapshot
# ─────────────────────────────────────────────────────────────────────────────
def _normalize(p: np.ndarray, dx: float) -> np.ndarray:
    p = np.clip(p, 0.0, None)
    mass = p.sum() * dx
    if mass > 0 and np.isfinite(mass):
        p = p / mass
    return p


def _expected(x: np.ndarray, p: np.ndarray, dx: float) -> float:
    return float(np.sum(x * p) * dx)


def _percentile_price(x: np.ndarray, p: np.ndarray, dx: float, q: float) -> float:
    """Price level at cumulative probability q (e.g. q=0.05 → 5th percentile / VaR)."""
    cdf = np.cumsum(p) * dx
    cdf = cdf / max(cdf[-1], 1e-12)
    idx = int(np.searchsorted(cdf, q))
    idx = max(0, min(idx, x.size - 1))
    return float(x[idx])


def _prob_up(x: np.ndarray, p: np.ndarray, dx: float, price: float) -> float:
    mask = x > price
    return float(np.clip(np.sum(p[mask]) * dx, 0.0, 1.0))


# ─────────────────────────────────────────────────────────────────────────────
# Public solver
# ─────────────────────────────────────────────────────────────────────────────
def solve_fokker_planck(
    field: ParameterField,
    *,
    horizon: str = "medium",
    N: int = DEFAULT_N,
    n_substeps: int = N_SUBSTEPS,
    total_days: int = TOTAL_DAYS,
    downsample: int = 1,
) -> Dict[str, Any]:
    """
    Solve the geometry-conditioned Fokker-Planck equation.

    Returns a JSON-serializable dict with x_grid, pdf snapshots (t1/t5/t21),
    expected prices, 95% VaR levels, prob-up, and the parameter field echo.
    """
    price = float(field.current_price)
    N = int(max(64, N))

    # ── adaptive spatial grid (clamped to [0.5p, 1.5p] per spec) ─────────────
    # Fractional spread over the horizon: diffusion σ√T plus the compound-Poisson
    # contribution √(λ_j T · E[(e^Y − 1)²]), which includes the jump mean μ_J.
    T_years = total_days * DT_YEAR
    diff_std = field.sigma_const * np.sqrt(T_years)             # fractional diffusion std
    jump_std = np.sqrt(max(field.lambda_j, 0.0) * T_years * field.jump_moments()["second_moment"])
    half_width = 6.0 * float(np.sqrt(diff_std ** 2 + jump_std ** 2))
    half_width = float(np.clip(half_width, 0.08, 0.50))
    x = np.linspace(price * (1.0 - half_width), price * (1.0 + half_width), N)
    dx = float(x[1] - x[0])

    # ── initial condition: narrow Gaussian at current price (price known) ────
    std0 = max(2.0 * dx, 0.004 * price)
    p = np.exp(-0.5 * ((x - price) / std0) ** 2)
    p = _normalize(p, dx)

    # ── operator + CN factorization ──────────────────────────────────────────
    sub, diag, sup, dx = _build_operator(x, field)
    n_sub = int(max(1, n_substeps))
    dt = DT_YEAR / n_sub
    half = 0.5 * dt

    # LHS matrix  M = I - half*L  (banded form for solve_banded)
    ab = np.zeros((3, N))
    ab[0, 1:] = -half * sup[:-1]      # super-diagonal
    ab[1, :] = 1.0 - half * diag      # diagonal
    ab[2, :-1] = -half * sub[1:]      # sub-diagonal

    nu = _jump_kernel(x, price, field.jump_mu, field.jump_sigma)
    intensity_dt = field.lambda_j * dt

    def _rhs(pv: np.ndarray) -> np.ndarray:
        # (I + half*L) p   — tridiagonal mat-vec
        out = (1.0 + half * diag) * pv
        out[:-1] += half * sup[:-1] * pv[1:]
        out[1:] += half * sub[1:] * pv[:-1]
        return out

    snapshots: Dict[int, np.ndarray] = {}
    target_days = set(SNAPSHOT_DAYS)

    for day in range(1, total_days + 1):
        for _ in range(n_sub):
            rhs = _rhs(p)
            p = solve_banded((1, 1), ab, rhs)
            # positivity post-processing (CN dispersive-ripple guard)
            p = np.clip(p, 0.0, None)
            # Merton jump (operator splitting, post-CN)
            p = _apply_jump(p, nu, intensity_dt, dx)
            p = _normalize(p, dx)
        if day in target_days:
            snapshots[day] = p.copy()

    # ensure all requested snapshots exist (e.g. if total_days < 21)
    for d in SNAPSHOT_DAYS:
        if d not in snapshots:
            snapshots[d] = p.copy()

    # ── outputs ───────────────────────────────────────────────────────────────
    def _pack(arr: np.ndarray) -> List[float]:
        if downsample > 1:
            arr = arr[::downsample]
        return [round(float(v), 8) for v in arr]

    x_out = x[::downsample] if downsample > 1 else x

    result: Dict[str, Any] = {
        "x_grid": [round(float(v), 6) for v in x_out],
        "pdf_t1": _pack(snapshots[1]),
        "pdf_t5": _pack(snapshots[5]),
        "pdf_t21": _pack(snapshots[21]),
        "expected_price_t1": round(_expected(x, snapshots[1], dx), 6),
        "expected_price_t5": round(_expected(x, snapshots[5], dx), 6),
        "expected_price_t21": round(_expected(x, snapshots[21], dx), 6),
        "var_95_t5": round(_percentile_price(x, snapshots[5], dx, 0.05), 6),
        "var_95_t21": round(_percentile_price(x, snapshots[21], dx, 0.05), 6),
        "prob_up_t5": round(_prob_up(x, snapshots[5], dx, price), 6),
        "prob_up_t21": round(_prob_up(x, snapshots[21], dx, price), 6),
        "current_price": round(price, 6),
        "horizon": horizon,
        "grid_half_width": round(half_width, 4),
        "parameter_field": field.to_dict(),
        "degraded": bool(field.degraded),
    }
    if field.warnings:
        result["warnings"] = list(field.warnings)
    return result
