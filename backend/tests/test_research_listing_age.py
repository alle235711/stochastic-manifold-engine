# flake8: noqa: E501
"""
research/listing_age — behaviour tests with hand-computed expectations (synthetic, in-memory / tmp_path only).

Covers panel.daily_arrays (VWAP, exit price, trailing volume, funding convention, no look-ahead, validation),
book.run_book (sets, weights, costs, funding sign, leg identity, force-close, stress), stats, the package
boundaries, the one-shot gates of study.py, the holdout (sentinel row in a tiny synthetic explore_v1-like dataset
read through the real loader) and the pinning of rules.preregistration_config() to line 1 of the registry.
No network, no real data.
"""

import ast
import dataclasses
import hashlib
import json
import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from crypto import holdout
from research import registry
from research.listing_age import book, data, panel, rules, stats, study

DAY, HOUR = rules.DAY_MS, rules.HOUR_MS
PKG = Path(__file__).resolve().parents[1] / "research" / "listing_age"
REPO = Path(__file__).resolve().parents[2]
D0 = rules.day_ms(date(2024, 3, 1))


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# panel.daily_arrays
# ══════════════════════════════════════════════════════════════════════════════════════════════════
class BarSet:
    """Mutable hourly bars on [t0, t1) with simple deterministic values; .bars() freezes them into panel.Bars."""

    def __init__(self, t0, t1, seed=0):
        self.t = np.arange(t0, t1, HOUR, dtype=np.int64)
        rng = np.random.default_rng(seed)
        n = self.t.size
        self.close = 100 + np.cumsum(rng.normal(0, 0.3, n))
        self.high = self.close + rng.uniform(0.1, 1.0, n)
        self.low = self.close - rng.uniform(0.1, 1.0, n)
        self.volume = rng.uniform(5, 15, n)
        self.quote_volume = self.volume * self.close * rng.uniform(0.99, 1.01, n)

    def i(self, t):
        return int(np.searchsorted(self.t, t))

    def drop(self, *times):
        keep = ~np.isin(self.t, times)
        for f in ("t", "close", "high", "low", "volume", "quote_volume"):
            setattr(self, f, getattr(self, f)[keep])

    def bars(self):
        return panel.Bars(self.t.copy(), self.high.copy(), self.low.copy(), self.close.copy(),
                          self.volume.copy(), self.quote_volume.copy())

    def vwap(self, t):
        i = self.i(t)
        return self.quote_volume[i] / self.volume[i]


N = 6
GRID = D0 + np.arange(N + 1, dtype=np.int64) * DAY
NOFUND = (np.zeros(0, np.int64), np.zeros(0))


def run(bs, fund=NOFUND, grid=GRID, **kw):
    return panel.daily_arrays(bs.bars(), fund[0], fund[1], grid, **kw)


def new_bs(seed=0):
    return BarSet(D0 - 40 * DAY, GRID[-1] + 3 * HOUR, seed)


def test_vwap_is_quote_over_volume_of_bar_at_grid_instant_and_nan_when_missing_or_zero_volume():
    bs = new_bs()
    bs.volume[bs.i(GRID[1])], bs.quote_volume[bs.i(GRID[1])] = 4.0, 400.0
    bs.drop(GRID[2])
    bs.volume[bs.i(GRID[3])] = 0.0
    out = run(bs)
    assert out["vwap"][1] == pytest.approx(100.0)
    assert np.isnan(out["vwap"][2])  # missing bar
    assert np.isnan(out["vwap"][3])  # volume 0
    for d in (0, 4, 5):
        assert out["vwap"][d] == pytest.approx(bs.vwap(GRID[d]))
    assert out["vwap"].shape == (N,)


def test_exit_px_and_closed_flag():
    bs = new_bs(1)
    # d=0: tradable bar at T[1] -> exit = vwap[1], not closed
    # d=1: bar at T[2] missing; last tradable bar of [T1, T2) is the one at T2-2h (T2-1h has volume 0)
    bs.drop(GRID[2])
    bs.volume[bs.i(GRID[2] - HOUR)] = 0.0
    # d=4: bar at T[5] missing, every bar of [T4, T5) after T4 has volume 0 -> exit = vwap[4]
    bs.drop(GRID[5])
    lo, hi = bs.i(GRID[4] + HOUR), bs.i(GRID[5])
    bs.volume[lo:hi] = 0.0
    out = run(bs)
    assert out["exit_px"][0] == pytest.approx(out["vwap"][1])
    assert out["closed"][0] == 0.0
    assert out["exit_px"][1] == pytest.approx(bs.vwap(GRID[2] - 2 * HOUR))
    assert out["closed"][1] == 1.0
    assert out["exit_px"][4] == pytest.approx(out["vwap"][4])
    assert out["closed"][4] == 1.0
    # d=5: T[6] bar exists (grid end) and is tradable
    assert out["exit_px"][5] == pytest.approx(bs.vwap(GRID[6]))
    assert out["closed"][5] == 0.0


