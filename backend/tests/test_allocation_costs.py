"""
Phase 1.3 / 1.5.7 — pure cost model: symmetry, monotonicity in Q, zero-cost
fill = Open, minimum-trade rule, EURUSD fallback and fill failure.
"""

from datetime import date

import numpy as np
import pytest

from models.allocation import costs

REL = 1e-9


def test_buy_sell_symmetry():
    for q in (1e3, 5e4, 2e6):
        buy = costs.fill_price(400.0, 1, 0.004, 0.015, q, 3e9)
        sell = costs.fill_price(400.0, -1, 0.004, 0.015, q, 3e9)
        assert buy - 400.0 == pytest.approx(400.0 - sell, rel=REL)
        assert buy > 400.0 > sell


def test_impact_monotone_in_q():
    qs = np.linspace(1e3, 1e7, 50)
    buys = [costs.fill_price(100.0, 1, 0.001, 0.02, q, 1e8) for q in qs]
    sells = [costs.fill_price(100.0, -1, 0.001, 0.02, q, 1e8) for q in qs]
    assert np.all(np.diff(buys) > 0) and np.all(np.diff(sells) < 0)


def test_fill_equals_open_with_zero_costs():
    for side in (1, -1):
        assert costs.fill_price(123.45, side, 0.0, 0.0, 1e5, 1e9) == 123.45
        assert costs.fill_price(123.45, side, 0.0, 0.02, 1e5, 1e9,
                                impact_y=0.0) == 123.45


def test_fill_price_formula():
    p = costs.fill_price(400.0, 1, 0.0050, 0.012, 4800.0, 1e10)
    expected = 400.0 * (1 + 0.0025 + 0.012 * np.sqrt(4800.0 / 1e10))
    assert p == pytest.approx(expected, rel=REL)


def test_effective_spread_floor_and_missing():
    assert costs.effective_spread(0.0) == pytest.approx(5e-4)
    assert costs.effective_spread(0.0043) == pytest.approx(0.0043)
    assert costs.effective_spread(None) == pytest.approx(5e-4)
    assert costs.effective_spread(float("nan")) == pytest.approx(5e-4)


def test_commission_and_fx_fallback():
    dates = [date(2026, 1, 2), date(2026, 1, 5), date(2026, 1, 7)]
    rates = [1.10, 1.12, 1.15]
    assert costs.fx_rate_on(date(2026, 1, 5), dates, rates) == 1.12
    assert costs.fx_rate_on(date(2026, 1, 6), dates, rates) == 1.12
    assert costs.fx_rate_on(date(2026, 1, 9), dates, rates) == 1.15
    assert costs.fx_rate_on(date(2026, 1, 1), dates, rates) is None
    assert costs.fx_rate_on(date(2026, 1, 6), dates,
                            [1.10, float("nan"), 1.15]) == 1.10
    assert costs.commission_usd(1.12) == pytest.approx(2.95 * 1.12, rel=REL)
    assert costs.commission_usd(None) is None          # fill fails


def test_minimum_trade_rule():
    comm = costs.commission_usd(1.17)
    floor = costs.min_trade_value(comm)
    assert floor == pytest.approx(comm / 0.01, rel=REL)   # 100 bps
    nav = 50_000.0
    dw = floor / nav
    assert costs.trade_allowed(dw * 1.0001, nav, 0.05, comm)
    assert not costs.trade_allowed(dw * 0.999, nav, 0.05, comm)
    assert not costs.trade_allowed(-dw * 0.999, nav, 0.01, comm)
    assert costs.trade_allowed(-dw * 0.01, nav, 0.0, comm)  # full exit
    assert not costs.trade_allowed(0.0, nav, 0.0, comm)


def test_round_trip_cost_bps():
    rt = costs.round_trip_cost_bps(4800.0, 0.0043, 0.015, 1e10, 3.45)
    one_way = 3.45 / 4800 + 0.00215 + 0.015 * np.sqrt(4800 / 1e10)
    assert rt == pytest.approx(2 * one_way * 1e4, rel=REL)


def test_invalid_inputs():
    with pytest.raises(ValueError):
        costs.fill_price(100.0, 0, 0.0, 0.0, 1.0, 1.0)
    with pytest.raises(ValueError):
        costs.fill_price(0.0, 1, 0.0, 0.0, 1.0, 1.0)
    with pytest.raises(ValueError):
        costs.fill_price(100.0, 1, 0.0, 0.02, 1e4, 0.0)
