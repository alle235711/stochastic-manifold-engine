"""C1 §4–§6: markout curve and errors, depth-conditional markout, no-quote condition, feasibility, inference."""

import math

import numpy as np
import pytest

from models.market_making import feasibility as fz
from models.market_making import markout as mk
from models.market_making import stats as st


def test_markout_signs_and_incomplete_windows():
    mid_ts = np.array([0, 10, 20, 30])
    mid = np.array([100.0, 99.0, 98.0, 101.0])
    # we bought at t=5 (pre-trade mid 100) and sold at t=25 (pre-trade mid 98)
    M = mk.markout_matrix([5, 25], [1, -1], [100.0, 98.0], mid_ts, mid, [10, 100], end_ts=30)
    assert M[0, 0] == pytest.approx((99.0 - 100.0) / 100.0)  # last mid at or before 5 + 10 = 15 is 99: adverse
    # sold at 25: 25 + 10 = 35 is beyond the data end (30) -> NaN, never filled with the last available mid
    assert np.isnan(M[1, 0]) and np.isnan(M[0, 1]) and np.isnan(M[1, 1])
    M2 = mk.markout_matrix([25], [-1], [98.0], mid_ts, mid, [5], end_ts=30)
    assert M2[0, 0] == pytest.approx(-(101.0 - 98.0) / 98.0)  # mid rose after our sale: adverse


def test_markout_matrix_uses_last_mid_at_or_before_horizon():
    M = mk.markout_matrix([0], [1], [100.0], [0, 10, 20], [100.0, 99.0, 98.0], [9, 10, 15])
    assert M[0].tolist() == pytest.approx([0.0, -0.01, -0.01])


def test_markout_curve_recovers_a_known_adverse_selection():
    rng = np.random.default_rng(0)
    n = 4000
    true = -2e-4
    # AR(1) noise: overlapping horizons make fill markouts autocorrelated
    e = np.zeros(n)
    for i in range(1, n):
        e[i] = 0.6 * e[i - 1] + rng.normal(0, 1e-4)
    M = (true + e)[:, None]
    row = mk.markout_curve(M, [1_000_000_000], B=500)[0]
    assert row["lo_hac"] <= true <= row["hi_hac"]
    assert row["lo_boot"] <= true <= row["hi_boot"]
    naive_se = np.std(M[:, 0], ddof=1) / math.sqrt(n)
    assert row["se_hac"] > 1.5 * naive_se  # HAC accounts for the overlap


def test_depth_conditional_markout_and_no_quote():
    rng = np.random.default_rng(1)
    d = rng.exponential(5e-4, size=20000)
    m = -1.5 * d + rng.normal(0, 1e-4, size=d.size)  # deeper sweeps carry more adverse selection
    grid = np.array([0.0, 2e-4, 5e-4, 1e-3])
    out = mk.depth_conditional_markout(d, m, grid)
    assert np.all(np.diff(out["mean"]) < 0)
    gross = mk.gross_edge(grid, out["mean"])
    assert mk.net_edge(grid, out["mean"], None) is None  # unknown fee: no net edge, ever
    lam = np.array([1.0, 0.5, 0.2, 0.1])
    assert mk.no_quote_condition(gross, lam) is True  # e(delta) < 0 everywhere a fill can happen
    assert mk.no_quote_condition(np.array([-1.0, 0.1]), np.array([1.0, 0.0])) is True  # positive only off-support
    assert mk.no_quote_condition(np.array([-1.0, 0.1]), np.array([1.0, 0.1])) is False


def test_feasibility_identities():
    assert fz.required_capture(0.01, 10) == pytest.approx(0.001)
    assert fz.turnover_needed(0.005, 0.0) == float("inf")
    tab = fz.capture_table((0.01,), (10,))
    assert tab[0]["capture_bps"] == pytest.approx(10.0)
    r = fz.expected_daily_return(0.01, 0.01, 20.0, 1000.0, 2e-4, participation_cap=0.05, daily_volume_quote=1e4)
    assert r["fills_per_day"] == pytest.approx(1728.0) and r["participation_binding"] is True
    assert r["turnover_quote"] == pytest.approx(500.0) and r["expected_daily_return"] == pytest.approx(1e-4)
    assert fz.expected_daily_return(0.01, 0.01, 20.0, 1000.0, None)["expected_daily_return"] is None


def test_newey_west_matches_iid_for_lag_zero_and_bh():
    x = np.random.default_rng(3).normal(size=500)
    assert st.newey_west_se(x, lag=0) == pytest.approx(np.std(x) / math.sqrt(500), rel=1e-12)
    assert st.nw_lag(100) == 4 and st.nw_lag(60) == 3
    mask = st.benjamini_hochberg([0.001, 0.02, 0.03, 0.5, float("nan")], q=0.10)
    assert mask.tolist() == [True, True, True, False, False]
    h = st.mean_hac([1.0, 2.0, 3.0])
    assert h["n"] == 3 and h["mde"] == pytest.approx(st.mde(h["se"]))
    assert st.circular_block_bootstrap_ci([1.0])["block"] == 0
