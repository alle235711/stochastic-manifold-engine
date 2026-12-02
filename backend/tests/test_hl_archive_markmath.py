"""Pure maths of the mark bracket against analytic truth: irregular-step EMA, weighted median with missing sources, premium constraint,
sync alignment, max_gap thresholds."""
import numpy as np
import pytest

from research.datakit.hyperliquid_archive import markmath as mm

TAU = 150.0


def test_ema_step_response_is_exact_on_a_regular_grid():
    t = np.arange(0, 1200, 60.0)
    s = mm.ema_irregular(t, np.ones_like(t), init=0.0)
    # first sample at t = 0 has dt = 0 (alpha 0): the state starts moving at the next sample
    expected = 1 - np.exp(-t / TAU)
    assert s == pytest.approx(expected, abs=1e-12)


def test_ema_is_exact_on_an_irregular_grid_semigroup():
    # constant input 1 from state 0: after total time T the state is 1 - exp(-T/tau), WHATEVER the partition of T
    for steps in ([30, 90, 20, 10], [150], [1, 1, 1, 147], [75, 75]):
        t = np.concatenate([[0.0], np.cumsum(steps)])
        s = mm.ema_irregular(t, np.ones_like(t), init=0.0)
        assert s[-1] == pytest.approx(1 - np.exp(-sum(steps) / TAU), abs=1e-12)


def test_ema_alpha_formula_and_nan_samples_carry_the_state():
    t = np.array([0.0, 60.0, 120.0, 300.0])
    x = np.array([2.0, 4.0, np.nan, 10.0])
    s = mm.ema_irregular(t, x)  # first valid sample is the state
    a1 = 1 - np.exp(-60 / TAU)
    a3 = 1 - np.exp(-240 / TAU)  # dt measured from the last VALID sample (t = 60), not from the NaN row
    assert s[0] == 2.0 and s[1] == pytest.approx(2 + a1 * 2) and s[2] == s[1]
    assert s[3] == pytest.approx(s[1] + a3 * (10 - s[1]))
    assert np.isnan(mm.ema_irregular(t, np.array([np.nan, np.nan, 1.0, 1.0]))[0])
    with pytest.raises(ValueError):
        mm.ema_irregular(np.array([5.0, 1.0]), np.array([1.0, 1.0]))


def test_docs_ema_has_the_same_steady_state_and_a_different_transient():
    t = np.arange(0, 6000, 60.0)
    a = mm.ema_irregular(t, np.ones_like(t))
    b = mm.ema_hl_doc(t, np.ones_like(t))
    assert a[-1] == pytest.approx(1.0) and b[-1] == pytest.approx(1.0)
    step = np.concatenate([np.zeros(10), np.ones(100)])
    ta = np.arange(0, 60.0 * step.size, 60.0)
    d = np.abs(mm.ema_irregular(ta, step) - mm.ema_hl_doc(ta, step))
    assert d.max() > 0 and d[-1] < 1e-3  # they differ in the transient, agree once it is over


def test_weighted_median_renormalises_with_missing_components():
    w = np.array([3.0, 2.0, 2.0])  # binance, okx, bybit
    v = np.array([100.0, 90.0, 110.0])
    assert mm.weighted_median(v, w) == 100.0                                   # three sources: the middle value
    assert mm.weighted_median(np.array([100.0, np.nan, 110.0]), w) == 100.0    # binance (3) outweighs bybit (2)
    assert mm.weighted_median(np.array([np.nan, 90.0, 110.0]), w) == 100.0     # 2 vs 2: exact half -> midpoint
    assert mm.weighted_median(np.array([np.nan, np.nan, 110.0]), w) == 110.0   # one source left
    assert np.isnan(mm.weighted_median(np.full(3, np.nan), w))
    assert mm.weighted_median(np.array([90.0, 100.0, 110.0]), np.array([3.0, 2.0, 2.0])) == 100.0
    assert mm.weighted_median(np.array([120.0, 100.0, 110.0]), np.array([3.0, 2.0, 2.0])) == 110.0  # heavy source on top: middle value


def test_weighted_median_rows_reports_sources_and_raw_total_weight():
    V = np.array([[100.0, 90.0, 110.0], [100.0, np.nan, 110.0], [np.nan, np.nan, np.nan], [np.nan, 90.0, np.nan]])
    med, used, tot = mm.weighted_median_rows(V, np.array([3.0, 2.0, 2.0]))
    assert med[:2].tolist() == [100.0, 100.0] and np.isnan(med[2]) and med[3] == 90.0
    assert used.sum(axis=1).tolist() == [3, 2, 0, 1] and tot.tolist() == [7.0, 5.0, 0.0, 2.0]


