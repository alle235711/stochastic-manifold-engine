"""
Tests for journal/advisor_verification.py's _simulate_honest_fill() and
_round_trip_cost_frac() — the honest paper-trade simulator that deliberately
does NOT use PaperBroker/POST /api/execute (which fill unconditionally at
any price with zero cost, per the prior audit).

Offline: pure functions over synthetic pandas OHLC frames, no network.
"""

from __future__ import annotations

import pandas as pd
import pytest

from journal.advisor_verification import (
    _is_valid_long,
    _round_trip_cost_frac,
    _simulate_honest_fill,
)


def _ohlc(closes, *, opens=None, band=0.5):
    idx = pd.date_range(start="2026-01-01", periods=len(closes), freq="D")
    opens = opens if opens is not None else closes
    return pd.DataFrame(
        {
            "Open": opens,
            "High": [c + band for c in closes],
            "Low": [c - band for c in closes],
            "Close": closes,
        },
        index=idx,
    )


COMMISSION = 2.95
SPREAD_BPS = 5.0


def test_entry_never_touched():
    # Low never drops to/below entry_price=99 (lowest Low is 105-0.5=104.5).
    df = _ohlc([105, 106, 107, 108, 109, 110, 111])
    r = _simulate_honest_fill(
        df, entry_price=99.0, take_profit=110.0, invalidation_level=95.0,
        commission_per_order_eur=COMMISSION, spread_bps=SPREAD_BPS,
    )
    assert r == {
        "sim_filled": False,
        "sim_exit_reason": "entry_non_riempito",
        "sim_gross_return": None,
        "sim_net_return": None,
    }


def test_tp_before_sl_is_a_win():
    # Day1 Low touches entry(99); later (NOT the entry bar) High reaches TP(110).
    df = _ohlc([105, 99.2, 102, 106, 109, 110.3, 112])
    r = _simulate_honest_fill(
        df, entry_price=99.0, take_profit=110.0, invalidation_level=95.0,
        commission_per_order_eur=COMMISSION, spread_bps=SPREAD_BPS,
    )
    assert r["sim_filled"] is True
    assert r["sim_exit_reason"] == "TP"
    expected_gross = (110.0 - 99.0) / 99.0
    expected_cost = _round_trip_cost_frac(COMMISSION, SPREAD_BPS)
    assert r["sim_gross_return"] == pytest.approx(expected_gross, abs=1e-6)
    assert r["sim_net_return"] == pytest.approx(expected_gross - expected_cost, abs=1e-6)


def test_sl_hit_intraday_without_gap_fills_at_nominal_stop():
    # Entry fills day0 (Low=98.5 <= 99). Day1 opens ABOVE the stop (97, no
    # gap) but trades down through it (Low=93) — a genuine intraday stop-out,
    # so the fill is the nominal invalidation level, not the Open.
    df = _ohlc(
        [99, 95],
        opens=[99.5, 97.0],
        band=2.0,  # day0 Low=97 (doesn't touch 95); day1 Low=93 (touches 95)
    )
    r = _simulate_honest_fill(
        df, entry_price=99.0, take_profit=110.0, invalidation_level=95.0,
        commission_per_order_eur=COMMISSION, spread_bps=SPREAD_BPS,
    )
    assert r["sim_filled"] is True
    assert r["sim_exit_reason"] == "SL"
    expected_gross = (95.0 - 99.0) / 99.0
    assert r["sim_gross_return"] == pytest.approx(expected_gross, abs=1e-6)
    assert r["sim_net_return"] < r["sim_gross_return"]  # costs always reduce net vs gross


def test_sl_gap_down_through_stop_fills_at_open_not_at_nominal_stop():
    # Entry fills day0. Day1 OPENS already below the stop (gap-down through
    # 95, opening at 88) — the honest fill is the worse Open price, not the
    # nominal stop level.
    df = _ohlc([99, 88], opens=[99.5, 88.0], band=1.5)
    r = _simulate_honest_fill(
        df, entry_price=99.0, take_profit=110.0, invalidation_level=95.0,
        commission_per_order_eur=COMMISSION, spread_bps=SPREAD_BPS,
    )
    assert r["sim_filled"] is True
    assert r["sim_exit_reason"] == "SL"
    expected_gross = (88.0 - 99.0) / 99.0  # worse than the nominal (95-99)/99
    assert r["sim_gross_return"] == pytest.approx(expected_gross, abs=1e-6)
    assert r["sim_gross_return"] < (95.0 - 99.0) / 99.0


def test_entry_and_tp_same_bar_does_not_count_but_next_day_does():
    # Day0: Low touches entry(99) AND High touches TP(110) on the SAME bar -
    # must NOT be counted as a TP win that day (can't prove fill-then-TP
    # order from daily OHLC). Day1 also reaches TP -> THAT is what counts.
    idx = pd.date_range("2026-01-01", periods=2, freq="D")
    df = pd.DataFrame(
        {"Open": [100, 109], "High": [111, 112], "Low": [98.5, 108], "Close": [100, 111]},
        index=idx,
    )
    r = _simulate_honest_fill(
        df, entry_price=99.0, take_profit=110.0, invalidation_level=95.0,
        commission_per_order_eur=COMMISSION, spread_bps=SPREAD_BPS,
    )
    assert r["sim_filled"] is True
    assert r["sim_exit_reason"] == "TP"
    expected_gross = (110.0 - 99.0) / 99.0
    assert r["sim_gross_return"] == pytest.approx(expected_gross, abs=1e-6)


