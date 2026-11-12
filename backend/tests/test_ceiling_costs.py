"""
CEILING_THEORY §4.2 — the cost per unit of turnover from data: quotes, OHLC proxies, fees, markouts, informed
adverse selection (C2 Prop. 4.1) and its information bound (Prop. 4.12).
"""

import math

import numpy as np
import pytest
from scipy import stats as sps

from crypto.f1 import spread as f1_spread
from models.ceiling import costs as C


def test_half_spread_from_quotes_weights_and_dropped_rows():
    bid = [99.9, 100.0, 100.1, 101.0, 0.0, np.nan]
    ask = [100.1, 100.2, 100.3, 100.9, 1.0, 5.0]  # a crossed quote, a non-positive bid, a NaN
    r = C.half_spread_from_quotes(bid, ask)
    assert r["n"] == 3 and r["dropped"] == 3
    hs = np.array([0.2 / 200.0, 0.2 / 200.2, 0.2 / 200.4])
    assert r["mean"] == pytest.approx(hs.mean()) and r["median"] == pytest.approx(np.median(hs))
    w = C.half_spread_from_quotes(bid[:3], ask[:3], weights=[1.0, 0.0, 3.0])
    assert w["mean"] == pytest.approx((hs[0] + 3 * hs[2]) / 4)
    assert math.isnan(C.half_spread_from_quotes([2.0], [1.0])["mean"])
    with pytest.raises(C.CostInputError):
        C.half_spread_from_quotes([1.0, 2.0], [1.0])


def test_ohlc_proxies_agree_with_the_f1_module_and_recover_a_simulated_bounce():
    rng = np.random.default_rng(0)
    n, m = 600, 60
    mid = 100 * np.exp(np.cumsum(rng.normal(0, 0.0002, n * m)))
    px = mid * (1 + 0.001 * rng.choice([-1, 1], n * m))  # full spread 20 bp: bounce of +- 10 bp around the mid
    bars = px.reshape(n, m)
    h, lo, c = bars.max(axis=1), bars.min(axis=1), bars[:, -1]
    assert C.corwin_schultz(h, lo) == pytest.approx(float(np.nanmean(f1_spread.cs_pairs(h, lo))), rel=1e-12)
    ar = math.sqrt(max(float(np.nanmean(f1_spread.ar_pair_products(c, h, lo))), 0.0))
    assert C.abdi_ranaldo(c, h, lo) == pytest.approx(ar, rel=1e-12)
    r = C.ohlc_half_spread(c, h, lo)
    assert r["abdi_ranaldo"] == pytest.approx(0.002, rel=0.15)  # nearly unbiased on the bounce
    assert r["corwin_schultz"] == pytest.approx(0.002, rel=0.25)
    assert r["half_spread"] == pytest.approx(r["spread"] / 2) and 0.0007 < r["half_spread"] < 0.0013
    assert math.isnan(C.corwin_schultz([1.0], [1.0])) and math.isnan(C.abdi_ranaldo([1.0], [1.0], [1.0]))
    nan_bar = C.corwin_schultz([101, np.nan, 102, 103], [99, np.nan, 100, 101])
    assert np.isfinite(nan_bar)  # missing bars are skipped, not filled
    with pytest.raises(C.CostInputError):
        C.corwin_schultz([1.0, 2.0], [1.0])


def test_unknown_is_not_zero_and_the_pessimistic_rule():
    assert C.taker_cost(None, 0.0003) is None and C.taker_cost(0.0005, None) is None
    assert C.taker_cost(0.0005, float("nan")) is None
    assert C.taker_cost(0.0005, 0.0003) == pytest.approx(0.0008)
    assert C.maker_cost(None, 0.0002, -0.0001) is None and C.maker_cost(0.0002, None, -0.0001) is None
    assert C.maker_cost(0.0002, 0.0003, -0.0004) == pytest.approx(0.0003)  # fee − depth − markout
    assert C.maker_cost(0.0002, 0.0001, 0.0) == pytest.approx(0.0001)
    none = C.effective_cost(None, None)
    assert none["one_way"] is None and none["round_trip"] is None
    # taker only
    e = C.effective_cost(0.0008)
    assert e["mode"] == "taker" and e["one_way"] == pytest.approx(0.0008) and e["round_trip"] == pytest.approx(0.0016)
    # the passive cost replaces the taker cost only if measured and lower
    e = C.effective_cost(0.0008, 0.0003)
    assert e["mode"] == "passive" and e["one_way"] == pytest.approx(0.0003) and not e["negative_passive"]
    assert C.effective_cost(0.0008, 0.0012)["mode"] == "taker"
    # a negative passive cost is flagged and floored at 0 for the ceilings
    e = C.effective_cost(0.0008, -0.0002)
    assert e["mode"] == "passive" and e["one_way"] == 0.0 and e["negative_passive"]
    # passive only
    assert C.effective_cost(None, 0.0004)["one_way"] == pytest.approx(0.0004)
    with pytest.raises(C.CostInputError):
        C.taker_cost(0.0005, -0.1)


