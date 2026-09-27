"""
Block 3 tests - ridge extraction, instantaneous frequency, entry point.
"""

import json
import time

import numpy as np

from models.wavelet_transform import run_wavelet_analysis
from models.wavelet_transform.cwt import cwt
from models.wavelet_transform.coi import valid_mask
from models.wavelet_transform.significance import (
    estimate_ar1, background_exact, pointwise_thresholds,
)
from models.wavelet_transform.ridge import extract_ridges, RIDGE_CAVEAT

N = 504
DT = 1.0


def _prep(x):
    big_w, scales, periods, meta = cwt(x, dt=DT)
    a = estimate_ar1(x)
    e_j = background_exact(scales, meta["omega"], a, dt=DT)
    thr = pointwise_thresholds(e_j)
    vm = valid_mask(scales, N, DT)
    return big_w, scales, periods, meta, vm, thr


def _ridge(x, **kw):
    big_w, scales, periods, meta, vm, thr = _prep(x)
    return extract_ridges(big_w, scales, vm, meta["sigma2"],
                          thr["threshold95"], thr["threshold99"], **kw)


def _interior(arr, lo, hi):
    a = np.array([np.nan if v is None else v for v in arr])
    idx = np.where(np.isfinite(a))[0]
    idx = idx[(idx > lo) & (idx < hi)]
    return a, idx


# -- pure tone ----------------------------------------------------------------
def test_pure_tone_period():
    p0 = 23.0
    t = np.arange(N)
    x = np.sin(2 * np.pi * t / p0)
    rg = _ridge(x, n_ridges=1)[0]
    pp, ii = _interior(rg["period_phase"], 150, 350)
    assert ii.size > 50
    assert np.max(np.abs(pp[ii] - p0) / p0) <= 1e-6
    # grid period within half a voice (factor 2^(1/16)) in the interior
    pg, jj = _interior(rg["period_grid"], 150, 350)
    assert np.all(np.abs(np.log2(pg[jj] / p0)) <= 1.0 / 16.0)


# -- linear chirp -------------------------------------------------------------
def test_linear_chirp_period():
    t = np.arange(N)
    f0, f1 = 1.0 / 40.0, 1.0 / 10.0
    phase = 2 * np.pi * (f0 * t + (f1 - f0) / (2 * N) * t ** 2)
    x = np.sin(phase)
    rg = _ridge(x, n_ridges=1)[0]
    inst_period = 1.0 / (f0 + (f1 - f0) * t / N)
    pp, ii = _interior(rg["period_phase"], 120, 384)
    rel = np.abs(pp[ii] - inst_period[ii]) / inst_period[ii]
    assert np.max(rel) <= 0.02


# -- two tones ----------------------------------------------------------------
def test_two_tones_two_ridges():
    t = np.arange(N)
    x = np.sin(2 * np.pi * t / 10) + np.sin(2 * np.pi * t / 40)
    rgs = _ridge(x, n_ridges=2)
    assert len(rgs) == 2
    medians = []
    for rg in rgs:
        pp, ii = _interior(rg["period_phase"], 150, 350)
        medians.append(float(np.median(pp[ii])))
    medians.sort()
    assert abs(medians[0] - 10.0) / 10.0 <= 0.02
    assert abs(medians[1] - 40.0) / 40.0 <= 0.02


# -- dynamic programming behaviour --------------------------------------------
def test_dp_kappa_zero_is_argmax():
    t = np.arange(N)
    x = np.sin(2 * np.pi * t / 23)
    big_w, scales, periods, meta, vm, thr = _prep(x)
    rg = extract_ridges(big_w, scales, vm, meta["sigma2"],
                        thr["threshold95"], thr["threshold99"],
                        n_ridges=1, kappa=0.0)[0]
    rect = (np.abs(big_w) ** 2 / meta["sigma2"]) / scales[:, None]
    for n in range(N):
        if not vm[:, n].any():
            continue
        rn = np.where(vm[:, n], rect[:, n], -np.inf)
        assert rg["scale_index"][n] == int(np.argmax(rn))


def test_dp_large_kappa_constant_scale():
    t = np.arange(N)
    x = np.sin(2 * np.pi * t / 23)
    rg = _ridge(x, n_ridges=1, kappa=1e6)[0]
    idx = [v for v in rg["scale_index"] if v is not None]
    assert len(set(idx)) == 1


def test_ridge_is_deterministic():
    rng = np.random.default_rng(3)
    x = rng.standard_normal(N)
    a = json.dumps(_ridge(x, n_ridges=2))
    b = json.dumps(_ridge(x, n_ridges=2))
    assert a == b


def test_white_noise_ridge_significance_reported():
    rng = np.random.default_rng(9)
    x = rng.standard_normal(N)
    rg = _ridge(x, n_ridges=1)[0]
    frac = rg["frac_significant95"]
    assert frac is not None and 0.0 <= frac <= 1.0
    # the over-5% inflation is documented in the ridge caveat
    assert "pointwise" in RIDGE_CAVEAT.lower()


# -- entry point --------------------------------------------------------------
def test_entry_point_shape_and_json():
    t = np.arange(N)
    noise = 0.3 * np.random.default_rng(0).standard_normal(N)
    x = np.sin(2 * np.pi * t / 23) + noise
    r = run_wavelet_analysis(x, params={"n_ridges": 2})
    assert r["status"] == "ok"
    for key in ("scales", "periods", "power", "coi_period", "valid_range",
                "threshold95", "threshold99", "global_spectrum",
                "band_variance", "local_slope", "shock_index", "ridges",
                "diagnostics", "caveats"):
        assert key in r
    assert len(r["power"]) == r["diagnostics"]["J"]
    assert len(r["power"][0]) == r["diagnostics"]["N"]
    # strict JSON, no NaN/Inf
    s = json.dumps(r, allow_nan=False)
    assert "NaN" not in s and "Infinity" not in s


def test_entry_point_degraded_modes():
    assert run_wavelet_analysis(np.ones(100))["status"] == "degraded"
    bad = np.concatenate([np.ones(200), [np.nan]])
    assert run_wavelet_analysis(bad)["status"] == "degraded"
    t = np.arange(N)
    x = np.sin(2 * np.pi * t / 23)
    bad_w0 = run_wavelet_analysis(x, params={"omega0": 5.0})
    assert bad_w0["status"] == "degraded"


def test_entry_point_performance():
    x = np.random.default_rng(1).standard_normal(1260)
    t0 = time.perf_counter()
    r = run_wavelet_analysis(x, params={"n_ridges": 3})
    dt = time.perf_counter() - t0
    assert r["status"] == "ok"
    assert r["diagnostics"]["J"] >= 55
    assert dt < 1.0, dt
