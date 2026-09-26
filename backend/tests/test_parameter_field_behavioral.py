"""
Behavioral (sentiment ψ) deformation of the ParameterField.

Checks: exact fixed point at ψ = 0, analytic form of each map, re-projection
onto the admissible bounds, degraded-mode inertness, and well-posedness of the
downstream Fokker-Planck / HJB solvers at the extremes ψ = ±1, including the
dynamic jump law (kernel moments, support leakage, grid convergence and a
Monte Carlo cross-check of the same jump-diffusion).
"""

import math

import numpy as np
import pytest

from models.fokker_planck import DT_YEAR, _jump_kernel, solve_fokker_planck
from models.hjb_solver import solve_hjb
from models.parameter_field import (
    JUMP_MU_BASE,
    JUMP_MU_MIN,
    JUMP_SIGMA_BASE,
    JUMP_SIGMA_MAX,
    KAPPA_MIN,
    LAMBDA_J_MAX,
    LAMBDA_J_MIN,
    THETA_BAND,
    BehavioralCoupling,
    build_parameter_field,
)

GEO = dict(obstruction_index=0.6, convergence_score=0.25, max_beta1=3.0,
           affine_discriminant=0.4, lambda_max=2.5, n_signal=4)
PRICE = 200.0


def _field(psi, **over):
    kw = {**GEO, **over}
    return build_parameter_field(PRICE, sentiment_index=psi, **kw)


def test_psi_zero_is_exact_fixed_point():
    legacy = build_parameter_field(PRICE, **GEO)
    f = _field(0.0)
    for k in ("kappa", "theta", "lambda_j", "sigma_const", "sigma_base", "jump_mu", "jump_sigma"):
        assert getattr(f, k) == getattr(legacy, k)
    assert not f.behavioral_applied and f.warnings == []
    assert f.jump_mu == JUMP_MU_BASE and f.jump_sigma == JUMP_SIGMA_BASE


def test_closed_form_maps():
    c = BehavioralCoupling()
    for psi in (-1.0, -0.37, 0.25, 1.0):
        f = _field(psi)
        assert f.kappa == pytest.approx(f.kappa_geom * (1 - c.alpha * max(psi, 0.0)), abs=1e-6)
        assert f.jump_mu == pytest.approx(JUMP_MU_BASE - c.eta_mu * max(-psi, 0.0), abs=1e-6)
        assert f.jump_sigma == pytest.approx(JUMP_SIGMA_BASE * (1 + c.eta_sigma * max(-psi, 0.0)), abs=1e-6)
        dl = c.gamma * (math.exp(-c.delta * (psi + 1)) - math.exp(-c.delta))
        assert f.lambda_j == pytest.approx(
            min(LAMBDA_J_MAX, max(LAMBDA_J_MIN, f.lambda_j_geom + dl)), abs=1e-6)
        assert f.theta == pytest.approx(f.theta_geom * (1 + c.beta * psi), abs=1e-6)


def test_jump_increment_strictly_decreasing_convex_asymmetric():
    c = BehavioralCoupling()
    psi = np.linspace(-1, 1, 401)
    dl = np.array([c.jump_increment(p) for p in psi])
    assert np.all(np.diff(dl) < 0)
    assert np.all(np.diff(dl, 2) > 0)
    assert c.jump_increment(-1.0) / abs(c.jump_increment(1.0)) > 19.0


def test_reprojection_onto_bounds():
    # λ₀ = 0 and ψ = +1 → negative raw intensity, projected to LAMBDA_J_MIN
    f = _field(1.0, obstruction_index=0.0)
    assert f.lambda_j == LAMBDA_J_MIN
    assert any("lambda_j" in w for w in f.warnings)
    # λ₀ = 2.5 (OI = 1) plus panic stays below the cap here; force the cap with γ large
    g = build_parameter_field(PRICE, sentiment_index=-1.0,
                              coupling=BehavioralCoupling(gamma=10.0), **{**GEO, "obstruction_index": 1.0})
    assert g.lambda_j == LAMBDA_J_MAX
    # jump law projected onto its box under an extreme coupling
    j = build_parameter_field(PRICE, sentiment_index=-1.0,
                              coupling=BehavioralCoupling(eta_mu=1.0, eta_sigma=20.0), **GEO)
    assert j.jump_mu == JUMP_MU_MIN and j.jump_sigma == JUMP_SIGMA_MAX
    assert any("jump_mu" in w for w in j.warnings) and any("jump_sigma" in w for w in j.warnings)
    # κ never below KAPPA_MIN; θ inside the band
    for psi in (-1.0, 1.0):
        h = _field(psi, max_beta1=0.0, affine_discriminant=-50.0)
        assert h.kappa >= KAPPA_MIN
        assert PRICE * (1 - THETA_BAND) - 1e-6 <= h.theta <= PRICE * (1 + THETA_BAND) + 1e-6


