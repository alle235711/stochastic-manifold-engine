"""
Block 1 tests — volatility proxies, their theoretical noise, fGn spectrum and
Davies-Harte generator, causal standardisation. Offline, fixed seeds.
"""

import numpy as np
import pytest

from models.rough_volatility.proxies import (
    GARMAN_KLASS, PARKINSON, ROGERS_SATCHELL, ewma_standardize,
    log_vol_proxy, proxy_increments, proxy_noise, proxy_noise_sd,
)
from models.rough_volatility.fgn import (
    circulant_eigenvalues, davies_harte, fgn_autocov, fgn_spectrum_on_grid,
)


# -- proxy noise --------------------------------------------------------------
def test_parkinson_noise_390_steps():
    mean, sd = proxy_noise(PARKINSON, nsteps=390)
    assert abs(sd - 0.2986) <= 0.005
    assert abs(mean - (-0.127)) <= 0.01        # documented; cancels in dy
    assert proxy_noise_sd(PARKINSON) == sd     # default nsteps = 390, cached


def test_parkinson_noise_4000_steps():
    assert abs(proxy_noise_sd(PARKINSON, nsteps=4000) - 0.2904) <= 0.005


def test_gk_rs_noise_defined_and_seeded():
    for proxy in (GARMAN_KLASS, ROGERS_SATCHELL):
        sd = proxy_noise_sd(proxy, n_paths=4000, seed=3)
        assert np.isfinite(sd) and 0.1 < sd < 0.6
        proxy_noise.cache_clear()
        assert proxy_noise_sd(proxy, n_paths=4000, seed=3) == sd


# -- proxy validity -----------------------------------------------------------
def _ohlc(n, rng):
    c = 100.0 * np.exp(np.cumsum(0.01 * rng.standard_normal(n)))
    o = c * np.exp(0.003 * rng.standard_normal(n))
    h = np.maximum(o, c) * np.exp(np.abs(0.005 * rng.standard_normal(n)))
    lo = np.minimum(o, c) * np.exp(-np.abs(0.005 * rng.standard_normal(n)))
    return o, h, lo, c


def test_invalid_days_excluded_and_no_bridging_increments():
    rng = np.random.default_rng(0)
    o, h, lo, c = _ohlc(40, rng)
    h[5] = lo[5]                                   # H <= L
    lo[12] = 0.0                                   # price <= 0
    c[20] = np.nan                                 # non-finite
    h[21], lo[21], o[21], c[21] = 101.0, 99.0, 100.0, 120.0   # GK s2 < 0
    h[30], lo[30], o[30], c[30] = 102.0, 98.0, 98.0, 102.0    # RS s2 = 0

    expected_bad = {PARKINSON: {5, 12, 20},
                    GARMAN_KLASS: {5, 12, 20, 21},
                    ROGERS_SATCHELL: {5, 12, 20, 30}}
    for proxy, bad in expected_bad.items():
        out = log_vol_proxy(o, h, lo, c, proxy)
        assert set(out["invalid_days"]) == bad
        assert np.all(np.isnan(out["y"][sorted(bad)]))
        assert np.all(np.isfinite(out["y"][out["valid"]]))

        inc = proxy_increments(out["y"], out["valid"])
        t = inc["t_index"]
        for d in bad:                              # nothing spans a bad day
            assert d not in t and d + 1 not in t
        assert set(inc["breaks"]) == ({d for d in bad}
                                      | {d + 1 for d in bad if d + 1 < 40})
        np.testing.assert_array_equal(inc["dy"],
                                      out["y"][t] - out["y"][t - 1])
        assert np.all(np.isfinite(inc["dy"]))
        assert t.size + len(inc["breaks"]) == 39


# -- fGn spectrum -------------------------------------------------------------
@pytest.mark.parametrize("n_pad", [256, 2048, 2 ** 16])
def test_fgn_spectrum_h05_constant(n_pad):
    s = fgn_spectrum_on_grid(n_pad, 0.5)
    assert s[0] == 0.0
    assert np.max(np.abs(s[1:] - 1.0)) <= 1e-12     # mean 1 on non-DC points


@pytest.mark.parametrize("hurst", [0.1, 0.3])
def test_fgn_spectrum_autocov_on_fine_grid(hurst):
    # H <= 1/2 only: for H > 1/2 the density has a |lam|^{1-2H} pole and
    # its grid sampling carries an intrinsic O(M^{2H-2}) error (1.3e-3 at
    # H = 0.7, M = 2^16); H = 0.7 is validated on the exact circulant below.
    s = fgn_spectrum_on_grid(2 ** 16, hurst)
    acv = np.real(np.fft.ifft(s))[:11]
    err = np.max(np.abs(acv - fgn_autocov(np.arange(11), hurst)))
    assert err <= 1e-5, f"H={hurst}: max |acv - gamma| = {err:.3e}"


def test_fgn_h07_autocov_from_exact_circulant_eigenvalues():
    hurst = 0.7
    eig = circulant_eigenvalues(2 ** 15, hurst)       # 2^16-point circulant
    assert eig.size == 2 ** 16 and eig.min() >= 0.0
    acv = np.real(np.fft.ifft(eig))[:11]
    err = np.max(np.abs(acv - fgn_autocov(np.arange(11), hurst)))
    assert err <= 1e-5, f"H={hurst}: max |acv - gamma| = {err:.3e}"


# -- Davies-Harte -------------------------------------------------------------
@pytest.mark.parametrize("hurst", [0.1, 0.3, 0.5, 0.7])
def test_davies_harte_autocov(hurst):
    n, reps = 512, 200
    assert circulant_eigenvalues(n, hurst).min() >= 0.0
    x = davies_harte(n, hurst, rng=11, size=reps)
    assert x.shape == (reps, n)
    lags = np.arange(1, 6)
    acv = np.array([[np.mean(r[:-k] * r[k:]) for k in lags] for r in x])
    se = acv.std(axis=0, ddof=1) / np.sqrt(reps)
    gap = np.abs(acv.mean(axis=0) - fgn_autocov(lags, hurst))
    assert np.all(gap <= 3.0 * se), (gap / se)


def test_davies_harte_rejects_bad_hurst():
    with pytest.raises(ValueError):
        fgn_spectrum_on_grid(64, 1.0)


# -- causal standardisation ---------------------------------------------------
def test_ewma_standardisation_is_causal():
    rng = np.random.default_rng(5)
    r = 0.01 * rng.standard_normal(300)
    z = ewma_standardize(r)
    assert np.all(np.isnan(z[:20])) and np.all(np.isfinite(z[20:]))
    for t in (20, 57, 150, 298):
        r2 = r.copy()
        r2[t + 1:] = 5.0 * rng.standard_normal(r.size - t - 1)
        z2 = ewma_standardize(r2)
        np.testing.assert_array_equal(z[:t + 1], z2[:t + 1])
