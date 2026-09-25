"""
parameter_field.py — ParameterField Builder (Module 0)
================================================================================
Translates the outputs of the 5 read-only geometry/topology models into a live
set of SDE/PDE parameters consumed by the predictive engine (Fokker-Planck, HJB,
…). Called before every solve.

Inputs (from existing API responses / model snapshots):
  - obstruction_index    : float [0,1]  from /api/sheaf/cohomology
  - convergence_score    : float [0,~.5] from /api/convergence (stddev of signals)
  - max_beta1            : float ≥ 0     from /api/tda/clique   (persistent H1 cycles)
  - affine_discriminant  : float         from /api/algebra/scheme (Δ cusp/node)
  - lambda_max           : float         from /api/spectral/quantum-graph
  - n_signal             : int           from /api/spectral/quantum-graph

Outputs (held on the ParameterField object):
  - mu(x, t)    : drift  (Ornstein-Uhlenbeck mean reversion toward theta)
  - sigma(x, t) : volatility (annualized; constant in x per the mapping rules)
  - lambda_j    : Merton jump intensity (annualized)
  - kappa       : mean-reversion speed (annualized)
  - theta       : long-run mean price level

Mapping rules (constants to be calibrated via walk-forward backtest later):
  lambda_j   = 2.5 * obstruction_index          # high obstruction = high jump risk
  sigma_base = 0.15 + 0.3 * convergence_score    # high convergence stddev = high vol
  kappa      = 1.0 + 2.0 * max_beta1             # strong H1 cycle = strong reversion
  theta      = current_price * (1 - 0.1 * affine_discriminant)
  mu(x,t)    = kappa * (theta - x)               # OU drift
  sigma(x,t) = sigma_base * (1 + 0.5 * lambda_max / n_signal)

Robustness: every parameter survives geometry_guard degraded mode. If any
geometry output is None / non-finite or the snapshot is flagged ``degraded``,
safe fallbacks are used and ``degraded=True`` is recorded:
  lambda_j=0.05, sigma_base=0.20, kappa=1.0, theta=current_price, mu=0.0
No NaN / None is ever propagated downstream.

Quant convention note
---------------------
All rate parameters (kappa, sigma, lambda_j) are treated as **annualized**.
The PDE solvers integrate with a daily step ``dt = 1/252`` so the produced
1/5/21-day distributions and value functions are economically sensible.
The diffusion is proportional (GBM-like): the price-space diffusion coefficient
used by the solvers is ``D(x) = 0.5 * sigma**2 * x**2``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

import numpy as np

# ── safe fallbacks (degraded geometry) ──────────────────────────────────────
FALLBACK_LAMBDA_J = 0.05
FALLBACK_SIGMA_BASE = 0.20
FALLBACK_KAPPA = 1.0

# ── clamping bounds (keep the solvers well-posed) ────────────────────────────
SIGMA_MIN, SIGMA_MAX = 0.05, 1.50
KAPPA_MIN, KAPPA_MAX = 0.10, 30.0
LAMBDA_J_MIN, LAMBDA_J_MAX = 0.0, 5.0
THETA_BAND = 0.15  # theta confined to current_price * (1 ± 0.15)


def _finite(x: Any) -> bool:
    try:
        return math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def _clamp(x: Any, lo: float, hi: float, default: Optional[float] = None) -> float:
    """Clamp x into [lo, hi]; non-finite -> default (or lo)."""
    if not _finite(x):
        return float(default if default is not None else lo)
    return float(max(lo, min(hi, float(x))))


@dataclass
class ParameterField:
    """Live SDE/PDE parameter bundle derived from geometry outputs."""

    current_price: float
    sigma_base: float          # base annualized vol from convergence
    sigma_const: float         # final annualized vol (sigma_base * spectral factor)
    lambda_j: float            # annualized jump intensity
    kappa: float               # annualized OU mean-reversion speed
    theta: float               # long-run mean price level
    degraded: bool = False
    warnings: list = field(default_factory=list)

    # echo of the geometry inputs (for frontend debug / transparency)
    obstruction_index: float = 0.0
    convergence_score: float = 0.0
    max_beta1: float = 0.0
    affine_discriminant: float = 0.0
    lambda_max: float = 0.0
    n_signal: int = 1

    # ── continuous coefficient functions ────────────────────────────────────
    def mu(self, x):
        """Ornstein-Uhlenbeck drift kappa*(theta - x). Vectorized."""
        x = np.asarray(x, dtype=np.float64)
        return self.kappa * (self.theta - x)

    def sigma(self, x):
        """Annualized volatility (constant in x per mapping rules). Vectorized."""
        x = np.asarray(x, dtype=np.float64)
        return self.sigma_const * np.ones_like(x)

    def diffusion(self, x):
        """Price-space diffusion coefficient D(x) = 0.5 * sigma(x)^2 * x^2."""
        x = np.asarray(x, dtype=np.float64)
        return 0.5 * (self.sigma_const ** 2) * (x ** 2)

    # ── serialization for API / frontend debug panel ─────────────────────────
    def to_dict(self) -> Dict[str, Any]:
        mu_now = float(self.kappa * (self.theta - self.current_price))
        return {
            "mu": round(mu_now, 6),                 # drift evaluated at current price
            "sigma": round(self.sigma_const, 6),    # annualized vol actually used
            "sigma_base": round(self.sigma_base, 6),
            "lambda_j": round(self.lambda_j, 6),
            "kappa": round(self.kappa, 6),
            "theta": round(self.theta, 6),
            "current_price": round(float(self.current_price), 6),
            "degraded": bool(self.degraded),
            "inputs": {
                "obstruction_index": round(float(self.obstruction_index), 4),
                "convergence_score": round(float(self.convergence_score), 4),
                "max_beta1": round(float(self.max_beta1), 4),
                "affine_discriminant": round(float(self.affine_discriminant), 4),
                "lambda_max": round(float(self.lambda_max), 4),
                "n_signal": int(self.n_signal),
            },
        }


def build_parameter_field(
    current_price: float,
    *,
    obstruction_index: Optional[float] = None,
    convergence_score: Optional[float] = None,
    max_beta1: Optional[float] = None,
    affine_discriminant: Optional[float] = None,
    lambda_max: Optional[float] = None,
    n_signal: Optional[int] = None,
    degraded: bool = False,
) -> ParameterField:
    """
    Build a :class:`ParameterField` from geometry outputs.

    Any non-finite / missing input (or ``degraded=True``) triggers safe
    fallbacks for the affected parameter so the solvers never see NaN/None.
    """
    warnings: list = []

    # current price sanity (never let a bad price poison the grid)
    if not _finite(current_price) or float(current_price) <= 0:
        warnings.append("Invalid current_price; defaulted to 100.0")
        price = 100.0
        degraded = True
    else:
        price = float(current_price)

    # Decide whether we are in degraded mode. Required signals for full fidelity.
    required = {
        "obstruction_index": obstruction_index,
        "convergence_score": convergence_score,
        "max_beta1": max_beta1,
        "lambda_max": lambda_max,
        "n_signal": n_signal,
    }
    missing = [k for k, v in required.items() if v is None or not _finite(v)]
    if missing:
        warnings.append(f"Geometry inputs unavailable: {', '.join(missing)} — using fallbacks")
        degraded = True

    if degraded:
        # ── safe fallback parameter set ──────────────────────────────────────
        sigma_base = FALLBACK_SIGMA_BASE
        sigma_const = FALLBACK_SIGMA_BASE
        lambda_j = FALLBACK_LAMBDA_J
        kappa = FALLBACK_KAPPA
        theta = price  # mu(price) = 0 -> no drift
        return ParameterField(
            current_price=price,
            sigma_base=sigma_base,
            sigma_const=sigma_const,
            lambda_j=lambda_j,
            kappa=kappa,
            theta=theta,
            degraded=True,
            warnings=warnings,
            obstruction_index=_clamp(obstruction_index, 0.0, 1.0, 0.0),
            convergence_score=_clamp(convergence_score, 0.0, 1.0, 0.0),
            max_beta1=max(0.0, float(max_beta1)) if _finite(max_beta1) else 0.0,
            affine_discriminant=float(affine_discriminant) if _finite(affine_discriminant) else 0.0,
            lambda_max=float(lambda_max) if _finite(lambda_max) else 0.0,
            n_signal=int(n_signal) if _finite(n_signal) else 1,
        )

    # ── full-fidelity mapping ────────────────────────────────────────────────
    oi = _clamp(obstruction_index, 0.0, 1.0, 0.0)
    cs = _clamp(convergence_score, 0.0, 1.0, 0.0)
    mb1 = max(0.0, float(max_beta1))
    disc = float(affine_discriminant) if _finite(affine_discriminant) else 0.0
    lmax = max(0.0, float(lambda_max))
    ns = max(1, int(n_signal))

    lambda_j = _clamp(2.5 * oi, LAMBDA_J_MIN, LAMBDA_J_MAX)
    sigma_base = 0.15 + 0.3 * cs
    kappa = _clamp(1.0 + 2.0 * mb1, KAPPA_MIN, KAPPA_MAX)

    # theta from affine discriminant cusp. The raw discriminant Δ = -4a³-27b² is
    # NOT O(1) on real feeds (it can reach ±10⁶), so the spec's literal
    # theta = price·(1 - 0.1·Δ) is squashed through tanh: this preserves Δ's sign
    # and the ~linear behaviour for small Δ while saturating large magnitudes.
    disc_norm = float(np.tanh(disc))
    theta_raw = price * (1.0 - 0.1 * disc_norm)
    theta = _clamp(theta_raw, price * (1.0 - THETA_BAND), price * (1.0 + THETA_BAND))

    # spectral volatility amplifier: sigma_base * (1 + 0.5 * lambda_max / n_signal)
    sigma_const = _clamp(sigma_base * (1.0 + 0.5 * lmax / ns), SIGMA_MIN, SIGMA_MAX)

    return ParameterField(
        current_price=price,
        sigma_base=round(sigma_base, 6),
        sigma_const=round(sigma_const, 6),
        lambda_j=round(lambda_j, 6),
        kappa=round(kappa, 6),
        theta=round(theta, 6),
        degraded=False,
        warnings=warnings,
        obstruction_index=oi,
        convergence_score=cs,
        max_beta1=mb1,
        affine_discriminant=disc,
        lambda_max=lmax,
        n_signal=ns,
    )
