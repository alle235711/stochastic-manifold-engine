"""Intraday Sniper signals: first-touch resolution, optional stopping under
H0 and the forward statistics (agent/sniper/outcomes.py; spec §3.4-§3.6;
tests 2, 4 and 5)."""

import itertools
import math

import numpy as np
import pandas as pd
import pytest
from scipy.stats import binom, kstest

from agent.sniper import levels as lv
from agent.sniper import outcomes as oc
from agent.sniper.levels import LONG, SHORT
from sniper_signal_helpers import bridge_bars

T0 = pd.Timestamp("2026-03-02 14:30", tz="UTC")       # 09:30 New York


def frame(rows, minutes=5, start=T0):
    idx = pd.DatetimeIndex([start + pd.Timedelta(minutes=minutes * i)
                            for i in range(len(rows))], name="bar_start")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"],
                        index=idx)


# ── 2. optional stopping ─────────────────────────────────────────────────
@pytest.mark.parametrize("k_tp,k_sl,H", [(2.0, 1.0, 6), (1.0, 1.0, 6),
                                         (3.0, 1.5, 4), (1.0, 2.0, 2)])
@pytest.mark.parametrize("side", [LONG, SHORT])
def test_optional_stopping_mean_is_zero_under_h0(k_tp, k_sl, H, side):
    """Martingale prices, bars with exact Brownian-bridge extremes, the
    resolution engine of outcomes.py: E[P_tau / E - 1] = 0 within 3 SE for
    every choice of TP, SL and expiry."""
    n = 30_000
    S = 0.004
    o, h, lo, c = bridge_bars(n, np.full(H, S * S / H), m_fine=8,
                              seed=17 + H)
    E = o[:, 0]                                  # spread 0: E = O_{k+1}
    out = np.empty(n)
    reasons = {oc.TP: 0, oc.SL: 0, oc.EXPIRY: 0}
    for i in range(n):
        tp, sl = lv.barriers(E[i], side, k_tp * S, k_sl * S)
        t = oc.first_touch_arrays(o[i], h[i], lo[i], side, tp, sl)
        px = c[i, -1] if t is None else t.price
        reasons[oc.EXPIRY if t is None else t.reason] += 1
        out[i] = px / E[i] - 1.0
    se = out.std(ddof=1) / math.sqrt(n)
    assert abs(out.mean()) < 3.0 * se, (out.mean(), se)
    assert min(reasons.values()) > 0                  # all exits occur
    # the TP frequency agrees with the finite-horizon null too
    p = lv.p_tp_finite(k_tp * S, k_sl * S, S * S, side)
    f = reasons[oc.TP] / n
    assert abs(f - p) < 3.0 * math.sqrt(p * (1 - p) / n), (f, p)


# ── 4. outcomes ──────────────────────────────────────────────────────────
def test_gap_beyond_the_barrier_exits_at_the_open():
    bars = frame([(100, 100.2, 99.9, 100.1), (98.0, 98.5, 97.5, 98.2)])
    t = oc.first_touch(bars, LONG, tp=101.0, sl=99.0)
    assert (t.reason, t.price, t.index, t.gap) == (oc.SL, 98.0, 1, True)
    t = oc.first_touch(frame([(100, 100.2, 99.9, 100.1),
                              (102.0, 102.5, 101.5, 102.2)]),
                       LONG, tp=101.0, sl=99.0)
    assert (t.reason, t.price, t.gap) == (oc.TP, 102.0, True)
    t = oc.first_touch(frame([(100, 100.2, 99.9, 100.1),
                              (98.0, 98.5, 97.5, 98.2)]),
                       SHORT, tp=99.0, sl=101.0)
    assert (t.reason, t.price, t.gap) == (oc.TP, 98.0, True)
    t = oc.first_touch(frame([(100, 100.2, 99.9, 100.1),
                              (102.0, 102.5, 101.5, 102.2)]),
                       SHORT, tp=99.0, sl=101.0)
    assert (t.reason, t.price, t.gap) == (oc.SL, 102.0, True)


