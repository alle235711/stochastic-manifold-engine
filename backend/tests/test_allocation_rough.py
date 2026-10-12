"""
Phase 2.2 / 2.8 — rough volatility -> S_H: block correlation on exact fGn,
conditional slope, delta method, empirical-Bayes shrinkage, feature
contract (None propagation, tags, sigma_h).
"""

import math

import numpy as np
import pytest

from models.allocation.features import FAILED, NOT_IDENTIFIABLE
from models.allocation.rough import (
    RoughInputs, block_rho, block_rho_se, eb_shrink_rho, eb_shrinkage,
    extract_rough, nu_top_decile, rough_features, signal_tag,
)
from models.rough_volatility.fgn import davies_harte

H = 21


@pytest.fixture(scope="module", params=[0.3, 0.5, 0.55, 0.7])
def block_sums(request):
    hurst = request.param
    xs = davies_harte(2 ** 14, hurst, rng=int(hurst * 1000), size=50)
    past, nxt = [], []
    for x in xs:
        nb = x.size // (2 * H)
        b = x[:nb * 2 * H].reshape(nb, 2, H).sum(axis=2)
        past.append(b[:, 0])
        nxt.append(b[:, 1])
    return hurst, np.concatenate(past), np.concatenate(nxt)


def test_block_correlation_on_exact_fgn(block_sums):
    hurst, p, q = block_sums
    rho = float(block_rho(hurst))
    se_mc = (1 - rho ** 2) / math.sqrt(p.size)
    assert abs(np.corrcoef(p, q)[0, 1] - rho) <= 3 * se_mc


def test_conditional_slope_matches_rho(block_sums):
    hurst, p, q = block_sums
    rho = float(block_rho(hurst))
    slope = float(np.polyfit(p, q, 1)[0])
    res = q - slope * p
    se = math.sqrt(np.sum(res ** 2) / (p.size - 2)
                   / np.sum((p - p.mean()) ** 2))
    assert abs(slope - rho) <= 3 * se


def test_delta_method_derivative():
    hs = np.linspace(0.05, 0.95, 19)
    eps = 1e-6
    num = (block_rho(hs + eps) - block_rho(hs - eps)) / (2 * eps)
    ana = block_rho_se(hs, np.ones_like(hs))
    assert np.max(np.abs(num / ana - 1)) <= 1e-6


def _eb_run(k, reps=4000, seed=11):
    """Blueprint DGP in rho space: rho_i ~ N(0, tau^2), tau = k * mean SE."""
    rng = np.random.default_rng(seed + int(k * 10))
    f_mean, mse_eb, mse_raw = [], [], []
    for _ in range(reps):
        se = rng.uniform(0.05, 0.09, 16)
        tau = k * se.mean()
        rho = rng.normal(0.0, tau, 16) if tau > 0 else np.zeros(16)
        rh = rho + se * rng.standard_normal(16)
        eb = eb_shrink_rho(rh, se, np.ones(16, dtype=bool))
        f_mean.append(np.mean(eb["f"]))
        mse_eb.append(np.mean((eb["rho_tilde"] - rho) ** 2))
        mse_raw.append(np.mean((rh - rho) ** 2))
    return np.mean(f_mean), np.mean(mse_eb), np.mean(mse_raw)


def test_h_space_eb_equals_rho_space_eb():
    rng = np.random.default_rng(3)
    h = rng.uniform(0.35, 0.7, 16)
    se_h = rng.uniform(0.03, 0.08, 16)
    ident = np.ones(16, dtype=bool)
    ident[3] = False
    a = eb_shrinkage(h, se_h, ident)
    b = eb_shrink_rho(block_rho(h), block_rho_se(h, se_h), ident)
    assert a["tau2"] == b["tau2"]
    np.testing.assert_array_equal(a["f"], b["f"])
    np.testing.assert_array_equal(a["rho_tilde"], b["rho_tilde"])
    assert a["h_tilde"][3] == 0.5