def test_qv_trail_sums_bars_in_30d_window_excluding_the_bar_at_T():
    bs = new_bs(2)
    bs.quote_volume[:] = 1.0
    bs.quote_volume[bs.i(GRID[2])] = 1e9  # opens exactly at T[2]: must NOT count for d=2
    bs.quote_volume[bs.i(GRID[2] - 30 * DAY)] = 7.0  # opens exactly at T[2]-30d: counts (window is [T-30d, T))
    out = run(bs)
    for d in range(N):
        lo, hi = GRID[d] - 30 * DAY, GRID[d]
        brute = bs.quote_volume[(bs.t >= lo) & (bs.t < hi)].sum()
        assert out["qv_trail"][d] == pytest.approx(brute)
    assert out["qv_trail"][2] == pytest.approx(30 * 24 - 1 + 7.0)
    assert out["qv_trail"][3] > 1e9 - 1  # the big bar is in the window of the NEXT days


def test_funding_day_assignment_rounding_and_price_ratio():
    bs = new_bs(3)
    bs.drop(GRID[2] + 7 * HOUR)  # P(tau) missing for the settlement at T2 + 8h -> ratio 1
    ft = np.array([
        GRID[2],  # exactly T[2]: belongs to day 1
        GRID[2] + 8 * HOUR,  # belongs to day 2 (bar T2+7h missing -> ratio 1)
        GRID[3] + 3,  # jitter +3 ms -> rounds to T[3] -> day 2
        GRID[4] - 3,  # jitter -3 ms -> rounds to T[4] -> day 3
        GRID[0] + 16 * HOUR,  # day 0
        GRID[0],  # exactly T[0]: day -1, outside
    ], dtype=np.int64)
    fr = np.array([0.001, 0.002, 0.004, 0.008, 0.016, 0.5])
    out = run(bs, (ft, fr))
    v = out["vwap"]
    p = lambda tau: bs.close[bs.i(tau - HOUR)]  # close of the bar opening at tau-1h
    exp = np.zeros(N)
    exp[1] += 0.001 * p(GRID[2]) / v[1]
    exp[2] += 0.002 * 1.0
    exp[2] += 0.004 * p(GRID[3]) / v[2]
    exp[3] += 0.008 * p(GRID[4]) / v[3]
    exp[0] += 0.016 * p(GRID[0] + 16 * HOUR) / v[0]
    np.testing.assert_allclose(out["fund_unit"], exp, rtol=1e-12, atol=1e-15)


def test_no_look_ahead_truncation_invariance():
    k = 3
    a = new_bs(4)
    base = run(a)
    b = new_bs(4)
    rng = np.random.default_rng(99)
    m = b.t >= GRID[k]
    n = int(m.sum())
    b.close[m] = 50 + rng.uniform(0, 100, n)
    b.high[m] = b.close[m] + rng.uniform(0.1, 5, n)
    b.low[m] = b.close[m] - rng.uniform(0.1, 5, n)
    b.volume[m] = rng.uniform(1, 100, n)
    b.quote_volume[m] = b.volume[m] * b.close[m]
    alt = run(b)
    for d in range(k):
        assert alt["vwap"][d] == base["vwap"][d]
    for f in ("qv_trail", "ar_spread"):
        np.testing.assert_array_equal(alt[f][: k + 1], base[f][: k + 1])
    # sensitivity: the bar AT T[k] does change vwap[k]; the future changes later trailing volume
    assert alt["vwap"][k] != base["vwap"][k]
    assert alt["qv_trail"][k + 1] != base["qv_trail"][k + 1]
    assert np.isfinite(base["ar_spread"][k])


