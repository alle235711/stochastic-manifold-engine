# flake8: noqa: E501  (long prose lines in docstrings / generated markdown)
"""
F1 portfolio simulation: hand-computed accounting (single positions), weights / K, participation cap, trims, funding
boundary rule, delisting, delta-neutral equity and borrow, no holdout mark, NAV conservation. Synthetic only.
"""

import numpy as np
import pandas as pd
import pytest

from crypto.f1 import portfolio as pf
from crypto.f1.carry import HOUR_MS, FundingSeries

H = HOUR_MS
DAY = 24 * H
T0 = 1_704_067_200_000  # 2024-01-01 00:00 UTC
END = T0 + 6 * DAY  # development window end (exclusive)


def ms_(open_by_hour, last_close=None, t0=T0):
    a = np.asarray(open_by_hour, float)
    return pf.MarketSeries(t0, a, float(a[-1]) if last_close is None else last_close)


def linear(n=6 * 24, p0=100.0, step=1.0):
    return p0 + step * np.arange(n)


def ev_row(sym="X", hour=10, qv24=1e9, sp_perp=0.0, sp_spot=0.0, pct=1.0):
    return {
        "symbol": sym,
        "pct": pct,
        "tail": "lo",
        "entry_ms": T0 + hour * H,
        "qv24": qv24,
        "spread_perp": sp_perp,
        "spread_spot": sp_spot,
    }


def run(events, perp, *, spot=None, funding=None, mode="gross", variant="perp", **kw):
    ev = pd.DataFrame(events)
    fund = funding or {s: FundingSeries.build([], [], []) for s in perp}
    p = pf.PortfolioParams(
        pct=1.0,
        horizon_h=kw.pop("H", 8),
        variant=variant,
        mode=mode,
        fee_perp=kw.pop("fee_perp", 0.0005 if mode == "net" else None),
        fee_spot=kw.pop("fee_spot", None),
        K=kw.pop("K", 1),
        end_ms=END,
        **kw,
    )
    return pf.run(ev, p, perp, spot or {}, fund, END)


def test_single_position_gross_price_plus_funding_to_the_cent():
    perp = {"X": ms_(linear())}
    fund = {
        "X": FundingSeries.build(
            [T0 + 10 * H, T0 + 16 * H, T0 + 18 * H, T0 + 24 * H], [-0.01, -0.001, -0.002, 0.5], [8] * 4
        )
    }
    r = run([ev_row(hour=10)], perp, funding=fund)  # entry hour 10 (P=110), exit hour 18 (P=118)
    # settlements: hour 10 = the entry instant: NOT received; 16 and 18 (the exit instant) received; 24 is after the exit
    expected = 1000 * (118 / 110) + 1000 * ((116 / 110) * 0.001 + (118 / 110) * 0.002)
    assert r.nav.iloc[-1] == pytest.approx(1000 - 1000 + expected)
    assert r.funding_net == pytest.approx(1000 * ((116 / 110) * 0.001 + (118 / 110) * 0.002))
    assert r.n_trades == 2 and r.costs_paid == 0.0  # one entry, one exit


def test_the_nav_series_is_read_at_utc_midnights_and_is_flat_without_a_position():
    perp = {"X": ms_(linear())}
    r = run([ev_row(hour=30)], perp)  # first event on day 2, 06:00
    assert list(r.nav.index)[0] == "2024-01-02"  # the series starts the day of the first executable event
    assert r.nav.iloc[0] == 1000.0 and r.nav.index[-1] == "2024-01-06"  # last midnight before END (2024-01-07 00:00)
    flat = run([ev_row(hour=10)], {"X": ms_(np.full(6 * 24, 100.0))})
    assert np.allclose(flat.nav.to_numpy(), 1000.0)  # no price move, no funding, gross: NAV conserved to the cent


def test_net_costs_fee_and_half_spread_on_every_crossing():
    perp = {"X": ms_(linear())}
    r = run([ev_row(hour=10, sp_perp=0.002)], perp, mode="net", spread_mult=1.0)
    c = 0.0005 + 0.002 / 2
    n0 = 1000 / (1 + c)
    exit_notional = n0 * 118 / 110
    exp = (1000 - n0 - c * n0) + n0 * 118 / 110 - c * exit_notional
    assert r.nav.iloc[-1] == pytest.approx(exp) and r.costs_paid == pytest.approx(c * n0 + c * exit_notional)
    r2 = run([ev_row(hour=10, sp_perp=0.002)], perp, mode="net", spread_mult=2.0)
    assert r2.nav.iloc[-1] < r.nav.iloc[-1]
    r0 = run([ev_row(hour=10, sp_perp=0.002)], perp, mode="net", spread_mult=0.0)  # fee only
    assert r0.costs_paid == pytest.approx(0.0005 * (1000 / 1.0005) * (1 + 118 / 110))


