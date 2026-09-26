"""
Integro-differential HJB (models/hjb_solver.py).

Checks: reduction to the original spec Hamiltonian when λ_j = 0, the jump CE
term against the continuous log-normal law, the CE decomposition identity,
the discrete maximum principle (unconditional L∞ stability), convergence in
the time step and in N, a Monte Carlo evaluation of V(x₀, 0) = E∫H(X_t)dt
under the exact multiplicative jump-diffusion, and the sentiment-driven
change of the optimal action.
"""

import numpy as np
import pytest
from numpy.polynomial.hermite import hermgauss

from models.hjb_solver import DT_YEAR, _hamiltonian_and_policy, _jump_ce, solve_hjb
from models.merton_jump import jump_transition_matrix
from models.parameter_field import build_parameter_field

GEO = dict(obstruction_index=0.6, convergence_score=0.25, max_beta1=3.0,
           affine_discriminant=0.4, lambda_max=2.5, n_signal=4)
PRICE = 200.0
T_YEARS = 21 * DT_YEAR


def _field(psi, **over):
    return build_parameter_field(PRICE, sentiment_index=psi, **{**GEO, **over})


def _H(f, x, gamma=2.0):
    T = jump_transition_matrix(x, f.jump_mu, f.jump_sigma)
    return _hamiltonian_and_policy(x, f, gamma, T)


def test_reduces_to_spec_hamiltonian_without_jumps():
    f = _field(0.0, obstruction_index=0.0)          # λ_j = 0
    assert f.lambda_j == 0.0
    x = np.linspace(150, 250, 301)
    H, pol, _ = _H(f, x)
    mu = f.kappa * (f.theta - x)
    net = np.abs(mu * x) - 0.5 * 2.0 * f.sigma_const ** 2 * x ** 2
    assert np.allclose(H, np.maximum(0.0, net), rtol=1e-12, atol=1e-9)
    assert np.array_equal(pol, np.where(net > 0, np.sign(mu * x), 0).astype(int))


@pytest.mark.parametrize("psi", [-1.0, 0.0])
def test_jump_ce_matches_continuous_law(psi):
    """Long side: −(λ/γ)E[e^{−γJ} − 1] is finite under the continuous law; compare."""
    f = _field(psi)
    x = np.linspace(100, 300, 1601)
    T = jump_transition_matrix(x, f.jump_mu, f.jump_sigma)
    cl, _cs, _m1, _m2 = _jump_ce(x, T, f.lambda_j, 2.0)
    z, w = hermgauss(96)
    J = np.expm1(f.jump_mu + np.sqrt(2.0) * f.jump_sigma * z)
    exact = -(f.lambda_j / 2.0) * float(np.sum(w * np.expm1(-2.0 * J)) / np.sqrt(np.pi))
    i = int(np.argmin(np.abs(x - PRICE)))
    assert cl[i] == pytest.approx(exact, rel=1e-4)


@pytest.mark.parametrize("psi", [-1.0, 0.0, 1.0])
def test_ce_decomposition_identity(psi):
    r = solve_hjb(_field(psi), N=400)
    for side in ("long", "short"):
        d = r["hamiltonian"][side]
        parts = (d["drift"] + d["diffusion_variance"] + d["jump_mean"]
                 + d["jump_variance"] + d["jump_higher_order"])
        assert parts == pytest.approx(d["certainty_equivalent"], abs=5e-8)


def test_higher_order_tail_term_is_asymmetric_in_panic():
    """Negative skew of J: the tail beyond mean/variance hurts LONG and helps SHORT."""
    h = solve_hjb(_field(-1.0), N=400)["hamiltonian"]
    assert h["long"]["jump_higher_order"] < 0.0 < h["short"]["jump_higher_order"]


@pytest.mark.parametrize("psi", [-1.0, 0.0, 1.0])
@pytest.mark.parametrize("n_sub", [1, 16])
def test_discrete_maximum_principle(psi, n_sub):
    f = _field(psi)
    r = solve_hjb(f, N=400, n_substeps=n_sub)
    x, V = np.array(r["x_grid"]), np.array(r["value_grid"])
    H, _, _ = _H(f, x)
    assert V.min() >= -1e-9
    assert V.max() <= T_YEARS * H.max() * (1 + 1e-12)


def test_time_step_convergence():
    f = _field(-1.0)
    v = {n: solve_hjb(f, N=400, n_substeps=n)["value_at_current_price"] for n in (4, 8, 16, 32)}
    e1, e2 = abs(v[4] - v[8]), abs(v[16] - v[32])
    assert e2 < e1 / 3.0                                  # first-order: factor ~4 over two halvings
    assert abs(v[16] - v[32]) / v[32] < 5e-4


def test_space_convergence():
    f = _field(-1.0)
    v = {N: solve_hjb(f, N=N)["value_at_current_price"] for N in (400, 800, 1600)}
    assert abs(v[400] - v[1600]) / v[1600] < 1e-4


def test_value_matches_monte_carlo_in_panic():
    f = _field(-1.0)
    r = solve_hjb(f, N=800)
    x = np.array(r["x_grid"])
    H, _, _ = _H(f, x)
    rng = np.random.default_rng(5)
    n, sub = 60_000, 10
    dt = DT_YEAR / sub
    X = np.full(n, PRICE)
    acc = np.zeros(n)
    for _ in range(21 * sub):
        h0 = np.interp(X, x, H)
        X = X + f.kappa * (f.theta - X) * dt + f.sigma_const * X * np.sqrt(dt) * rng.standard_normal(n)
        k = rng.poisson(f.lambda_j * dt, n)
        hit = k > 0
        kk = k[hit]
        X[hit] *= np.exp(kk * f.jump_mu + np.sqrt(kk) * f.jump_sigma * rng.standard_normal(kk.size))
        X = np.clip(X, x[0], x[-1])
        acc += 0.5 * (h0 + np.interp(X, x, H)) * dt
    se = acc.std() / np.sqrt(n)
    assert r["value_at_current_price"] == pytest.approx(acc.mean(), abs=4 * se + 2e-3 * acc.mean())


def test_panic_flips_the_optimal_action_through_jump_risk():
    """θ₀ above price (Δ < 0): the geometric drift says LONG, the panic jump law says SHORT."""
    assert solve_hjb(_field(0.0, affine_discriminant=-0.4))["optimal_action"] == "LONG"
    r = solve_hjb(_field(-1.0, affine_discriminant=-0.4))
    assert r["optimal_action"] == "SHORT"
    # the flip is carried by the jump terms, not by the drift alone
    long = r["hamiltonian"]["long"]
    assert long["drift"] + long["diffusion_variance"] < 0.0
    assert long["jump_mean"] + long["jump_variance"] + long["jump_higher_order"] < -0.3


def test_degraded_field_stays_flat():
    d = build_parameter_field(PRICE, sentiment_index=-1.0)
    r = solve_hjb(d)
    assert r["optimal_action"] == "FLAT" and np.all(np.isfinite(r["value_grid"]))
