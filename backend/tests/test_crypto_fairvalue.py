"""C2 pure maths (models/market_making/fairvalue.py): filter exactness, causality, HY lead-lag, estimators, bounds."""

import math

import numpy as np
import pytest
from scipy import stats as sps
from scipy.signal import lfilter

from models.market_making import fairvalue as fv
from models.market_making.causal import LookAheadError
from models.market_making.fairvalue import FairValueFilter, FVParams, OUParams, PiecewiseConstant

NS = 1_000_000_000


# ── piecewise constants and OU transitions ──
def test_piecewise_integral_and_pieces():
    pc = PiecewiseConstant([10 * NS, 20 * NS], [1.0, 3.0, 0.5])
    assert pc.at(0) == 1.0 and pc.at(10 * NS) == 3.0 and pc.at(25 * NS) == 0.5
    assert pc.integral(5 * NS, 25 * NS) == pytest.approx(5 * 1.0 + 10 * 3.0 + 5 * 0.5)
    assert pc.integral(12 * NS, 15 * NS) == pytest.approx(9.0)
    assert list(pc.pieces(5 * NS, 25 * NS)) == [(5 * NS, 10 * NS, 0), (10 * NS, 20 * NS, 1), (20 * NS, 25 * NS, 2)]
    assert list(pc.pieces(3, 3)) == []
    assert PiecewiseConstant.constant(2.0).integral(0, 3 * NS) == pytest.approx(6.0)
    with pytest.raises(ValueError):
        PiecewiseConstant([2, 1], [0, 0, 0])


def test_ou_step_composition_is_exact_and_random_walk_limit():
    a = fv.ou_step(0.01, 2e-9, 1e-3, 30.0)
    b = fv.ou_step(0.01, 2e-9, 1e-3, 70.0)
    ab = fv.compose(a, b)
    one = fv.ou_step(0.01, 2e-9, 1e-3, 100.0)
    assert ab == pytest.approx(one, rel=1e-12)
    phi, c, q = fv.ou_step(0.0, 3e-9, 5.0, 10.0)
    assert (phi, c) == (1.0, 0.0) and q == pytest.approx(3e-8)
    assert OUParams(0.01, 2e-9, 0.0).stationary_var == pytest.approx(1e-7)


# ── the filter is EXACT: compare with batch Gaussian conditioning ──
def _batch(params, regime, obs, t, x0, p0x, V, mu):
    """obs: list of (kind, ts, value, r). Latent: X_u and B_{u+theta} at every u needed; returns mean/var of F, X."""
    th = params.theta_ns
    us = sorted({ts if k == "u" else ts - th for k, ts, _, _ in obs} | {t})
    u0 = (obs[0][1] - th)  # the filter initialises at the first observation's u
    ou = params.ou[1]
    n = len(us)
    idx = {u: i for i, u in enumerate(us)}
    m = np.r_[np.full(n, x0), np.full(n, mu)]
    S = np.zeros((2 * n, 2 * n))
    for i, ui in enumerate(us):
        for j, uj in enumerate(us):
            sx = p0x + sum(params.sigma2[int(regime.values[k] >= 0.5)] * (b - a) / NS
                           for a, b, k in regime.pieces(u0, min(ui, uj)))
            S[i, j] = sx
            S[n + i, n + j] = V * math.exp(-ou.kappa * abs(ui - uj) / NS)
    H, o, R = [], [], []
    for k, ts, val, r in obs:
        row = np.zeros(2 * n)
        u = ts if k == "u" else ts - th
        row[idx[u]] = 1.0
        if k == "p":
            row[n + idx[u]] = 1.0
        H.append(row)
        o.append(val)
        R.append(r)
    H, o, R = np.array(H), np.array(o), np.diag(R)
    G = S @ H.T @ np.linalg.inv(H @ S @ H.T + R)
    post_m = m + G @ (o - H @ m)
    post_S = S - G @ H @ S
    cF = np.zeros(2 * n)
    cF[idx[t]] = cF[n + idx[t]] = 1.0
    cX = np.zeros(2 * n)
    cX[idx[t]] = 1.0
    return cF @ post_m, cF @ post_S @ cF, cX @ post_m, cX @ post_S @ cX


