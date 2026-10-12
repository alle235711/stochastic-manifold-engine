"""
Block 2 tests - COI, exact-response AR(1) significance, and observables.

Monte-Carlo tests use N=504 and <=300 realisations.
"""

import numpy as np

from models.wavelet_transform.cwt import cwt
from models.wavelet_transform.coi import (
    coi_scale, valid_mask, valid_ranges, n_valid_per_scale,
)
from models.wavelet_transform.significance import (
    estimate_ar1, background_exact, background_classic, pointwise_thresholds,
    global_spectrum,
)
from models.wavelet_transform.observables import (
    scalogram, local_slope, shock_index, band_variances,
)

N = 504
DT = 1.0
BANDS = [(2, 8), (8, 32), (32, 128)]


def _ar1(n, alpha, rng):
    x = np.zeros(n)
    e = rng.standard_normal(n)
    for t in range(1, n):
        x[t] = alpha * x[t - 1] + e[t]
    return x


# -- COI ----------------------------------------------------------------------
def test_coi_mask_and_ranges():
    x = np.random.default_rng(0).standard_normal(N)
    big_w, scales, periods, meta = cwt(x, dt=DT)
    vm = valid_mask(scales, N, DT)
    # symmetric in time
    assert np.array_equal(vm, vm[:, ::-1])
    # nothing valid at the two ends (d_n = 0 there)
    assert not vm[:, 0].any()
    assert not vm[:, N - 1].any()
    # valid_ranges consistent with the mask
    ranges = valid_ranges(scales, N, DT)
    for j in range(scales.size):
        idx = np.where(vm[j])[0]
        if ranges[j] is None:
            assert idx.size == 0
        else:
            assert [int(idx[0]), int(idx[-1])] == ranges[j]
            assert idx.size == ranges[j][1] - ranges[j][0] + 1
    # the largest grid scale still has at least one valid point
    assert n_valid_per_scale(scales, N, DT)[-1] >= 1
    # s_COI is 0 at the borders, max at the centre
    sc = coi_scale(N, DT)
    assert sc[0] == 0 and sc[-1] == 0
    assert np.argmax(sc) in (N // 2 - 1, N // 2)


# -- exact background E_j ------------------------------------------
def test_exact_background_white_noise():
    x = np.random.default_rng(1).standard_normal(N)
    big_w, scales, periods, meta = cwt(x, dt=DT)
    e_j = background_exact(scales, meta["omega"], 0.0, dt=DT)
    assert abs(e_j[0] - 0.55) <= 0.01
    assert abs(e_j[1] - 0.82) <= 0.01
    assert abs(e_j[2] - 0.96) <= 0.01
    assert np.all(e_j[8:45] >= 0.99) and np.all(e_j[8:45] <= 1.01)


def test_classic_background_conservative_at_small_scales():
    x = np.random.default_rng(2).standard_normal(N)
    big_w, scales, periods, meta = cwt(x, dt=DT)
    e_j = background_exact(scales, meta["omega"], 0.0, dt=DT)
    b_j = background_classic(scales, 0.0, periods, dt=DT)
    # classic ignores Nyquist truncation -> larger E0 -> conservative
    assert b_j[0] > e_j[0] + 0.3
    assert abs(b_j[0] - 1.0) < 1e-6


# -- pointwise false positives ------------------------------------------------
def test_false_positives_white_noise():
    tot95 = tot99 = cnt = 0
    per_hit = None
    per_cnt = None
    for r in range(300):
        x = np.random.default_rng(7000 + r).standard_normal(N)
        big_w, scales, periods, meta = cwt(x, dt=DT)
        e_j = background_exact(scales, meta["omega"], 0.0, dt=DT)
        thr = pointwise_thresholds(e_j)
        power = np.abs(big_w) ** 2 / meta["sigma2"]
        vm = valid_mask(scales, N, DT)
        h95 = (power >= thr["threshold95"][:, None]) & vm
        h99 = (power >= thr["threshold99"][:, None]) & vm
        tot95 += h95.sum()
        tot99 += h99.sum()
        cnt += vm.sum()
        per_hit = (h95.sum(axis=1) if per_hit is None
                   else per_hit + h95.sum(axis=1))
        per_cnt = (vm.sum(axis=1) if per_cnt is None
                   else per_cnt + vm.sum(axis=1))
    rate95 = tot95 / cnt
    rate99 = tot99 / cnt
    assert 0.045 <= rate95 <= 0.055, rate95
    assert 0.008 <= rate99 <= 0.012, rate99
    per = per_hit / np.maximum(per_cnt, 1)
    # per-scale ~0.05 +/- 0.01; sparse largest scales a bit wider
    assert 0.045 <= np.median(per) <= 0.055, np.median(per)
    assert np.all((per >= 0.03) & (per <= 0.07))


def test_false_positives_ar1_estimated_alpha():
    tot95 = cnt = 0
    ahat = []
    gws_sum = np.zeros(0)
    e_sum = np.zeros(0)
    for r in range(300):
        x = _ar1(N, 0.6, np.random.default_rng(8000 + r))
        big_w, scales, periods, meta = cwt(x, dt=DT)
        a = estimate_ar1(x)
        ahat.append(a)
        e_j = background_exact(scales, meta["omega"], a, dt=DT)
        thr = pointwise_thresholds(e_j)
        power = np.abs(big_w) ** 2 / meta["sigma2"]
        vm = valid_mask(scales, N, DT)
        tot95 += ((power >= thr["threshold95"][:, None]) & vm).sum()
        cnt += vm.sum()
        gs = global_spectrum(power, vm, e_j, scales, dt=DT)
        gp = np.nan_to_num(gs["global_power"])
        gws_sum = gp if gws_sum.size == 0 else gws_sum + gp
        e_sum = e_j if e_sum.size == 0 else e_sum + e_j
    rate95 = tot95 / cnt
    assert 0.042 <= rate95 <= 0.058, rate95
    assert abs(np.mean(ahat) - 0.6) <= 0.05, np.mean(ahat)
    # global spectrum tracks E_j within 5% in the interior
    ratio = (gws_sum[8:45] / e_sum[8:45])
    assert abs(np.mean(ratio) - 1.0) <= 0.05, np.mean(ratio)


# -- band variance ------------------------------------------------------------
def test_band_variance_volatility_burst():
    rng = np.random.default_rng(11)
    x = rng.standard_normal(N)
    c = N // 2
    x[c - 20:c + 20] *= 3.0                            # 40-day vol burst
    big_w, scales, periods, meta = cwt(x, dt=DT)
    a = estimate_ar1(x)
    e_j = background_exact(scales, meta["omega"], a, dt=DT)
    vm = valid_mask(scales, N, DT)
    bv = band_variances(big_w, scales, periods, vm, e_j, meta["sigma2"], BANDS)
    b28 = bv["2-8"]
    ser = np.array([np.nan if v is None else v for v in b28["series"]])
    thr = b28["threshold95"]
    inside = np.arange(c - 20, c + 20)
    outside = np.array([i for i in range(N) if i < c - 40 or i >= c + 40])
    in_v = inside[np.isfinite(ser[inside])]
    out_v = outside[np.isfinite(ser[outside])]
    assert np.mean(ser[in_v] > thr) > 0.5             # burst exceeds 95%
    assert np.mean(ser[out_v] > thr) <= 0.10          # few outside


# -- shock index --------------------------------------------------------------
def test_shock_index_locates_8sigma_spike():
    for seed in (22, 23, 24):
        rng = np.random.default_rng(seed)
        x = rng.standard_normal(N)
        t0 = 300
        x[t0] = 8.0
        big_w, scales, periods, meta = cwt(x, dt=DT)
        a = estimate_ar1(x)
        e_j = background_exact(scales, meta["omega"], a, dt=DT)
        vm = valid_mask(scales, N, DT)
        power, _ = scalogram(big_w, meta["sigma2"], scales)
        thr = pointwise_thresholds(e_j)["threshold95"]
        bv = band_variances(big_w, scales, periods, vm, e_j,
                            meta["sigma2"], BANDS)
        si = shock_index(power, vm, thr, bv["2-8"]["series"])
        # The continuous intensity (significance-weighted excess) locates the
        # shock exactly; the raw fraction is a coarse companion that can peak
        # at sparse COI-edge times, so it is not used as the locator.
        inten = np.array([np.nan if v is None else v for v in si["intensity"]])
        assert int(np.nanargmax(inten)) == t0
        # the band 2-8 variance also peaks at the spike time
        band = np.array([np.nan if v is None else v
                         for v in bv["2-8"]["series"]])
        assert int(np.nanargmax(band)) == t0


# -- local slope --------------------------------------------------------------
def _mean_beta(alpha, seed0, n_real=30):
    betas = []
    for r in range(n_real):
        rng = np.random.default_rng(seed0 + r)
        x = rng.standard_normal(N) if alpha is None else _ar1(N, alpha, rng)
        big_w, scales, periods, meta = cwt(x, dt=DT)
        power, _ = scalogram(big_w, meta["sigma2"], scales)
        vm = valid_mask(scales, N, DT)
        b = [v for v in local_slope(power, vm, scales) if v is not None]
        betas.append(np.mean(b))
    return float(np.mean(betas))


def test_local_slope_signs():
    assert -0.1 <= _mean_beta(None, 300) <= 0.1
    assert _mean_beta(0.5, 400) > 0.0
    assert _mean_beta(-0.5, 500) < 0.0
