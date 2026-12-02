from datetime import date

import numpy as np
import pytest

from crypto.hlb import calib
from crypto.hlb.cutoff import HoldoutViolation


def test_date_guard():
    calib.assert_calib_date(date(2025, 12, 1))
    for d in (date(2026, 1, 1), date(2026, 3, 1), date(2026, 8, 1), date(2026, 11, 1)):
        with pytest.raises(HoldoutViolation):
            calib.assert_calib_date(d)


def test_half_spread_and_depth():
    hs = calib.half_spread_bp([99.0, 0.0], [101.0, 1.0])
    assert hs.shape == (1,) and hs[0] == pytest.approx(100.0)  # 2/(2*100) = 1% = 100 bp
    assert calib.top_depth_usd([10], [2], [11], [4])[0] == pytest.approx((20 + 44) / 2)


def test_latency_move():
    ts = np.array([0, 1000, 2000, 3000])
    mid = np.array([100.0, 101.0, 100.0, 100.0])
    m = calib.latency_move_bp(ts, mid, 1.0, [0, 1000])
    assert np.allclose(m, [100.0, abs(100 - 101) / 101 * 1e4])
    assert calib.latency_move_bp(ts, mid, 1.0, [3000]).size == 0  # past the last quote


def test_first_beyond_timing_sweep_and_notional():
    # bar [0, 4h); first trade 100. below 1%: level 99. strict: 99.0 is NOT beyond.
    ts = [0, 500, 700, 700, 700, 900, 5000]
    px = [100, 99.0, 98.9, 98.5, 98.0, 98.0, 98.0]
    sz = [1, 1, 1, 2, 3, 1, 1]
    r = calib.bar_beyond_stats(ts, px, sz, 0, 4 * 3600 * 1000, 0.01, "below")
    assert r["hit"] and r["first_s"] == pytest.approx(0.7) and r["sweep_n"] == 3
    assert r["sweep_notional"] == pytest.approx(98.9 + 2 * 98.5 + 3 * 98.0)
    assert r["beyond_notional"] == pytest.approx(r["sweep_notional"] + 2 * 98.0)  # prints at 900 ms and 5000 ms
    assert calib.bar_beyond_stats(ts, px, sz, 0, 4 * 3600 * 1000, 0.05, "below")["hit"] is False
    assert calib.bar_beyond_stats(ts, px, sz, 0, 4 * 3600 * 1000, 0.01, "above")["hit"] is False
    assert calib.bar_beyond_stats(ts, px, sz, 10**9, 10**9 + 1, 0.01, "below") is None


def test_summaries():
    s = calib.share_within([0.05, 0.4, 1.5, 10])
    assert s["le_0.1s"] == 0.25 and s["le_2.0s"] == 0.75
    n = calib.notional_summary([50, 200, 500, 5000])
    assert n["share_lt_100"] == 0.25 and n["share_lt_250"] == 0.5 and n["share_lt_1000"] == 0.75
