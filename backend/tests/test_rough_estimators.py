"""
Block 2 tests — exact expected response (wavelet extension + response.py) and
the wavelet Hurst estimators, including the Parkinson proxy-noise confounding.
Offline, fixed seeds; Monte Carlo sizes as in the specification.
"""

import time

import numpy as np
import pytest

from models.wavelet_transform.coi import valid_mask
from models.wavelet_transform.cwt import cwt
from models.wavelet_transform.morlet import morlet_ft
from models.wavelet_transform.observables import local_slope, scalogram
from models.wavelet_transform.significance import (
    ar1_spectrum, background_exact, expected_power,
)
from models.rough_volatility.estimators import (
    estimate_hurst, estimate_hurst_local, hurst_from_log2_regression,
    hurst_from_package_slope, se_redundancy,
)
from models.rough_volatility.fgn import davies_harte, fft_grid
from models.rough_volatility.proxies import (
    PARKINSON, ewma_standardize, log_vol_proxy, proxy_increments,
    proxy_noise_sd,
)
from models.rough_volatility.response import H_GRID, response_tables


# -- wavelet extension: expected_power ----------------------------------------
def _background_exact_before(scales, omega, alpha, dt=1.0, omega0=6.0):
    """Verbatim copy of background_exact before the refactor."""
    scales = np.asarray(scales, dtype=np.float64)
    omega = np.asarray(omega, dtype=np.float64)
    n_pad = omega.size
    s_k = ar1_spectrum(alpha, omega, dt)
    s_k = s_k / np.mean(s_k)
    e = np.empty(scales.size)
    for j, s in enumerate(scales):
        psi2 = (2.0 * np.pi * s / dt) * morlet_ft(s * omega, omega0) ** 2
        e[j] = np.sum(psi2 * s_k) / n_pad
    return e


@pytest.mark.parametrize("n", [126, 504, 1024])
def test_expected_power_ar1_regression(n):
    x = np.random.default_rng(n).standard_normal(n)
    _w, scales, _p, meta = cwt(x)
    for alpha in (0.0, 0.35, 0.7, -0.4):
        new = background_exact(scales, meta["omega"], alpha)
        old = _background_exact_before(scales, meta["omega"], alpha)
        assert np.max(np.abs(new - old)) <= 1e-15
    lam = fft_grid(meta["N_pad"])
    stack = np.vstack([np.ones_like(lam), 1.0 + np.cos(lam)])
    both = expected_power(scales, meta["N_pad"], stack)
    for row, spec in zip(both, stack):
        np.testing.assert_array_equal(
            row, expected_power(scales, meta["N_pad"], spec))


@pytest.mark.parametrize("n", [126, 1024])
def test_fgn_response_h05_equals_package_white_noise(n):
    x = np.random.default_rng(1).standard_normal(n)
    _w, scales, _p, meta = cwt(x)
    tab = response_tables(n, scales)
    i05 = int(np.flatnonzero(np.isclose(H_GRID, 0.5))[0])
    white = background_exact(scales, meta["omega"], 0.0)
    assert np.max(np.abs(tab["E_fgn"][i05] - white)) <= 1e-12
    assert response_tables(n, scales) is tab                     # cached
    lam = fft_grid(meta["N_pad"])                # E_eps: variance-2 input
    np.testing.assert_allclose(
        tab["E_eps"],
        expected_power(scales, meta["N_pad"], 2.0 * (1.0 - np.cos(lam))),
        rtol=1e-12)


# -- global estimator on exact fGn --------------------------------------------
@pytest.fixture(scope="module")
def global_fgn():
    out = {}
    for h in (0.1, 0.3, 0.5, 0.7):
        xs = davies_harte(1024, h, rng=100 + int(10 * h), size=100)
        out[h] = [estimate_hurst(x, diagnostics=False) for x in xs]
    return out


@pytest.mark.parametrize("hurst", [0.1, 0.3, 0.5, 0.7])
def test_global_fgn_bias_sd_and_se(global_fgn, hurst):
    h = np.array([r["H"] for r in global_fgn[hurst]])
    se = np.array([r["se"] for r in global_fgn[hurst]])
    assert abs(h.mean() - hurst) <= 0.015
    assert h.std(ddof=1) <= 0.03
    assert 0.75 <= h.std(ddof=1) / se.mean() <= 1.33
    assert abs(se_redundancy() - np.sqrt(0.6 / 0.125)) < 1e-15


def test_simple_log2_regression_is_biased_at_h01(global_fgn):
    # why it is only a diagnostic: it ignores the exact response (Nyquist
    # truncation, discrete fGn), so at H = 0.1 it is off by ~ -0.14
    hs = np.array([r["diagnostics"]["H_simple_log2_regression"]
                   for r in global_fgn[0.1]])
    assert abs(hs.mean() - 0.1) > 0.05


def test_slope_units_package_vs_log2_regression():
    x = np.random.default_rng(3).standard_normal(512)
    big_w, scales, _p, meta = cwt(x)
    power, _r = scalogram(big_w, meta["sigma2"], scales)
    vm = valid_mask(scales, x.size)
    beta = local_slope(power, vm, scales)
    checked = 0
    for n in range(0, x.size, 7):
        if beta[n] is None:
            continue
        sel = vm[:, n]
        h2 = hurst_from_log2_regression(power[sel, n], scales[sel])
        assert abs(float(hurst_from_package_slope(beta[n])) - h2) <= 1e-10
        checked += 1
    assert checked > 20


# -- local estimators ---------------------------------------------------------
def _last_window(window, reps, seed):
    xs = davies_harte(window, 0.5, rng=seed, size=reps)
    res = [estimate_hurst_local(x, window) for x in xs]
    return (np.array([r["H"][-1] for r in res]),
            np.array([r["se"][-1] for r in res]))


