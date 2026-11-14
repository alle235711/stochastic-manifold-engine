"""crypto.forcedflow execution (G1/G2), statistics and portfolio accounting: hand-built cases. No network."""

import numpy as np
import pandas as pd
import pytest

from crypto.forcedflow.execution import (eligible_mask, funding_fraction, price_at, replay_event, transfer_return,
                                         worst_in)
from crypto.forcedflow.portfolio import Leg, MinuteBook, simulate, choose_legs
from crypto.forcedflow.stats import bar_values, cluster_bootstrap, newey_west_se, without_best_days

T0 = int(pd.Timestamp("2025-03-03 12:00", tz="UTC").timestamp() * 1000)
S = 1000


# ── G1 ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_price_at_uses_candle_opening_one_minute_before_and_never_the_future():
    opens = np.array([T0 - 120_000, T0 - 60_000, T0])
    closes = np.array([10.0, 11.0, 99.0])
    assert price_at(opens, closes, T0) == 11.0  # candle [T-1m, T)
    assert price_at(opens[:1], closes[:1], T0) == 10.0  # stale by one minute: allowed
    assert np.isnan(price_at(opens[:1], closes[:1], T0 + 10 * 60_000))  # older than 5 minutes
    assert transfer_return(opens, closes, T0, 0, 0) == 0.0
    assert np.isnan(transfer_return(opens, closes, T0 - 240_000, 0, 0))  # nothing at or before T-1m


# ── G2 ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_worst_print_window_inclusive_ends_and_latency():
    ts = np.array([T0 + 1_999, T0 + 2_000, T0 + 30_000, T0 + 62_000, T0 + 62_001], dtype=float)
    px = np.array([500.0, 101.0, 103.0, 102.0, 900.0])
    p, n = worst_in(ts, px, T0 + 2_000, T0 + 62_000, "buy")
    assert (p, n) == (103.0, 3)
    p, n = worst_in(ts, px, T0 + 2_000, T0 + 62_000, "sell")
    assert (p, n) == (101.0, 3)


def test_assignment_and_unwind_are_not_book_prints():
    m = eligible_mask(["Post", "Assignment", "Limit", "Unwind", "Liquidation"])
    assert m.tolist() == [True, False, True, False, True]


