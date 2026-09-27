"""
Block 3 tests — Hurst regime alarms (ARL0, detection, identifiability,
causality) and fractional metrics. Offline, fixed seeds.
"""

import numpy as np
import pytest

from models.rough_volatility import run_rough_volatility
from models.rough_volatility.estimators import estimate_hurst_local
from models.rough_volatility.fgn import davies_harte
from models.rough_volatility.metrics import horizon_factors, vol_of_vol
from models.rough_volatility.regimes import (
    M_DEFAULT, Z_IN_DEFAULT, Z_OUT_DEFAULT, arl0_estimate, calibrate_alarm,
    detect_regimes, h_vol_reference, minimum_detectable_deviation, z_scores,
)

W = 126


# -- hysteresis mechanics -----------------------------------------------------
def test_hysteresis_segments_and_sign_flip():
    z = np.array([0.0, 2.5, 2.5, 2.5, 1.5, 1.2, 0.8, 0.0,
                  -2.2, -2.3, -2.4, -1.5, 3.0, 3.0, 3.0, 0.0])
    h = np.linspace(0.3, 0.7, z.size)
    out = detect_regimes(z, z_in=2.0, m=3, z_out=1.0, h=h)
    assert out["alarms"] == [3, 10, 14]
    segs = [(s["start"], s["end"], s["sign"]) for s in out["segments"]]
    assert segs == [(3, 5, 1), (10, 11, -1), (14, 14, 1)]
    assert out["segments"][0]["mean_H"] == pytest.approx(h[3:6].mean())
    assert out["state"].tolist() == [0, 0, 0, 1, 1, 1, 0, 0,
                                     0, 0, -1, -1, 0, 0, 1, 0]
    # a negative excursion inside a positive regime ends it (s*z <= z_out)
    flip = detect_regimes(np.array([2.5, 2.5, -3.0, -3.0]), 2.0, 2, 1.0)
    assert flip["alarms"] == [1, 3]
    assert [s["sign"] for s in flip["segments"]] == [1, -1]


def test_undefined_z_never_alarms_and_closes_regime():
    z = np.array([2.5, 2.5, 2.5, np.nan, 2.5, 2.5, 2.5, 2.5])
    out = detect_regimes(z, 2.0, 3, 1.0)
    assert out["state"][3] == 0
    assert out["alarms"] == [2, 6]            # counter restarts after NaN
    assert out["segments"][0]["end"] == 2


def test_unidentifiable_h_vol_points_never_alarm():
    rng = np.random.default_rng(4)
    n = 600
    h = 0.1 + 0.5 * (np.arange(n) > 300) + 0.01 * rng.standard_normal(n)
    se = np.full(n, 0.05)
    ident = np.ones(n, dtype=bool)
    ident[300:] = False                       # the big deviation is unident.
    z = z_scores(h, se, 0.1, ident)
    out = detect_regimes(z, Z_IN_DEFAULT, M_DEFAULT, Z_OUT_DEFAULT)
    assert np.all(out["state"][~ident] == 0)
    assert all(ident[a] for a in out["alarms"])
    # with every point identifiable the same series does alarm
    z_all = z_scores(h, se, 0.1)
    assert detect_regimes(z_all, Z_IN_DEFAULT, M_DEFAULT,
                          Z_OUT_DEFAULT)["alarms"]
    ref = h_vol_reference(h, ident, 252)
    assert ref["h_ref"] == pytest.approx(np.median(h[:252]))
    assert ref["ref_end"] == 251
    none = h_vol_reference(h, np.zeros(n, dtype=bool))
    assert none["h_ref"] is None
    assert np.all(np.isnan(z_scores(h, se, none["h_ref"])))


# -- ARL0 under the null ------------------------------------------------------
def test_arl0_with_calibrated_defaults():
    rng = np.random.default_rng(4242)
    zs = []
    for _ in range(4):
        loc = estimate_hurst_local(davies_harte(2520, 0.5, rng=rng), W)
        zs.append(z_scores(loc["H"], loc["se"], 0.5))
    arl = arl0_estimate(zs, Z_IN_DEFAULT, M_DEFAULT, Z_OUT_DEFAULT)
    assert arl["arl0_days"] >= 200, arl


def test_calibrate_alarm_structure_and_rule():
    cal = calibrate_alarm(window=W, n_series=2, series_len=500, seed=1,
                          z_in_grid=(2.0, 3.0), m_grid=(1, 5),
                          z_out_grid=(1.0,), target_arl0=50)
    assert len(cal["table"]) == 4
    ok = [r for r in cal["table"] if r["arl0_days"] >= 50]
    if ok:
        zmin = min(r["z_in"] for r in ok)
        assert cal["selected"]["z_in"] == zmin
        assert cal["selected"]["arl0_days"] == max(
            r["arl0_days"] for r in ok if r["z_in"] == zmin)
    assert cal["median_se"] > 0


