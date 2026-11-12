"""
F1 verification 2: the funding carry sums the REAL settlements of (entry, exit] with the right sign (mixed 8h/4h/1h
intervals, ms jitter, holes), and the expanding threshold / entry / spread / volume use no information from after the
decision. Synthetic data only.
"""

import numpy as np
import pandas as pd
import pytest

from crypto import events
from crypto.f1 import spread as sp
from crypto.f1.carry import GAP_FACTOR, HOUR_MS, FundingSeries, normalize_settlement_ms

H = HOUR_MS


def _series(times_h, rates, intervals=None, jitter_ms=0):
    t = np.asarray(times_h, float) * H + jitter_ms
    return FundingSeries.build(t.astype(np.int64), rates, intervals)


# ── carry window and sign ──
def test_window_is_open_at_the_entry_and_closed_at_the_exit():
    fs = _series([0, 8, 16, 24, 32], [1, 2, 3, 4, 5], [8] * 5)
    assert fs.carry_long(8 * H, 24 * H) == pytest.approx(3 + 4)  # (8, 24]: 16 and 24, not 8
    assert fs.count(8 * H, 24 * H) == 2
    assert fs.carry_long(8 * H + 1, 16 * H) == pytest.approx(3)  # the settlement at the exit instant IS paid
    assert fs.carry_long(16 * H, 16 * H) == 0  # empty window


def test_sub_second_jitter_does_not_move_the_boundary_settlement():
    for jitter in (-4, 0, 4, 400, -400):
        fs = _series([0, 8, 16, 24], [1, 2, 3, 4], [8] * 4, jitter_ms=jitter)
        assert fs.carry_long(8 * H, 24 * H) == pytest.approx(3 + 4), jitter
    assert normalize_settlement_ms([16 * H + 4])[0] == 16 * H and normalize_settlement_ms([16 * H - 4])[0] == 16 * H


def test_events_carry_long_has_the_same_boundary_rule_with_jitter():
    ct = np.array([0, 8, 16, 24, 32]) * H + 4  # +4 ms jitter on every settlement
    rates = np.array([0.001, 0.002, 0.003, 0.004, 0.005])
    assert events.carry_long(ct, rates, [8 * H], 16)[0] == pytest.approx(0.003 + 0.004)
    ct_neg = (
        np.array([0, 8, 16, 24, 32]) * H - 4
    )  # negative jitter: the entry-instant settlement must still be excluded
    assert events.carry_long(ct_neg, rates, [8 * H], 16)[0] == pytest.approx(0.003 + 0.004)


def test_mixed_intervals_sum_the_real_settlements():
    # 8 h until hour 16, then 4 h until hour 32, then hourly
    times = [0, 8, 16, 20, 24, 28, 32, 33, 34, 35, 36]
    iv = [8, 8, 8, 4, 4, 4, 4, 1, 1, 1, 1]
    rate = [0.001, 0.001, 0.001, 0.0005, 0.0005, 0.0005, 0.0005, 0.0001, 0.0001, 0.0001, 0.0001]
    fs = _series(times, rate, iv)
    # window (12h, 36h]: 16, 20, 24, 28, 32, 33, 34, 35, 36
    assert fs.carry_long(12 * H, 36 * H) == pytest.approx(0.001 + 4 * 0.0005 + 4 * 0.0001)
    assert fs.count(12 * H, 36 * H) == 9
    assert not fs.has_gap(12 * H, 36 * H)
    # window entirely inside the hourly regime
    assert fs.carry_long(32 * H, 35 * H) == pytest.approx(3 * 0.0001)
    assert fs.interval_at([20 * H, 33 * H])[0] == 4 and fs.interval_at([20 * H, 33 * H])[1] == 1