def test_hand_built_round_trip_to_the_cent():
    """Buy 1000 USD at the worst print 100.0, sell at the worst exit print 103.0, fee 0.05 % per side, funding
    +0.001 %/h for 4 hours on the entry notional: P&L = 10 * 3 - 0.5 - 0.515 - 0.04 = 28.945 USD."""
    d, h = 1, 48
    t_dec = T0 + 300_000
    t_x = t_dec + 48 * 300_000
    ts = np.array([t_dec + 5_000, t_dec + 30_000, t_x + 3_000, t_x + 50_000], dtype=float)
    px = np.array([99.0, 100.0, 104.0, 103.0])
    hours = np.arange((t_dec // 3_600_000) * 3_600_000 - 3_600_000, t_x + 2 * 3_600_000, 3_600_000).astype(np.int64)
    fr = np.full(len(hours), 0.00001)
    f = replay_event(ts, px, T0, d, h, latency_s=2.0, fee=0.0005, fund_ts=hours, fund_rate=fr)
    assert f.executed and f.p_buy == 100.0 and f.p_sell == 103.0 and f.exit_mode == "window"
    assert f.funding == pytest.approx(0.00001 * 4, rel=1e-9)
    pnl_usd = 1000 * f.net
    assert pnl_usd == pytest.approx(30 - 0.5 - 0.515 - 0.04, abs=0.005)


def test_no_print_no_entry_and_latency_boundary():
    t_dec = T0 + 300_000
    ts = np.array([t_dec + 1_999], dtype=float)  # before T_dec + L
    f = replay_event(ts, np.array([100.0]), T0, 1, 48, latency_s=2.0, fee=0.0005)
    assert not f.executed
    ts = np.array([t_dec + 10_000, t_dec + 48 * 300_000 + 10_000], dtype=float)
    f10 = replay_event(ts, np.array([100.0, 101.0]), T0, 1, 48, latency_s=10.0, fee=0.0005)
    assert f10.executed and f10.p_sell == 101.0


def test_exit_fallback_and_not_executable_is_pessimistic():
    t_dec = T0 + 300_000
    t_x = t_dec + 48 * 300_000
    ts = np.array([t_dec + 3_000, t_x + 600_000, t_x + 610_000], dtype=float)
    px = np.array([100.0, 105.0, 104.0])
    f = replay_event(ts, px, T0, 1, 48, latency_s=2.0, fee=0.0)
    assert f.exit_mode == "fallback" and f.p_sell == 104.0
    opens = np.arange(t_dec - 600_000, t_x + 1_800_000, 60_000, dtype=np.int64)
    lows = np.full(len(opens), 99.0)
    lows[3] = 80.0  # a candle BEFORE t_dec must not count: index 3 opens at t_dec - 7 min
    lows[20] = 95.0
    f2 = replay_event(ts[:1], px[:1], T0, 1, 48, latency_s=2.0, fee=0.0, candle_open_ms=opens, candle_low=lows)
    assert f2.exit_mode == "not_executable" and f2.p_sell == 95.0


def test_funding_pro_rata_and_missing_hours():
    H = 3_600_000
    base = (T0 // H) * H
    hs = np.array([base, base + H], dtype=np.int64)
    rs = np.array([0.001, -0.002])
    fr, miss = funding_fraction(hs, rs, base + H / 2, base + 2 * H + H / 4)
    assert fr == pytest.approx(0.001 * 0.5 - 0.002 * 1.0)
    assert miss == 1  # the hour base+2H has no rate


# ── statistics ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_bar_values_equal_weight_and_bootstrap_ratio():
    t = pd.to_datetime(["2025-01-01 10:00", "2025-01-01 10:00", "2025-01-02 11:00"], utc=True)
    ev = pd.DataFrame({"T": t, "R": [0.01, 0.03, -0.01]})
    b = bar_values(ev, "R")
    assert b.tolist() == pytest.approx([0.02, -0.01])
    bs = cluster_bootstrap(b, draws=200)
    assert bs["n_bars"] == 2 and bs["mean"] == pytest.approx(0.005)
    wb = without_best_days(b, k=1)
    assert wb["mean"] == pytest.approx(-0.01) and wb["removed_days"] == ["2025-01-01"]


def test_newey_west_reduces_to_iid_with_lag_zero():
    x = np.random.default_rng(0).normal(size=500)
    assert newey_west_se(x, lag=0) == pytest.approx(np.std(x) / np.sqrt(500), rel=1e-12)


# ── portfolio ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _book(t_start, n, price=100.0, low=None, close=None):
    opens = (t_start + 60_000 * np.arange(n)).astype(np.int64)
    lo = np.full(n, price) if low is None else low
    cl = np.full(n, price) if close is None else close
    return MinuteBook(opens, lo, cl, np.full(n, np.nan))


def _leg(cid, k, r15, t_dec, p_buy, p_sell, hold_min=240, executed=True, funding=0.0):
    return Leg(cid, k, r15, t_dec, executed, p_buy, p_sell, t_dec + 2_000, t_dec + hold_min * 60_000 + 2_000,
               funding, 0.10)


def test_portfolio_single_round_trip_to_the_cent():
    start = int(pd.Timestamp("2025-03-03", tz="UTC").timestamp() * 1000)
    t_dec = start + 12 * 3_600_000
    books = {"A": _book(t_dec - 600_000, 300)}
    legs = [_leg(0, "A", -0.05, t_dec, 100.0, 103.0)]
    res = simulate(legs, books, start, start + 2 * 86_400_000, f=1.0, fee=0.0005)
    C0 = 1000 * 0.999
    N = C0  # f=1 x NAV at decision
    expect = C0 + N * 0.03 - 0.0005 * N - 0.0005 * N * 1.03
    assert res.nav.iloc[1] == pytest.approx(expect, abs=0.005)
    assert res.nav_end_reconverted == pytest.approx(expect * 0.999, abs=0.005)
    assert res.liquidations == 0 and res.legs_executed == 1


def test_portfolio_liquidation_at_worst_minute_price_with_penalty():
    start = int(pd.Timestamp("2025-03-03", tz="UTC").timestamp() * 1000)
    t_dec = start + 12 * 3_600_000
    n = 300
    low = np.full(n, 100.0)
    low[100] = 65.0  # one-minute wick of -35 %: at f=3 the equity goes negative; at f=1 it does not
    books = {"A": _book(t_dec - 600_000, n, low=low)}
    legs = [_leg(0, "A", -0.05, t_dec, 100.0, 100.0)]
    r3 = simulate(legs, books, start, start + 86_400_000, f=3.0, fee=0.0)
    assert r3.liquidations == 1
    C0 = 999.0
    N = 3 * C0
    q = N / 100
    expect = C0 + q * (65 - 100) - 0.05 * q * 65
    assert r3.nav.iloc[-1] == pytest.approx(expect, abs=1e-6)
    legs = [_leg(0, "A", -0.05, t_dec, 100.0, 100.0)]
    r1 = simulate(legs, books, start, start + 86_400_000, f=1.0, fee=0.0)
    assert r1.liquidations == 0


def test_portfolio_exposure_cap_and_leg_choice():
    start = int(pd.Timestamp("2025-03-03", tz="UTC").timestamp() * 1000)
    t1 = start + 3_600_000
    books = {k: _book(t1 - 600_000, 600) for k in "ABCD"}
    legs = [_leg(0, "A", -0.05, t1, 100, 100), _leg(0, "B", -0.09, t1, 100, 100), _leg(0, "C", -0.06, t1, 100, 100),
            _leg(0, "D", -0.04, t1, 100, 100)]
    assert [L.ksym for L in choose_legs(legs, 3)] == ["B", "C", "A"]
    legs2 = [_leg(1, "D", -0.05, t1 + 300_000, 100, 100)]
    res = simulate(legs + legs2, books, start, start + 86_400_000, f=3.0, fee=0.0)
    assert res.max_gross_x_nav <= 5.0 + 1e-9
    assert legs2[0].notional == pytest.approx(2 * 999.0)  # 5x cap: 3 open, 2 left


def test_unexecutable_leg_stays_in_cash():
    start = int(pd.Timestamp("2025-03-03", tz="UTC").timestamp() * 1000)
    t1 = start + 3_600_000
    books = {k: _book(t1 - 600_000, 600) for k in "AB"}
    legs = [_leg(0, "A", -0.05, t1, 100, 110), _leg(0, "B", -0.06, t1, np.nan, np.nan, executed=False)]
    res = simulate(legs, books, start, start + 86_400_000, f=2.0, fee=0.0)
    assert legs[0].notional == pytest.approx(999.0)  # half of 2 x NAV; B's half stays in cash
    assert res.nav.iloc[-1] == pytest.approx(999.0 + 99.9)


def test_amendment1_size_rule_entry_needs_taker_buys_and_exit_taker_sells():
    """A single bid-hit print (taker SELL) at 99 is not an executable buy; a 500 USD taker buy makes the entry
    executable and the price stays the HIGHEST eligible print of the window."""
    t_dec = T0 + 300_000
    t_x = t_dec + 48 * 300_000
    ts = np.array([t_dec + 5_000], dtype=float)
    f = replay_event(ts, np.array([99.0]), T0, 1, 48, latency_s=2.0, fee=0.0, pr_side=np.array([-1]),
                     pr_usd=np.array([5_000.0]), min_usd=333.0)
    assert not f.executed
    ts = np.array([t_dec + 5_000, t_dec + 9_000, t_x + 5_000, t_x + 2_000_000, t_x + 2_010_000], dtype=float)
    px = np.array([99.0, 100.5, 104.0, 90.0, 89.0])
    side = np.array([-1, 1, 1, -1, -1])
    usd = np.array([5_000.0, 500.0, 5_000.0, 200.0, 200.0])
    f = replay_event(ts, px, T0, 1, 48, latency_s=2.0, fee=0.0, pr_side=side, pr_usd=usd, min_usd=333.0)
    assert f.executed and f.p_buy == 100.5
    # the exit window has only a taker BUY: no seller-initiated volume -> fallback; the later sells (400 USD within
    # 60 s, but 2000 s > 30 min after T_x) are out of reach -> not executable, valued at the lowest print <= T_x+30m
    assert f.exit_mode == "not_executable" and f.p_sell == 99.0