# -- detection of a change in H_ret -------------------------------------------
@pytest.mark.parametrize("h_alt,sign", [(0.85, 1), (0.15, -1)])
def test_detects_h_ret_segment(h_alt, sign):
    l0, l1 = 378, 200
    rng = np.random.default_rng(31 if sign > 0 else 32)
    hits = 0
    for _ in range(20):
        x = np.concatenate([davies_harte(l0, 0.5, rng=rng),
                            davies_harte(l1, h_alt, rng=rng)])
        loc = estimate_hurst_local(x, W)
        out = detect_regimes(z_scores(loc["H"], loc["se"], 0.5),
                             Z_IN_DEFAULT, M_DEFAULT, Z_OUT_DEFAULT)
        hits += any(out["state"][a] == sign and l0 <= a <= l0 + W + M_DEFAULT
                    for a in out["alarms"])
    assert hits / 20 >= 0.8, hits


def test_mdd_definition():
    se = np.array([0.08, 0.09, np.nan, 0.10, 0.5])
    assert minimum_detectable_deviation(se, 2.0) == pytest.approx(
        2.0 * np.median([0.08, 0.09, 0.10, 0.5]))
    ident = np.array([True, True, True, True, False])
    assert minimum_detectable_deviation(se, 2.0, ident) == pytest.approx(
        2.0 * 0.09)


# -- causality ----------------------------------------------------------------
def _ohlc(n, seed, vol_of_vol=0.25):
    rng = np.random.default_rng(seed)
    x = np.log(0.012) + np.cumsum(vol_of_vol * davies_harte(n, 0.1, rng=rng))
    steps = rng.standard_normal((n, 390)) * (np.exp(x) / np.sqrt(390))[:, None]
    path = np.cumsum(steps, axis=1)
    lvl = np.concatenate([[0.0], np.cumsum(path[:, -1])[:-1]])
    o = 100.0 * np.exp(lvl)
    return (o, o * np.exp(np.maximum(path.max(axis=1), 0.0)),
            o * np.exp(np.minimum(path.min(axis=1), 0.0)),
            o * np.exp(path[:, -1]))


@pytest.mark.parametrize("standardize", [False, True])
def test_trailing_estimates_and_regimes_are_causal(standardize):
    o, h, lo, c = _ohlc(700, 12)
    t = 620
    params = {"standardize_returns": standardize}
    base = run_rough_volatility(o, h, lo, c, params)
    o2, h2, lo2, c2 = (a.copy() for a in (o, h, lo, c))
    rng = np.random.default_rng(99)
    bump = np.exp(0.05 * rng.standard_normal(700 - t - 1))
    for a in (o2, h2, lo2, c2):
        a[t + 1:] *= bump
    h2[t + 1:] *= 1.02
    alt = run_rough_volatility(o2, h2, lo2, c2, params)
    assert base["status"] == alt["status"] == "ok"
    for key in ("H_ret", "H_vol"):
        for field in ("H", "se"):
            assert (base[key]["trailing"][field][:t + 1]
                    == alt[key]["trailing"][field][:t + 1])
        rb, ra = base["regimes"][key], alt["regimes"][key]
        assert rb["z"][:t + 1] == ra["z"][:t + 1]
        assert rb["state"][:t + 1] == ra["state"][:t + 1]
        assert rb["h_ref"] == ra["h_ref"]
        closed = [s for s in rb["segments"] if s["end"] < t]
        assert closed == [s for s in ra["segments"] if s["end"] < t]
    assert (base["H_vol"]["trailing"]["identifiable"][:t + 1]
            == alt["H_vol"]["trailing"]["identifiable"][:t + 1])
    assert any(v is not None for v in base["H_ret"]["trailing"]["H"][t - 5:])


# -- metrics ------------------------------------------------------------------
def test_horizon_factor_is_one_at_half():
    out = horizon_factors(0.5, 0.04)
    for tau in (5, 21):
        f = out[str(tau)]
        assert f["factor"] == 1.0
        assert f["se"] == pytest.approx(np.log(tau) * 0.04)
        assert f["ci95"][0] < 1.0 < f["ci95"][1]
    assert horizon_factors(0.7, 0.03)["21"]["factor"] == pytest.approx(
        21 ** 0.2)


def test_vol_of_vol_null_when_not_identifiable():
    assert vol_of_vol(0.04, 0.1, identifiable=False) is None
    v = vol_of_vol(0.04, 0.1, identifiable=True)
    assert v["nu"] == pytest.approx(0.2)
    assert v["var_log_vol_change"]["5"] == pytest.approx(0.04 * 5 ** 0.2)
    assert v["sd_log_vol_change"]["21"] == pytest.approx(
        np.sqrt(0.04 * 21 ** 0.2))