def test_entry_and_sl_same_bar_gap_through_still_counts():
    # A stop exit (including gap-through) IS allowed on the entry bar itself
    # — only TP is excluded on that bar, not SL.
    idx = pd.date_range("2026-01-01", periods=1, freq="D")
    df = pd.DataFrame({"Open": [99.5], "High": [100.0], "Low": [85.0], "Close": [86.0]}, index=idx)
    r = _simulate_honest_fill(
        df, entry_price=99.0, take_profit=110.0, invalidation_level=95.0,
        commission_per_order_eur=COMMISSION, spread_bps=SPREAD_BPS,
    )
    assert r["sim_filled"] is True
    assert r["sim_exit_reason"] == "SL"
    # Open(99.5) is above the stop(95) -> no gap -> nominal stop fill.
    expected_gross = (95.0 - 99.0) / 99.0
    assert r["sim_gross_return"] == pytest.approx(expected_gross, abs=1e-6)


def test_tp_and_sl_in_same_non_entry_bar_invalidation_wins():
    # Entry fills day0. Day1 (NOT the entry bar) has a single huge-range bar
    # touching both TP and SL — can't prove order from daily OHLC, so SL wins.
    idx = pd.date_range("2026-01-01", periods=2, freq="D")
    df = pd.DataFrame(
        {"Open": [99.5, 102], "High": [100, 112], "Low": [98.5, 90], "Close": [99, 102]},
        index=idx,
    )
    r = _simulate_honest_fill(
        df, entry_price=99.0, take_profit=110.0, invalidation_level=95.0,
        commission_per_order_eur=COMMISSION, spread_bps=SPREAD_BPS,
    )
    assert r["sim_filled"] is True
    assert r["sim_exit_reason"] == "SL"


def test_neither_hit_exits_at_horizon_close():
    # Touches entry(99) but stays strictly between SL(95) and TP(110) all the way.
    df = _ohlc([105, 99.2, 100, 101, 102, 103, 104])
    r = _simulate_honest_fill(
        df, entry_price=99.0, take_profit=110.0, invalidation_level=95.0,
        commission_per_order_eur=COMMISSION, spread_bps=SPREAD_BPS,
    )
    assert r["sim_filled"] is True
    assert r["sim_exit_reason"] == "horizon"
    last_close = 104.0
    expected_gross = (last_close - 99.0) / 99.0
    assert r["sim_gross_return"] == pytest.approx(expected_gross, abs=1e-6)


def test_non_long_entry_is_skipped_not_mis_simulated():
    df = _ohlc([99, 99, 99])
    r = _simulate_honest_fill(
        df, entry_price=99.0, take_profit=90.0, invalidation_level=110.0,  # TP < entry, stop > entry
        commission_per_order_eur=COMMISSION, spread_bps=SPREAD_BPS, ticker="XXX",
    )
    assert r == {
        "sim_filled": None,
        "sim_exit_reason": "non_long_skipped",
        "sim_gross_return": None,
        "sim_net_return": None,
    }


def test_is_valid_long_helper():
    assert _is_valid_long(99.0, 110.0, 95.0) is True
    assert _is_valid_long(99.0, None, 95.0) is True
    assert _is_valid_long(99.0, 110.0, None) is True
    assert _is_valid_long(99.0, None, None) is True
    assert _is_valid_long(99.0, 90.0, 95.0) is False    # TP below entry
    assert _is_valid_long(99.0, 110.0, 105.0) is False  # stop above entry
    assert _is_valid_long(99.0, 99.0, None) is False    # TP == entry, not strictly above


def test_round_trip_cost_frac_matches_spec_formula():
    # 2 orders x 2.95 EUR on 1000 EUR notional + 2 x 5bps spread.
    cost = _round_trip_cost_frac(2.95, 5.0)
    expected = (2 * 2.95 / 1000.0) + (2 * 5.0 / 10_000.0)
    assert cost == pytest.approx(expected, abs=1e-9)
    assert cost == pytest.approx(0.0069, abs=1e-9)


def test_gross_vs_net_return_differ_by_exactly_the_cost_fraction():
    df = _ohlc([105, 99.2, 102, 106, 109, 110.3, 112])
    r = _simulate_honest_fill(
        df, entry_price=99.0, take_profit=110.0, invalidation_level=95.0,
        commission_per_order_eur=COMMISSION, spread_bps=SPREAD_BPS,
    )
    cost = _round_trip_cost_frac(COMMISSION, SPREAD_BPS)
    assert r["sim_gross_return"] - r["sim_net_return"] == pytest.approx(cost, abs=1e-6)


def test_zero_cost_config_means_gross_equals_net():
    df = _ohlc([105, 99.2, 102, 106, 109, 110.3, 112])
    r = _simulate_honest_fill(
        df, entry_price=99.0, take_profit=110.0, invalidation_level=95.0,
        commission_per_order_eur=0.0, spread_bps=0.0,
    )
    assert r["sim_gross_return"] == r["sim_net_return"]