def test_eb_shrinks_to_zero_without_dispersion():
    f, _e, _r = _eb_run(0)
    assert f <= 0.15


def test_eb_keeps_signal_with_large_dispersion():
    f, _e, _r = _eb_run(5)
    assert f >= 0.93


@pytest.mark.parametrize("k", [0, 0.5, 1, 2, 5])
def test_eb_mse_never_worse_than_raw(k):
    _f, mse_eb, mse_raw = _eb_run(k)
    assert mse_eb <= mse_raw


def test_eb_needs_five_identifiable():
    h = np.array([0.4, 0.6, 0.45, 0.7, 0.5, 0.55])
    se = np.full(6, 0.02)
    ident = np.array([True, True, True, True, False, False])
    eb = eb_shrinkage(h, se, ident)
    assert eb["tau2"] == 0.0 and eb["n_identifiable"] == 4
    assert np.all(eb["h_tilde"] == 0.5)


def _payload(h_ret=0.55, se=0.05, alarm=0, snr=None, ident=None):
    n = 300
    snr = snr if snr is not None else [0.9] * n
    ident = ident if ident is not None else [True] * n
    return {"status": "ok",
            "H_ret": {"trailing": {"H": [None] * (n - 1) + [h_ret],
                                   "se": [None] * (n - 1) + [se]}},
            "H_vol": {"trailing": {"snr": snr, "identifiable": ident}},
            "diagnostics": {"sigma_eps": 0.3},
            "regimes": {"H_vol": {"state": [0] * (n - 1) + [alarm]},
                        "H_ret": {"state": [0] * n}}}


def test_extract_rough_and_nu_decile():
    snr = list(np.linspace(0.1, 1.0, 299)) + [1.2]
    ri = extract_rough(_payload(alarm=1, snr=snr))
    assert ri.status == "ok" and ri.rv_alarm is True
    assert ri.h_ret == 0.55 and ri.se_ret == 0.05
    assert ri.nu_now == pytest.approx(1.2 * 0.3)
    assert nu_top_decile(ri.nu_now, ri.nu_history) is True
    assert nu_top_decile(0.01, ri.nu_history) is False
    assert nu_top_decile(None, ri.nu_history) is None
    assert nu_top_decile(0.5, [0.1] * 5) is None          # short history
    failed = extract_rough({"status": "degraded"})
    assert failed.status == "failed" and failed.h_ret is None


def test_rough_features_contract():
    tickers = [f"T{i}" for i in range(6)]
    hs = [0.40, 0.45, 0.50, 0.58, 0.62, 0.66]
    rough = {t: extract_rough(_payload(h_ret=h)) for t, h in
             zip(tickers, hs)}
    rough["T5"] = RoughInputs(None, None, None, None, [], "failed")
    rough["T4"] = RoughInputs(0.62, 0.20, False, None, [], "ok")
    s1 = {t: 0.02 for t in tickers}
    ps = {t: 0.05 for t in tickers}
    out = rough_features(tickers, rough, s1, ps, H)
    f = out["features"]
    assert f["T5"]["S_H"].value is None and f["T5"]["S_H"].status == FAILED
    assert f["T5"]["RV_ALARM"].status == FAILED
    assert f["T4"]["S_H"].status == NOT_IDENTIFIABLE      # SE > 0.10
    assert f["T4"]["VOL_H"].value == pytest.approx(0.02 * math.sqrt(H))
    for t in tickers[:4]:
        sh = f[t]["S_H"]
        ht = out["diagnostics"]["h_tilde"][t]
        assert f[t]["VOL_H"].value == pytest.approx(0.02 * H ** ht)
        assert sh.tag in ("persist", "revert", "neutral")
        assert sh.label in ("none", "weak", "moderate", "strong")
    assert signal_tag(0.1) == "persist" and signal_tag(-0.1) == "revert"
    assert signal_tag(0.0) == "neutral"
