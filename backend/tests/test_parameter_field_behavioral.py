"""
Behavioral (sentiment ψ) deformation of the ParameterField.

Checks: exact fixed point at ψ = 0, analytic form of each map, re-projection
onto the admissible bounds, degraded-mode inertness, and well-posedness of the
downstream Fokker-Planck / HJB solvers at the extremes ψ = ±1.
"""

import math

import numpy as np
import pytest

from models.fokker_planck import solve_fokker_planck
from models.hjb_solver import solve_hjb
from models.parameter_field import (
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
    for k in ("kappa", "theta", "lambda_j", "sigma_const", "sigma_base"):
        assert getattr(f, k) == getattr(legacy, k)
    assert not f.behavioral_applied and f.warnings == []


def test_closed_form_maps():
    c = BehavioralCoupling()
    for psi in (-1.0, -0.37, 0.25, 1.0):
        f = _field(psi)
        assert f.kappa == pytest.approx(f.kappa_geom * (1 - c.alpha * abs(psi)), abs=1e-6)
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


@pytest.mark.parametrize("bad", [dict(alpha=1.0), dict(alpha=-0.1), dict(beta=1.0),
                                 dict(gamma=-1.0), dict(delta=0.0), dict(alpha=float("nan"))])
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


def test_panic_fattens_left_tail():
    neutral, panic = solve_fokker_planck(_field(0.0), N=400), solve_fokker_planck(_field(-1.0), N=400)
    assert panic["var_95_t21"] < neutral["var_95_t21"]


def test_kappa_decay_competes_with_attractor_shift():
    """
    Documented property of the specified maps: μ(p) = κ₀(1−α|ψ|)(θ₀(1+βψ) − p).
    At ψ = −1 the drift at p is more bearish than at ψ = 0 iff
    θ₀/p > α / (1 − (1−α)(1−β)) = 0.8/0.81 ≈ 0.9877 with the default coupling. For θ₀ well below p the
    κ-decay dominates and panic *weakens* the (already negative) drift.
    """
    far = _field(-1.0), _field(0.0)          # θ₀ ≈ 0.962·p  (tanh(0.4) ≈ 0.38)
    assert far[0].mu(PRICE) > far[1].mu(PRICE)
    near = _field(-1.0, affine_discriminant=0.0), _field(0.0, affine_discriminant=0.0)   # θ₀ = p
    assert near[0].mu(PRICE) < near[1].mu(PRICE)