def test_sign_a_long_pays_a_positive_rate_and_receives_a_negative_one():
    fs = _series([8, 16], [-0.003, -0.001], [8, 8])
    paid_by_long = fs.carry_long(0, 16 * H)
    assert paid_by_long == pytest.approx(-0.004)  # negative: the long RECEIVES
    # fade of a LOW extreme is long: carry received = -carry_long > 0 ; fade of a HIGH extreme is short: = +carry_long
    ev = pd.DataFrame(
        {
            "symbol": ["X", "X"],
            "pct": [1.0, 1.0],
            "tail": ["lo", "hi"],
            "day": ["2024-01-01"] * 2,
            "interval_h": [8.0, 8.0],
            "qv24": [1e6, 1e6],
            "btc_ret7d": [0.0, 0.0],
            "rate": [-0.003, 0.003],
            "spread_perp": [np.nan, np.nan],
            "ret_8h": [0.0, 0.0],
            "status_8h": ["complete"] * 2,
            "carry_long_8h": [-0.004, 0.004],
            "cgap_8h": [0.0, 0.0],
        }
    )
    from crypto.f1 import robustness as rb

    lo = rb.cell_frame(ev, 1.0, "lo", 8, 0.0005)["frame"].iloc[0]
    hi = rb.cell_frame(ev, 1.0, "hi", 8, 0.0005)["frame"].iloc[0]
    assert lo["carry"] == pytest.approx(0.004) and hi["carry"] == pytest.approx(0.004)  # both RECEIVE
    assert lo["net"] == pytest.approx(0.004 - 0.001)


def test_holes_in_the_series_are_flagged_never_repaired():
    # 8h interval declared but 16 -> 40 is missing two settlements
    fs = _series([0, 8, 16, 40, 48], [1, 1, 1, 1, 1], [8, 8, 8, 8, 8])
    assert fs.has_gap(10 * H, 30 * H) and fs.has_gap(0, 48 * H) and fs.has_gap(36 * H, 44 * H)
    assert not fs.has_gap(0, 16 * H)  # the pairs before the hole
    assert fs.has_gap(20 * H, 36 * H)  # a window INSIDE the hole (no settlement at all) is also unreliable
    assert fs.carry_long(10 * H, 30 * H) == 1.0  # the one real settlement (hour 16); the missing ones are NOT invented
    assert GAP_FACTOR == 1.5


def test_a_changed_interval_is_not_a_gap_if_it_is_declared():
    fs = _series([0, 8, 12, 16], [1, 1, 1, 1], [8, 8, 4, 4])
    assert not fs.has_gap(0, 16 * H)


def test_duplicate_second_after_normalisation_is_dropped_and_arrays_stay_aligned():
    fs = FundingSeries.build([8 * H, 8 * H + 3, 16 * H], [1.0, 2.0, 3.0], [8, 8, 8])
    assert len(fs) == 2 and fs.rate.tolist() == [2.0, 3.0]


# ── expanding threshold and entry: no look-ahead ──
def test_expanding_flags_at_k_do_not_change_when_the_future_changes():
    rng = np.random.default_rng(3)
    r = rng.normal(0, 1, 400)
    r2 = r.copy()
    r2[300:] = rng.normal(5, 3, 100)  # a different future
    a_hi, a_lo = events.extreme_flags(r, 0.05, min_history=50)
    b_hi, b_lo = events.extreme_flags(r2, 0.05, min_history=50)
    assert np.array_equal(a_hi[:300], b_hi[:300]) and np.array_equal(a_lo[:300], b_lo[:300])


def test_the_observation_itself_is_not_in_its_own_threshold():
    r = np.concatenate([np.zeros(60), [-1.0]])  # the last value is below everything before it
    hi, lo = events.extreme_flags(r, 0.01, min_history=50)
    assert lo[-1] and not hi[-1]  # strict, against the PAST only


def test_entry_is_after_the_settlement_even_with_negative_jitter():
    t0 = 1_704_067_200_000  # 2024-01-01 00:00 UTC
    times = [t0 + i * 8 * H - 4 for i in range(1, 400)]  # 4 ms BEFORE each settlement hour
    rates = [1e-4] * len(times)
    rates[350] = -0.01
    fr = pd.DataFrame({"calc_time": times, "rate": rates})
    px = {t0 + i * H: 100.0 + i for i in range(0, 400 * 8 + 100)}
    ev = events.funding_symbol_events(fr, px, pcts=[1.0], min_history=100, mode="expanding", entry_delay_bars=1)
    row = ev[(ev["tail"] == "lo")].iloc[0]
    assert row["entry_ms"] == t0 + 351 * 8 * H + H  # settlement hour + 1 bar, never the settlement hour itself
    assert row["entry_ms"] > row["calc_time"]