def test_input_validation_errors():
    bs = new_bs(5)
    b = bs.bars()
    bad_t = b.open_time.copy()
    bad_t[10], bad_t[11] = bad_t[11], bad_t[10]
    with pytest.raises(ValueError, match="strictly increasing"):
        panel.daily_arrays(dataclasses.replace(b, open_time=bad_t), *NOFUND, GRID)
    with pytest.raises(ValueError, match="hourly"):
        panel.daily_arrays(dataclasses.replace(b, open_time=b.open_time + 60_000), *NOFUND, GRID)
    with pytest.raises(ValueError, match="1-day"):
        panel.daily_arrays(b, *NOFUND, GRID[:-1].tolist() + [GRID[-2] + 2 * DAY])
    with pytest.raises(ValueError, match="1-day"):
        panel.daily_arrays(b, *NOFUND, np.arange(D0, D0 + 5 * 2 * DAY, 2 * DAY))


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# book.run_book
# ══════════════════════════════════════════════════════════════════════════════════════════════════
UC = 0.0005 + 0.001  # fee + clip(0.002 / 2): the unit cost with ar_spread = 0.002


def mk_panel(n, m, age, pre=None, **over):
    p = {
        "vwap": np.full((n, m), 100.0),
        "exit_px": np.full((n, m), 100.0),
        "closed": np.zeros((n, m)),
        "qv_trail": np.ones((n, m)),
        "ar_spread": np.full((n, m), 0.002),
        "fund_unit": np.zeros((n, m)),
        "hi_ratio": np.ones((n, m)),
        "lo_ratio": np.ones((n, m)),
    }
    age = np.asarray(age, float)
    p["age"] = np.broadcast_to(age, (n, m)).copy()
    p["pre"] = np.zeros(m, bool) if pre is None else np.asarray(pre, bool)
    for k, v in over.items():
        p[k] = v
    return p


# cols: 0 age .5 | 1 age 1.0 | 2 age 45 | 3 age 89.9 | 4 age 90 | 5 pre (age 50) | 6, 7 established (age 400)
AGES = [0.5, 1.0, 45, 89.9, 90, 50, 400, 400]
PRE = [0, 0, 0, 0, 0, 1, 0, 0]


def base_panel(n=1, **over):
    return mk_panel(n, 8, AGES, PRE, **over)


def test_short_set_age_bounds_and_pre_never_short():
    res = book.run_book(base_panel(), rules.PRIMARY)
    w = res.weights[0]
    assert [int(x) for x in (w < 0)] == [0, 1, 1, 1, 0, 0, 0, 0]  # lo inclusive, hi exclusive, pre excluded
    assert w[0] == 0 and w[4] == 0  # neither short nor established
    assert res.n_short[0] == 3
    assert res.n_hedge[0] == 3  # cols 5 (pre), 6, 7


def test_weights_scale_and_flat_rules():
    res = book.run_book(base_panel(), rules.PRIMARY)  # S = 3/10
    np.testing.assert_allclose(res.weights[0], [0, -.1, -.1, -.1, 0, .1, .1, .1], atol=1e-15)
    full = dataclasses.replace(rules.PRIMARY, n_full=2)  # S = min(1, 1.5) = 1
    w = book.run_book(base_panel(), full).weights[0]
    np.testing.assert_allclose(w[[1, 2, 3]], -1 / 3)
    np.testing.assert_allclose(w[[5, 6, 7]], 1 / 3)
    # no hedge candidates -> flat
    p = mk_panel(1, 4, [1, 2, 3, 4])
    r = book.run_book(p, rules.PRIMARY)
    assert np.all(r.weights == 0) and r.n_hedge[0] == 0 and r.r_net[0] == 0
    # naked short is NOT flat without a hedge
    r = book.run_book(p, dataclasses.replace(rules.PRIMARY, hedge="none"))
    np.testing.assert_allclose(r.weights[0], [-0.1] * 4, atol=1e-15)
    # no short set -> flat
    r = book.run_book(mk_panel(1, 3, [200, 300, 400]), rules.PRIMARY)
    assert np.all(r.weights == 0)
    with pytest.raises(ValueError, match="unknown hedge"):
        book.run_book(base_panel(), dataclasses.replace(rules.PRIMARY, hedge="bogus"))


