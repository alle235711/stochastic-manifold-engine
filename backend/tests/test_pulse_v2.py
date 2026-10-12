"""
Elfo DSS v2, Phase 3 — pure Fast-Pulse (models/pulse):
  synthetic GBM with a known U profile, 100 tickers x 500 sessions, z*
  calibrated on the first half: the per-ticker-day alarm rate of the second
  half lies in the 99% binomial interval of alpha_td;
  estimated vs true profile: ||v_hat - v||_inf <= 0.01;
  calibration refuses sessions on or after its date (anti look-ahead);
  scoring 120 tickers at one bar (download excluded) takes < 5 s.
"""

import time

import numpy as np
import pytest
from scipy.stats import binom

from agent.sim import synthetic_intraday
from models.pulse import (
    breadth, calibrate, classify_bar, cumulative_profile, cumulative_z,
    exit_proximity, estimate_profile,
)
from models.pulse.calibration import scores
from models.pulse.profile import bar_returns

ALPHA = 0.005


@pytest.fixture(scope="module")
def market():
    return synthetic_intraday(n_tickers=100, n_days=500, seed=11)


def test_profile_matches_the_true_u_shape(market):
    closes, prev, s1, _dates, _sig, v_true = market
    ret = bar_returns(closes[-60:], prev[-60:])
    v_hat = estimate_profile(ret, s1[-60:], 0.995)
    assert v_hat.sum() == pytest.approx(1.0)
    assert np.max(np.abs(v_hat - v_true)) <= 0.01
    assert cumulative_profile(v_hat)[-1] == pytest.approx(1.0)


def test_alarm_rate_out_of_sample_matches_alpha(market):
    closes, prev, s1, dates, _sig, _v = market
    half = 250
    cal = calibrate(closes[:half], prev[:half], s1[:half], dates[:half],
                    dates[half], alpha_td=ALPHA, alpha_sys=0.02,
                    profile_sessions=60)
    z = scores(closes[half:], prev[half:], s1[half:], cal["profile_cum"])
    m = np.nanmax(np.abs(z), axis=-1)
    n = m.size
    alarms = int((m >= cal["z_star"]).sum())
    lo, hi = binom.ppf(0.005, n, ALPHA), binom.ppf(0.995, n, ALPHA)
    assert lo <= alarms <= hi, (alarms, lo, hi, cal["z_star"])
    # about 0.5 false alarms a day for 100 tickers
    assert alarms / (n / 100) == pytest.approx(0.5, abs=0.2)
    assert 2.0 < cal["z_star"] < 4.5
    assert 0.0 < cal["b_star"] <= 1.0


def test_calibration_uses_only_the_past(market):
    closes, prev, s1, dates, _s, _v = market
    with pytest.raises(ValueError, match="look-ahead"):
        calibrate(closes[:100], prev[:100], s1[:100], dates[:100],
                  dates[99])
    a = calibrate(closes[:100], prev[:100], s1[:100], dates[:100],
                  dates[100])
    b = calibrate(closes[:100], prev[:100], s1[:100], dates[:100],
                  dates[100])
    assert a == b and len(a["version"]) == 16
    c = calibrate(closes[1:101], prev[1:101], s1[1:101], dates[1:101],
                  dates[101])
    assert c["version"] != a["version"]


def test_events_breadth_and_exit_proximity():
    z = np.array([-4.0, -3.0, 0.5, 3.1, np.nan, 2.0])
    assert classify_bar(z, 3.0) == ["shock_down", "shock_down", None,
                                    "breakout_up", None, None]
    assert breadth(z) == pytest.approx(4 / 5)
    assert breadth(np.array([np.nan])) is None
    assert exit_proximity(90.0, np.log(91.0), np.log(120.0)) == \
        "protective_breach_intraday"
    assert exit_proximity(121.0, np.log(91.0), np.log(120.0)) == \
        "target_reached_intraday"
    assert exit_proximity(100.0, np.log(91.0), None) is None


def test_scoring_120_tickers_is_fast():
    closes, prev, s1, _d, _s, _v = synthetic_intraday(120, 70, seed=3)
    v = estimate_profile(bar_returns(closes[:60], prev[:60]), s1[:60])
    V = cumulative_profile(v)
    t0 = time.perf_counter()
    for k in range(7):
        z = cumulative_z(closes[-1, :, k], prev[-1], s1[-1], V[k])
        classify_bar(z, 3.2)
        breadth(z)
        for i in range(120):
            exit_proximity(float(closes[-1, i, k]), np.log(80.0),
                           np.log(130.0))
    assert time.perf_counter() - t0 < 5.0
