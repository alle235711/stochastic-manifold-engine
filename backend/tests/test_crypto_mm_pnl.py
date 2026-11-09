"""C1 §1: the P&L identity is exact (1e-12) on random sequences; daily slicing telescopes; unknown fees stay unknown."""

import numpy as np
import pytest

from models.market_making import pnl


def _random_book(rng, n):
    side = rng.choice([-1.0, 1.0], size=n)
    qty = rng.lognormal(0.0, 1.0, size=n)
    mid_fill = 100.0 * np.exp(np.cumsum(rng.normal(0, 1e-3, size=n)))
    price = mid_fill * (1.0 - side * rng.uniform(-5e-4, 2e-3, size=n))  # mostly passive, some through mid
    mid_h = mid_fill * np.exp(rng.normal(0, 2e-3, size=n))
    fees = rng.uniform(-1e-4, 5e-4, size=n) * qty * price  # rebates allowed
    return side, qty, price, mid_fill, mid_h, fees


@pytest.mark.parametrize("seed", range(200))
def test_identity_is_exact_on_random_sequences(seed):
    rng = np.random.default_rng(seed)
    n = int(rng.integers(0, 400))
    side, qty, price, mid_fill, mid_h, fees = _random_book(rng, n)
    q0 = float(rng.normal(0, 5)) if seed % 2 else 0.0
    m0, mT = 99.0 + rng.uniform(), 100.0 + rng.normal()
    F = float(rng.normal(0, 0.3))
    d = pnl.decompose(side, qty, price, mid_fill, mid_h, mT, fees, q0=q0, mid_start=m0, funding_paid=F)
    lhs = pnl.direct_pnl(side, qty, price, mT, fees, q0=q0, mid_start=m0, funding_paid=F)
    scale = max(1.0, float(np.sum(qty * price)) + abs(q0) * 100.0)
    assert d.net == pytest.approx(lhs, abs=1e-12 * scale)
    parts = d.initial_inventory + d.spread + d.markout + d.inventory - d.funding - d.fees
    assert parts == pytest.approx(lhs, abs=1e-12 * scale)


def test_identity_holds_for_any_choice_of_reference_mids():
    """The spread/markout split depends on the reference mids, the total never does (telescoping)."""
    rng = np.random.default_rng(7)
    side, qty, price, mid_fill, mid_h, fees = _random_book(rng, 50)
    a = pnl.decompose(side, qty, price, mid_fill, mid_h, 101.0, fees)
    b = pnl.decompose(side, qty, price, mid_fill * 1.01, mid_h * 0.97, 101.0, fees)
    assert a.net == pytest.approx(b.net, abs=1e-10) and a.spread != pytest.approx(b.spread)


def test_unknown_fees_give_gross_only():
    rng = np.random.default_rng(1)
    side, qty, price, mid_fill, mid_h, _ = _random_book(rng, 30)
    d = pnl.decompose(side, qty, price, mid_fill, mid_h, 100.0, None)
    assert d.fees is None and d.net is None
    assert d.gross == pytest.approx(pnl.direct_pnl(side, qty, price, 100.0, None), abs=1e-10)


def test_daily_slicing_telescopes_with_carried_inventory():
    rng = np.random.default_rng(3)
    side, qty, price, mid_fill, mid_h, fees = _random_book(rng, 300)
    day = np.sort(rng.integers(0, 4, size=300))
    day_mid = [100.0, 100.4, 99.1, 98.7, 99.9]  # mid at the start of day d = day_mid[d], end = day_mid[d+1]
    total = pnl.direct_pnl(side, qty, price, day_mid[-1], fees, q0=0.0, mid_start=day_mid[0])
    q, acc = 0.0, 0.0
    for d in range(4):
        m = day == d
        # within a day the horizon mid is clipped to the day end (u_j = min(t_j + tau, T_d))
        part = pnl.decompose(
            side[m], qty[m], price[m], mid_fill[m], mid_h[m], day_mid[d + 1], fees[m], q0=q, mid_start=day_mid[d]
        )
        acc += part.net
        q += float(np.sum(side[m] * qty[m]))
    assert acc == pytest.approx(total, abs=1e-9)


def test_mid_lookups_are_strict_and_non_strict():
    mt = np.array([10, 20, 30])
    mv = np.array([1.0, 2.0, 3.0])
    assert np.isnan(pnl.mid_strictly_before([10], mt, mv)[0])
    assert pnl.mid_strictly_before([20, 25], mt, mv).tolist() == [1.0, 2.0]
    assert pnl.mid_at_or_before([20, 9], mt, mv)[0] == 2.0 and np.isnan(pnl.mid_at_or_before([9], mt, mv)[0])


def test_daily_metrics_and_validation():
    m = pnl.daily_metrics(5.0, None, 1000.0, 100.0, 102.0)
    assert m.ret == pytest.approx(0.005) and m.bh == pytest.approx(0.02) and m.excess_vs_bh == pytest.approx(-0.015)
    assert m.ret_net is None and m.excess_vs_bh_net is None
    with pytest.raises(ValueError):
        pnl.decompose([2.0], [1.0], [1.0], [1.0], [1.0], 1.0)
    with pytest.raises(ValueError):
        pnl.decompose([1.0], [1.0], [1.0], [1.0], [1.0], 1.0, q0=1.0)
    assert pnl.funding_paid([2.0, -1.0], [100.0, 100.0], [1e-4, 1e-4]) == pytest.approx(0.01)