def test_top_volume_hedge_picks_top_n_among_established_only():
    qv = np.ones((1, 8))
    qv[0, [0, 1, 4]] = 1e12  # not established (new / short) -> must be ignored
    qv[0, 5], qv[0, 6], qv[0, 7] = 10.0, 30.0, 20.0
    r = book.run_book(base_panel(qv_trail=qv), dataclasses.replace(rules.PRIMARY, hedge_top_n=2))
    assert r.n_hedge[0] == 2
    np.testing.assert_allclose(r.weights[0][[5, 6, 7]], [0, .15, .15])  # S/2 each on cols 6, 7
    # a symbol whose vwap is NaN is not tradable: not short, not hedge
    vw = np.full((1, 8), 100.0)
    vw[0, 6] = np.nan
    r = book.run_book(base_panel(vwap=vw), rules.PRIMARY)
    assert r.weights[0][6] == 0 and r.n_hedge[0] == 2


def test_btc_and_all_established_hedges():
    r = book.run_book(base_panel(), dataclasses.replace(rules.PRIMARY, hedge="btc"), btc=6)
    np.testing.assert_allclose(r.weights[0][[5, 6, 7]], [0, .3, 0])
    r = book.run_book(base_panel(), dataclasses.replace(rules.PRIMARY, hedge="btc"), btc=None)
    assert np.all(r.weights == 0)  # no btc -> empty hedge -> flat
    r = book.run_book(base_panel(), dataclasses.replace(rules.PRIMARY, hedge="all_established"))
    np.testing.assert_allclose(r.weights[0][[5, 6, 7]], .1)


def test_half_spreads_clip_missing_and_fixed():
    ar = np.array([np.nan, 0.0001, 0.002, 0.1])
    np.testing.assert_allclose(book.half_spreads(rules.PRIMARY, ar), [0.005, 0.0002, 0.001, 0.02])
    fx = dataclasses.replace(rules.PRIMARY, half_spread="fixed")
    np.testing.assert_allclose(book.half_spreads(fx, ar), 0.0005)


def test_costs_entry_from_flat_and_only_the_drift_gap_afterwards():
    R1 = np.zeros((2, 8))
    px = np.full((2, 8), 100.0)
    px[0, 1] = 110.0  # day 0: col 1 (short) +10 %
    r = book.run_book(base_panel(2, exit_px=px), rules.PRIMARY)
    # day 0: from flat, turnover = sum |w| = 0.6
    assert r.turnover[0] == pytest.approx(0.6)
    assert r.legs["cost_open"][0] == pytest.approx(-0.6 * UC)
    # drift: g = -0.1 * 0.1 = -0.01 ; w_next = w (1 + R) / (1 + g)
    g = -0.01
    w_next = np.array([0, -.1 * 1.1, -.1, -.1, 0, .1, .1, .1]) / (1 + g)
    w_t = np.array([0, -.1, -.1, -.1, 0, .1, .1, .1])
    gap = np.abs(w_t - w_next).sum()
    assert r.turnover[1] == pytest.approx(gap)
    assert r.legs["cost_open"][1] == pytest.approx(-gap * UC)
    # without any price move no re-trade is needed on day 1
    r0 = book.run_book(base_panel(2), rules.PRIMARY)
    assert r0.turnover[1] == pytest.approx(0, abs=1e-15)
    assert r0.legs["cost_open"][1] == pytest.approx(0, abs=1e-15)


def test_costs_missing_spread_and_fixed_mode():
    ar = np.full((1, 8), np.nan)
    r = book.run_book(base_panel(ar_spread=ar), rules.PRIMARY)
    assert r.legs["cost_open"][0] == pytest.approx(-0.6 * (0.0005 + 0.005))
    r = book.run_book(base_panel(), dataclasses.replace(rules.PRIMARY, half_spread="fixed"))
    assert r.legs["cost_open"][0] == pytest.approx(-0.6 * (0.0005 + 0.0005))


def test_funding_sign_short_receives_positive_rate_long_pays():
    fu = np.zeros((1, 8))
    fu[0, [1, 5]] = 0.001  # one short, one long, positive funding
    r = book.run_book(base_panel(fund_unit=fu), rules.PRIMARY)
    assert r.legs["short_funding"][0] == pytest.approx(+0.1 * 0.001)
    assert r.legs["hedge_funding"][0] == pytest.approx(-0.1 * 0.001)
    r = book.run_book(base_panel(fund_unit=-fu), rules.PRIMARY)
    assert r.legs["short_funding"][0] == pytest.approx(-0.1 * 0.001)
    assert r.legs["hedge_funding"][0] == pytest.approx(+0.1 * 0.001)
    assert r.r_gross[0] == pytest.approx(0.0)