@pytest.mark.parametrize("theta_ms", [0, 700, 2500])
def test_filter_equals_batch_gaussian_conditioning(theta_ms):
    rng = np.random.default_rng(theta_ms + 1)
    t0 = 1_000 * NS
    regime = PiecewiseConstant([t0 + 4 * NS, t0 + 9 * NS], [1.0, 0.0, 1.0])  # session, closed, session
    ou = OUParams(kappa=0.05, eta2=4e-9, mu=1e-3)
    p = FVParams(theta_ns=theta_ms * 1_000_000, sigma2=(9e-9, 4e-8), ou=(ou, ou), prior_var_x=1e-4)
    f = FairValueFilter(p, regime)
    ts = np.sort(rng.choice(np.arange(t0, t0 + 14 * NS, 50_000_000), 60, replace=False))
    obs = []
    for x in ts:
        if rng.random() < 0.5:
            obs.append(("u", int(x), 4.6 + rng.normal(0, 3e-4), float(rng.uniform(1e-9, 4e-9))))
        else:
            obs.append(("p", int(x), 4.601 + rng.normal(0, 3e-4), float(rng.uniform(1e-9, 4e-9))))
    for k, x, v, r in obs:
        (f.observe_underlying if k == "u" else f.observe_perp)(x, v, r)
    t = int(ts[-1]) + 3 * NS
    est = f.estimate(t, 0)
    first = obs[0]
    x0 = first[2] if first[0] == "u" else first[2] - ou.mu
    F, vF, X, vX = _batch(p, regime, obs, t, x0, p.prior_var_x, ou.stationary_var, ou.mu)
    assert est.F == pytest.approx(F, abs=1e-11)
    assert est.x == pytest.approx(X, abs=1e-11)
    assert est.var_F == pytest.approx(vF, rel=1e-6)
    assert est.var_x == pytest.approx(vX, rel=1e-6)


def test_filter_causality_and_order_guards():
    ou = OUParams(0.01, 1e-9, 0.0)
    f = FairValueFilter(FVParams(0, (1e-8, 1e-8), (ou, ou)), PiecewiseConstant.constant(1.0))
    f.observe_underlying(10 * NS, 4.6, 1e-9)
    f.estimate(10 * NS + 1, 0)  # strictly after: fine
    with pytest.raises(LookAheadError):
        f.estimate(10 * NS, 0)  # the observation is not strictly before t
    with pytest.raises(LookAheadError):
        f.estimate(10 * NS + 5, 10)  # within the latency window
    with pytest.raises(LookAheadError):
        f.observe_perp(9 * NS, 4.6, 1e-9)  # out of order
    with pytest.raises(ValueError):
        FVParams(-1, (1e-8, 1e-8), (ou, ou))


def test_posterior_variance_grows_linearly_after_the_close_without_observations():
    ou = OUParams(0.01, 1e-9, 0.0)
    regime = PiecewiseConstant([100 * NS], [1.0, 0.0])
    f = FairValueFilter(FVParams(0, (2e-9, 5e-8), (ou, ou)), regime)
    for k in range(50):
        f.observe_underlying(50 * NS + k * NS, 4.6, 1e-9)
    e1 = f.estimate(200 * NS, 0)
    e2 = f.estimate(1_200 * NS, 0)
    assert e2.var_x - e1.var_x == pytest.approx(2e-9 * 1000, rel=1e-9)  # sigma^2_closed x elapsed, exactly
    assert fv.posterior_var_since_close(e1.var_x, 2e-9, 1000) == pytest.approx(e2.var_x, rel=1e-12)
    assert e1.regime == 0 and e2.age_under_s == pytest.approx(1_200 - 99, rel=1e-9)


def test_offsession_filter_converges_to_the_riccati_steady_state():
    """Only the perpetual observed (every 0.05 s): discrete filter -> continuous ARE (VERIFICATO NUMERICAMENTE)."""
    ou = OUParams(kappa=1 / 300, eta2=1e-9, mu=0.0)
    s2, r, dt = 4e-9, 1e-10, 0.05
    f = FairValueFilter(FVParams(0, (s2, s2), (ou, ou)), PiecewiseConstant.constant(0.0))
    for k in range(40_000):  # 2000 s
        f.observe_perp(int(k * dt * NS), 0.0, r)
    P = fv.offsession_steady_state(s2, ou, r, dt)
    # just after an update / half a step later: the continuous limit sits between them
    a = f.estimate(int(39_999 * dt * NS) + 1, 0)
    b = f.estimate(int(39_999.5 * dt * NS), 0)
    assert a.var_x == pytest.approx(P[0, 0], rel=0.05)
    vF = P[0, 0] + 2 * P[0, 1] + P[1, 1]
    assert a.var_F < vF * 1.05 and b.var_F > vF * 0.95
    assert P[0, 0] < ou.stationary_var  # X is pinned down to within the basis' stationary spread


