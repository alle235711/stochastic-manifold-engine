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
  - jump_mu     : mean of the log jump size  Y ~ N(jump_mu, jump_sigma²)
  - jump_sigma  : std of the log jump size   (a jump maps x ↦ x·e^Y)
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
  lambda_j=0.05, sigma_base=0.20, kappa=1.0, theta=current_price, mu=0.0,
  jump_mu=JUMP_MU_BASE, jump_sigma=JUMP_SIGMA_BASE
No NaN / None is ever propagated downstream.

Quant convention note
---------------------
All rate parameters (kappa, sigma, lambda_j) are treated as **annualized**.
The PDE solvers integrate with a daily step ``dt = 1/252`` so the produced
1/5/21-day distributions and value functions are economically sensible.
The diffusion is proportional (GBM-like): the price-space diffusion coefficient
used by the solvers is ``D(x) = 0.5 * sigma**2 * x**2``.

Behavioral deformation (collective sentiment ψ ∈ [-1, 1])
---------------------------------------------------------
An exogenous sentiment scalar ψ deforms the geometry-derived coefficients
(κ₀, θ₀, λ₀) and the base jump law (μ_J⁰, σ_J⁰) *after* their own clamping,
and the admissible bounds are then re-imposed on the deformed values. With
ψ₊ = max(ψ, 0) (exuberance) and ψ₋ = max(−ψ, 0) (panic):

  κ   = Π_K[ κ₀ · (1 − α ψ₊) ]                                  α ∈ [0, 1)
  λ_j = Π_Λ[ λ₀ + γ · e^{−δ} · (e^{−δψ} − 1) ]                   γ ≥ 0, δ > 0
      = Π_Λ[ λ₀ + γ · (e^{−δ(ψ+1)} − e^{−δ}) ]
  θ   = Π_Θ[ θ₀ · (1 + βψ) ]                                     β ∈ [0, 1)
  μ_J = Π_M[ μ_J⁰ − η_μ ψ₋ ]                                     η_μ ≥ 0
  σ_J = Π_S[ σ_J⁰ · (1 + η_σ ψ₋) ]                               η_σ ≥ 0

with Π_K, Π_Λ, Π_Θ, Π_M, Π_S the projections onto [KAPPA_MIN, KAPPA_MAX],
[LAMBDA_J_MIN, LAMBDA_J_MAX], price·[1 − THETA_BAND, 1 + THETA_BAND],
[JUMP_MU_MIN, JUMP_MU_MAX] and [JUMP_SIGMA_MIN, JUMP_SIGMA_MAX].

  * Exuberance decouples the price from its dynamic equilibrium (κ decays);
    panic leaves κ untouched and acts on the jump law instead.
  * Panic deforms the jump measure ν in all three of its degrees of freedom:
    frequency (λ_j ↑, convex), location (μ_J ↓) and scale (σ_J ↑). The jump
    term is NOT compensated, so it shifts the mean by λ_j·(e^{μ_J+σ_J²/2} − 1)·x
    per unit time in addition to fattening the left tail.
  * The κ, μ_J, σ_J maps are piecewise-linear in ψ (C⁰, with a kink at ψ = 0);
    λ_j and θ are C^∞.

The jump increment is the specified γ·e^{−δ(ψ+1)} minus its value at ψ = 0,
so that ψ = 0 is an exact fixed point of all five maps. ψ is frozen at solve
time: the solvers assume time-invariant coefficients (quasi-static
approximation, valid when the sentiment correlation time ≫ the 21-day horizon).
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

# ── Merton log-normal jump law  Y ~ N(jump_mu, jump_sigma²),  x ↦ x·e^Y ──────
JUMP_MU_BASE = -0.02      # small downward bias (formerly fokker_planck.JUMP_MU)
JUMP_SIGMA_BASE = 0.03    # (formerly fokker_planck.JUMP_SIGMA)
JUMP_MU_MIN, JUMP_MU_MAX = -0.25, 0.05
JUMP_SIGMA_MIN, JUMP_SIGMA_MAX = 0.005, 0.15

# ── behavioral channel ──────────────────────────────────────────────────────
SENTIMENT_MIN, SENTIMENT_MAX = -1.0, 1.0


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