def test_legs_sum_to_net_every_day_on_a_random_panel():
    rng = np.random.default_rng(7)
    n, m = 40, 12
    age = rng.uniform(0, 400, (n, m)) + np.arange(n)[:, None]
    vw = rng.uniform(50, 150, (n, m))
    vw[rng.random((n, m)) < 0.1] = np.nan
    p = mk_panel(n, m, 0, rng.random(m) < 0.3,
                 vwap=vw, exit_px=vw * rng.uniform(0.9, 1.1, (n, m)),
                 closed=(rng.random((n, m)) < 0.15).astype(float),
                 qv_trail=rng.uniform(1, 1e6, (n, m)), ar_spread=np.where(rng.random((n, m)) < .2, np.nan, rng.uniform(0, .05, (n, m))),
                 fund_unit=rng.normal(0, 0.002, (n, m)), hi_ratio=rng.uniform(1, 1.3, (n, m)), lo_ratio=rng.uniform(.7, 1, (n, m)))
    p["age"] = age
    for rule in (rules.PRIMARY, *rules.SECONDARY.values()):
        r = book.run_book(p, rule, btc=0)
        total = sum(r.legs[k] for k in book.LEGS)
        np.testing.assert_allclose(total, r.r_net, atol=1e-12, rtol=0)
        assert np.all(r.legs["cost_open"] <= 0) and np.all(r.legs["cost_close"] <= 0)
    assert (book.run_book(p, rules.PRIMARY, btc=0).n_short > 0).any()


def test_force_closed_position_is_closed_with_cost_and_not_carried():
    cl = np.zeros((2, 8))
    cl[0, 1] = 1.0
    px = np.full((2, 8), 100.0)
    px[0, 1] = 105.0
    r = book.run_book(base_panel(2, closed=cl, exit_px=px), rules.PRIMARY)
    assert r.legs["cost_close"][0] == pytest.approx(-(0.1 * 1.05) * UC)
    assert r.legs["cost_close"][1] == 0
    g = -0.1 * 0.05
    # day 1: col 1 has zero drifted weight -> full re-entry 0.1; others drifted by 1/(1+g)
    others = 5 * 0.1 * abs(1 / (1 + g) - 1)
    assert r.turnover[1] == pytest.approx(0.1 + others)


def test_stress_uses_hi_for_shorts_and_lo_for_longs():
    hi = np.full((1, 8), 2.0)
    lo = np.full((1, 8), 0.5)
    hi[0, 1], lo[0, 5] = 1.2, 0.9
    hi[0, [2, 3]], lo[0, [6, 7]] = 1.0, 1.0
    r = book.run_book(base_panel(hi_ratio=hi, lo_ratio=lo), rules.PRIMARY)
    # shorts: -0.1*0.2 (col1) + 0 + 0 ; longs: 0.1*(-0.1) (col5) + 0 + 0
    assert r.stress[0] == pytest.approx(-0.02 - 0.01)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# stats
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def test_summarize_constant_series():
    s = stats.summarize(np.full(50, 0.01), boot=False)
    assert s["T"] == 50 and s["mean"] == pytest.approx(0.01) and s["sd"] == pytest.approx(0)
    assert s["worst_day"] == s["best_day"] == pytest.approx(0.01)
    assert s["share_positive"] == 1.0 and s["share_zero"] == 0.0
    assert s["max_drawdown_lambda1"] == 0.0
    assert s["growth"]["1"]["growth_per_day"] == pytest.approx(math.log(1.01))
    assert abs(s["se_nw"]) < 1e-12
    assert stats.summarize([0.1], boot=False) == {"T": 1}


def test_summarize_iid_sign_of_t_and_mde():
    rng = np.random.default_rng(3)
    up = stats.summarize(rng.normal(0.01, 0.01, 1500), boot=False)
    dn = stats.summarize(rng.normal(-0.01, 0.01, 1500), boot=False)
    assert up["mean"] == pytest.approx(0.01, abs=1e-3) and up["t_nw"] > 10
    assert dn["t_nw"] < -10
    assert up["mde"] == pytest.approx(2.486 * up["se_nw"])
    assert up["se_nw"] == pytest.approx(up["sd"] / math.sqrt(1500), rel=0.3)
    # best-days share: 5 best days of a series of ones and a few large values
    r = np.ones(20)
    r[:5] = 10.0
    s = stats.summarize(r, boot=False)
    assert s["best_days_share_of_total"] == pytest.approx(50 / 65)
    assert s["mean_without_best_days"] == pytest.approx(1.0)