def test_sentiment_sanitization():
    assert _field(3.0).sentiment_index == 1.0
    assert _field(-7.0).sentiment_index == -1.0
    f = _field(float("nan"))
    assert f.sentiment_index == 0.0 and not f.degraded
    assert _field(None).sentiment_index == 0.0


def test_degraded_mode_is_inert():
    d = build_parameter_field(PRICE, sentiment_index=-1.0)
    assert d.degraded and not d.behavioral_applied
    assert d.theta == PRICE and d.kappa == 1.0 and d.lambda_j == 0.05
    assert d.jump_mu == JUMP_MU_BASE and d.jump_sigma == JUMP_SIGMA_BASE


@pytest.mark.parametrize("bad", [dict(alpha=1.0), dict(alpha=-0.1), dict(beta=1.0),
                                 dict(gamma=-1.0), dict(delta=0.0), dict(alpha=float("nan")),
                                 dict(eta_mu=-0.01), dict(eta_sigma=-0.5), dict(eta_mu=float("inf"))])
def test_invalid_coupling_rejected(bad):
    with pytest.raises(ValueError):
        BehavioralCoupling(**bad)


@pytest.mark.parametrize("psi", [-1.0, -0.5, 0.5, 1.0])
def test_downstream_solvers_well_posed(psi):
    f = _field(psi)
    fp = solve_fokker_planck(f, N=300)
    x = np.array(fp["x_grid"])
    dx = x[1] - x[0]
    for tag in ("pdf_t1", "pdf_t5", "pdf_t21"):
        p = np.array(fp[tag])
        assert np.all(np.isfinite(p)) and p.min() >= -1e-12
        assert abs(p.sum() * dx - 1.0) < 1e-3
    # θ inside the spatial grid (no boundary pile-up from the attractor shift)
    assert x[0] < f.theta < x[-1]
    hjb = solve_hjb(f, N=300)
    assert np.all(np.isfinite(hjb["value_grid"]))


def test_panic_fattens_left_tail_and_skews_left():
    def skew(res):
        x, p = np.array(res["x_grid"]), np.array(res["pdf_t21"])
        dx = x[1] - x[0]
        m = np.sum(x * p) * dx
        v = np.sum((x - m) ** 2 * p) * dx
        return np.sum((x - m) ** 3 * p) * dx / v ** 1.5

    neutral, panic = solve_fokker_planck(_field(0.0), N=400), solve_fokker_planck(_field(-1.0), N=400)
    assert panic["var_95_t21"] < neutral["var_95_t21"]
    assert panic["expected_price_t21"] < neutral["expected_price_t21"]
    assert skew(neutral) > 0.0 > skew(panic)


def test_panic_drift_is_monotone_in_psi_minus():
    """κ is untouched for ψ ≤ 0, so μ(p) = κ₀(θ₀(1+βψ) − p) is strictly increasing in ψ on [−1, 0]."""
    for disc in (-50.0, 0.0, 0.4, 50.0):
        mus = [float(_field(psi, affine_discriminant=disc).mu(PRICE)) for psi in np.linspace(-1, 0, 11)]
        assert np.all(np.diff(mus) > 0)


def test_exuberance_kappa_decay_competes_with_attractor_shift():
    """
    Documented property: μ(p) = κ₀(1−αψ)(θ₀(1+βψ) − p) for ψ > 0.  At ψ = +1 the
    drift at p exceeds its ψ = 0 value iff θ₀/p < α / (1 − (1−α)(1+β)) = 0.8/0.79 ≈ 1.0127:
    when the geometric attractor is well above p, exuberance *weakens* the pull
    toward it (decoupling from equilibrium), by construction of the spec.
    """
    below = _field(1.0, affine_discriminant=0.4), _field(0.0, affine_discriminant=0.4)     # θ₀ ≈ 0.962 p
    assert below[0].mu(PRICE) > below[1].mu(PRICE)
    above = _field(1.0, affine_discriminant=-50.0), _field(0.0, affine_discriminant=-50.0)  # θ₀ = 1.1 p
    assert above[0].mu(PRICE) < above[1].mu(PRICE)