def test_informed_adverse_selection_is_the_truncated_normal_mean_and_exceeds_the_depth():
    rng = np.random.default_rng(1)
    sigma = 1.3e-4
    v = rng.normal(0.0, sigma, 4_000_000)  # V − F
    for depth in (0.0, 0.5e-4, 1e-4, 2e-4, 4e-4):
        hit = v < -depth
        mc = float(-v[hit].mean())
        assert C.informed_adverse_selection(depth, sigma) == pytest.approx(mc, rel=0.01)
        assert C.informed_adverse_selection(depth, sigma) > depth  # C2 Prop. 4.1: the gain per fill is negative
        assert C.informed_adverse_selection(depth, sigma) == pytest.approx(
            sigma * sps.norm.pdf(depth / sigma) / sps.norm.sf(depth / sigma), rel=1e-10)
    far = C.informed_adverse_selection(30 * sigma, sigma)  # far in the tail: no overflow, ~ depth + sigma^2/depth
    assert far == pytest.approx(30 * sigma + sigma / 30, rel=1e-3)
    with pytest.raises(C.CostInputError):
        C.informed_adverse_selection(1e-4, 0.0)


def test_passive_cost_in_the_lag_model():
    fee, depth, sig, lag = 2e-4, 3e-4, 1.3e-4, 1.0
    full = C.passive_cost_lag_model(fee, depth, sig, lag, 1.0)
    assert full == pytest.approx(fee - depth + C.informed_adverse_selection(depth, sig * math.sqrt(lag)))
    assert full > fee  # against informed flow only, the passive cost exceeds the fee (Prop. 4.1)
    assert C.passive_cost_lag_model(fee, depth, sig, lag, 0.0) == pytest.approx(fee - depth)  # uninformed flow only
    assert C.passive_cost_lag_model(fee, depth, sig, 0.25, 1.0) < full  # a faster quoter faces less adverse selection
    with pytest.raises(C.CostInputError):
        C.passive_cost_lag_model(fee, depth, sig, 0.0, 0.5)


def test_adverse_selection_is_bounded_by_the_information_the_fill_carries():
    """Prop. 4.12: |a| <= sqrt(2 v I(F; r) / phi), with F = 1{r < −t} a deterministic function of r."""
    sigma = 1.0
    for t in (0.0, 0.5, 1.0, 2.0, 3.0):
        phi = sps.norm.sf(t / sigma)
        a = sigma * sps.norm.pdf(t / sigma) / phi  # |E[r | F = 1]| (the unconditional mean is 0)
        info = -phi * math.log(phi) - (1 - phi) * math.log1p(-phi)  # I(F; r) = H(F)
        assert a <= C.adverse_selection_bound(sigma**2, info, phi) + 1e-12
    # a fill that carries no information has no adverse selection
    assert C.adverse_selection_bound(1.0, 0.0, 0.3) == 0.0
    with pytest.raises(C.CostInputError):
        C.adverse_selection_bound(1.0, 0.1, 0.0)


def test_markout_summary_sign_convention():
    side = np.array([1, 1, -1, -1])
    m0 = np.array([100.0, 100.0, 100.0, 100.0])
    m1 = np.array([100.1, 99.9, 99.9, 100.1])  # bought then rose / fell; sold then fell / rose
    r = C.markout_summary(side, m0, m1)
    assert r["mean"] == pytest.approx(0.0, abs=1e-15) and r["n"] == 4
    adverse = C.markout_summary([1, 1, -1, -1], m0, [99.9, 99.9, 100.1, 100.1])  # always moves against us
    assert adverse["mean"] == pytest.approx(-1e-3)
    assert C.markout_summary([1], [np.nan], [1.0])["n"] == 0.0
    with pytest.raises(C.CostInputError):
        C.markout_summary([1, 1], [1.0], [1.0, 1.0])