@dataclass(frozen=True)
class BehavioralCoupling:
    """
    Coupling constants of the sentiment channel ψ → (κ, λ_j, θ, μ_J, σ_J).

    The admissible domains are the ones that keep each map well defined
    *before* clamping, so that the projections Π only ever act as safety
    rails and never repair an ill-posed deformation:

      α ∈ [0, 1)  ⇒  1 − αψ₊ ∈ (1 − α, 1] ⊂ (0, 1]    (κ stays strictly > 0)
      β ∈ [0, 1)  ⇒  1 + βψ  ∈ [1 − β, 1 + β] ⊂ (0, 2) (θ keeps its sign)
      γ ≥ 0, δ > 0 ⇒ Δλ is strictly decreasing and strictly convex in ψ
      η_μ ≥ 0     ⇒  μ_J is non-increasing in ψ₋        (panic jumps deeper)
      η_σ ≥ 0     ⇒  1 + η_σψ₋ ≥ 1                      (σ_J stays > 0)
    """

    alpha: float = 0.8      # mean-reversion decay amplitude (exuberance only)
    gamma: float = 2.0      # jump-intensity amplitude  [1/yr]
    delta: float = 3.0      # jump-intensity asymmetry rate
    beta: float = 0.05      # equilibrium-attractor shift amplitude
    eta_mu: float = 0.08    # panic shift of the log jump mean  (μ_J: −2% → −10%)
    eta_sigma: float = 2.0  # panic amplification of the log jump std (σ_J: 3% → 9%)

    def __post_init__(self) -> None:
        for name in ("alpha", "gamma", "delta", "beta", "eta_mu", "eta_sigma"):
            if not _finite(getattr(self, name)):
                raise ValueError(f"BehavioralCoupling.{name} must be finite")
        if not 0.0 <= self.alpha < 1.0:
            raise ValueError("alpha must lie in [0, 1) to keep kappa > 0")
        if self.gamma < 0.0:
            raise ValueError("gamma must be >= 0")
        if self.delta <= 0.0:
            raise ValueError("delta must be > 0")
        if not 0.0 <= self.beta < 1.0:
            raise ValueError("beta must lie in [0, 1) to keep theta > 0")
        if self.eta_mu < 0.0:
            raise ValueError("eta_mu must be >= 0")
        if self.eta_sigma < 0.0:
            raise ValueError("eta_sigma must be >= 0")

    def kappa_factor(self, psi: float) -> float:
        """Multiplicative deformation of κ:  1 − α·max(ψ, 0)  (exuberance only)."""
        return 1.0 - self.alpha * max(psi, 0.0)

    def jump_increment(self, psi: float) -> float:
        """
        Additive deformation of λ_j:  γ·(e^{−δ(ψ+1)} − e^{−δ}) = γ·e^{−δ}·expm1(−δψ).

        ``expm1`` avoids the catastrophic cancellation of e^{−δψ} − 1 for
        |ψ| ≪ 1 and returns exactly 0.0 at ψ = 0.
        """
        return self.gamma * math.exp(-self.delta) * math.expm1(-self.delta * psi)

    def theta_factor(self, psi: float) -> float:
        """Multiplicative deformation of θ:  1 + βψ."""
        return 1.0 + self.beta * psi

    def jump_mu_shift(self, psi: float) -> float:
        """Additive deformation of μ_J:  −η_μ·max(−ψ, 0)  (panic only)."""
        return -self.eta_mu * max(-psi, 0.0)

    def jump_sigma_factor(self, psi: float) -> float:
        """Multiplicative deformation of σ_J:  1 + η_σ·max(−ψ, 0)  (panic only)."""
        return 1.0 + self.eta_sigma * max(-psi, 0.0)

    def to_dict(self) -> Dict[str, float]:
        return {"alpha": self.alpha, "gamma": self.gamma, "delta": self.delta, "beta": self.beta,
                "eta_mu": self.eta_mu, "eta_sigma": self.eta_sigma}


DEFAULT_BEHAVIORAL_COUPLING = BehavioralCoupling()


