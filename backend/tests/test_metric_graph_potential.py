"""
Phase 3 tests for the Corwin–Schultz illiquidity estimator and the potential
normalisation (models.metric_graph.potential).
"""

import numpy as np

from models.metric_graph.potential import (
    corwin_schultz_daily,
    corwin_schultz_illiquidity,
    normalized_potential_weights,
    vertex_potential_values,
)

_DEN = 3.0 - 2.0 * np.sqrt(2.0)


def _ref_pair(H0, L0, C0, H1, L1):
    """Reference CS spread for one pair, with the overnight adjustment."""
    if L1 > C0:
        H1, L1 = H1 - (L1 - C0), C0
    elif H1 < C0:
        H1, L1 = C0, L1 + (C0 - H1)
    beta = np.log(H0 / L0) ** 2 + np.log(H1 / L1) ** 2
    gamma = np.log(max(H0, H1) / min(L0, L1)) ** 2
    alpha = (np.sqrt(2 * beta) - np.sqrt(beta)) / _DEN - np.sqrt(gamma / _DEN)
    S = 2 * (np.exp(alpha) - 1) / (1 + np.exp(alpha))
    return max(S, 0.0)


def test_spread_increases_with_injected_spread():
    rng = np.random.default_rng(1)
    T = 250
    mid = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, T)))
    Ds = []
    for s in (0.001, 0.01, 0.03, 0.06):
        half = mid * s / 2
        high, low = mid + half, mid - half
        close = mid + rng.normal(0, mid * 0.0005, T)
        Ds.append(corwin_schultz_illiquidity(high, low, close))
    assert all(a < b for a, b in zip(Ds, Ds[1:])), Ds


def test_negative_spread_clipped_to_zero():
    # a continuous 2-day up-move (no overnight gap) makes the 2-day range γ
    # exceed the summed intraday ranges β → raw α < 0 → S must clip to 0.
    high = np.array([100.5, 102.5])
    low = np.array([98.0, 100.0])
    close = np.array([100.0, 102.0])
    assert _ref_pair(100.5, 98.0, 100.0, 102.5, 100.0) == 0.0    # reference is negative→0
    S = corwin_schultz_daily(high, low, close)
    assert S[0] == 0.0
    assert np.all(S[np.isfinite(S)] >= 0.0)


def test_overnight_adjustment_gap_up_and_down():
    # gap up: L1 > C0
    up = corwin_schultz_daily([102.0, 110.0], [98.0, 105.0], [100.0, 107.0])[0]
    assert up == _ref_pair(102.0, 98.0, 100.0, 110.0, 105.0)
    # gap down: H1 < C0
    dn = corwin_schultz_daily([102.0, 95.0], [98.0, 90.0], [100.0, 92.0])[0]
    assert dn == _ref_pair(102.0, 98.0, 100.0, 95.0, 90.0)


def test_invalid_days_discarded():
    high = np.array([102.0, -1.0, 103.0, 104.0])   # bar 1 invalid (H<=0)
    low = np.array([98.0, 1.0, 99.0, 100.0])
    close = np.array([100.0, 100.0, 101.0, 102.0])
    S = corwin_schultz_daily(high, low, close)
    assert np.isnan(S[0]) and np.isnan(S[1])       # pairs (0,1) and (1,2) invalid
    assert np.isfinite(S[2])


def test_D_ref_when_median_is_zero():
    D = np.zeros(10)                                # perfectly liquid basket
    w = normalized_potential_weights(D, eps=0.05)
    assert w["D_ref"] == 1e-4                        # floored, not zero
    assert np.allclose(w["v_tilde"], 1.0)            # all equal → all 1


def test_v_tilde_in_unit_interval():
    rng = np.random.default_rng(0)
    D = rng.uniform(0, 0.05, 30)
    D[5] = 0.5                                       # one very illiquid name
    w = normalized_potential_weights(D)
    vt = w["v_tilde"]
    assert np.all(vt > 0) and np.all(vt <= 1.0)
    assert vt[5] == np.min(vt)                       # illiquid → smallest v (V∝1/D... )


def test_vertex_potential_scaling():
    vt = np.array([1.0, 0.5, 0.1])
    p = vertex_potential_values(vt, Lambda=2.0, L_bar=1.0)
    assert np.allclose(p, 2.0 * np.pi ** 2 * vt)
