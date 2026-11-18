"""Tests of backend/models/premia (docs/research/PREMIA_X2.md). Synthetic data only, no network."""

import math

import numpy as np
import pytest

from models.premia import crypto as pc
from models.premia import growth as pg


def test_required_sharpe_closed_forms():
    assert pg.required_sharpe(pg.LN2, 1.0, 0.0) == pytest.approx(math.sqrt(2 * math.log(2)))
    for f in (0.25, 0.5, 1.0):
        s = pg.required_sharpe(pg.LN2, f, 0.02)
        assert pg.growth_at_fraction(s, f, 0.02) == pytest.approx(pg.LN2)
    assert pg.required_sharpe(0.01, 1.0, 0.05) == 0.0


def test_halving_formulas_agree():
    for f in (0.25, 0.5, 1.0, 1.5):
        S = 1.3
        drift, vol = pg.growth_at_fraction(S, f), f * S
        assert pg.p_ever_below(0.5, drift, vol) == pytest.approx(pg.p_halving_kelly_fraction(f))
        assert pg.p_below_within(0.5, drift, vol, 500.0) == pytest.approx(pg.p_ever_below(0.5, drift, vol), abs=1e-6)
        assert pg.p_below_within(0.5, drift, vol, 1.0) < pg.p_below_within(0.5, drift, vol, 5.0)


def test_finite_horizon_halving_matches_simulation():
    rng = np.random.default_rng(1)
    drift, vol, T, n = 0.3, 0.9, 1.0, 2000
    dt = T / n
    paths = np.cumsum(drift * dt + vol * math.sqrt(dt) * rng.standard_normal((4000, n)), axis=1)
    p_sim = float(np.mean(paths.min(axis=1) <= -math.log(2)))
    assert pg.p_below_within(0.5, drift, vol, T) == pytest.approx(p_sim, abs=0.03)


def test_leverage_for_growth_solves_the_quadratic():
    k = pg.leverage_for_growth(0.10, 0.08, pg.LN2, 0.0)
    assert 0.10 * k - 0.5 * k * k * 0.0064 == pytest.approx(pg.LN2)
    assert pg.leverage_for_growth(0.05, 0.10, pg.LN2, 0.0) is None  # S = 0.5 < sqrt(2 ln 2)


def test_sharpe_se_iid():
    rng = np.random.default_rng(2)
    x = 0.0005 + 0.01 * rng.standard_normal(252 * 40)
    st = pg.sharpe_stats(x, 252.0, k_trials=10)
    assert st["sharpe"] == pytest.approx(0.0005 / 0.01 * math.sqrt(252), abs=3 * st["se"])
    assert st["se"] == pytest.approx(math.sqrt(1.0 / 40), rel=0.15)
    assert st["lb95_bonf"] < st["lb95"] < st["sharpe"] < st["ub95"]


def test_kelly_leverage_gaussian():
    rng = np.random.default_rng(3)
    mu, sd = 0.0004, 0.01
    x = mu + sd * rng.standard_normal(200_000)
    k = pg.kelly_leverage(x, None, 252.0, k_max=50.0)
    k_hat = x.mean() / x.var()
    assert k == pytest.approx(k_hat, rel=0.05)


def test_ruin_leverage():
    x = np.array([0.1, -0.05, 0.02, -0.2])
    assert pg.ruin_leverage(x) == pytest.approx(5.0)
    assert math.isinf(pg.ruin_leverage(np.array([0.1, 0.2])))


def test_after_tax_growth():
    assert pg.after_tax_growth([0.5, 0.5], 0.26) == pytest.approx(math.log(1 + 0.5 * 0.74))
    # a loss fully offsets the next gain within 4 years: no tax
    w = (1 - 0.2) * (1 + 0.25)
    assert pg.after_tax_growth([-0.2, 0.25], 0.26) == pytest.approx(math.log(w) / 2)
    # loss expired after 4 years: the gain of year 6 is fully taxed
    g = pg.after_tax_growth([-0.2, 0, 0, 0, 0, 0.25], 0.26)
    assert g == pytest.approx(math.log(0.8 * (1 + 0.25 * 0.74)) / 6)