def test_growth():
    r = np.array([0.1, -0.05, 0.02])
    assert stats.growth(r, 2.0) == pytest.approx(np.mean(np.log(1 + 2 * r)))
    assert stats.growth(np.array([0.1, -0.5]), 2.0) == -math.inf  # 1 + 2(-0.5) = 0
    assert stats.growth(np.array([0.1, -0.6]), 2.0) == -math.inf


def test_max_drawdown_hand_series():
    # NAV: 1.1, 0.99, 1.485 -> peak 1.1 then trough 0.99 => dd = 1 - 0.99/1.1 = 0.1
    assert stats.max_drawdown(np.array([0.1, -0.1, 0.5])) == pytest.approx(0.1)
    assert stats.max_drawdown(np.array([0.1, 0.1])) == 0.0
    # lambda = 2 on [-0.25, 0.1]: nav 0.5, 0.6 -> dd 0.5
    assert stats.max_drawdown(np.array([-0.25, 0.1]), 2.0) == pytest.approx(0.5)
    assert stats.max_drawdown(np.zeros(0)) == 0.0


def test_kelly_lambda_clipping():
    assert stats.kelly_lambda(0.001, 0.01) == 0.25  # 0.5*0.1 = 0.05 -> lo
    assert stats.kelly_lambda(0.01, 0.0001) == 3.0  # 50 -> hi
    assert stats.kelly_lambda(0.01, 0.01) == pytest.approx(0.5)  # 0.5 inside
    assert stats.kelly_lambda(float("nan"), 0.01) == 0.25
    assert stats.kelly_lambda(0.01, 0.0) == 0.25
    assert stats.kelly_lambda(-0.01, 0.01) == 0.25


def test_circular_block_indices_and_bootstrap_reproducible():
    idx = stats.circular_block_indices(37, 10, 50, 5)
    assert idx.shape == (50, 37) and idx.min() >= 0 and idx.max() < 37
    # blocks are consecutive modulo T
    d = np.diff(idx[:, :10], axis=1) % 37
    assert np.all(d == 1)
    np.testing.assert_array_equal(idx, stats.circular_block_indices(37, 10, 50, 5))
    assert not np.array_equal(idx, stats.circular_block_indices(37, 10, 50, 6))
    r = np.random.default_rng(1).normal(0.001, 0.01, 200)
    a = stats.summarize(r, lambdas=(1.0, 2.0))
    b = stats.summarize(r, lambdas=(1.0, 2.0))
    assert a["boot_mean_q05_q95"] == b["boot_mean_q05_q95"]
    assert a["growth"]["2"]["boot_q05_q95"] == b["growth"]["2"]["boot_q05_q95"]
    lo, hi = a["boot_mean_q05_q95"]
    assert lo < a["mean"] < hi


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# boundaries
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def _trees():
    return {p.name: ast.parse(p.read_text(encoding="utf-8")) for p in sorted(PKG.glob("*.py"))}


def test_package_never_reads_parquet_or_opens_files_directly():
    for name, tree in _trees().items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                if isinstance(f, ast.Name):
                    assert f.id != "open", f"{name}: open() call"
                if isinstance(f, ast.Attribute):
                    assert f.attr not in ("read_parquet", "ParquetFile", "read_table"), f"{name}: {f.attr}"
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                mods = [a.name for a in node.names] + [getattr(node, "module", None) or ""]
                assert not any(m.split(".")[0] in ("pyarrow", "fastparquet") for m in mods), f"{name}: parquet import"
        assert "pq." not in PKG.joinpath(name).read_text(encoding="utf-8")
    assert any(n == "data.py" for n in _trees())
    src = (PKG / "data.py").read_text(encoding="utf-8")
    assert "loader.load(" in src and "from research.datakit import loader" in src


def test_package_import_boundaries():
    forbidden = {"agent", "services", "execution", "reader", "models",
                 "httpx", "requests", "urllib", "urllib3", "websockets", "aiohttp", "http", "socket"}
    seen = set()
    for name, tree in _trees().items():
        for node in ast.walk(tree):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                mods = [node.module or ""]
            for m in mods:
                seen.add(m.split(".")[0])
                assert m.split(".")[0] not in forbidden, f"{name} imports {m}"
    assert {"numpy", "research", "crypto"} <= seen


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# study gates (never reaching the data)
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def _boom(*a, **k):
    raise AssertionError("data loading must not be reached")