# ── Hayashi–Yoshida with a shift ──
def test_hy_contrast_matches_brute_force_on_irregular_data():
    rng = np.random.default_rng(5)
    tx = np.cumsum(rng.integers(1, 40, 60)) * 10_000_000
    ty = np.cumsum(rng.integers(1, 40, 70)) * 10_000_000
    x, y = rng.normal(size=60).cumsum(), rng.normal(size=70).cumsum()
    grid = [-700_000_000, -30_000_000, 0, 10_000_000, 250_000_000, 1_000_000_000]
    U = fv.hy_contrast(tx, x, ty, y, grid)
    for th, u in zip(grid, U):
        assert u == pytest.approx(fv.hy_brute(tx, x, ty, y, th), abs=1e-9)
    with pytest.raises(ValueError):
        fv.hy_contrast([1, 1, 2], [0, 0, 0], ty, y, grid)


@pytest.mark.parametrize("theta_s", [1.3, -0.8, 0.0])
def test_lead_lag_recovers_the_shift_from_asynchronous_poisson_samples(theta_s):
    """HRY 2013 setting: Y_t = rho X_{t − theta} + idiosyncratic, sampled at independent Poisson times."""
    rng = np.random.default_rng(11)
    dt = 0.01
    n = 360_000  # 1 h on a 10 ms grid
    lag = int(round(abs(theta_s) / dt))
    w = rng.normal(0, math.sqrt(dt), n + lag)
    X = np.cumsum(w)
    lead = X[lag:] if theta_s < 0 else X[: n]  # theta<0: Y leads X
    xx = X[lag: lag + n] if theta_s >= 0 else X[:n]
    Y = 0.9 * (X[:n] if theta_s >= 0 else lead) + 0.3 * np.cumsum(rng.normal(0, math.sqrt(dt), n))
    t = np.arange(n) * int(dt * NS)
    ix = np.sort(rng.choice(n, 30_000, replace=False))
    iy = np.sort(rng.choice(n, 25_000, replace=False))
    grid = np.arange(-2 * NS, 3 * NS + 1, 100_000_000)
    ll = fv.lead_lag(t[ix], xx[ix], t[iy], Y[iy], grid)
    assert abs(ll.theta_ns - int(theta_s * NS)) <= 100_000_000
    assert ll.peak_ratio > 5 and ll.rho.max() > 0.5


def test_lead_lag_without_dependence_has_no_clear_peak():
    rng = np.random.default_rng(2)
    t = np.arange(50_000) * 50_000_000
    x, y = rng.normal(size=50_000).cumsum(), rng.normal(size=50_000).cumsum()
    ll = fv.lead_lag(t, x, t + 7_000_000, y, np.arange(-NS, NS + 1, 100_000_000))
    assert np.abs(ll.rho).max() < 0.05


def test_previous_tick_thinning_is_strict_and_keeps_the_last_value():
    t, v = fv.previous_tick([1, 5, 99, 100, 150, 199, 250], [1, 2, 3, 4, 5, 6, 7], 100)
    assert t.tolist() == [99, 199, 250] and v.tolist() == [3, 6, 7]


# ── moment estimators ──
def test_noise_variance_regression_recovers_sigma_and_noise():
    rng = np.random.default_rng(3)
    dts = rng.exponential(0.2, 200_000)
    s2, r = 4e-8, 3e-9
    X = np.cumsum(rng.normal(0, np.sqrt(s2 * dts)))
    z = X + rng.normal(0, math.sqrt(r), X.size)
    out = fv.noise_variance_regression(dts[1:], np.diff(z))
    assert out["sigma2"] == pytest.approx(s2, rel=0.05)
    assert out["r"] == pytest.approx(r, rel=0.05)
    assert out["r_roll"] == pytest.approx(r, rel=0.1)


def _ou_path(rng, kappa, V, n, dt=1.0):
    phi = math.exp(-kappa * dt)
    w = rng.normal(0, math.sqrt(V * (1 - phi * phi)), n)
    return lfilter([1.0], [1.0, -phi], w, zi=[phi * rng.normal(0, math.sqrt(V))])[0]