@pytest.mark.parametrize("side,tp,sl", [(LONG, 101.0, 99.0),
                                        (SHORT, 99.0, 101.0)])
def test_both_barriers_in_one_bar_is_ambiguous_and_resolved_as_sl(side, tp,
                                                                  sl):
    bars = frame([(100, 100.3, 99.8, 100.0), (100, 101.5, 98.5, 100.0)])
    t = oc.first_touch(bars, side, tp, sl)
    assert t.ambiguous and t.reason == oc.SL and t.price == sl
    assert t.optimistic_reason == oc.TP and t.optimistic_price == tp
    o = oc.outcome_of(t, bars, side, 100.0, 0.01, 0.0, 0.0, 10_000, "5m")
    assert o.tp_hit == 0 and o.ambiguous
    assert o.optimistic_ret_net_log > 0 > o.ret_net_log


def test_time_exit_at_the_close_of_bar_k_plus_h():
    rows = [(100, 100.4, 99.7, 100.1), (100.1, 100.5, 99.8, 100.3),
            (100.3, 100.6, 99.9, 100.2)]
    bars = frame(rows)
    t = oc.resolve_window(bars, list(bars.index), LONG, 101.0, 99.0)
    assert (t.reason, t.price, t.index) == (oc.EXPIRY, 100.2, 2)
    # an incomplete window stays open, a touch in the prefix is final
    assert oc.resolve_window(bars.iloc[:2], list(bars.index), LONG, 101.0,
                             99.0) is None
    gap = bars.drop(bars.index[1])
    assert oc.resolve_window(gap, list(bars.index), LONG, 101.0, 99.0) \
        is None
    t = oc.resolve_window(bars.iloc[:2], list(bars.index), LONG, 100.45,
                          99.0)
    assert (t.reason, t.index) == (oc.TP, 1)