def test_max_drawdown():
    lw = np.log(np.array([1.0, 2.0, 1.0, 1.5, 0.5]))
    assert pg.max_drawdown(lw) == pytest.approx(0.75)


def _prices(D=400, N=3, seed=4):
    rng = np.random.default_rng(seed)
    C = 100 * np.exp(np.cumsum(0.03 * rng.standard_normal((D, N)), axis=0))
    C[:150, 2] = np.nan  # a late listing
    return C


def test_trend_weights_have_no_look_ahead():
    C = _prices()
    members = np.ones_like(C, dtype=bool)
    tradable = np.isfinite(C)
    w_full = pc.trend_weights(C, members, tradable)
    for d in (120, 200, 260, 399):
        w_trunc = pc.trend_weights(C[: d + 1], members[: d + 1], tradable[: d + 1])
        np.testing.assert_allclose(w_trunc[d], w_full[d], rtol=0, atol=1e-15)


def test_trend_weight_scale():
    C = _prices()
    w = pc.trend_weights(C, np.ones_like(C, dtype=bool), np.isfinite(C))
    s = pc.trend_signal(C)
    v = pc.ewma_vol(C)
    d = 300
    n = np.sum(np.isfinite(s[d]) & np.isfinite(v[d]))
    np.testing.assert_allclose(w[d], s[d] * 0.40 / v[d] / n)
    assert np.all(w[:90] == 0)  # 90-day lookback


def test_unit_returns_by_hand():
    w = np.array([[0.5, -0.5], [1.0, 0.0]])
    R = np.array([[0.02, 0.01], [-0.01, np.nan]])
    F = np.array([[0.001, 0.002], [0.0, 0.0]])
    cost = np.array([0.001, 0.002])
    out = pc.unit_returns(w, R, F, cost)
    x0 = 0.5 * 0.02 - 0.5 * 0.01 - (0.5 * 0.001 - 0.5 * 0.002) - (0.5 * 0.001 + 0.5 * 0.002)
    x1 = -0.01 - 0 - (0.5 * 0.001 + 0.5 * 0.002)
    np.testing.assert_allclose(out["x"], [x0, x1])
    with pytest.raises(ValueError):
        pc.unit_returns(np.array([[0.0, 1.0]]), np.array([[0.0, np.nan]]), np.zeros((1, 2)), cost)


def test_cap_leverage_scales_only_capped_days():
    parts = {"x": np.array([0.01, 0.02]), "gross_notional": np.array([0.5, 2.0])}
    out = pc.cap_leverage(parts, 2.0, 2.0)
    np.testing.assert_allclose(out, [2.0 * 0.01, 2.0 * 0.5 * 0.02])


def test_carry_account_flat_prices_earns_funding():
    D, N, L = 30, 2, 2.0
    Ps = np.full((D + 1, N), 100.0)
    Pp = np.full((D + 1, N), 100.0)
    F = np.full((D, N), 0.001)
    r = pc.carry_account(Ps, Pp, Pp[:D], F, L, 0.0, 0.0)
    # notional per unit equity = 1 / (1 + 1/L); funding accrues on the margin account
    expected_first = 0.001 / (1 + 1 / L)
    assert r["r"][0] == pytest.approx(expected_first)
    assert r["closeouts"] == 0


def test_carry_account_is_hedged_and_closes_out_on_spikes():
    D, N, L = 3, 1, 2.0
    path = np.array([[100.0], [140.0], [140.0], [140.0]])
    hi = np.array([[140.0], [140.0], [140.0]])
    r = pc.carry_account(path, path, hi, np.zeros((D, N)), L, 0.001, 0.0005)
    # +40 % move: the short is closed out (equity at the high < 50 % of initial margin), costs paid, still hedged
    assert r["closeouts"] == 1
    assert abs(np.prod(1 + r["r"]) - 1) < 0.01


def test_bootstrap_halving_deterministic_paths():
    x = np.full(500, 0.001)
    out = pg.bootstrap_halving(x, 1.0, 252.0, (1,), 21, reps=50)
    assert out["p_halve_1y"] == 0.0
    x = np.full(500, -0.01)
    out = pg.bootstrap_halving(x, 1.0, 252.0, (1,), 21, reps=50)
    assert out["p_halve_1y"] == 1.0
