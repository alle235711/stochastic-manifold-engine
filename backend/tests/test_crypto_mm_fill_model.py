"""C1 §2: the strict fill rule, sweeps, the causal local-likelihood estimator (coverage with known truth), Hawkes."""

import math

import numpy as np
import pytest

from models.market_making import LookAheadError
from models.market_making import fill_model as fm

# ── the rule ────────────────────────────────────────────────────────────────────────────────────


def test_no_fill_at_touch_and_fill_only_strictly_through():
    live = 1_000
    # our bid at 100 ticks: a taker SELL at exactly 100 is a touch -> no fill; at 99 -> fill
    assert not fm.fills(fm.BID, 100, live, fm.TAKER_SELL, 100, live + 1)
    assert fm.fills(fm.BID, 100, live, fm.TAKER_SELL, 99, live + 1)
    # our ask at 105: a taker BUY at 105 is a touch -> no fill; at 106 -> fill
    assert not fm.fills(fm.ASK, 105, live, fm.TAKER_BUY, 105, live + 1)
    assert fm.fills(fm.ASK, 105, live, fm.TAKER_BUY, 106, live + 1)
    # wrong aggressor never fills, whatever the price
    assert not fm.fills(fm.BID, 100, live, fm.TAKER_BUY, 90, live + 1)
    assert not fm.fills(fm.ASK, 105, live, fm.TAKER_SELL, 120, live + 1)


def test_no_fill_within_latency():
    placed, latency = 5_000, 200
    live = placed + latency
    for ts in (placed, placed + 1, live - 1, live):  # the order is not in the book yet (or exactly at live)
        assert not fm.fills(fm.BID, 100, live, fm.TAKER_SELL, 50, ts)
    assert fm.fills(fm.BID, 100, live, fm.TAKER_SELL, 50, live + 1)


def test_touch_mode_is_only_the_upper_bound():
    assert fm.fills(fm.BID, 100, 0, fm.TAKER_SELL, 100, 1, mode="touch")
    assert fm.fills(fm.ASK, 100, 0, fm.TAKER_BUY, 100, 1, mode="touch")
    with pytest.raises(ValueError):
        fm.fills(0, 100, 0, fm.TAKER_BUY, 100, 1)


def test_sweeps_group_same_timestamp_prints_and_use_the_strictly_prior_mid():
    # book: mid 100 at t=0, mid 90 at t=10 (same instant as the sweep -> must NOT be used)
    mid_ts, mid = [0, 10], [100.0, 90.0]
    ts = [10, 10, 10, 20]
    px = [99.5, 99.0, 98.0, 91.0]
    qty = [1.0, 2.0, 0.5, 1.0]
    ag = [-1, -1, -1, 1]
    sw = fm.group_sweeps(ts, px, qty, ag, mid_ts, mid)
    assert sw.ts.tolist() == [10, 20]
    assert sw.depth[0] == pytest.approx((100.0 - 98.0) / 100.0)  # deepest print vs mid strictly before
    assert sw.volume[0] == pytest.approx(3.5)
    assert sw.depth[1] == pytest.approx((91.0 - 90.0) / 90.0)
    assert sw.side(fm.BID).ts.tolist() == [10] and sw.side(fm.ASK).ts.tolist() == [20]


def test_through_and_touch_rates_bound_each_other():
    d = np.array([1.0, 1.0, 2.0, 3.0])
    r = fm.through_rates(d, 10.0, [1.0, 2.0])
    assert r["through"].tolist() == [0.2, 0.1] and r["touch"].tolist() == [0.4, 0.2]
    lo, hi = fm.fill_probability_bounds(0.2, 0.4, 5.0)
    assert lo == pytest.approx(1 - math.exp(-1)) and hi == pytest.approx(1 - math.exp(-2)) and lo < hi


# ── estimator: known truth ──────────────────────────────────────────────────────────────────────


def _marked_poisson(rng, lam0, k, delta0, T):
    n = rng.poisson(lam0 * T)
    t = np.sort(rng.uniform(0, T, size=n))
    d = delta0 + rng.exponential(1.0 / k, size=n)
    return t, d