# ── spread proxies and trailing volume ──
def _simulate_bars(s, n=400, vol=0.002, seed=5):
    """Hourly OHLC from a mid random walk observed with a bid/ask of full width s (close at a random side)."""
    rng = np.random.default_rng(seed)
    sub = 60
    mid = 100.0 * np.exp(np.cumsum(rng.normal(0, vol / np.sqrt(sub), n * sub)))
    mid = mid.reshape(n, sub)
    side = rng.choice([-1.0, 1.0], size=(n, sub))
    px = mid * (1 + side * s / 2)
    return px[:, -1], px.max(1), px.min(1)  # close, high, low


def test_corwin_schultz_recovers_a_known_spread_when_it_is_not_swamped_by_volatility():
    for s in (0.002, 0.004, 0.008):
        c, h, lw = _simulate_bars(s, n=3000)
        assert np.nanmean(sp.cs_pairs(h, lw)) == pytest.approx(s, rel=0.15), s


def test_corwin_schultz_is_biased_UP_for_small_spreads_and_never_negative():
    # known property of the estimator with the zero floor (2012 paper): with vol 0.2%/h a true 0 reads ~7 bp.
    # Documented in crypto.f1.spread: it is a conservative (high) cost proxy for liquid symbols.
    for s in (0.0, 0.0005):
        c, h, lw = _simulate_bars(s, n=3000)
        pairs = sp.cs_pairs(h, lw)
        assert np.nanmin(pairs) >= 0.0
        assert s <= np.nanmean(pairs) < s + 0.0010


def test_abdi_ranaldo_recovers_a_known_spread_on_average():
    for s in (0.001, 0.002, 0.004, 0.008):
        c, h, lw = _simulate_bars(s, n=3000)
        est = np.sqrt(max(np.nanmean(sp.ar_pair_products(c, h, lw)), 0.0))
        assert est == pytest.approx(s, rel=0.10), s
    c, h, lw = _simulate_bars(0.0, n=3000)
    assert np.sqrt(max(np.nanmean(sp.ar_pair_products(c, h, lw)), 0.0)) < 1e-4


def test_trailing_estimates_use_only_bars_before_the_entry():
    c, h, lw = _simulate_bars(0.002, n=300)
    e = np.array([100, 200])
    cs0, ar0 = sp.trailing_spreads(c, h, lw, e)
    c2, h2, l2 = c.copy(), h.copy(), lw.copy()
    c2[200:], h2[200:], l2[200:] = c[200:] * 3, h[200:] * 5, lw[200:] * 0.5  # change the entry bar and everything after
    cs1, ar1 = sp.trailing_spreads(c2, h2, l2, e)
    assert np.allclose(cs0, cs1, equal_nan=True) and np.allclose(ar0, ar1, equal_nan=True)
    # and it does use the 24 bars immediately before: change bar e-1 and the estimate moves
    h3 = h.copy()
    h3[99] *= 1.05
    assert sp.trailing_spreads(c, h3, lw, e)[0][0] != cs0[0]


def test_trailing_estimate_needs_enough_pairs_and_a_full_window():
    c, h, lw = _simulate_bars(0.002, n=100)
    cs, ar = sp.trailing_spreads(c, h, lw, np.array([10, 40]))
    assert np.isnan(cs[0]) and np.isnan(ar[0])  # fewer than 24 bars of history: a new listing has no estimate
    assert np.isfinite(cs[1]) and np.isfinite(ar[1])
    h_gap = h.copy()
    h_gap[20:40] = np.nan  # a long hole in the window: fewer than MIN_PAIRS pairs
    assert np.isnan(sp.trailing_spreads(c, h_gap, lw, np.array([50]))[0][0])


def test_trailing_quote_volume_is_the_sum_of_the_24_closed_bars():
    qv = np.arange(100, dtype=float)
    v = sp.trailing_quote_volume(qv, np.array([30, 5]))
    assert v[0] == qv[6:30].sum() and np.isnan(v[1])
    qv2 = qv.copy()
    qv2[30:] = 1e9
    assert sp.trailing_quote_volume(qv2, np.array([30]))[0] == v[0]  # the entry bar itself is not included


def test_combine_is_the_mean_of_the_finite_estimates():
    out = sp.combine(np.array([0.002, np.nan, np.nan]), np.array([0.004, 0.001, np.nan]))
    assert out[0] == pytest.approx(0.003) and out[1] == pytest.approx(0.001) and np.isnan(out[2])
