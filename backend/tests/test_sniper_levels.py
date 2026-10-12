"""Intraday Sniper signals: null probabilities, levels and causality of the
volatility state (agent/sniper/levels.py; spec §3.1-§3.4; tests 1 and 3)."""

import math

import numpy as np
import pytest

from agent.sniper import levels as lv
from agent.sniper.levels import LONG, SHORT
from sniper_signal_helpers import mc_exit

AB = [(2.0, 1.0), (1.0, 1.0), (0.5, 1.5), (3.0, 0.7)]


# ── 1. null probabilities ────────────────────────────────────────────────
@pytest.mark.parametrize("a,b", [(2.0, 1.0), (1.0, 2.0)])
@pytest.mark.parametrize("side", [LONG, SHORT])
def test_p_inf_matches_monte_carlo(a, b, side):
    """Unit horizon scale (S = 1): the drift -1/2 moves P far from the
    driftless value, so the scale function is really tested."""
    lo, u = (-b, a) if side == LONG else (-a, b)
    L = u - lo
    pu, seu, pl, sel = mc_exit(lo, u, 25.0 * L * L, n=40_000, m=6000,
                               seed=11)
    assert pu + pl == pytest.approx(1.0, abs=1e-4)      # all absorbed
    p_hat, se = (pu, seu) if side == LONG else (pl, sel)
    p = lv.p_tp_infinite(a, b, side)
    assert abs(p_hat - p) < 3.0 * se, (p_hat, p, se)


@pytest.mark.parametrize("S", [0.003, 0.05, 1.0])
@pytest.mark.parametrize("a_k,b_k", AB)
def test_martingale_identity(S, a_k, b_k):
    a, b = a_k * S, b_k * S
    p = lv.p_tp_infinite(a, b, LONG)
    assert abs(p * math.expm1(a) + (1 - p) * math.expm1(-b)) < 1e-12
    q = lv.p_tp_infinite(a, b, SHORT)
    assert abs(q * math.expm1(-a) + (1 - q) * math.expm1(b)) < 1e-12


@pytest.mark.parametrize("a,b", AB)
@pytest.mark.parametrize("T", [0.3, 1.0, 4.0, math.inf])
def test_long_short_symmetry(a, b, T):
    # reflection x -> -x maps SHORT under drift -1/2 to LONG under +1/2
    short = lv.exit_probabilities(a, b, T, SHORT, mu=-0.5)
    mirror = lv.exit_probabilities(a, b, T, LONG, mu=+0.5)
    assert np.allclose(short, mirror, atol=1e-13, rtol=0)
    # driftless: the two sides coincide
    assert np.allclose(lv.exit_probabilities(a, b, T, LONG, mu=0.0),
                       lv.exit_probabilities(a, b, T, SHORT, mu=0.0),
                       atol=1e-13, rtol=0)


@pytest.mark.parametrize("S", [0.003, 1.0])
@pytest.mark.parametrize("a_k,b_k", AB)
@pytest.mark.parametrize("side", [LONG, SHORT])
def test_finite_horizon_limits(S, a_k, b_k, side):
    a, b = a_k * S, b_k * S
    L2 = (a + b) ** 2
    p_inf = lv.p_tp_infinite(a, b, side)
    # T -> infinity
    assert abs(lv.p_tp_finite(a, b, 1e3 * L2, side) - p_inf) < 1e-12
    assert lv.exit_probabilities(a, b, math.inf, side)[0] == \
        pytest.approx(p_inf, abs=1e-15)
    # T -> 0 and monotonicity in T
    assert lv.p_tp_finite(a, b, 1e-4 * L2, side) < 1e-12
    Ts = L2 * np.array([0.01, 0.05, 0.1, 0.3, 1.0, 3.0, 10.0])
    ps = [lv.exit_probabilities(a, b, T, side) for T in Ts]
    tp = [p[0] for p in ps]
    sl = [p[1] for p in ps]
    assert all(x <= y + 1e-15 for x, y in zip(tp, tp[1:]))
    assert all(x <= y + 1e-15 for x, y in zip(sl, sl[1:]))
    assert all(abs(sum(p) - 1.0) < 1e-12 and min(p) >= 0 for p in ps)


@pytest.mark.parametrize("S,a_k,b_k,T_k", [
    (1.0, 2.0, 1.0, 1.0),          # strong drift
    (1.0, 1.0, 1.0, 0.5),
    (0.003, 2.0, 1.0, 1.0),        # the default signal: T = S^2
    (0.003, 1.0, 2.0, 2.0),
])
@pytest.mark.parametrize("side", [LONG, SHORT])
def test_finite_horizon_series_matches_monte_carlo(S, a_k, b_k, T_k, side):
    a, b, T = a_k * S, b_k * S, T_k * S * S
    lo, u = (-b, a) if side == LONG else (-a, b)
    pu, seu, pl, sel = mc_exit(lo, u, T, n=60_000, m=400, seed=5)
    p_tp, p_sl, _ = lv.exit_probabilities(a, b, T, side)
    tp_hat, tp_se = (pu, seu) if side == LONG else (pl, sel)
    sl_hat, sl_se = (pl, sel) if side == LONG else (pu, seu)
    assert abs(tp_hat - p_tp) < 3.0 * tp_se, (tp_hat, p_tp, tp_se)
    assert abs(sl_hat - p_sl) < 3.0 * sl_se, (sl_hat, p_sl, sl_se)