def test_window_fit_exact_intervals_have_declared_coverage():
    A, k, delta0, T = 0.8, 0.6, 1.0, 400.0
    lam0 = A * math.exp(-k * delta0)
    cov = {"k": 0, "L": 0, "A": 0}
    R = 4000
    for r in range(R):
        rng = np.random.default_rng(10_000 + r)
        _, d = _marked_poisson(rng, lam0, k, delta0, T)
        fit = fm.fit_exponential(d, T, delta0)
        cov["k"] += fit.k_ci[0] <= k <= fit.k_ci[1]
        cov["L"] += fit.Lambda0_ci[0] <= lam0 <= fit.Lambda0_ci[1]
        cov["A"] += fit.A_ci[0] <= A <= fit.A_ci[1]
    # 95 % nominal; Monte Carlo SE ~ 0.34 % at R = 4000 (bands = ±4.4 SE). k and Lambda0 are exact (Garwood is
    # conservative); A uses the delta method (approximate, declared).
    assert 0.935 <= cov["k"] / R <= 0.965
    assert 0.935 <= cov["L"] / R <= 0.975
    assert 0.925 <= cov["A"] / R <= 0.975


def test_online_estimator_constant_parameters_coverage_and_causality():
    A, k, delta0, h = 1.2, 0.5, 0.5, 120.0
    lam0 = A * math.exp(-k * delta0)
    T = 1200.0
    R = 400
    cov_k = cov_l = 0
    for r in range(R):
        rng = np.random.default_rng(50_000 + r)
        t, d = _marked_poisson(rng, lam0, k, delta0, T)
        est = fm.EWExpIntensity(h, delta0, ts_unit=1.0)
        est.start(0)
        for ti, di in zip(t, d):
            est.add(float(ti), float(di))
        fit = est.estimate(T + 1.0, 1.0)
        cov_k += fit.k_ci[0] <= k <= fit.k_ci[1]
        cov_l += fit.Lambda0_ci[0] <= lam0 <= fit.Lambda0_ci[1]
    # kernel weights: Kish-approximate intervals (C1_THEORY Prop. 2.5), declared approximate
    assert 0.91 <= cov_k / R <= 0.98
    assert 0.91 <= cov_l / R <= 0.985


def test_online_estimator_tracks_time_varying_truth_with_kernel_target():
    """A(t) varies; the CI covers the kernel-weighted average of Lambda0 (the estimator's exact target)."""
    k, delta0, h, P = 0.7, 0.2, 60.0, 1800.0

    def A_of(t):
        return 1.5 * (1.0 + 0.6 * np.sin(2 * np.pi * t / P))

    lam_max = 1.5 * 1.6
    R, hits, errs = 300, 0, []
    T_eval = 1.37 * P
    for r in range(R):
        rng = np.random.default_rng(90_000 + r)
        n = rng.poisson(lam_max * T_eval)
        t = np.sort(rng.uniform(0, T_eval, size=n))
        keep = rng.uniform(size=n) < A_of(t) / lam_max  # thinning: rate of all sweeps (depth >= 0) = A(t)
        t = t[keep]
        dep = rng.exponential(1.0 / k, size=t.size)
        est = fm.EWExpIntensity(h, delta0, ts_unit=1.0)
        est.start(0)
        for ti, di in zip(t, dep):
            est.add(float(ti), float(di))
        fit = est.estimate(T_eval + 1e-9, 0.0)
        s = np.linspace(0, T_eval, 20001)
        w = np.exp(-(T_eval - s) / h)
        target = np.trapezoid(w * A_of(s) * math.exp(-k * delta0), s) / np.trapezoid(w, s)
        hits += fit.Lambda0_ci[0] <= target <= fit.Lambda0_ci[1]
        errs.append(fit.k / k - 1.0)
    assert 0.9 <= hits / R <= 0.99
    assert abs(np.mean(errs)) < 0.03  # k constant: the ratio estimator is consistent