def test_ou_from_autocov_is_noise_immune_and_lag_m_beats_lag_1():
    """VERIFICATO NUMERICAMENTE: 4 h at 1 s, half-life ~7 min, white noise: lag 30 has a much tighter spread."""
    kappa, V = 1 / 600, 1.2e-7
    k1, k30, nv = [], [], []
    for seed in range(40):
        rng = np.random.default_rng(seed)
        b = 1e-3 + _ou_path(rng, kappa, V, 14_400) + rng.normal(0, 1e-4, 14_400)
        k1.append(fv.ou_from_autocov(b, 1.0, lag=1)["kappa"])
        o = fv.ou_from_autocov([b[:7000], b[7000:]], 1.0, lag=30)
        k30.append(o["kappa"])
        nv.append(o["noise_var"])
    k1, k30 = np.array(k1) / kappa, np.array(k30) / kappa
    assert 0.8 < np.nanmedian(k30) < 1.5
    q = lambda a: np.nanpercentile(a, 90) - np.nanpercentile(a, 10)  # noqa: E731
    assert q(k30) < q(k1)
    assert np.median(nv) == pytest.approx(1e-8, rel=0.5)


def test_ou_from_autocov_degenerate_and_ols_slope():
    assert math.isnan(fv.ou_from_autocov(np.arange(5.0), 1.0)["kappa"])
    rw = np.cumsum(np.random.default_rng(0).normal(size=5000))
    out = fv.ou_from_autocov(rw, 1.0, lag=10)
    assert math.isnan(out["kappa"]) or out["kappa"] < 1e-2  # a random walk is not mean-reverting
    assert fv.ols_slope([1, 2, 3], [2, 4, 6]) == pytest.approx((0.0, 2.0))
    assert fv.ols_slope([1, 1, 1], [2, 3, 4]) == (3.0, 0.0)


def test_predictability_slope_minus_one_for_a_pure_reversion():
    rng = np.random.default_rng(1)
    gap = rng.normal(0, 1e-4, 50_000)
    dm = -gap + rng.normal(0, 2e-5, gap.size)
    out = fv.predictability(gap, dm)
    assert out["beta"] == pytest.approx(-1.0, abs=0.01) and out["r2"] > 0.9
    assert abs(fv.predictability(gap, rng.normal(0, 1e-4, gap.size))["beta"]) < 0.03


# ── §4 informed takers ──
def test_psi_properties():
    assert fv.psi(0.0) == pytest.approx(1 / math.sqrt(2 * math.pi))
    xs = np.linspace(-3, 6, 50)
    vals = [fv.psi(x) for x in xs]
    assert all(v > 0 for v in vals) and all(a > b for a, b in zip(vals, vals[1:]))
    z = np.random.default_rng(0).normal(size=400_000)
    assert fv.psi(0.7) == pytest.approx(np.mean(np.maximum(z - 0.7, 0)), rel=0.01)


def test_informed_gain_per_fill_is_negative_and_matches_monte_carlo():
    rng = np.random.default_rng(4)
    S = 4.0
    D = rng.normal(0, math.sqrt(S), 2_000_000)
    for delta in (0.0, 0.5, 2.0, 5.0):
        g = fv.informed_gain_per_fill(delta, S)
        fill = D < -delta
        assert g < 0
        assert g == pytest.approx(np.mean(D[fill] + delta), abs=0.02)


def test_quote_value_rate_and_the_no_quote_bound():
    A, k, lam, f, rho = 2.0, 0.3, 0.5, 2.0, 0.05
    b = fv.no_quote_sigma_threshold(A, k, lam, f, rho)
    assert b["Sigma_star"] > 0 and b["delta_max"] > f + 1 / k
    deltas = np.linspace(0, 200, 4001)
    for mult in (1.01, 2.0, 10.0):
        S = b["Sigma_star"] * mult
        assert max(fv.quote_value_rate(d, S, A, k, lam, f) for d in deltas) < rho
    # with no informed flow the best depth does reach rho (the bound is about informed takers)
    assert max(fv.quote_value_rate(d, 1e-12, A, k, 0.0, f) for d in deltas) >= rho
    # uninformed sup below rho: never worth quoting, Sigma_star = 0
    assert fv.no_quote_sigma_threshold(0.01, 0.3, 1.0, 2.0, 1.0)["Sigma_star"] == 0.0
    with pytest.raises(ValueError):
        fv.no_quote_sigma_threshold(A, k, lam, -0.1, rho)


def test_required_net_per_fill_and_mde():
    # 1000 USDT capital, 20 USDT orders, 250 fills/day => turnover 5x => 20 bp per fill for 1 %/day
    assert fv.required_net_per_fill_bps(0.01, 250, 20.0, 1000.0) == pytest.approx(20.0)
    assert fv.mde_in_sd(20) == pytest.approx((sps.norm.ppf(0.975) + sps.norm.ppf(0.8)) / math.sqrt(20))
    assert fv.mde_in_sd(0) == math.inf