def test_median3_and_the_two_of_three_rule():
    c1 = np.array([1.0, 9.0, 5.0, np.nan])
    c2 = np.array([2.0, 1.0, 7.0, 2.0])
    c3 = np.array([3.0, 5.0, np.nan, np.nan])
    e30 = np.array([0.0, 0.0, 6.0, 0.0])
    assert mm.median3(c1, c2, c3).tolist()[:2] == [2.0, 5.0] and np.isnan(mm.median3(c1, c2, c3)[2])
    out = mm.median3(c1, c2, c3, ema30_c2=e30)
    assert out[2] == 6.0  # exactly two inputs (5, 7) + EMA30(C2) = 6 -> median 6
    assert np.isnan(out[3])  # fewer than two inputs: nothing


def test_premium_is_used_as_an_hourly_integral_constraint():
    hour = np.repeat([10, 11, 12, 13, 14, 15], 60)
    x = np.zeros(360)
    x[:60] = -0.10          # hour 10: CEX basis -10 % all hour, premium -5 %  -> lambda = 0.5
    x[60:120] = -0.10       # hour 11: same basis, premium ~ 0               -> no sustained dislocation
    x[120:180] = +0.05      # hour 12: stress of the OPPOSITE sign of the premium  -> the premium itself
    x[180:240] = -0.02      # hour 13: premium -20 % but the bar only allows -10 %  -> pinned
    x[240:300] = np.nan     # hour 14: no CEX data at all
    x[300:] = -0.1          # hour 15: no premium row
    prem = {10: -0.05, 11: -1e-9, 12: -0.03, 13: -0.20, 14: -0.04}
    lo = np.full(360, -np.inf)
    lo[180:240] = -0.10
    d, st, lam = mm.premium_constrained_deviation(x, hour, prem, lo=lo)
    assert d[:60].mean() == pytest.approx(-0.05) and st[0] == 0 and lam[10] == pytest.approx(0.5)  # hourly mean of d^ equals the premium
    assert abs(d[60:120]).max() < 1e-7 and st[60] == 0                                             # premium ~ 0 -> no sustained dislocation
    assert d[120:180].tolist() == [-0.03] * 60 and st[120] == 1                                     # opposite sign -> the premium itself
    assert (d[180:240] == -0.10).all() and st[180] == 3 and lam[13] == float("inf")                # pinned at the HL bar, flat floor at the bound
    assert (d[240:300] == -0.04).all() and st[240] == 1                                             # premium alone when there is no CEX shape
    assert (st[300:] == 2).all() and (d[300:] == 0).all()                                           # no premium row -> flagged, zero


def test_a_spike_is_scaled_until_the_hourly_mean_hits_the_premium_and_clipped_at_the_bar():
    hour = np.repeat([1], 60)
    x = np.zeros(60)
    x[10:16] = -0.20                                   # six stressed minutes
    d, st, lam = mm.premium_constrained_deviation(x, hour, {1: -0.005}, lo=np.full(60, -0.10))
    assert st[0] == 0 and lam[1] == pytest.approx(0.25) and d[10:16].tolist() == pytest.approx([-0.05] * 6) and d.mean() == pytest.approx(-0.005)
    d2, st2, _ = mm.premium_constrained_deviation(x, hour, {1: -0.008}, lo=np.full(60, -0.10))
    assert st2[0] == 0 and d2.mean() == pytest.approx(-0.008) and d2.min() > -0.10   # still below the bound
    d3, st3, _ = mm.premium_constrained_deviation(x, hour, {1: -0.0099}, lo=np.full(60, -0.10))
    assert st3[0] == 0 and d3.min() == pytest.approx(-0.099) and d3.mean() == pytest.approx(-0.0099)  # six minutes at 99 % of the bound
    d4, st4, lam4 = mm.premium_constrained_deviation(x, hour, {1: -0.02}, lo=np.full(60, -0.10))  # beyond the 6 x 10 % = -0.01 achievable
    assert st4[0] == 3 and d4.mean() <= -0.02 + 1e-12 and np.isinf(lam4[1])
    du, stu, lamu = mm.premium_constrained_deviation(x, hour, {1: -0.02})                         # without a bound the root always exists
    assert stu[0] == 0 and du.mean() == pytest.approx(-0.02) and np.isfinite(lamu[1])
    dp, stp, _ = mm.premium_constrained_deviation(-x, hour, {1: 0.005}, hi=np.full(60, 0.10))      # squeezes: the mirror image
    assert stp[0] == 0 and dp.mean() == pytest.approx(0.005)


