"""
DISCOVERY_FRONTIER §7 — a signal seen on A and executed on B: identity, factor transfer, basis mean reversion,
counterexamples. Synthetic checks with fixed seeds (not market evidence).
"""

import numpy as np
import pytest

from models.frontier import transfer as T


def test_decomposition_identity_is_exact_and_detects_misalignment():
    rng = np.random.default_rng(61)
    n = 5000
    st = rng.integers(0, 4, n)
    ra, rb, ka = rng.normal(0, 0.02, n), rng.normal(0, 0.02, n), rng.normal(0.001, 0.0005, n)
    d = T.decomposition(st, ra, rb, ka, cost_a=0.001, cost_b=0.002)
    assert np.max(np.abs(d["identity_gap"])) < 1e-15
    assert np.allclose(d["total_b"], d["price_a"] - d["basis_change"])
    assert np.allclose(d["net_b"], np.abs(d["total_b"]) - 0.002)
    assert "net_a" in d and "net_b" in d
    assert "net_b" not in T.decomposition(st, ra, rb, ka)  # unknown cost ⇒ no net figure


def test_pure_carry_edge_transfers_only_minus_the_basis_convergence():
    """Perp price leg unpredictable, basis mean-reverting: on spot the conditional mean is (1 − phi^h)(b − bbar)."""
    phi = 0.9
    m = T.simulate_two_leg_market(2_000_000, phi=phi, sd_factor=0.002, sd_basis_shock=0.0008, spot_loading=1 - phi,
                                  seed=62)
    b = m["basis"]
    q = np.quantile(b, [0.1, 0.9])
    lo, hi = b <= q[0], b >= q[1]
    for sel in (lo, hi):
        pred = float(T.basis_shift(b[sel].mean(), 0.0, phi, 1))
        se = m["r_spot"][sel].std() / np.sqrt(sel.sum())
        assert abs(pred) > 10 * se  # the effect is resolved by this sample
        # the basis converges by the predicted amount ...
        assert m["basis_change"][sel].mean() == pytest.approx(-pred, abs=4 * 0.0008 / np.sqrt(sel.sum()))
        # ... the identity of Prop. 7.1 is exact on the sample ...
        legs = m["r_perp"][sel].mean() - m["basis_change"][sel].mean()
        assert m["r_spot"][sel].mean() == pytest.approx(legs, abs=1e-15)
        # ... the perp PRICE leg is unpredictable and the spot moves by (1 − phi)(b − bbar) (Cor. 7.4)
        assert abs(m["r_perp"][sel].mean()) < 4 * se
        assert m["r_spot"][sel].mean() == pytest.approx(pred, abs=4 * se)
    assert m["r_spot"][lo].mean() < 0 < m["r_spot"][hi].mean()  # the spot falls when the perp is cheap
    # the long-perp carry is positive when the perp is cheap, and none of it reaches the spot holder
    assert m["carry_perp"][lo].mean() > 0 > m["carry_perp"][hi].mean()
    d = T.decomposition(np.where(lo, "cheap", np.where(hi, "rich", "mid")), m["r_perp"], m["r_spot"], m["carry_perp"])
    i = list(d["state"]).index("cheap")
    assert d["carry_b"][i] == 0.0 and d["carry_a"][i] > 0
    assert d["total_b"][i] < 0 < d["total_a"][i]  # same events: positive on the perp (carry), negative on the spot


def test_spot_unpredictable_then_the_perp_price_earns_the_convergence():
    phi = 0.8
    m = T.simulate_two_leg_market(1_000_000, phi=phi, sd_factor=0.002, spot_loading=0.0, seed=66)
    b = m["basis"]
    lo = b <= np.quantile(b, 0.1)
    se = m["r_spot"][lo].std() / np.sqrt(lo.sum())
    assert abs(m["r_spot"][lo].mean()) < 4 * se
    assert m["r_perp"][lo].mean() == pytest.approx(-float(T.basis_shift(b[lo].mean(), 0.0, phi, 1)), abs=4 * se)


def test_the_difference_of_the_legs_is_measured_far_more_precisely_than_either_leg():
    m = T.simulate_two_leg_market(50_000, seed=63)
    assert m["basis_change"].std() < 0.1 * m["r_spot"].std()


def test_factor_transfer_is_exactly_rho_squared():
    rng = np.random.default_rng(64)
    n = 600_000
    x = rng.integers(0, 5, n)
    mu = np.array([-0.004, -0.001, 0.0, 0.001, 0.004])[x]
    f = mu + 0.01 * rng.standard_normal(n)
    for beta, noise in [(1.0, 0.002), (0.7, 0.01), (1.3, 0.02)]:
        rb = beta * f + noise * rng.standard_normal(n)
        rho = np.corrcoef(f, rb)[0, 1]
        assert T.eta_squared(rb, x) == pytest.approx(T.factor_transfer(T.eta_squared(f, x), rho), rel=0.03)
    assert T.factor_transfer(0.04, 0.8) == pytest.approx(0.0256)


def test_counterexamples_outside_the_factor_hypothesis():
    rng = np.random.default_rng(65)
    n = 400_000
    x = rng.integers(0, 2, n)
    f = 0.01 * rng.standard_normal(n)  # the common factor is NOT predictable
    # (a) the signal is about the A-specific leg (the basis): nothing reaches B although A is predictable
    ra = f + np.where(x == 1, 0.003, -0.003)
    rb = f + 0.001 * rng.standard_normal(n)
    assert T.eta_squared(ra, x) > 0.05 and T.eta_squared(rb, x) < 1e-4
    # (b) the signal is about the B-specific noise: B is MORE predictable than rho^2 eta^2(F | X) = 0
    rb2 = f + np.where(x == 1, 0.003, -0.003)
    assert T.eta_squared(rb2, x) > 0.05 > T.factor_transfer(T.eta_squared(f, x), np.corrcoef(f, rb2)[0, 1])


def test_soft_threshold_growth_and_cost_inflation_through_beta():
    mu = np.array([-0.004, 0.0, 0.004])
    assert T.soft_threshold_growth(mu, 0.01, 0.0) == pytest.approx((2 / 3) * 0.004 ** 2 / (2 * 0.01 ** 2))
    assert T.soft_threshold_growth(mu, 0.01, 0.004) == 0.0
    # executing on B = beta F: the mean scales by beta, so the cost threshold in units of the F-signal is c / beta
    beta, c = 0.5, 0.001
    assert T.soft_threshold_growth(beta * mu, 0.01, c) == pytest.approx(
        beta ** 2 * T.soft_threshold_growth(mu, 0.01, c / beta))


def test_input_validation():
    with pytest.raises(T.TransferInputError):
        T.eta_squared([1.0, 2.0], [0])
    with pytest.raises(T.TransferInputError):
        T.factor_transfer(1.2, 0.5)
    with pytest.raises(T.TransferInputError):
        T.basis_shift(0.0, 0.0, 1.5, 1)
    assert T.eta_squared([1.0, 1.0, 1.0], [0, 1, 0]) == 0.0