def test_no_position_survives_the_close():
    from agent.nyse import NY, session_close
    for day in ("2026-03-02", "2026-11-27"):             # regular, half day
        d = pd.Timestamp(day).date()
        op = pd.Timestamp(f"{day} 09:30", tz=NY).tz_convert("UTC")
        cl = pd.Timestamp(session_close(d)).tz_convert("UTC")
        for minutes in (5, 15):
            n_b = int((cl - op).total_seconds() // (60 * minutes))
            for k in range(1, n_b):
                H = lv.horizon_bars(k, n_b, 6)
                st = oc.window_starts(op, cl, minutes, k, H)
                end = min(st[-1] + pd.Timedelta(minutes=minutes), cl)
                assert end <= cl and len(st) == H
            with pytest.raises(ValueError):
                oc.window_starts(op, cl, minutes, n_b - 1, 3)


def test_resolution_uses_1m_bars_when_present():
    coarse = frame([(100, 100.4, 99.7, 100.1), (100.1, 100.5, 99.8, 100.3)])
    starts = list(coarse.index)
    end = starts[-1] + pd.Timedelta(minutes=5)
    fine = frame([(100, 100.1, 99.95, 100.05)] * 10, minutes=1)
    bars, st, label = oc.pick_resolution_bars(coarse, starts, 5, end, fine,
                                              1, "5m")
    assert label == "1m" and len(st) == 10 and bars is fine
    # 1m with a hole before the coarse coverage ends -> back to 5m
    holed = fine.drop(fine.index[3])
    _b, st, label = oc.pick_resolution_bars(coarse, starts, 5, end, holed,
                                            1, "5m")
    assert label == "5m" and st == starts
    _b, _s, label = oc.pick_resolution_bars(coarse, starts, 5, end, None,
                                            1, "5m")
    assert label == "5m"
    # same outcome resolution at 1m: the touch is found inside bar 2
    fine2 = frame([(100, 100.1, 99.95, 100.05)] * 7 +
                  [(100.05, 100.6, 100.0, 100.5)] * 3, minutes=1)
    b, st, label = oc.pick_resolution_bars(coarse, starts, 5, end, fine2, 1,
                                           "5m")
    t = oc.resolve_window(b, st, LONG, 100.55, 99.0)
    assert label == "1m" and t.reason == oc.TP and t.index == 7


def test_net_returns_and_r_multiple():
    m = oc.net_returns(LONG, 100.0, 101.0, 2e-4, 3.0, 10_000)
    assert m["ret_net_simple"] == pytest.approx(101 * (1 - 1e-4) / 100 - 1
                                                - 6e-4)
    assert m["ret_net_log"] == pytest.approx(math.log1p(m["ret_net_simple"]))
    s = oc.net_returns(SHORT, 100.0, 99.0, 2e-4, 3.0, 10_000)
    assert s["ret_net_simple"] == pytest.approx(1 - 99 * (1 + 1e-4) / 100 -
                                                6e-4)
    bars = frame([(100, 101.2, 99.9, 101.0)])
    t = oc.first_touch(bars, LONG, 101.0, 99.0)
    o = oc.outcome_of(t, bars, LONG, 100.0, 0.01, 2e-4, 3.0, 10_000, "5m")
    assert o.r_multiple == pytest.approx(o.ret_net_log / 0.01)
    assert o.tp_hit == 1 and o.bars_used == "5m"


# ── 5. statistics ────────────────────────────────────────────────────────
def test_poisson_binomial_equals_direct_convolution():
    rng = np.random.default_rng(4)
    p = rng.uniform(0.01, 0.6, 40)
    conv = np.array([1.0])
    for q in p:
        conv = np.convolve(conv, [1 - q, q])
    assert np.allclose(oc.poisson_binomial_pmf(p), conv, atol=1e-15,
                       rtol=1e-10)
    # brute force on a small case
    small = p[:10]
    brute = np.zeros(11)
    for bits in itertools.product((0, 1), repeat=10):
        brute[sum(bits)] += np.prod([q if b else 1 - q
                                     for q, b in zip(small, bits)])
    assert np.allclose(oc.poisson_binomial_pmf(small), brute, atol=1e-15)
    # identical p: the binomial
    assert np.allclose(oc.poisson_binomial_pmf([0.3] * 25),
                       binom.pmf(np.arange(26), 25, 0.3), atol=1e-14)
    pv = oc.poisson_binomial_pvalues(7, [0.3] * 25)
    assert pv["p_exact"] == pytest.approx(binom.sf(6, 25, 0.3), rel=1e-12)


def test_pvalues_are_uniform_under_h0():
    rng = np.random.default_rng(8)
    rand, exact = [], []
    for _ in range(3000):
        p = rng.uniform(0.02, 0.5, 40)
        x = int((rng.random(40) < p).sum())
        pv = oc.poisson_binomial_pvalues(x, p, u=rng.random())
        rand.append(pv["p_randomized"])
        exact.append(pv["p_exact"])
    assert kstest(rand, "uniform").pvalue > 0.01
    # the exact (non-randomised) test is conservative
    assert np.mean(np.asarray(exact) <= 0.05) <= 0.05 + 3 * math.sqrt(
        0.05 * 0.95 / 3000)


def test_forward_stats_threshold_and_content():
    rng = np.random.default_rng(1)
    rows = [{"tp_hit": int(rng.random() < 0.3), "p_tp_T": 0.3,
             "ret_net_log": float(rng.normal(-5e-4, 3e-3)),
             "ambiguous": False} for _ in range(45)]
    small = oc.forward_stats(rows[:29])
    assert small["status"] == "insufficient_sample" and small["n"] == 29
    assert "tp_test" not in small and "net_return_bps" not in small
    full = oc.forward_stats(rows)
    assert full["status"] == "ok"
    tt = full["tp_test"]
    assert tt["method"] == "exact_poisson_binomial"
    assert tt["z"] == pytest.approx((tt["tp"] - 45 * 0.3) /
                                    math.sqrt(45 * 0.3 * 0.7))
    nr = full["net_return_bps"]
    from agent.report import hac_lag
    assert nr["lag"] == hac_lag(45) and nr["se_hac"] > 0
    big = oc.tp_frequency_test([1, 0] * 300, [0.5] * 600)
    assert big["method"] == "normal" and big["p_value"] == \
        pytest.approx(0.5, abs=1e-12)