def test_trailing_w126_h05():
    h, se = _last_window(126, 150, 133)
    assert abs(h.mean() - 0.5) <= 0.03
    assert 0.07 <= h.std(ddof=1) <= 0.12
    assert 0.75 <= h.std(ddof=1) / se.mean() <= 1.33


def test_trailing_w252_sd():
    h, _se = _last_window(252, 150, 259)
    assert 0.04 <= h.std(ddof=1) <= 0.07


def test_centered_mode_on_white_noise():
    x = np.random.default_rng(8).standard_normal(1260)
    out = estimate_hurst_local(x, 126, mode="centered")
    h = out["H"]
    assert np.isfinite(h).mean() > 0.95
    assert abs(np.nanmean(h) - 0.5) <= 0.05
    assert max(out["scales"]) <= 126 / 4


# -- Parkinson proxy-noise confounding ----------------------------------------
def _parkinson_dy(x, rng, nsteps=390):
    """Delta ln sigma_hat_P from simulated 390-step intraday paths.

    Day t has volatility sigma_t = 0.01 exp(x_t). By Brownian scaling the
    day-t path is sigma_t/0.01 times a path of volatility 0.01, and every
    range proxy is homogeneous of degree 2 in log-price differences, so
    ln sigma_hat_t = x_t + ln sigma_hat(unit path) EXACTLY; simulating the
    unit path avoids overflowing exp() when x wanders to +-6.
    """
    n = x.size
    path = np.cumsum(rng.standard_normal((n, nsteps))
                     * (0.01 / np.sqrt(nsteps)), axis=1)
    hi = np.maximum(path.max(axis=1), 0.0)
    lo = np.minimum(path.min(axis=1), 0.0)
    o = np.full(n, 100.0)
    pr = log_vol_proxy(o, o * np.exp(hi), o * np.exp(lo),
                       o * np.exp(path[:, -1]), PARKINSON)
    y = pr["y"] + x
    return proxy_increments(y, pr["valid"])["dy"]


@pytest.fixture(scope="module")
def parkinson_runs():
    sig = proxy_noise_sd(PARKINSON, 390)
    runs = {}
    for hurst, a in ((0.5, 0.2), (0.1, 0.2), (0.5, 0.1), (0.1, 0.1)):
        rng = np.random.default_rng(int(1000 * a + 100 * hurst))
        res = {"none": [], "theo": [], "ident": [], "free_sig": []}
        for _ in range(30):
            x = np.concatenate(
                [[0.0], np.cumsum(a * davies_harte(1024, hurst, rng=rng))])
            dy = _parkinson_dy(x, rng)
            assert dy.size == 1024
            res["none"].append(estimate_hurst(dy, diagnostics=False)["H"])
            th = estimate_hurst(dy, "theoretical", sig, diagnostics=False)
            res["theo"].append(th["H"])
            res["ident"].append(th["identifiable"])
            if a == 0.2 and hurst == 0.5:
                res["free_sig"].append(estimate_hurst(
                    dy, "free", diagnostics=False)["sigma_eps"])
        runs[(hurst, a)] = {k: np.array(v) for k, v in res.items()}
    return runs


def test_parkinson_confounding_none_is_rough(parkinson_runs):
    assert parkinson_runs[(0.5, 0.2)]["none"].mean() <= 0.25
    assert parkinson_runs[(0.5, 0.1)]["none"].mean() <= 0.15


def test_parkinson_theoretical_recovers_h(parkinson_runs):
    assert abs(parkinson_runs[(0.5, 0.2)]["theo"].mean() - 0.5) <= 0.05
    h01 = parkinson_runs[(0.1, 0.2)]["theo"]
    assert abs(h01.mean() - 0.1) <= 0.05
    assert h01.std(ddof=1) <= 0.06


def test_parkinson_identifiability_flags(parkinson_runs):
    for hurst in (0.1, 0.5):
        flagged_low = 1.0 - parkinson_runs[(hurst, 0.1)]["ident"].mean()
        flagged_ok = 1.0 - parkinson_runs[(hurst, 0.2)]["ident"].mean()
        assert flagged_low >= 0.8, (hurst, flagged_low)
        assert flagged_ok <= 0.2, (hurst, flagged_ok)


def test_parkinson_free_noise_level(parkinson_runs):
    assert abs(parkinson_runs[(0.5, 0.2)]["free_sig"].mean() - 0.29) <= 0.05


def test_heteroscedastic_returns_h_ret():
    rng = np.random.default_rng(42)
    raw, std = [], []
    for _ in range(30):
        x = np.cumsum(0.2 * davies_harte(1044, 0.1, rng=rng)) + np.log(0.01)
        r = np.exp(x) * rng.standard_normal(x.size)       # H_ret = 0.5
        raw.append(estimate_hurst(r[20:], diagnostics=False)["H"])
        z = ewma_standardize(r)
        std.append(estimate_hurst(z[20:], diagnostics=False)["H"])
    assert abs(np.mean(raw) - 0.5) <= 0.05
    assert abs(np.mean(std) - 0.5) <= 0.05


# -- performance --------------------------------------------------------------
def test_trailing_performance():
    rng = np.random.default_rng(9)
    r = rng.standard_normal(1260)
    t0 = time.perf_counter()
    estimate_hurst_local(r, 126)
    assert time.perf_counter() - t0 < 5.0
    dy = 0.2 * rng.standard_normal(1260) + np.diff(
        0.3 * rng.standard_normal(1261))
    t0 = time.perf_counter()
    estimate_hurst_local(dy, 126, noise="theoretical", sigma_eps=0.2966)
    assert time.perf_counter() - t0 < 15.0