# ── PDE stability with the dynamic jump law ──────────────────────────────────
@pytest.mark.parametrize("psi", [-1.0, -0.5, 0.0])
def test_jump_kernel_moments_match_lognormal(psi):
    """Discrete kernel ν reproduces E[p·J] and Var[p·J], J = e^Y − 1, to O(dx²)."""
    f = _field(psi)
    x = np.linspace(0.5 * PRICE, 1.5 * PRICE, 2001)
    dx = x[1] - x[0]
    nu = _jump_kernel(x, PRICE, f.jump_mu, f.jump_sigma)
    M = (nu.size - 1) // 2
    d = np.arange(-M, M + 1) * dx
    mom = f.jump_moments()
    m1, var = PRICE * mom["mean"], PRICE ** 2 * (mom["second_moment"] - mom["mean"] ** 2)
    assert abs(float(nu.sum()) - 1.0) < 1e-12
    assert float(np.sum(d * nu)) == pytest.approx(m1, abs=2 * dx)
    assert float(np.sum((d - m1) ** 2 * nu)) == pytest.approx(var, rel=1e-2)


def test_jump_support_leak_negligible_in_panic():
    """Mass that a full jump pushes outside the grid (before renormalization)."""
    f = _field(-1.0)
    res = solve_fokker_planck(f, N=500)
    x, p = np.array(res["x_grid"]), np.array(res["pdf_t21"])
    dx = x[1] - x[0]
    jumped = np.clip(np.convolve(p, _jump_kernel(x, PRICE, f.jump_mu, f.jump_sigma), mode="same"), 0, None)
    leak_per_jump = 1.0 - jumped.sum() * dx / (p.sum() * dx)
    assert 0.0 <= leak_per_jump < 2e-3
    # integrated over the horizon: λ_j · T · leak ≪ 1
    assert f.lambda_j * 21 * DT_YEAR * leak_per_jump < 1e-3


def test_grid_convergence_in_panic():
    f = _field(-1.0)
    stats = []
    for N in (300, 1000):
        r = solve_fokker_planck(f, N=N)
        x, p = np.array(r["x_grid"]), np.array(r["pdf_t21"])
        dx = x[1] - x[0]
        m = np.sum(x * p) * dx
        stats.append((m, np.sqrt(np.sum((x - m) ** 2 * p) * dx), r["prob_up_t21"]))
    (m0, s0, u0), (m1, s1, u1) = stats
    assert abs(m0 - m1) < 1e-2 and abs(s0 - s1) / s1 < 5e-3 and abs(u0 - u1) < 1e-3


def test_fp_matches_monte_carlo_of_same_process():
    """
    Euler–Maruyama + Bernoulli-thinned compound Poisson for the process the FP
    solver discretizes: dX = κ(θ−X)dt + σX dW, jumps X ↦ X + p₀(e^Y − 1).
    Tolerances are ~4 MC standard errors.
    """
    f = _field(-1.0)
    rng = np.random.default_rng(7)
    n, sub = 60_000, 10
    dt = DT_YEAR / sub
    r = solve_fokker_planck(f, N=500)
    x = np.array(r["x_grid"])
    X = PRICE + max(2 * (x[1] - x[0]), 0.004 * PRICE) * rng.standard_normal(n)
    for _ in range(21 * sub):
        X = X + f.kappa * (f.theta - X) * dt + f.sigma_const * X * np.sqrt(dt) * rng.standard_normal(n)
        hit = rng.random(n) < f.lambda_j * dt
        X[hit] += PRICE * np.expm1(rng.normal(f.jump_mu, f.jump_sigma, int(hit.sum())))
    se = X.std() / np.sqrt(n)
    assert r["expected_price_t21"] == pytest.approx(X.mean(), abs=4 * se)
    assert r["prob_up_t21"] == pytest.approx((X > PRICE).mean(), abs=4 * np.sqrt(0.25 / n))
