"""
Exact multiplicative Merton jump operator (models/merton_jump.py).

Checks: stochasticity and positivity of T, agreement of the discrete jump law
with the continuous log-normal moments, exactness of the uniformization
propagator against the dense matrix exponential, and mass conservation of the
jump sub-flow without renormalization.
"""

import numpy as np
import pytest
from numpy.polynomial.hermite import hermgauss
from scipy.linalg import expm

from models.merton_jump import (
    horizon_half_width,
    jump_propagator,
    jump_transition_matrix,
    uniformization_order,
)

PANIC = (-0.10, 0.09)
BASE = (-0.02, 0.03)


def _grid(N=801, p=200.0, hw=0.5):
    return np.linspace(p * (1 - hw), p * (1 + hw), N)


def _continuous_moment(mu, sigma, n):
    z, w = hermgauss(96)
    J = np.expm1(mu + np.sqrt(2.0) * sigma * z)
    return float(np.sum(w * J ** n) / np.sqrt(np.pi))


@pytest.mark.parametrize("law", [BASE, PANIC])
def test_column_stochastic_and_nonnegative(law):
    T = jump_transition_matrix(_grid(), *law)
    assert T.min() >= 0.0
    assert np.allclose(T.sum(axis=0), 1.0, atol=1e-14)


@pytest.mark.parametrize("law", [BASE, PANIC])
def test_discrete_moments_match_lognormal_at_interior_node(law):
    x = _grid(N=1601)
    T = jump_transition_matrix(x, *law)
    i = int(np.argmin(np.abs(x - 200.0)))
    R = x / x[i] - 1.0
    dx_rel = (x[1] - x[0]) / x[i]
    for n in (1, 2, 3, 4):
        disc = float(np.sum(T[:, i] * R ** n))
        cont = _continuous_moment(*law, n)
        # midpoint (node) quantization: error O(dx²) on the relative scale
        assert disc == pytest.approx(cont, abs=dx_rel ** 2 + 1e-12 + 1e-6 * abs(cont))


def test_multiplicative_not_translation_invariant():
    """A jump from a lower price displaces less in absolute terms (x ↦ x·e^Y)."""
    x = _grid()
    T = jump_transition_matrix(x, *PANIC)
    lo, hi = int(np.argmin(np.abs(x - 150.0))), int(np.argmin(np.abs(x - 250.0)))
    shift_lo = float(np.sum(T[:, lo] * x)) - x[lo]
    shift_hi = float(np.sum(T[:, hi] * x)) - x[hi]
    assert shift_lo / x[lo] == pytest.approx(shift_hi / x[hi], rel=2e-2)
    assert abs(shift_lo) < abs(shift_hi)


@pytest.mark.parametrize("a", [1e-4, 2.5e-3, 0.05, 0.8])
def test_uniformization_equals_matrix_exponential(a):
    x = _grid(N=201)
    T = jump_transition_matrix(x, *PANIC)
    rng = np.random.default_rng(0)
    p = rng.random(x.size)
    exact = expm(a * (T - np.eye(x.size))) @ p
    assert np.allclose(jump_propagator(T, a)(p), exact, rtol=1e-12, atol=1e-14)


def test_jump_subflow_conserves_mass_and_positivity():
    x = _grid()
    T = jump_transition_matrix(x, *PANIC)
    p = np.exp(-0.5 * ((x - 200.0) / 5.0) ** 2)
    p /= p.sum()
    J = jump_propagator(T, 5.0 / 1008)     # λ_max·h at the solver's finest sub-step
    q = p
    for _ in range(1000):
        q = J(q)
    assert q.min() >= 0.0
    assert abs(q.sum() - 1.0) < 1e-12


def test_uniformization_order_tail():
    for a in (1e-3, 1e-2, 0.1, 1.0):
        K = uniformization_order(a)
        from scipy.stats import poisson
        assert poisson.sf(K, a) < 1e-15
        assert K == 0 or poisson.sf(K - 1, a) >= 1e-15


def test_horizon_half_width_bounds():
    assert horizon_half_width(0.0, 0.0, 0.0, 21 / 252) == 0.08
    assert horizon_half_width(1.5, 5.0, 0.1, 21 / 252) == 0.50


def test_rejects_invalid_grid_and_law():
    with pytest.raises(ValueError):
        jump_transition_matrix(np.array([1.0, 1.0, 2.0]), *BASE)
    with pytest.raises(ValueError):
        jump_transition_matrix(np.array([-1.0, 1.0, 2.0]), *BASE)
    with pytest.raises(ValueError):
        jump_transition_matrix(_grid(N=11), -0.02, 0.0)