@dataclass
class ParameterField:
    """Live SDE/PDE parameter bundle derived from geometry (+ sentiment) outputs."""

    current_price: float
    sigma_base: float          # base annualized vol from convergence
    sigma_const: float         # final annualized vol (sigma_base * spectral factor)
    lambda_j: float            # annualized jump intensity (post-deformation)
    kappa: float               # annualized OU mean-reversion speed (post-deformation)
    theta: float               # long-run mean price level (post-deformation)
    jump_mu: float = JUMP_MU_BASE        # log jump-size mean   (post-deformation)
    jump_sigma: float = JUMP_SIGMA_BASE  # log jump-size std    (post-deformation)
    degraded: bool = False
    warnings: list = field(default_factory=list)

    # echo of the geometry inputs (for frontend debug / transparency)
    obstruction_index: float = 0.0
    convergence_score: float = 0.0
    max_beta1: float = 0.0
    affine_discriminant: float = 0.0
    lambda_max: float = 0.0
    n_signal: int = 1

    # behavioral channel: ψ and the undeformed geometric coefficients (κ₀, θ₀, λ₀)
    sentiment_index: float = 0.0
    behavioral_applied: bool = False
    kappa_geom: Optional[float] = None
    theta_geom: Optional[float] = None
    lambda_j_geom: Optional[float] = None
    coupling: BehavioralCoupling = DEFAULT_BEHAVIORAL_COUPLING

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

    def jump_moments(self) -> Dict[str, float]:
        """
        Moments of the relative jump J = e^Y − 1,  Y ~ N(μ_J, σ_J²):

          m1 = E[J]  = e^{μ_J + σ_J²/2} − 1
          m2 = E[J²] = e^{2μ_J + σ_J²}·(e^{σ_J²} − 1) + m1²

        computed with expm1 to avoid cancellation for small (μ_J, σ_J).
        """
        mu, s2 = float(self.jump_mu), float(self.jump_sigma) ** 2
        m1 = math.expm1(mu + 0.5 * s2)
        m2 = math.exp(2.0 * mu + s2) * math.expm1(s2) + m1 * m1
        return {"mean": m1, "second_moment": m2}

    # ── serialization for API / frontend debug panel ─────────────────────────
    def to_dict(self) -> Dict[str, Any]:
        mu_now = float(self.kappa * (self.theta - self.current_price))

        def _r(v: Optional[float]) -> Optional[float]:
            return None if v is None else round(float(v), 6)

        return {
            "mu": round(mu_now, 6),                 # drift evaluated at current price
            "sigma": round(self.sigma_const, 6),    # annualized vol actually used
            "sigma_base": round(self.sigma_base, 6),
            "lambda_j": round(self.lambda_j, 6),
            "jump_mu": round(self.jump_mu, 6),
            "jump_sigma": round(self.jump_sigma, 6),
            "jump_mean_relative": round(self.jump_moments()["mean"], 6),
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
            "behavioral": {
                "sentiment_index": round(float(self.sentiment_index), 6),
                "applied": bool(self.behavioral_applied),
                "kappa_geom": _r(self.kappa_geom),
                "theta_geom": _r(self.theta_geom),
                "lambda_j_geom": _r(self.lambda_j_geom),
                "coupling": self.coupling.to_dict(),
            },
        }


def _sanitize_sentiment(sentiment_index: Any, warnings: list) -> float:
    """ψ → finite value in [SENTIMENT_MIN, SENTIMENT_MAX]; None/NaN → 0 (neutral)."""
    if sentiment_index is None:
        return 0.0
    if not _finite(sentiment_index):
        warnings.append("Non-finite sentiment_index; behavioral channel neutralized (psi=0)")
        return 0.0
    psi = float(sentiment_index)
    if psi < SENTIMENT_MIN or psi > SENTIMENT_MAX:
        warnings.append(f"sentiment_index={psi:.4g} outside [-1, 1]; projected onto the interval")
        psi = min(SENTIMENT_MAX, max(SENTIMENT_MIN, psi))
    return psi