def test_estimate_refuses_look_ahead():
    est = fm.EWExpIntensity(60.0, 0.0, ts_unit=1.0)
    est.add(100.0, 1.0)
    with pytest.raises(LookAheadError):
        est.estimate(100.5, 1.0)  # event at 100 is not < 100.5 − 1
    with pytest.raises(LookAheadError):
        est.estimate(101.0, 1.0)  # strict: 100 is not < 100
    assert est.estimate(101.5, 1.0) is not None
    with pytest.raises(LookAheadError):
        est.add(99.0, 1.0)  # out of order ingestion
    vol = fm.EWVolatility(60.0, ts_unit=1.0)
    vol.add(10.0, 100.0)
    vol.add(11.0, 100.1)
    with pytest.raises(LookAheadError):
        vol.estimate(11.0, 0.0)


def test_volatility_estimator_recovers_sigma():
    rng = np.random.default_rng(5)
    sigma, dt = 2e-4, 0.5
    n = 20000
    lm = np.cumsum(rng.normal(0, sigma * math.sqrt(dt), size=n))
    v = fm.EWVolatility(1e9, ts_unit=1.0)  # effectively unweighted
    for i in range(n):
        v.add(i * dt, 100.0 * math.exp(lm[i]))
    s2 = v.estimate(n * dt + 1, 0.5)
    assert math.sqrt(s2) == pytest.approx(sigma, rel=0.03)


def test_bandwidth_selection_prefers_short_kernels_when_parameters_move():
    rng = np.random.default_rng(11)
    T, P = 6 * 3600.0, 1800.0
    lam_max = 3.0
    n = rng.poisson(lam_max * T)
    t = np.sort(rng.uniform(0, T, size=n))
    rate = 1.5 * (1 + 0.9 * np.sign(np.sin(2 * np.pi * t / P)))
    t = t[rng.uniform(size=n) < rate / lam_max]
    d = rng.exponential(1.0, size=t.size)
    res = fm.select_bandwidth(t, d, 0, int(T), 0.0, [30.0, 120.0, 3600.0], block_s=60.0, burn_s=3600.0, ts_unit=1.0)
    assert res["best_h_s"] in (30.0, 120.0)


# ── clustering ──────────────────────────────────────────────────────────────────────────────────


def test_hawkes_fit_and_time_rescaling_detect_clustering():
    rng = np.random.default_rng(2)
    mu, a, b, T = 0.5, 0.6, 1.5, 4000.0
    ev = fm.simulate_bivariate_hawkes([mu, 1e-12], np.array([[a, 0.0], [0.0, 0.0]]), b, T, rng)[0]
    fit = fm.fit_hawkes_exp(ev, T)
    assert fit["n"] == pytest.approx(a / b, abs=0.08)
    assert fit["mu"] == pytest.approx(mu, rel=0.25)
    # Poisson model (constant rate) is rejected by time rescaling; the fitted Hawkes is not
    lam = ev.size / T
    assert fm.time_rescaling_ks(lam * ev)["p"] < 1e-3
    comp = fm.hawkes_exp_compensator(fit["mu"], fit["alpha"], fit["beta"], ev)
    assert fm.time_rescaling_ks(comp)["p"] > 0.01
    assert fm.fano_factor((ev * 1000).astype(np.int64), 0, int(T * 1000), 50_000) > 2.0


def test_inventory_variance_factor_matches_simulation():
    """Prop. 2.7: Var(N_b − N_a)/T -> 2 Lambda / (1 − a + c)^2 for a symmetric bivariate Hawkes."""
    rng = np.random.default_rng(4)
    mu, beta, T = 0.4, 2.0, 60000.0
    a, c = 0.45, 0.15  # BRANCHING ratios ||phi_self||, ||phi_cross||; kernel amplitudes are a*beta, c*beta
    ev = fm.simulate_bivariate_hawkes([mu, mu], beta * np.array([[a, c], [c, a]]), beta, T, rng)
    lam = mu / (1 - a - c)
    assert ev[0].size / T == pytest.approx(lam, rel=0.05)
    W = 100.0
    edges = np.arange(0, T + W, W)
    d = np.histogram(ev[0], edges)[0] - np.histogram(ev[1], edges)[0]
    var_rate = d.var(ddof=1) / W
    theory = 2 * lam * fm.inventory_variance_factor(a, c)
    assert var_rate == pytest.approx(theory, rel=0.15)
    assert fm.inventory_variance_factor(a, c) > 1.0 > fm.inventory_variance_factor(0.0, 0.3)
    with pytest.raises(ValueError):
        fm.inventory_variance_factor(0.6, 0.5)