def test_h0_expected_net_is_minus_the_round_trip_cost():
    s, c, N = 5e-4, 3.3, 10_000.0
    for side in (LONG, SHORT):
        ev = lv.h0_expected_net(side, s, c, N)
        assert ev == pytest.approx(-(s + 2 * c / N), rel=1e-3)
        assert ev < 0
    assert lv.h0_expected_net(LONG, 0.0, 0.0, N) == 0.0
    assert lv.h0_expected_net(LONG, s, None, N) is None


# ── levels ───────────────────────────────────────────────────────────────
def test_levels_formulas():
    v = np.full(78, 1 / 78)
    vol = lv.VolState("2026-01-05", 78, tuple(v), 4e-4, (), ())
    L = lv.make_levels(LONG, 70, 78, 100.0, vol, 2.0, 1.0, 6)
    assert L.H == 6 and L.rr == 2.0
    S = math.sqrt(4e-4 * 6 / 78)
    assert L.S == pytest.approx(S, rel=1e-12)
    assert L.tp_ref == pytest.approx(100 * math.exp(2 * S))
    assert L.sl_ref == pytest.approx(100 * math.exp(-S))
    L2 = lv.make_levels(SHORT, 75, 78, 100.0, vol, 2.0, 1.0, 6)
    assert L2.H == 3                       # bars up to the last one
    assert L2.tp_ref < 100 < L2.sl_ref
    assert lv.entry_price(100, LONG, 2e-4) == pytest.approx(100.01)
    assert lv.entry_price(100, SHORT, 2e-4) == pytest.approx(99.99)
    assert lv.p_tp_infinite(L.a, L.b, LONG) == pytest.approx(L.p_tp_inf)
    assert 0 < L.p_tp_T < L.p_tp_inf


@pytest.mark.parametrize("rule,z,s0,expect", [
    ("breakout_z", 2.0, None, LONG), ("breakout_z", -2.1, None, SHORT),
    ("breakout_z", 1.99, None, None), ("reversion_z", -2.0, None, LONG),
    ("reversion_z", 2.5, None, SHORT), ("reversion_z", 0.0, None, None),
    ("s0_filter", 5.0, True, LONG), ("s0_filter", -5.0, False, None),
    ("s0_filter", None, None, None), ("breakout_z", float("nan"), None,
                                      None),
])
def test_direction_rules(rule, z, s0, expect):
    assert lv.direction(rule, z, 2.0, s0) == expect


def test_unknown_rule_is_rejected():
    with pytest.raises(ValueError):
        lv.direction("momentum", 3.0, 2.0)


# ── 3. causality of the volatility state ─────────────────────────────────
def _history(n_sessions, n_b=26, seed=3):
    rng = np.random.default_rng(seed)
    prof = np.linspace(2.0, 1.0, n_b) ** 2
    prof /= prof.sum()
    out = []
    for i in range(n_sessions):
        s = f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}"
        sig = 0.01 * (1 + 0.3 * math.sin(i / 5))
        out.append((s, sig * np.sqrt(prof) * rng.standard_normal(n_b)))
    return out


def test_profile_and_sigma_ignore_the_future_bit_for_bit():
    hist = _history(60)
    t = hist[45][0]
    base = lv.vol_state(t, hist, 26)
    perturbed = [(s, r if s < t else r * 7.0 + 0.01) for s, r in hist]
    alt = lv.vol_state(t, perturbed, 26)
    assert alt == base                              # dataclass equality
    assert alt.sigma2 == base.sigma2 and alt.v == base.v
    assert base.ewma_sessions[-1] < t and len(base.ewma_sessions) == 40
    assert base.profile_sessions == tuple(s for s, _ in hist[25:45])
    assert abs(sum(base.v) - 1.0) < 1e-12


def test_score_ignores_later_bars():
    rng = np.random.default_rng(0)
    o = 100 * np.exp(np.cumsum(rng.normal(0, 1e-3, 26)))
    c = o * np.exp(rng.normal(0, 1e-3, 26))
    V = np.cumsum(np.full(26, 1 / 26))
    k = 9
    z = lv.score(c[k - 1], o[0], 1e-4, V[k - 1])
    c2 = c.copy()
    c2[k:] *= 1.5
    assert lv.score(c2[k - 1], o[0], 1e-4, V[k - 1]) == z
    assert z == math.log(c[k - 1] / o[0]) / math.sqrt(1e-4 * V[k - 1])


def test_profile_definition_and_degeneracy():
    R = np.array([[1.0, 2.0, 0.5], [0.5, 1.0, 1.0]])
    v = lv.intraday_profile(R)
    num = (R ** 2).sum(axis=0)
    assert np.allclose(v, num / num.sum(), atol=0, rtol=1e-15)
    with pytest.raises(ValueError):
        lv.intraday_profile([[1.0, 0.0], [2.0, 0.0]])
    assert lv.weighted_rv([1.0, 2.0], [0.5, 0.5]) == pytest.approx(5.0)
    rv = list(range(1, 13))
    s = float(np.mean(rv[:10]))
    for x in rv[10:]:
        s = 0.94 * s + 0.06 * x
    assert lv.ewma_forecast(rv) == pytest.approx(s, rel=1e-15)
    with pytest.raises(ValueError):
        lv.ewma_forecast(rv[:9])
    with pytest.raises(ValueError):
        lv.vol_state("2026-01-02", _history(10), 26)


def test_session_returns_exclude_the_overnight_gap():
    r = lv.session_returns([10.0, 11.0, 12.0], [10.5, 11.5, 12.5])
    assert r[0] == pytest.approx(math.log(10.5 / 10.0))
    assert r[1] == pytest.approx(math.log(11.5 / 10.5))
    assert r[2] == pytest.approx(math.log(12.5 / 11.5))