def test_net_mode_needs_the_fee_and_dn_net_needs_the_spot_fee():
    perp = {"X": ms_(linear())}
    with pytest.raises(ValueError):
        pf.PortfolioParams(mode="net", fee_perp=None).validate()
    with pytest.raises(ValueError):
        pf.PortfolioParams(mode="net", variant="dn", fee_perp=0.0005, fee_spot=None).validate()
    with pytest.raises(ValueError):
        pf.PortfolioParams(tail="hi").validate()
    pf.PortfolioParams(mode="gross", variant="dn").validate()  # gross never needs a fee
    assert perp


def test_weights_are_nav_over_max_positions_and_K():
    perp = {s: ms_(np.full(6 * 24, 100.0)) for s in "ABC"}
    ev3 = [ev_row(s, hour=10) for s in "ABC"]
    r = run(ev3, perp, K=2, H=8)  # 3 positions > K=2: each NAV/3
    # exposure at the midnight right after the entries is not observable (they exit at 18): check through counters/turnover
    assert r.turnover == pytest.approx(2 * 3 * (1000 / 3) / 1000)  # entry + exit of 3 x 333.33
    r2 = run(ev3[:2], perp, K=4, H=8)  # 2 positions < K=4: each NAV/4, the rest in cash
    assert r2.turnover == pytest.approx(2 * 2 * 250 / 1000)


def test_participation_cap_binds_when_volume_is_thin():
    perp = {"X": ms_(np.full(6 * 24, 100.0))}
    thin = run([ev_row(hour=10, qv24=24 * 5000.0)], perp, participation=0.01)  # 1% of 5,000 USDT/h = 50 USDT
    assert thin.turnover == pytest.approx(2 * 50 / 1000)
    ok = run([ev_row(hour=10, qv24=1e12)], perp, participation=0.01)
    assert ok.turnover == pytest.approx(2.0)  # K=1: the whole capital in, then out


def test_a_new_entry_trims_the_existing_positions_without_changing_nav_in_gross_mode():
    p_x = np.concatenate([np.full(11, 100.0), np.linspace(100, 120, 6 * 24 - 11)])  # X rallies after hour 10
    perp = {"X": ms_(p_x), "Y": ms_(np.full(6 * 24, 50.0))}
    r = run([ev_row("X", hour=10), ev_row("Y", hour=30)], perp, K=1, H=48)
    e = 1000 * p_x[30] / 100  # X alone, fully invested, marked at hour 30 = NAV
    # hour 30: the second entry halves X to NAV/2 (realised half -> cash -> Y); nothing is lost (gross, no costs)
    assert r.n_trades == 5  # X in, X trim, Y in, X out (58), Y out (78)
    assert r.nav["2024-01-03"] == pytest.approx(e / 2 * p_x[48] / p_x[30] + e / 2)  # midnight hour 48
    assert r.nav.iloc[-1] == pytest.approx(e / 2 * p_x[58] / p_x[30] + e / 2)
    assert r.turnover == pytest.approx(
        (1000 + e / 2 * p_x[30] / p_x[30] + e / 2 + e / 2 * p_x[58] / p_x[30] + e / 2) / 1000
    )


def test_same_symbol_is_skipped_while_it_is_held_and_taken_again_after_the_exit():
    perp = {"X": ms_(linear())}
    r = run([ev_row(hour=10), ev_row(hour=14), ev_row(hour=40)], perp, H=24)
    assert r.counters["skip_symbol_open"] == 1 and r.n_trades == 4  # (in, out) x 2


def test_delisting_closes_the_position_at_the_last_close_of_the_series():
    perp = {"X": ms_(linear(n=14), last_close=90.0)}  # the series ends at hour 14, last Close 90
    r = run([ev_row(hour=10)], perp, H=8)
    assert r.counters["closed_at_delisting"] == 1
    assert r.nav.iloc[-1] == pytest.approx(1000 * 90.0 / 110.0)  # entry Open 110, closed at 90


def test_events_whose_exit_falls_beyond_the_development_window_are_not_entered():
    perp = {"X": ms_(linear())}
    r = run([ev_row(hour=6 * 24 - 4), ev_row(sym="X", hour=20)], perp, H=8)
    assert r.counters["skip_exit_beyond_window"] == 1 and r.n_trades == 2


def test_no_price_after_the_window_end_is_ever_used():
    base = linear()
    ext = np.concatenate([base, np.full(24, 1e9)])  # absurd "holdout" prices after END
    ev = [ev_row("X", hour=10), ev_row("Y", hour=6 * 24 - 12)]
    a = run(ev, {"X": ms_(base), "Y": ms_(base)}, K=2, H=8)
    b = run(ev, {"X": ms_(ext), "Y": ms_(ext)}, K=2, H=8)
    assert np.allclose(a.nav.to_numpy(), b.nav.to_numpy()) and a.counters == b.counters