def test_premium_is_never_inverted_into_a_price():
    # source-level guard: the forbidden shortcut perp / (1 + premium) does not appear in the maths or the grid code
    from pathlib import Path

    for name in ("markmath.py", "grid.py", "derive.py"):
        text = (Path(mm.__file__).parent / name).read_text()
        assert "/ (1 + premium" not in text and "/ (1.0 + premium" not in text and "/(1+premium" not in text


def test_dislocation_duration_bound():
    short = mm.dislocation_duration_bound(0.0002, 0.20)
    long = mm.dislocation_duration_bound(0.19, 0.20)
    assert short["rho"] == pytest.approx(0.001) and short["min_duration_s"] == pytest.approx(3.6)
    assert long["rho"] == pytest.approx(0.95) and long["min_duration_s"] == pytest.approx(3420.0)
    assert mm.dislocation_duration_bound(0.5, 0.2)["min_duration_s"] == 3600.0  # capped at the hour
    assert np.isnan(mm.dislocation_duration_bound(0.1, 0.0)["rho"]) and np.isnan(mm.dislocation_duration_bound(np.nan, 0.1)["rho"])


def test_sync_gate_shape_and_pess_sync_analytic_values():
    ts = np.arange(0, 3600_000, 60_000, dtype=np.int64)
    t_star = 1_200_000  # minute 20
    g = mm.sync_gate(ts, t_star)
    assert (g[:18] == 0).all() and (g[18:23] == 1).all()                      # [t*-2, t*+2] minutes
    assert g[23] == pytest.approx(np.exp(-60 / TAU)) and g[30] == pytest.approx(np.exp(-(8 * 60) / TAU))
    base = np.full(ts.size, 100.0)
    p = mm.pess_sync(base, 80.0, g)
    assert p[:18].tolist() == [100.0] * 18 and p[20] == 80.0
    assert p[25] == pytest.approx(100 - 20 * np.exp(-(3 * 60) / TAU))
    assert mm.pess_sync(base, 120.0, g).tolist() == base.tolist()             # an HL low above the base never raises the mark
    assert np.isnan(mm.pess_sync(base, np.nan, g)).all()


def test_bracket_ordering_and_nan_propagation():
    bar, sync, mid, opt = mm.enforce_bracket(np.array([90.0, 99.0, np.nan]), np.array([95.0, 98.0, 80.0]), np.array([97.0, 96.0, 99.0]), np.array([100.0, 95.0, 100.0]))
    assert (bar <= sync + 1e-15)[:2].all() and (sync <= mid)[:2].all() and (mid <= opt).all()
    assert bar.tolist()[:2] == [90.0, 95.0] and mid.tolist() == [97.0, 95.0, 99.0]
    assert np.isnan(bar[2]) and sync[2] == 80.0


def test_max_gap_thresholds_are_nested_and_carry_exactly_that_long():
    x = np.array([1.0, np.nan, np.nan, np.nan, np.nan, 2.0, np.nan, 3.0])
    g0, g1, g3 = (mm.carry_forward(x, g) for g in (0, 1, 3))
    assert np.array_equal(g0, x, equal_nan=True)
    assert g1[:6].tolist()[:2] == [1.0, 1.0] and np.isnan(g1[2])                  # one minute of carry only
    assert g3[1:4].tolist() == [1.0, 1.0, 1.0] and np.isnan(g3[4])                # three minutes, the fourth stays missing
    assert g1[6] == 2.0 and g3[6] == 2.0
    age = mm.gap_ages(np.isfinite(x))
    assert age.tolist() == [0, 1, 2, 3, 4, 0, 1, 0] and np.isinf(mm.gap_ages(np.array([False, True]))[0])
    # nesting: whatever is finite under g0 is finite under g1, and under g1 under g3, with the same values
    for a, b in ((g0, g1), (g1, g3)):
        m = np.isfinite(a)
        assert np.array_equal(a[m], b[m]) and np.isfinite(b[m]).all()