def _append(path, name, **metrics):
    return registry.append_trial(f"{rules.STUDY}.{name}", label="exploratory",
                                 config=metrics.pop("config", {}), metrics=metrics, path=path, git={})


def test_run_c1_refuses_without_passing_e1_and_when_already_started(tmp_path, monkeypatch):
    monkeypatch.setattr(study, "build_panel", _boom)
    reg = tmp_path / "reg.jsonl"
    with pytest.raises(RuntimeError, match="E1 did not pass"):  # no registry at all
        study.run_c1(reg, tmp_path / "out")
    _append(reg, "prereg", event="p")
    with pytest.raises(RuntimeError, match="E1 did not pass"):  # no E1 line
        study.run_c1(reg, tmp_path / "out")
    _append(reg, "E1", **{"pass": False, "lambda_star": 1.0})
    with pytest.raises(RuntimeError, match="E1 did not pass"):  # failing E1
        study.run_c1(reg, tmp_path / "out")
    reg2 = tmp_path / "reg2.jsonl"
    _append(reg2, "E1", **{"pass": True, "lambda_star": 1.0})
    _append(reg2, "C1.start", event="C1.start")
    n = len(registry.read_trials(reg2))
    with pytest.raises(RuntimeError, match="already started"):
        study.run_c1(reg2, tmp_path / "out")
    assert len(registry.read_trials(reg2)) == n  # nothing appended by the refusal
    assert not (tmp_path / "out").exists()


def test_run_e1_refuses_without_prereg_and_when_already_run(tmp_path, monkeypatch):
    monkeypatch.setattr(study, "build_panel", _boom)
    reg = tmp_path / "reg.jsonl"
    with pytest.raises(RuntimeError, match="no pre-registration"):
        study.run_e1(reg, tmp_path / "out")
    _append(reg, "E1", **{"pass": True})  # E1 without prereg: still refused for the prereg
    with pytest.raises(RuntimeError, match="no pre-registration"):
        study.run_e1(reg, tmp_path / "out")
    reg2 = tmp_path / "reg2.jsonl"
    _append(reg2, "prereg", event="p")
    _append(reg2, "E1", **{"pass": False})
    with pytest.raises(RuntimeError, match="E1 already registered"):
        study.run_e1(reg2, tmp_path / "out")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# holdout through the real loader on a tiny synthetic dataset
# ══════════════════════════════════════════════════════════════════════════════════════════════════
SENTINEL_MS = 1785542400000  # 2026-08-01T00:00Z


def _make_dataset(root: Path, rows: pd.DataFrame, symbol="AAAUSDT"):
    pytest.importorskip("pyarrow")
    pdir = root / "klines_perp" / symbol
    pdir.mkdir(parents=True)
    f = pdir / "2024.parquet"
    rows.to_parquet(f)
    raw = f.read_bytes()
    manifest = {"symbols": [symbol], "files": [{
        "kind": "klines_perp", "symbol": symbol, "year": 2024,
        "path": f"klines_perp/{symbol}/2024.parquet", "sha256": hashlib.sha256(raw).hexdigest()}]}
    (root / "MANIFEST.json").write_text(json.dumps(manifest))
    pd.DataFrame({"symbol": [symbol], "first_ts": ["2024-01-01T00:00:00Z"],
                  "last_ts": ["2024-12-31T23:00:00Z"]}).to_csv(root / "universe.csv", index=False)


def _klines(t0, n):
    t = t0 + np.arange(n, dtype=np.int64) * HOUR
    c = 100.0 + np.arange(n) * 0.01
    return pd.DataFrame({"open_time": t, "open": c, "high": c + 1, "low": c - 1, "close": c,
                         "volume": np.full(n, 10.0), "quote_volume": np.full(n, 1000.0)})


