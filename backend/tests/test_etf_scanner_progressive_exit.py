"""Tests of etf_scanner.progressive_exit (engine) and study_progressive_exit (signals, aggregation): synthetic
fixtures only, no network. Prices: entry 100, K = 700 -> N = 7, I = 700; with c = 0 and s = 0, C = 0, b = 0 and
r(X) = (X - 100) / 100, L(x) = 100 (1 + x)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from crypto.holdout import HoldoutViolation
from etf_scanner import progressive_exit as PE
from etf_scanner import sizing as SZ
from research import holdout_guard

H = 20
FLAT = (100.0, 100.0, 100.0, 100.0)


def bars(days, h=H, pad=FLAT):
    """(o, hi, lo, cl) matrices (1, h) from a dict {day (1-based): (o, h, l, c)}; other days = `pad`."""
    m = np.array([days.get(d, pad) for d in range(1, h + 1)], dtype=float)[None, :, :]
    return m[..., 0], m[..., 1], m[..., 2], m[..., 3]


def pos_eur(c=0.0, s=0.0, entry=100.0, n=1):
    p, _ = PE.build_positions([entry] * n, ["EUR"] * n, [1.0] * n, c, s)
    return p


def run(policy, days, entry=100.0, peak=110.0, c=0.0, s=0.0, trace=False, pad=FLAT):
    o, hi, lo, cl = bars(days, max(policy.h, H), pad)
    return PE.simulate(policy, o, hi, lo, cl, pos_eur(c, s, entry), np.array([peak]), trace=trace)


# ── economics: costs, GBX, N = 0 ──────────────────────────────────────────
@pytest.mark.parametrize("ccy,fx,price", [("EUR", 1.0, 100.0), ("USD", 0.86, 125.0), ("GBP", 1.15, 40.0)])
@pytest.mark.parametrize("c,s", PE.COST_SCENARIOS)
def test_r_of_level_is_x_and_matches_sizing(ccy, fx, price, c, s):
    p, notes = PE.build_positions([price], [ccy], [fx], c, s)
    assert notes == ["ok"] and p.ok[0]
    sizing = SZ.size_position(price, ccy, fx, SZ.SizingParams(capital=700.0, commission_per_order=c, spread_bps=s))
    for x, key in ((0.005, "price_net_05pct"), (0.010, "price_net_10pct")):
        assert p.level(x)[0] == pytest.approx(sizing[key], rel=1e-12)
    for x in (-0.03, 0.0, 0.0025, 0.005, 0.01, 0.0175):
        assert p.net_return(p.level(x))[0] == pytest.approx(x, rel=1e-9, abs=1e-12)


def test_gbx_native_pence_equals_gbp_main_unit():
    """A GBX listing in native pence (scale 0.01) and the same price in GBP (scanner frames: already x 0.01)."""
    for c, s in PE.COST_SCENARIOS:
        pg, _ = PE.build_positions([5000.0], ["GBX"], [1.15], c, s)
        pp, _ = PE.build_positions([50.0], ["GBP"], [1.15], c, s)
        assert pg.scale[0] == 0.01 and pp.scale[0] == 1.0
        assert pg.shares[0] == pp.shares[0] and pg.cost[0] == pytest.approx(pp.cost[0])
        for x in (0.005, 0.01):
            assert pg.net_return(pg.level(x))[0] == pytest.approx(x, rel=1e-9)
            assert pg.level(x)[0] == pytest.approx(100.0 * pp.level(x)[0], rel=1e-12)
        assert pg.net_return(5100.0)[0] == pytest.approx(pp.net_return(51.0)[0], rel=1e-12)


def test_n_zero_and_missing_fx_are_excluded_with_a_reason():
    p, notes = PE.build_positions([800.0, 100.0, 100.0, -1.0, 100.0], ["EUR", "USD", None, "EUR", "EUR"],
                                  [1.0, None, 1.0, 1.0, 1.0], 1.0, 10.0)
    assert list(p.ok) == [False, False, False, False, True]
    assert notes == ["price_gt_capital", "fx_unavailable", "currency_unknown", "invalid_price", "ok"]


def test_costs_enter_through_sizing():
    p, _ = PE.build_positions([100.0], ["EUR"], [1.0], 3.0, 10.0)
    assert p.cost[0] == pytest.approx(2 * 3.0 + 700.0 * 10.0 / 1e4)
    assert p.net_return(100.0)[0] == pytest.approx(-p.cost[0] / 700.0)
    assert p.pnl_eur(100.0)[0] == pytest.approx(-p.cost[0])


# ── policies: levels, gaps, precedence ────────────────────────────────────
def test_p0_target_exit_at_level_even_on_gap_up():
    r = run(PE.Policy("P0"), {3: (112.0, 113.0, 111.0, 112.0)})          # gap above the target 109.45
    assert (r.exit_day[0], r.reason[0]) == (3, PE.R_TP)
    assert r.exit_px[0] == pytest.approx(109.45)                          # R4: the level, not the open


def test_close_far_below_the_stop_exits_at_the_close_not_at_the_level():
    r = run(PE.Policy("P0"), {2: (90.0, 91.0, 79.0, 80.0)})              # stop level 97, close 80 (R2)
    assert (r.exit_day[0], r.reason[0], r.exit_px[0]) == (2, PE.R_STOP, 80.0)


def test_low_below_the_stop_without_close_below_does_not_stop_a_close_stop():
    r = run(PE.Policy("P0"), {2: (100.0, 101.0, 90.0, 99.0)})            # intraday dip only
    assert r.reason[0] == PE.R_TIMEOUT


def test_same_bar_target_wins_over_a_close_stop():
    r = run(PE.Policy("P0"), {2: (100.0, 110.0, 90.0, 95.0)})            # high >= target and close <= stop
    assert (r.reason[0], r.exit_day[0]) == (PE.R_TP, 2)
    assert r.exit_px[0] == pytest.approx(109.45)
    r = run(PE.Policy("P_scalp", x=0.005), {2: (100.0, 101.0, 90.0, 95.0)})
    assert (r.reason[0], r.exit_px[0]) == (PE.R_TP, pytest.approx(100.5))


def test_p_scalp_levels_are_net_of_costs():
    p3 = pos_eur(3.0, 10.0)
    o, hi, lo, cl = bars({2: (100.0, 101.0, 99.0, 100.5)})
    # L(0.5 %) with c = 3 EUR is above 100.5 (break-even b = (6 + 0.7) / 700): not touched at 101? 100(1+0.005+b)
    lvl = p3.level(0.005)[0]
    assert lvl > 100.5
    r = PE.simulate(PE.Policy("P_scalp", x=0.005), o, hi, lo, cl, p3, np.array([110.0]))
    assert (r.reason[0] == PE.R_TP) == (101.0 >= lvl)


def intraday_p2(**kw):
    return PE.Policy("P2", h=20, a=0.01, step=0.005, variant="A", stop_trigger=PE.STOP_INTRADAY, **kw)


ACTIVATE = {1: (100.0, 102.0, 100.0, 102.0)}   # r_close = 2 %: variant A floor = (4 - 1) * 0.5 % = 1.5 %


def test_intraday_open_below_the_stop_exits_at_the_open():
    r = run(intraday_p2(), {**ACTIVATE, 2: (98.0, 99.0, 97.0, 98.5)})    # stop L(1.5 %) = 101.5, open 98
    assert (r.reason[0], r.exit_day[0], r.exit_px[0]) == (PE.R_FLOOR, 2, 98.0)


def test_intraday_low_through_the_stop_exits_at_the_level_not_below():
    r = run(intraday_p2(), {**ACTIVATE, 2: (103.0, 104.0, 99.0, 103.0)})
    assert (r.reason[0], r.exit_px[0]) == (PE.R_FLOOR, pytest.approx(101.5))


def test_close_stop_variant_exits_at_the_close_below_the_level():
    pol = PE.Policy("P2", h=20, a=0.01, step=0.005, variant="A", stop_trigger=PE.STOP_CLOSE)
    r = run(pol, {**ACTIVATE, 2: (103.0, 104.0, 99.0, 100.2)})            # close 100.2 <= 101.5
    assert (r.reason[0], r.exit_px[0]) == (PE.R_FLOOR, 100.2)
    r = run(pol, {**ACTIVATE, 2: (103.0, 104.0, 99.0, 102.0)}, pad=(102.0, 102.5, 101.8, 102.0))
    assert r.reason[0] == PE.R_TIMEOUT                                    # low through but close above: no exit


def test_intraday_same_bar_stop_wins_over_the_target():
    pol = PE.Policy("P1", h=20, a=0.01, f=0.005, stop_trigger=PE.STOP_INTRADAY)
    day2 = (102.0, 111.0, 100.0, 105.0)                                   # high >= 109.45 and low <= 100.5
    r = run(pol, {1: (100.0, 101.5, 100.0, 101.5), 2: day2})
    assert (r.reason[0], r.exit_px[0]) == (PE.R_FLOOR, pytest.approx(100.5))
    r = run(PE.Policy("P1", h=20, a=0.01, f=0.005), {1: (100.0, 101.5, 100.0, 101.5), 2: day2})
    assert (r.reason[0], r.exit_px[0]) == (PE.R_TP, pytest.approx(109.45))   # close-stop: the target wins


def test_p1_floor_binds_from_the_day_after_the_activation_close():
    pol = PE.Policy("P1", h=20, a=0.01, f=0.0)
    # day 1 closes at +1 % (activation) and dips to 99 intraday: no stop on day 1; day 2 closes at 99.9 <= 100
    r = run(pol, {1: (100.0, 101.2, 99.0, 101.0), 2: (100.5, 101.0, 99.5, 99.9)})
    assert (r.reason[0], r.exit_day[0], r.exit_px[0]) == (PE.R_FLOOR, 2, 99.9)
    assert r.active_day[0] == 1
    r = run(pol, {1: (100.0, 101.2, 99.0, 101.0), 2: (100.5, 101.0, 99.5, 100.1)}, pad=(100.3, 100.5, 100.2, 100.3))
    assert r.reason[0] == PE.R_TIMEOUT


def test_initial_stop_is_3pct_on_the_close_for_every_policy():
    for pol in (PE.Policy("P0"), PE.Policy("P_scalp", x=0.01), PE.Policy("P1", a=0.01, f=0.0),
                PE.Policy("P2", h=20, a=0.01, step=0.01, variant="B"), PE.Policy("P3", h=15, a=0.01, trail=0.01)):
        r = run(pol, {4: (99.0, 99.0, 95.0, 96.9)})
        assert (r.reason[0], r.exit_day[0], r.exit_px[0]) == (PE.R_STOP, 4, 96.9), pol.label
        r = run(pol, {4: (99.0, 99.0, 95.0, 97.1)})
        assert r.reason[0] in (PE.R_TIMEOUT, PE.R_TP), pol.label


def test_timeout_at_the_close_of_day_h_and_stale_close():
    r = run(PE.Policy("P0", h=10), {10: (100.0, 101.0, 99.0, 100.7)})
    assert (r.reason[0], r.exit_day[0], r.exit_px[0], r.stale[0]) == (PE.R_TIMEOUT, 10, 100.7, False)
    o, hi, lo, cl = bars({9: (100.0, 101.0, 99.0, 100.4), 10: (np.nan,) * 4})
    r = PE.simulate(PE.Policy("P0", h=10), o, hi, lo, cl, pos_eur(), np.array([110.0]))
    assert (r.reason[0], r.exit_px[0], r.stale[0]) == (PE.R_TIMEOUT, 100.4, True)
    o, hi, lo, cl = (np.full((1, H), np.nan) for _ in range(4))
    r = PE.simulate(PE.Policy("P0", h=10), o, hi, lo, cl, pos_eur(), np.array([110.0]))
    assert r.reason[0] == PE.R_INVALID and r.exit_day[0] == 0


# ── P2 ratchet, P3 trailing ───────────────────────────────────────────────
def test_ratchet_variants_and_floor_values():
    r = np.array([0.005, 0.0099, 0.01, 0.0149, 0.02, 0.0301])
    nan = np.full(len(r), np.nan)
    assert PE.ratchet_floor(r, nan, 0.005, "A").tolist() == pytest.approx([0.0, 0.0, 0.005, 0.005, 0.015, 0.025])
    assert PE.ratchet_floor(r, nan, 0.005, "B").tolist() == pytest.approx(
        [0.0025, 0.0025, 0.0075, 0.0075, 0.0175, 0.0275])
    # never decreases, never below 0
    assert PE.ratchet_floor(np.array([0.005]), np.array([0.02]), 0.005, "A")[0] == 0.02
    assert PE.ratchet_floor(np.array([-0.05]), np.array([np.nan]), 0.005, "B")[0] == 0.0


@pytest.mark.parametrize("variant", ["A", "B"])
def test_p2_floor_is_monotone_nonnegative_and_the_stop_never_below_the_initial_sl(variant):
    rng = np.random.default_rng(7)
    n = 300
    steps = rng.normal(0.0004, 0.01, size=(n, H))
    cl = 100.0 * np.exp(np.cumsum(steps, axis=1))
    o = np.concatenate([np.full((n, 1), 100.0), cl[:, :-1]], axis=1)
    hi, lo = np.maximum(o, cl) * 1.004, np.minimum(o, cl) * 0.996
    pos = pos_eur(1.0, 10.0, n=n)
    pol = PE.Policy("P2", h=H, a=0.005, step=0.005, variant=variant)
    res = PE.simulate(pol, o, hi, lo, cl, pos, np.full(n, 110.0), trace=True)
    fl = res.floor_path
    for i in range(n):
        f = fl[i][np.isfinite(fl[i])]
        if len(f):
            assert (f >= 0.0).all() and (np.diff(f) >= -1e-15).all()
    s0 = pos.entry * (1 - PE.SL_PCT)
    for d in range(H):                                   # the stop applied on day d+1 is max(SL R10, L(floor_d))
        lvl = np.maximum(s0, pos.level(np.nan_to_num(fl[:, d], nan=0.0)))
        assert (lvl >= s0).all()
    hit = np.flatnonzero(res.reason == PE.R_FLOOR)
    assert len(hit) > 0
    bb = pos.b
    for i in hit:                                        # a ratchet exit is a close at or below the previous floor level
        d = res.exit_day[i]
        assert d >= 2 and np.isfinite(fl[i, d - 2])
        assert res.exit_px[i] <= pos.entry[i] * (1 + fl[i, d - 2] + bb[i]) * (1 + 1e-12)


def test_p2_floor_path_hand_example_variant_a():
    pol = PE.Policy("P2", h=20, a=0.01, step=0.005, variant="A")
    res = run(pol, {1: (100, 101.2, 100, 101.0), 2: (101, 103.0, 101, 102.6), 3: (102.6, 102.7, 101.0, 101.2)},
              trace=True)
    f = res.floor_path[0]
    # day 1: r = 1.0 % -> k = 2 -> floor = 0.5 %; day 2: r = 2.6 % -> k = 5 -> 2.0 %; day 3: r = 1.2 % -> k = 2 -> 0.5 % < 2.0 %
    assert f[0] == pytest.approx(0.005) and f[1] == pytest.approx(0.02) and f[2] == pytest.approx(0.02)
    assert (res.reason[0], res.exit_day[0], res.exit_px[0]) == (PE.R_FLOOR, 3, 101.2)   # close 101.2 <= L(2 %) = 102


def test_p3_trailing_is_max_of_sl_and_cmax_times_one_minus_trail():
    pol = PE.Policy("P3", h=20, a=0.01, trail=0.01)
    days = {1: (100, 101.5, 100, 101.2),                    # activation (r = 1.2 %): C_max = 101.2, stop from day 2
            2: (101.2, 103.5, 101.0, 103.0),                # close above the day-2 stop 100.188; C_max -> 103.0
            3: (103.0, 105.2, 102.9, 105.0),                # stop 101.97 not hit; C_max -> 105.0
            4: (105.0, 105.1, 103.9, 103.94)}               # stop 103.95: close 103.94 <= 103.95 -> exit at the close
    res = run(pol, days, trace=True)
    assert res.cmax_path[0][:3].tolist() == pytest.approx([101.2, 103.0, 105.0])
    assert (res.reason[0], res.exit_day[0], res.exit_px[0]) == (PE.R_TRAIL, 4, 103.94)
    # the trailing level can never be below the initial SL
    res2 = run(PE.Policy("P3", h=20, a=0.005, trail=0.015), {1: (100, 100.8, 100, 100.6), 2: (100.6, 100.7, 96.0, 97.2)})
    assert (res2.reason[0], res2.exit_px[0]) == (PE.R_TRAIL, 97.2)        # 100.6 * 0.985 = 99.09 > SL 97 -> trail


# ── no look-ahead ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("pol", [PE.Policy("P1", h=H, a=0.005, f=0.0), PE.Policy("P1", h=H, a=0.01, f=0.005),
                                 PE.Policy("P2", h=H, a=0.005, step=0.005, variant="A"),
                                 PE.Policy("P2", h=H, a=0.01, step=0.005, variant="B", stop_trigger=PE.STOP_INTRADAY),
                                 PE.Policy("P3", h=H, a=0.01, trail=0.0075), PE.Policy("P0", h=H)])
def test_changing_bars_after_t_does_not_alter_decisions_up_to_t(pol):
    rng = np.random.default_rng(11)
    n = 200
    cl = 100.0 * np.exp(np.cumsum(rng.normal(0.0005, 0.009, size=(n, H)), axis=1))
    o = np.concatenate([np.full((n, 1), 100.0), cl[:, :-1]], axis=1)
    hi, lo = np.maximum(o, cl) * 1.003, np.minimum(o, cl) * 0.997
    pos = pos_eur(1.0, 10.0, n=n)
    peak = np.full(n, 108.0)
    base = PE.simulate(pol, o, hi, lo, cl, pos, peak, trace=True)
    for t in (3, 7, 12):                                   # bars of days > t are rewritten
        o2, h2, l2, c2 = (a.copy() for a in (o, hi, lo, cl))
        wild = rng.normal(0.0, 0.08, size=(n, H - t))
        c2[:, t:] = 100.0 * np.exp(wild)
        o2[:, t:], h2[:, t:], l2[:, t:] = c2[:, t:], c2[:, t:] * 1.05, c2[:, t:] * 0.95
        alt = PE.simulate(pol, o2, h2, l2, c2, pos, peak, trace=True)
        early = (base.exit_day <= t) & (base.exit_day > 0)
        assert (alt.exit_day[early] == base.exit_day[early]).all()
        assert np.allclose(alt.exit_px[early], base.exit_px[early])
        assert (alt.reason[early] == base.reason[early]).all()
        for nm in ("active_day",):
            a, b = getattr(alt, nm), getattr(base, nm)
            seen = (b <= t) & (b > 0)
            assert (a[seen] == b[seen]).all() and (((a <= t) & (a > 0)) == seen).all()
        for tr in ("floor_path", "cmax_path"):
            a, b = getattr(alt, tr)[:, :t], getattr(base, tr)[:, :t]
            assert np.array_equal(a, b, equal_nan=True)


def test_determinism_two_runs_identical():
    rng = np.random.default_rng(3)
    n = 150
    cl = 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.01, size=(n, H)), axis=1))
    o = np.concatenate([np.full((n, 1), 100.0), cl[:, :-1]], axis=1)
    hi, lo = np.maximum(o, cl) * 1.004, np.minimum(o, cl) * 0.996
    pos = pos_eur(1.0, 10.0, n=n)
    for pol in PE.policy_grid():
        a = PE.simulate(pol, o, hi, lo, cl, pos, np.full(n, 108.0))
        b = PE.simulate(pol, o, hi, lo, cl, pos, np.full(n, 108.0))
        for nm in ("exit_day", "exit_px", "reason", "stale", "active_day"):
            assert np.array_equal(getattr(a, nm), getattr(b, nm), equal_nan=True), (pol.label, nm)


def test_policy_grid_size_and_unique_labels():
    g = PE.policy_grid()
    assert len(g) == 43
    assert len({p.label for p in g}) == 43
    assert sum(p.kind == "P1" for p in g) == 4 and sum(p.kind == "P2" for p in g) == 24
    assert all(p.f <= p.a for p in g if p.kind == "P1") and all(p.step <= p.a for p in g if p.kind == "P2")
    with pytest.raises(ValueError):
        PE.Policy("P1", a=0.005, f=0.01)
    with pytest.raises(ValueError):
        PE.Policy("P2", a=0.005, step=0.01, variant="A")
    with pytest.raises(ValueError):
        PE.Policy("P3", a=0.005, trail=0.01, stop_trigger=PE.STOP_INTRADAY)


# ── Part 1: reachability ──────────────────────────────────────────────────
def test_reachability_high_vs_close_and_the_stop_before_the_touch():
    n = 3
    pos = pos_eur(n=n)
    cl = np.full((n, 10), 100.0)
    hi = np.full((n, 10), 100.4)
    # row 0: high reaches 100.5 on day 2, close never
    hi[0, 1] = 100.6
    # row 1: close stops at day 1 (96) and the high reaches 101 on day 3: the stop came first
    cl[1, 0], hi[1, 2] = 96.0, 101.0
    # row 2: high touches on the same bar as the close-stop: the target wins (R5)
    cl[2, 3], hi[2, 3] = 96.0, 101.0
    rh = PE.reachability(hi, cl, pos, 0.005, (1, 2, 3, 5, 10), "high")
    assert rh[1].tolist() == [False, False, False] and rh[2].tolist() == [True, False, False]
    assert rh[5].tolist() == [True, False, True] and rh[10].tolist() == [True, False, True]
    rc = PE.reachability(hi, cl, pos, 0.005, (10,), "close")
    assert rc[10].tolist() == [False, False, False]
    cl[0, 4] = 100.5
    assert PE.reachability(hi, cl, pos, 0.005, (3, 5), "close")[5][0] and not PE.reachability(
        hi, cl, pos, 0.005, (3, 5), "close")[3][0]


# ── statistics ────────────────────────────────────────────────────────────
def test_wilson_known_values():
    lo, hi = PE.wilson(50, 100)
    assert (lo, hi) == (pytest.approx(0.4038, abs=5e-4), pytest.approx(0.5962, abs=5e-4))
    assert PE.wilson(0, 10)[0] == 0.0 and PE.wilson(10, 10)[1] == pytest.approx(1.0)
    assert np.isnan(PE.wilson(0, 0)[0])


def test_block_bootstrap_is_seeded_and_brackets_the_mean():
    rng = np.random.default_rng(1)
    v = rng.normal(0.3, 1.0, 600)
    blocks = np.repeat(np.arange(60), 10)
    a, b = PE.block_bootstrap_mean(v, blocks, B=500, seed=5), PE.block_bootstrap_mean(v, blocks, B=500, seed=5)
    assert a == b and a["lo"] < a["mean"] < a["hi"] and a["n_blocks"] == 60


def test_expanding_quartiles_use_only_earlier_dates():
    rng = np.random.default_rng(2)
    n = 600
    d = np.sort(rng.integers(0, 200, n))
    v = rng.normal(size=n)
    q1 = PE.quartile_expanding(v, d, min_prior=50)
    v2 = v.copy()
    cut = 120
    v2[d >= cut] = rng.normal(5.0, 1.0, (d >= cut).sum())            # the future changes
    q2 = PE.quartile_expanding(v2, d, min_prior=50)
    assert np.array_equal(q1[d < cut], q2[d < cut])
    assert (q1[d == d.min()] == 0).all()                              # no prior: unclassified
    full = PE.quartile_full(v)
    assert set(np.unique(full)) == {1, 2, 3, 4} and abs((full == 1).mean() - 0.25) < 0.02


# ── selection rules: R9 and the one-slot portfolio ───────────────────────
def test_r9_one_position_per_ticker():
    tid = np.array([0, 0, 0, 1, 0])
    t0 = np.array([10, 12, 20, 11, 30])
    ex = np.array([5, 5, 2, 3, 1])           # exits at 15, 17, 22, 14, 31
    keep = PE.one_position_per_ticker(tid, t0, ex, np.ones(5, bool))
    # ticker 0: t0=10 kept (exit 15); t0=12 ignored; t0=20 kept (exit 22); t0=30 kept; ticker 1 kept
    assert keep.tolist() == [True, False, True, True, True]
    pos = (t0 + ex)[keep]
    for t in (0, 1):
        sel = np.flatnonzero(keep & (tid == t))
        for a, b in zip(sel[:-1], sel[1:]):
            assert t0[b] > t0[a] + ex[a]
    keep2 = PE.one_position_per_ticker(tid, t0, ex, np.array([False, True, True, True, True]))
    assert keep2.tolist() == [False, True, True, True, True]


def test_one_slot_no_overlap_next_entry_strictly_after_exit_and_precedence():
    date = np.array([100, 100, 100, 101, 103, 103, 104])
    dd = np.array([0.05, 0.09, 0.09, 0.2, 0.06, 0.04, 0.07])
    tk = np.array(["ZZZ", "MMM", "AAA", "BBB", "CCC", "DDD", "EEE"])
    ex = np.array([102, 102, 102, 103, 104, 106, 105])
    taken, busy = PE.one_slot_portfolio(date, dd, tk, ex, np.ones(7, bool))
    # day 100: dd 0.09 twice -> alphabetical AAA (idx 2); exit 102 -> 101 busy; 103 > 102 -> CCC dd 0.06 beats DDD;
    # exit 104 -> next entry strictly after: EEE at 104 is NOT allowed (104 > 104 false)
    assert taken.tolist() == [False, False, True, False, True, False, False]
    assert busy == 5
    sel = np.flatnonzero(taken)
    for a, b in zip(sel[:-1], sel[1:]):
        assert date[b] > ex[a]
    t2, _ = PE.one_slot_portfolio(date, dd, tk, ex, np.ones(7, bool))
    assert np.array_equal(taken, t2)                                    # deterministic
    # invalid signals are never taken
    t3, _ = PE.one_slot_portfolio(date, dd, tk, ex, np.array([1, 1, 0, 1, 1, 1, 1], bool))
    assert not t3[2] and t3[1]


def test_max_drawdown_sequential():
    pnl = np.array([10.0, -5.0, -7.0, 20.0, -30.0, 5.0])
    dd, pct = PE.max_drawdown_sequential(pnl, np.arange(6))
    assert dd == pytest.approx(30.0) and pct == pytest.approx(100 * 30 / 700)
    assert PE.max_drawdown_sequential(np.array([]), np.array([], int)) == (0.0, 0.0)


def test_trade_metrics_fields():
    r = np.array([0.012, -0.03, 0.0, 0.006, np.nan])
    pnl = r * 700
    m = PE.trade_metrics(r, pnl, np.array([3, 5, 20, 2, 4]), np.array([0, 1, 4, 0, 4]), 20)
    assert m["n"] == 4 and m["pct_r_ge_0"] == 0.75 and m["pct_r_ge_05"] == 0.5 and m["pct_r_ge_10"] == 0.25
    assert m["exit_reasons"]["TP"] == 0.5 and m["worst_r"] == -0.03
    assert m["profit_factor"] == pytest.approx((0.012 + 0.006) / 0.03)
    assert sum(m["hold_dist"].values()) == 4


# ── holdout guard ─────────────────────────────────────────────────────────
def test_series_after_the_cutoff_raise_through_the_holdout_guard():
    ok = pd.DataFrame({"close": [1.0, 2.0]}, index=pd.DatetimeIndex(["2026-07-30", "2026-07-31"]))
    PE.assert_frames_before_cutoff({"OK": ok}, "series")
    bad = pd.DataFrame({"close": [1.0, 2.0]}, index=pd.DatetimeIndex(["2026-07-31", "2026-08-03"]))
    with pytest.raises((HoldoutViolation, holdout_guard.WindowGuardError)):
        PE.assert_frames_before_cutoff({"BAD": bad}, "series")
    early = pd.DataFrame({"close": [1.0]}, index=pd.DatetimeIndex(["2006-12-29"]))
    with pytest.raises(holdout_guard.WindowGuardError):
        PE.assert_frames_before_cutoff({"EARLY": early}, "series")


# ═══════════════════════════════════════════════════════════════════════════
# study_progressive_exit: synthetic cache, signals, cutoff, determinism (no network)
# ═══════════════════════════════════════════════════════════════════════════
import hashlib
import json
from pathlib import Path

from etf_scanner import bars as B
from etf_scanner import study_progressive_exit as SP
from etf_scanner import venues as V
from research import registry

SYN_DROPS = {"AAA.DE": (300, 600, 900), "BBB.DE": (400,), "CCC": (500, 800), "DDD.L": (450,)}
SYN_PRICE = {"AAA.DE": 100.0, "BBB.DE": 900.0, "CCC": 120.0, "DDD.L": 5000.0}     # DDD.L in pence (GBX)


def synth_frame(ticker, venue_code, drops, price0, adjusted, n_tail_drop=None):
    v = V.venue_for(ticker, venue_code if venue_code in ("NYSE", "NASDAQ") else None)
    sess = V.sessions(v, "2021-01-04", "2026-07-31")
    n = len(sess)
    rng = np.random.default_rng(abs(hash(ticker)) % 1000 + 7)
    c = price0 * np.exp(0.0004 * np.arange(n) + 0.002 * rng.standard_normal(n).cumsum() * 0.2)
    drops = list(drops) + ([n - n_tail_drop] if n_tail_drop else [])
    for d in drops:
        c[d:] = c[d:] * 0.94               # one-day -6 % then the series continues from there
    o = np.r_[c[0], c[:-1]] * (1.0 + 0.0005 * rng.standard_normal(n))
    hi = np.maximum(o, c) * 1.010
    lo = np.minimum(o, c) * 0.999
    for d in drops:                         # close at the low of the day (range position ~ 0)
        lo[d] = c[d] * 0.9995
        hi[d] = c[d] * 1.011
    df = pd.DataFrame({"open": o, "high": hi, "low": lo, "close": c, "volume": 1000.0 + rng.integers(0, 50, n)},
                      index=pd.DatetimeIndex(sess, name="session"))
    df["stale"] = False
    df["open_ok"] = True
    if not adjusted:
        df.insert(5, "dividend", 0.0)
        df.insert(6, "adj_close", df["close"])
    return df


class FakeSource:
    def __init__(self, n_tail_drop=None, leak=False):
        self.n_tail_drop, self.leak = n_tail_drop, leak

    def daily(self, tickers, start, end, adjusted):
        frames, reports = {}, {}
        for t in tickers:
            if t in ("SWDA.MI", "SPY"):
                f = synth_frame(t, "NYSE" if t == "SPY" else None, (), 100.0, adjusted)
            else:
                f = synth_frame(t, None, SYN_DROPS[t], SYN_PRICE[t], adjusted,
                                self.n_tail_drop if t == "AAA.DE" else None)
            if self.leak and t == "AAA.DE":
                f.loc[pd.Timestamp("2026-08-03")] = f.iloc[-1]
            frames[t], reports[t] = f, {"non_session_dropped": 0}
        return B.DailyResult(frames, reports, [], [])


def fake_fx(symbols, **kw):
    idx = pd.bdate_range("2021-01-01", "2026-07-31")
    cols = {}
    for s_, v in (("EURUSD=X", 1.10), ("EURGBP=X", 0.85)):
        cols[(s_, "Close")] = pd.Series(v, index=idx)
    out = pd.DataFrame(cols)
    out.columns = pd.MultiIndex.from_tuples(out.columns)
    return out


@pytest.fixture()
def tmp_universe(monkeypatch, tmp_path):
    uni = pd.DataFrame([
        {"ticker": "AAA.DE", "isin": "I1", "venue": "XETRA", "currency": "EUR", "region": "EU", "sector": "tech",
         "asset_class": "equity"},
        {"ticker": "BBB.DE", "isin": "I2", "venue": "XETRA", "currency": "EUR", "region": "EU", "sector": "tech",
         "asset_class": "equity"},
        {"ticker": "CCC", "isin": "I3", "venue": "NYSE", "currency": "USD", "region": "US", "sector": "health",
         "asset_class": "equity"},
        {"ticker": "DDD.L", "isin": "I4", "venue": "LSE", "currency": "GBX", "region": "EU", "sector": "health",
         "asset_class": "equity"},
        {"ticker": "SWDA.MI", "isin": "I5", "venue": "MIL", "currency": "EUR", "region": "EU", "sector": "broad",
         "asset_class": "equity"},
        {"ticker": "SPY", "isin": "I6", "venue": "NYSE", "currency": "USD", "region": "US", "sector": "broad",
         "asset_class": "equity"}])
    f = tmp_path / "universe.csv"
    uni.to_csv(f, index=False)
    monkeypatch.setattr(SP, "UNIVERSE_FILE", f)
    return uni


def build_cache(tmp_path, **kw):
    cache = tmp_path / "cache"
    SP.fetch(cache, source=FakeSource(**kw), fx_download=fake_fx, log=lambda *_: None)
    return cache


def test_fetch_cuts_at_the_cutoff_and_load_verifies_the_manifest(tmp_universe, tmp_path):
    cache = build_cache(tmp_path)
    raw, adj, fx, uni, man = SP.load_cache(cache)
    assert max(f.index.max() for f in raw.values()) < pd.Timestamp("2026-08-01")
    assert fx.index.max() < pd.Timestamp("2026-08-01")
    assert man["requested"] == 6 and man["have"] == 6
    (cache / "fx_history.csv").write_text((cache / "fx_history.csv").read_text() + "\n")      # tamper
    with pytest.raises(SystemExit):
        SP.load_cache(cache)


def test_fetch_refuses_a_row_after_the_cutoff_through_the_holdout_guard(tmp_universe, tmp_path):
    with pytest.raises(HoldoutViolation):
        SP.fetch(tmp_path / "c2", source=FakeSource(leak=True), fx_download=fake_fx, log=lambda *_: None)


def test_fx_asof_is_causal_identity_for_eur_and_stale_is_nan():
    fx = pd.DataFrame({"USD": [1.10, 1.20], "GBP": [0.90, 0.80]}, index=pd.to_datetime(["2020-01-02", "2020-01-10"]))
    days = np.array(["2020-01-01", "2020-01-02", "2020-01-09", "2020-01-10", "2020-02-20"], dtype="datetime64[D]")
    usd = SP.fx_asof(fx, ["USD"] * 5, days)
    assert np.isnan(usd[0]) and usd[1] == pytest.approx(1 / 1.10) and usd[2] == pytest.approx(1 / 1.10)
    assert usd[3] == pytest.approx(1 / 1.20) and np.isnan(usd[4])                  # 41 days old
    assert (SP.fx_asof(fx, ["EUR"] * 5, days) == 1.0).all()
    cst = SP.fx_asof(None, ["USD", "GBP", "EUR"], days[:3], {"USD": 0.9, "GBP": 1.1})
    assert list(cst) == [0.9, 1.1, 1.0]


def test_declustered_mask_is_causal_per_ticker():
    df = pd.DataFrame({"ticker": ["A", "A", "A", "B"], "t0_pos": [100, 105, 130, 101]})
    assert list(SP.declustered_mask(df)) == [True, False, True, True]


def test_signals_respect_the_cutoff_and_exclusion_counts(tmp_universe, tmp_path):
    cache = build_cache(tmp_path, n_tail_drop=6)       # a signal 5 sessions before the end: t0 + 20 > cutoff
    raw, adj, fx, uni, man = SP.load_cache(cache)
    raw, adj, _ = SP.SH.guard_panels(raw, adj, uni)
    sig = SP.build_signals(raw, adj, uni)
    assert len(sig) > 0
    assert sig.fwd_dates.max() < np.datetime64("2026-08-01")                    # every forward bar before the cutoff
    assert sig.excluded["cutoff"] >= 1
    assert sig.mats["close"].shape == (len(sig), 20)
    assert set(sig.df["ticker"]) <= {"AAA.DE", "BBB.DE", "CCC", "DDD.L"}
    pos, notes = SP.positions_for(sig, SP.fx_asof(fx, list(sig.df["ccy_iso"]), sig.df["date"].values), 1.0, 10.0)
    bbb = (sig.df["ticker"] == "BBB.DE").to_numpy()
    assert not pos.ok[bbb].any() and all(n == "price_gt_capital" for n, b in zip(notes, bbb) if b)   # N = 0 excluded
    ddd = (sig.df["ticker"] == "DDD.L").to_numpy()
    assert (sig.df["ccy_iso"][ddd] == "GBP").all()                                # GBX frames already in GBP


def test_study_run_is_deterministic_and_internally_consistent(tmp_universe, tmp_path):
    cache = build_cache(tmp_path)
    reg = tmp_path / "registry.jsonl"
    SP.write_plan(reg)
    outs = []
    for i in range(2):
        out = tmp_path / f"out{i}"
        res = SP.run(cache=cache, out=out, report=tmp_path / f"rep{i}.md", registry_path=reg, log=lambda *_: None)
        outs.append({f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(out.glob("*"))
                     if f.name != "summary.json"})
    assert outs[0] == outs[1]
    assert (tmp_path / "rep0.md").read_text() == (tmp_path / "rep1.md").read_text()
    m2, p1, pr = res["m2"], res["p1"], res["pr"]
    ntrad = res["info"]["n_tradable"]
    assert ntrad > 0
    ov = p1[(p1["segment_dim"] == "overall") & (p1["filter"] == "tutti")]
    assert (ov["n"] == ntrad).all() and ov["p"].between(0, 1).all()
    assert (ov["ci_lo"] <= ov["p"] + 1e-12).all() and (ov["p"] <= ov["ci_hi"] + 1e-12).all()
    full = m2[m2["scope"] == "full"]
    l1, l2 = full[full["level"] == "L1"], full[full["level"] == "L2"]
    key = ["policy", "filter", "c_eur"]
    j = l1.merge(l2, on=key, suffixes=("_1", "_2"))
    assert (j["n_2"] <= j["n_1"]).all() and (j["n_1"] <= ntrad).all()            # R9 and one-slot only remove trades
    assert l2["trades_per_month"].notna().all() or (l2["n"] == 0).any()
    assert len(registry.read_trials(reg)) == 3                                    # plan + 2 runs


# ═══════════════════════════════════════════════════════════════════════════
# currency_refresh / runner refresh-currencies (offline, mocked metadata)
# ═══════════════════════════════════════════════════════════════════════════
from etf_scanner import currency_refresh as CR
from etf_scanner import fx as FXM
from etf_scanner import runner as RUN


def cat_ccy():
    return pd.DataFrame([
        {"ticker": "AAA.DE", "venue": "XETRA", "currency": "EUR"}, {"ticker": "USD1.DE", "venue": "XETRA", "currency": "USD"},
        {"ticker": "BLK.DE", "venue": "XETRA", "currency": ""},
        {"ticker": "L1.L", "venue": "LSE", "currency": "GBX"}, {"ticker": "L2.L", "venue": "LSE", "currency": "GBP"},
        {"ticker": "L3.L", "venue": "LSE", "currency": "USD"}, {"ticker": "M1.MI", "venue": "MIL", "currency": "EUR"},
        {"ticker": "SPY", "venue": "NYSE", "currency": "USD"}])


def test_refresh_seeds_only_xetra_lse_from_explicit_metadata_and_resolver_uses_the_cache(tmp_path):
    cache = tmp_path / "cc.json"
    rep = CR.refresh(cat_ccy(), cache)
    assert rep["before"]["XETRA"]["currency_unknown"] == 3 and rep["before"]["LSE"]["currency_unknown"] == 3
    assert rep["written"] == 5                                    # the blank catalogue row is NOT guessed
    assert rep["blank_in_catalogue"] == ["BLK.DE"]
    assert rep["after"]["XETRA"]["resolved"] == 2 and rep["after"]["XETRA"]["currency_unknown"] == 1
    assert rep["after"]["LSE"]["by"] == {"cache": 3}
    data = json.loads(cache.read_text())
    assert set(data) == {"AAA.DE", "USD1.DE", "L1.L", "L2.L", "L3.L"}          # MIL / NYSE are not touched
    assert data["L1.L"]["currency"] == "GBX" and data["L1.L"]["source"] == CR.SOURCE_CATALOGUE
    res = FXM.CurrencyResolver(fetch_currency=lambda t: pytest.fail("no lookup expected"), cache_path=cache)
    assert res.resolve("USD1.DE", "XETRA", None) == ("USD", "cache")
    assert res.resolve("BLK.DE", "XETRA", None, [0]) == (None, None)


def test_refresh_is_idempotent_keeps_conflicts_and_honours_overwrite_and_dry_run(tmp_path):
    cache = tmp_path / "cc.json"
    cache.write_text(json.dumps({"AAA.DE": {"currency": "USD", "ts": "x"}}))
    rep = CR.refresh(cat_ccy(), cache, dry_run=True)
    assert rep["dry_run"] and json.loads(cache.read_text()) == {"AAA.DE": {"currency": "USD", "ts": "x"}}
    rep = CR.refresh(cat_ccy(), cache)
    assert rep["conflicts"] == [{"ticker": "AAA.DE", "cache": "USD", "explicit": "EUR"}]
    assert json.loads(cache.read_text())["AAA.DE"]["currency"] == "USD"          # kept
    CR.refresh(cat_ccy(), cache, overwrite=True)
    assert json.loads(cache.read_text())["AAA.DE"]["currency"] == "EUR"
    again = CR.refresh(cat_ccy(), cache)
    assert again["written"] == 0 and again["unchanged"] == 5


def test_yahoo_metadata_only_for_blank_rows_with_a_budget_and_never_a_price_guess(tmp_path):
    asked = []

    def fake(t):
        asked.append(t)
        return "EUR"

    cat = pd.concat([cat_ccy(), pd.DataFrame([{"ticker": "BL2.DE", "venue": "XETRA", "currency": ""}])])
    rep = CR.refresh(cat, tmp_path / "c.json", yahoo=fake, max_fetch=1)
    assert asked == ["BLK.DE"] and rep["yahoo_filled"] == 1 and rep["yahoo_attempted"] == 1
    assert json.loads((tmp_path / "c.json").read_text())["BLK.DE"]["source"] == CR.SOURCE_YAHOO
    assert "BL2.DE" in rep["blank_in_catalogue"] and rep["after"]["XETRA"]["currency_unknown"] == 1
    none_rep = CR.refresh(cat, tmp_path / "d.json", yahoo=lambda t: None)
    assert none_rep["yahoo_no_answer"] == 2 and "BLK.DE" not in json.loads((tmp_path / "d.json").read_text())


def test_runner_refresh_currencies_is_offline_and_outside_stage1(tmp_path, monkeypatch, capsys):
    cat = tmp_path / "u.csv"
    cat_ccy().assign(isin=["I%d" % i for i in range(8)], region="EU", sector="x", asset_class="equity").to_csv(
        cat, index=False)
    monkeypatch.setattr(RUN.U, "load_catalogue", lambda p: pd.read_csv(p, dtype=str, keep_default_na=False))
    for name in ("make_source", "make_live_source", "load_listings", "_two_stage"):       # nothing of Stage 1 / Yahoo
        monkeypatch.setattr(RUN, name, lambda *a, **k: pytest.fail("Stage 1 / price source must not be touched"))
    monkeypatch.setattr(RUN.ST, "connect", lambda *a, **k: pytest.fail("no database needed"))
    monkeypatch.setattr(FXM, "yahoo_currency", lambda *a, **k: pytest.fail("no network without --yahoo"))
    cache = tmp_path / "cc.json"
    assert RUN.main(["--catalogue", str(cat), "refresh-currencies", "--cache", str(cache), "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["written"] == 5 and rep["after"]["LSE"]["currency_unknown"] == 0
    assert rep["before"]["LSE"]["by"] == {"currency_unknown": 3}


def test_real_catalogue_every_xetra_lse_listing_has_explicit_currency_and_resolves_from_the_cache(tmp_path):
    from etf_scanner import universe as U
    cat = U.load_catalogue(U.UNIVERSE_1000) if U.UNIVERSE_1000.exists() else None
    if cat is None:
        pytest.skip("universe_1000.csv not built")
    rep = CR.refresh(cat, tmp_path / "cc.json")
    for v in ("XETRA", "LSE"):
        assert rep["before"][v]["currency_unknown"] == rep["before"][v]["listings"] > 0
        assert rep["after"][v]["currency_unknown"] == 0 and rep["after"][v]["by"] == {"cache": rep["after"][v]["listings"]}
    assert not rep["blank_in_catalogue"] and not rep["conflicts"]