def test_positive_funding_is_paid_by_the_long():
    perp = {"X": ms_(np.full(6 * 24, 100.0))}
    fund = {"X": FundingSeries.build([T0 + 16 * H], [0.001], [8])}
    r = run([ev_row(hour=10)], perp, funding=fund)
    assert r.nav.iloc[-1] == pytest.approx(1000 - 1.0) and r.funding_net == pytest.approx(-1.0)


def test_unavailable_inputs_are_skipped_and_counted_not_invented():
    perp = {"X": ms_(linear()), "N": ms_(np.concatenate([np.full(30, np.nan), linear(6 * 24 - 30)]))}
    ev = [
        ev_row("X", hour=10, sp_perp=np.nan),
        ev_row("N", hour=12),
        ev_row("Z", hour=14),
        ev_row("X", hour=40, qv24=np.nan),
    ]
    r = run(ev, perp, mode="net", spread_mult=1.0)
    c = r.counters
    assert (c["skip_no_spread"], c["skip_no_entry_bar"], c["skip_no_series"], c["skip_no_volume"]) == (1, 1, 1, 1)
    assert r.n_trades == 0 and r.nav.empty
    g = run(ev[:1], perp, mode="gross")  # gross charges no spread: the same event IS executable
    assert g.n_trades == 2


def test_delta_neutral_equity_borrow_and_costs_by_hand():
    perp = {"X": ms_(linear())}
    spot = {"X": ms_(np.full(6 * 24, 50.0))}
    base = run([ev_row(hour=10)], perp, spot=spot, variant="dn", mode="gross")
    assert base.nav.iloc[-1] == pytest.approx(1000 * (1 + 118 / 110 - 1 - 50 / 50 + 1))  # N (1 + r_perp - r_spot)
    assert base.nav.iloc[-1] == pytest.approx(1000 * 118 / 110)
    b = run([ev_row(hour=10)], perp, spot=spot, variant="dn", mode="gross", borrow_rate_ann=0.876)  # 1 bp per hour
    assert b.borrow_paid == pytest.approx(8 * 1000 * 0.0001) and b.nav.iloc[-1] == pytest.approx(1000 * 118 / 110 - 0.8)
    n = run(
        [ev_row(hour=10)], perp, spot=spot, variant="dn", mode="net", fee_perp=0.0005, fee_spot=0.001, spread_mult=0.0
    )
    n0 = 1000 / (1 + 0.0015)
    exit_cost = 0.0005 * n0 * 118 / 110 + 0.001 * n0
    assert n.costs_paid == pytest.approx(0.0015 * n0 + exit_cost)
    assert n.nav.iloc[-1] == pytest.approx(1000 - n.costs_paid + n0 * (118 / 110 - 1))
    miss = run([ev_row(hour=10)], perp, spot={}, variant="dn", mode="gross")
    assert miss.counters["skip_no_spot"] == 1 and miss.nav.empty


def test_perp_only_gross_exposure_never_exceeds_the_nav_and_nav_stays_positive():
    rng = np.random.default_rng(8)
    perp = {f"S{i}": ms_(100 * np.exp(np.cumsum(rng.normal(0, 0.01, 6 * 24)))) for i in range(12)}
    ev = [ev_row(f"S{i % 12}", hour=int(rng.integers(0, 100)), qv24=float(rng.choice([1e5, 1e9]))) for i in range(60)]
    for K in (1, 3, 20):
        r = run(ev, perp, K=K, H=24)
        assert (r.exposure.dropna() <= 1.0 + 1e-9).all() and (r.nav > 0).all()


def test_metrics_vs_cash_and_btc_and_drawdown():
    nav = pd.Series(
        [1000.0, 1010.0, 1005.0, 1030.0, 1000.0, 1020.0],
        index=pd.date_range("2024-01-01", periods=6).strftime("%Y-%m-%d"),
    )
    res = pf.PortfolioResult(
        pf.PortfolioParams(),
        nav,
        {},
        pd.Series(0.5, index=nav.index),
        pd.Series([True, True, False, True, True, True], index=nav.index),
    )
    btc = ms_(np.repeat([100.0, 101.0, 102.0, 103.0, 99.0, 98.0], 24), t0=T0)
    s = pf.summarize_result(res, btc)
    r = nav.pct_change().dropna()
    assert s["days"] == 5 and s["mean_daily_net"]["mean"] == pytest.approx(r.mean())
    assert s["max_drawdown"] == pytest.approx(1000 / 1030 - 1) and s["total_return"] == pytest.approx(0.02)
    assert s["share_days_invested"] == pytest.approx(0.8)  # day d-1 <-> the return that ends at midnight d
    assert s["vs_btc_buy_and_hold"]["total_return"] == pytest.approx(98 / 100 - 1)
    assert s["vs_cash"]["mean"] == s["mean_daily_net"]["mean"] and s["mean_daily_net"]["mde"] > 0
    assert pf.max_drawdown([100, 120, 90, 130]) == pytest.approx(90 / 120 - 1)