def test_build_panel_end_to_end_on_clean_synthetic_dataset(tmp_path):
    t0 = rules.day_ms(date(2024, 1, 1))
    _make_dataset(tmp_path, _klines(t0, 24 * 40))
    d1, d2 = rules.day_ms(date(2024, 1, 5)), rules.day_ms(date(2024, 1, 8))
    p = data.build_panel(d1, d2, period="discovery", root=tmp_path)
    assert p.symbols == ["AAAUSDT"] and p.arrays["vwap"].shape == (4, 1)
    np.testing.assert_allclose(p.arrays["vwap"], 100.0)  # qv/volume
    assert p.arrays["age"][0, 0] == pytest.approx(4.0)  # 2024-01-05 minus listing 2024-01-01
    assert not p.arrays["pre"][0]
    assert p.btc is None and p.rows_read["klines_perp"] == 24 * 40


def test_holdout_sentinel_row_raises_and_is_not_swallowed(tmp_path):
    t0 = rules.day_ms(date(2024, 1, 1))
    df = _klines(t0, 24 * 40)
    sent = _klines(SENTINEL_MS, 1)
    _make_dataset(tmp_path, pd.concat([df, sent], ignore_index=True))
    from research.datakit import loader
    with pytest.raises(holdout.HoldoutViolation):
        loader.load("klines_perp", ["AAAUSDT"], "discovery", root=tmp_path)
    d1, d2 = rules.day_ms(date(2024, 1, 5)), rules.day_ms(date(2024, 1, 8))
    with pytest.raises(holdout.HoldoutViolation):
        data.build_panel(d1, d2, period="discovery", root=tmp_path)


def test_holdout_violation_from_loader_propagates_with_fake_loader(monkeypatch):
    """Fallback form of the sentinel test: a fake loader.load that raises HoldoutViolation must reach the caller."""
    u = pd.DataFrame({"symbol": ["AAAUSDT"], "first_ts": ["2024-01-01T00:00:00Z"], "last_ts": ["2024-12-31T00:00:00Z"]})

    def fake(kind, *a, **k):
        if kind == "universe":
            return u
        raise holdout.HoldoutViolation("sentinel")

    monkeypatch.setattr(data.loader, "load", fake)
    with pytest.raises(holdout.HoldoutViolation):
        data.build_panel(rules.day_ms(date(2024, 1, 5)), rules.day_ms(date(2024, 1, 8)), period="discovery")


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# pre-registration pin
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def test_preregistration_config_is_pinned_to_registry_line_1():
    cfg = rules.preregistration_config()
    json.dumps(cfg, allow_nan=False)
    assert cfg["frozen"] is False
    path = REPO / rules.REGISTRY_REL
    lines = registry.read_trials(path)
    first = lines[0]
    assert first["study"] == "explore_x2.listing_age.prereg" == f"{rules.STUDY}.prereg"
    assert first["config_hash"] == registry.config_hash(registry._clean(cfg))
    assert first["config"]["frozen"] is False
    registry.verify(path)


def test_run_c1_ignores_a_voided_passing_e1_and_refuses(tmp_path):
    """Audit soft spot: a passing E1 voided by an amendment must not unlock C1 (validation never read)."""
    from research import registry as reg
    from research.listing_age import study

    path = tmp_path / "reg.jsonl"
    reg.append_trial(f"{rules.STUDY}.prereg", label="exploratory", config={"frozen": False}, metrics={}, path=path)
    e1 = reg.append_trial(f"{rules.STUDY}.E1", label="exploratory", config={"frozen": False},
                          metrics={"pass": True, "lambda_star": 1.0}, path=path)
    reg.append_trial(f"{rules.STUDY}.amendment.1", label="exploratory", config={"voids": e1["entry_hash"]},
                     metrics={}, path=path)
    n_before = len(reg.read_trials(path))
    with pytest.raises(RuntimeError, match="E1 did not pass"):
        study.run_c1(path, tmp_path / "out")
    assert len(reg.read_trials(path)) == n_before


def test_gates_refuse_a_broken_registry_chain(tmp_path):
    from research import registry as reg
    from research.listing_age import study

    path = tmp_path / "reg.jsonl"
    reg.append_trial(f"{rules.STUDY}.prereg", label="exploratory", config={"frozen": False}, metrics={}, path=path)
    reg.append_trial(f"{rules.STUDY}.E1", label="exploratory", config={}, metrics={"pass": True, "lambda_star": 1.0}, path=path)
    lines = path.read_text().splitlines()
    path.write_text(lines[1] + "\n" + lines[0] + "\n")  # reordered => broken chain
    with pytest.raises(reg.RegistryError):
        study.run_c1(path, tmp_path / "out")