def _project(name: str, raw: float, lo: float, hi: float, warnings: list) -> float:
    """Π_[lo,hi](raw), logging when the behavioral deformation hits a bound."""
    val = _clamp(raw, lo, hi)
    if val != raw:
        warnings.append(f"behavioral: {name}={raw:.6g} projected onto [{lo:.6g}, {hi:.6g}]")
    return val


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
    sentiment_index: Optional[float] = 0.0,
    coupling: BehavioralCoupling = DEFAULT_BEHAVIORAL_COUPLING,
) -> ParameterField:
    """
    Build a :class:`ParameterField` from geometry outputs and collective sentiment.

    Any non-finite / missing geometry input (or ``degraded=True``) triggers safe
    fallbacks so the solvers never see NaN/None. In degraded mode the behavioral
    deformation is NOT applied: (κ₀, θ₀, λ₀) are placeholders rather than
    geometric estimates, and a deformation of a placeholder has no meaning.
    ``sentiment_index=0.0`` (default) reproduces the pre-behavioral field exactly.
    """
    warnings: list = []
    psi = _sanitize_sentiment(sentiment_index, warnings)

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
        # ── safe fallback parameter set (behavioral channel inert) ──────────
        if psi != 0.0:
            warnings.append("Degraded geometry: sentiment deformation not applied")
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
            jump_mu=JUMP_MU_BASE,
            jump_sigma=JUMP_SIGMA_BASE,
            degraded=True,
            warnings=warnings,
            obstruction_index=_clamp(obstruction_index, 0.0, 1.0, 0.0),
            convergence_score=_clamp(convergence_score, 0.0, 1.0, 0.0),
            max_beta1=max(0.0, float(max_beta1)) if _finite(max_beta1) else 0.0,
            affine_discriminant=float(affine_discriminant) if _finite(affine_discriminant) else 0.0,
            lambda_max=float(lambda_max) if _finite(lambda_max) else 0.0,
            n_signal=int(n_signal) if _finite(n_signal) else 1,
            sentiment_index=psi,
            behavioral_applied=False,
            kappa_geom=kappa,
            theta_geom=theta,
            lambda_j_geom=lambda_j,
            coupling=coupling,
        )

    # ── full-fidelity geometric mapping  (κ₀, θ₀, λ₀) ─────────────────────────
    oi = _clamp(obstruction_index, 0.0, 1.0, 0.0)
    cs = _clamp(convergence_score, 0.0, 1.0, 0.0)
    mb1 = max(0.0, float(max_beta1))
    disc = float(affine_discriminant) if _finite(affine_discriminant) else 0.0
    lmax = max(0.0, float(lambda_max))
    ns = max(1, int(n_signal))

    lambda_j_geom = _clamp(2.5 * oi, LAMBDA_J_MIN, LAMBDA_J_MAX)
    sigma_base = 0.15 + 0.3 * cs
    kappa_geom = _clamp(1.0 + 2.0 * mb1, KAPPA_MIN, KAPPA_MAX)

    # theta from affine discriminant cusp. The raw discriminant Δ = -4a³-27b² is
    # NOT O(1) on real feeds (it can reach ±10⁶), so the spec's literal
    # theta = price·(1 - 0.1·Δ) is squashed through tanh: this preserves Δ's sign
    # and the ~linear behaviour for small Δ while saturating large magnitudes.
    theta_lo, theta_hi = price * (1.0 - THETA_BAND), price * (1.0 + THETA_BAND)
    disc_norm = float(np.tanh(disc))
    theta_raw = price * (1.0 - 0.1 * disc_norm)
    theta_geom = _clamp(theta_raw, theta_lo, theta_hi)

    # spectral volatility amplifier: sigma_base * (1 + 0.5 * lambda_max / n_signal)
    sigma_const = _clamp(sigma_base * (1.0 + 0.5 * lmax / ns), SIGMA_MIN, SIGMA_MAX)

    # ── behavioral deformation ψ ↦ (κ, λ_j, θ, μ_J, σ_J), then re-projection ──
    # ψ = 0 is an exact fixed point: every factor is 1.0 and every increment is
    # 0.0 in IEEE arithmetic, so the projections are identities.
    kappa = _project("kappa", kappa_geom * coupling.kappa_factor(psi),
                     KAPPA_MIN, KAPPA_MAX, warnings)
    lambda_j = _project("lambda_j", lambda_j_geom + coupling.jump_increment(psi),
                        LAMBDA_J_MIN, LAMBDA_J_MAX, warnings)
    theta = _project("theta", theta_geom * coupling.theta_factor(psi),
                     theta_lo, theta_hi, warnings)
    jump_mu = _project("jump_mu", JUMP_MU_BASE + coupling.jump_mu_shift(psi),
                       JUMP_MU_MIN, JUMP_MU_MAX, warnings)
    jump_sigma = _project("jump_sigma", JUMP_SIGMA_BASE * coupling.jump_sigma_factor(psi),
                          JUMP_SIGMA_MIN, JUMP_SIGMA_MAX, warnings)

    return ParameterField(
        current_price=price,
        sigma_base=round(sigma_base, 6),
        sigma_const=round(sigma_const, 6),
        lambda_j=round(lambda_j, 6),
        kappa=round(kappa, 6),
        theta=round(theta, 6),
        jump_mu=round(jump_mu, 6),
        jump_sigma=round(jump_sigma, 6),
        degraded=False,
        warnings=warnings,
        obstruction_index=oi,
        convergence_score=cs,
        max_beta1=mb1,
        affine_discriminant=disc,
        lambda_max=lmax,
        n_signal=ns,
        sentiment_index=psi,
        behavioral_applied=psi != 0.0,
        kappa_geom=kappa_geom,
        theta_geom=theta_geom,
        lambda_j_geom=lambda_j_geom,
        coupling=coupling,
    )
