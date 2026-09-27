"""
Block 1 of models.quantum_dynamics: H₀ from the metric-graph topology, the
causal Corwin–Schultz potential V(t) and the τ grid / H(τ) providers.
Offline and deterministic (fixed seeds). ``synthetic_market`` is shared with
the other test_qdyn_* files.
"""

import numpy as np
import pytest
import scipy.linalg

from models.metric_graph import build_metric_graph_topology
from models.metric_graph.potential import corwin_schultz_illiquidity
from models.quantum_dynamics import (
    LinearProvider,
    ZOHProvider,
    build_h0,
    build_potential_series,
    h0_from_returns,
    rolling_cs_illiquidity,
    tau_grid,
    time_scale,
)


def synthetic_market(n_assets=50, n_days=756, seed=0, n_sectors=5):
    """Factor-model returns + OHLC with a time-varying bid-ask spread.

    Returns (returns, high, low, close, labels), all with n_days rows; row t
    of the OHLC is the day of returns[t]. A liquidity shock hits every 7th
    asset around 70% of the sample.
    """
    rng = np.random.default_rng(seed)
    sector = np.arange(n_assets) % n_sectors
    beta = rng.uniform(0.5, 1.5, n_assets)
    ret = (beta * rng.normal(0, 0.015, n_days)[:, None]
           + rng.normal(0, 0.006, (n_days, n_sectors))[:, sector]
           + rng.normal(0, 0.008, (n_days, n_assets)))
    close = 100.0 * np.exp(np.cumsum(ret, axis=0))
    prev = np.vstack([close[:1] * np.exp(-ret[:1]), close[:-1]])
    t = np.arange(n_days)[:, None]
    bump = np.exp(-0.5 * ((t - 0.7 * n_days) / 15.0) ** 2)
    shock = 1.0 + 2.0 * bump * (np.arange(n_assets) % 7 == 0)
    spread = (rng.uniform(0.001, 0.02, n_assets) * shock
              * np.exp(rng.normal(0, 0.2, (n_days, n_assets))))
    wig = 0.006 * np.abs(rng.normal(size=(2, n_days, n_assets)))
    high = np.maximum(prev, close) * np.exp(wig[0]) * (1 + spread / 2)
    low = np.minimum(prev, close) * np.exp(-wig[1]) * (1 - spread / 2)
    labels = [f"S{i:02d}" for i in range(n_assets)]
    return ret, high, low, close, labels


@pytest.fixture(scope="module")
def market():
    return synthetic_market(50, 756, seed=0)


@pytest.fixture(scope="module")
def realistic(market):
    ret, _h, _l, _c, labels = market
    return h0_from_returns(ret, labels, calib_days=252)


def _small_multigraph():
    # 0=1 double edge, 1-2, self-loop on 2, 2-3
    return {"n_vertices": 4,
            "u": [0, 0, 1, 2, 2], "v": [1, 1, 2, 2, 3],
            "lengths": [1.0, 2.0, 0.5, 0.7, 1.5]}


# ── H₀ properties ────────────────────────────────────────────────────────────
def test_h0_exactly_symmetric_and_psd(realistic):
    _topo, h0 = realistic
    H0 = h0["H0"]
    assert np.array_equal(H0, H0.T)
    assert np.all(np.isfinite(H0))
    assert h0["eigenvalues"][0] >= -1e-12
    assert h0["n_components"] == 1 and h0["lambda2"] > 0


def test_h0_kernel_is_sqrt_mass_on_each_component(realistic):
    _topo, h0 = realistic
    two = {"n_vertices": 5, "u": [0, 1, 3], "v": [1, 2, 4],
           "lengths": [0.4, 1.3, 0.8]}
    for h in (h0, build_h0(two), build_h0(_small_multigraph())):
        for c in range(h["n_components"]):
            x = h["sqrt_mass"] * (h["component_labels"] == c)
            res = np.max(np.abs(h["H0"] @ x))
            assert res <= 1e-12 * h["norm2"]
    assert build_h0(two)["n_components"] == 2


def test_h0_spectrum_equals_generalized_k_m(realistic):
    _topo, h0 = realistic
    for h in (h0, build_h0(_small_multigraph())):
        gen = scipy.linalg.eigh(h["K"], h["M"], eigvals_only=True)
        scale = np.max(np.abs(gen))
        assert np.max(np.abs(gen - h["eigenvalues"])) <= 1e-12 * scale


def test_total_mass_is_total_length(realistic):
    topo, h0 = realistic
    assert abs(h0["mass"].sum() - topo["lengths"].sum()) <= 1e-12 * h0[
        "L_tot"]
    h = build_h0(_small_multigraph())
    assert h["mass"].sum() == pytest.approx(5.7, rel=1e-15)


# ── topology: multi-edges, self-loops, fused vertices, relabelling ───────────
def test_multi_edges_add_and_self_loops_only_add_mass():
    h = build_h0(_small_multigraph())
    w01, w12, w23 = 1.0 + 0.5, 2.0, 1.0 / 1.5
    K = np.array([[w01, -w01, 0, 0],
                  [-w01, w01 + w12, -w12, 0],
                  [0, -w12, w12 + w23, -w23],
                  [0, 0, -w23, w23]])
    np.testing.assert_allclose(h["K"], K, rtol=1e-15, atol=0)
    np.testing.assert_allclose(h["mass"], [1.5, 1.75, 1.0 + 0.7, 0.75],
                               rtol=1e-15)
    s = 1.0 / np.sqrt(h["mass"])
    np.testing.assert_allclose(h["H0"], K * np.outer(s, s), rtol=1e-15)


def test_contracted_topology_labels_and_loops():
    ret, *_rest, labels = synthetic_market(12, 300, seed=3)
    ret[:, 1] = ret[:, 0] + 1e-2 * ret[:, 5]          # near-duplicate triple
    ret[:, 2] = ret[:, 0] + 1e-2 * ret[:, 6]
    topo = build_metric_graph_topology(ret, labels, mp_clip=False,
                                       delta=0.05)
    h = build_h0(topo)
    assert h["n_vertices"] == 10
    assert "S00+S01+S02" in h["labels"]
    assert np.any(topo["u"] == topo["v"])              # a self-loop survives
    assert h["mass"].sum() == pytest.approx(topo["lengths"].sum(), rel=1e-13)
    assert np.array_equal(h["H0"], h["H0"].T)
    x = h["sqrt_mass"]
    assert np.max(np.abs(h["H0"] @ x)) <= 1e-12 * h["norm2"]


def test_spectrum_invariant_under_vertex_renumbering(realistic, market):
    topo, h0 = realistic
    rng = np.random.default_rng(7)
    perm = rng.permutation(topo["n_vertices"])
    relab = {"n_vertices": topo["n_vertices"], "u": perm[topo["u"]],
             "v": perm[topo["v"]], "lengths": topo["lengths"]}
    h = build_h0(relab)
    assert np.max(np.abs(h["eigenvalues"] - h0["eigenvalues"])) <= 1e-12
    # also through the whole topology pipeline (assets permuted)
    ret, *_rest, labels = market
    cols = rng.permutation(ret.shape[1])
    _t, hp = h0_from_returns(ret[:, cols], [labels[c] for c in cols],
                             calib_days=252)
    assert np.max(np.abs(hp["eigenvalues"] - h0["eigenvalues"])) <= 1e-12


def test_invalid_geometry_rejected():
    bad = dict(_small_multigraph(), lengths=[1.0, 0.0, 0.5, 0.7, 1.5])
    with pytest.raises(ValueError):
        build_h0(bad)
    isolated = {"n_vertices": 3, "u": [0], "v": [1], "lengths": [1.0]}
    with pytest.raises(ValueError):
        build_h0(isolated)


# ── causality (exact equality) ───────────────────────────────────────────────
def test_h0_from_calibration_ignores_dynamics_rows(market):
    ret, *_rest, labels = market
    _t, h_ref = h0_from_returns(ret, labels, calib_days=252)
    altered = ret.copy()
    altered[252:] = np.random.default_rng(1).normal(0, 0.05,
                                                    altered[252:].shape)
    _t, h_alt = h0_from_returns(altered, labels, calib_days=252)
    assert np.array_equal(h_alt["H0"], h_ref["H0"])
    _t, h_full = h0_from_returns(altered, labels, calib_days=252,
                                 h0_mode="full")
    assert not np.array_equal(h_full["H0"], h_ref["H0"])


@pytest.mark.parametrize("normalization", ["calibration", "cross_sectional"])
def test_potential_is_causal(market, realistic, normalization):
    _r, high, low, close, _l = market
    topo, h0 = realistic
    T_dyn = close.shape[0] - 252
    psi = np.sin(np.arange(T_dyn) / 9.0)
    kw = dict(calib_days=252, eps_bar=h0["eps_bar"],
              normalization=normalization, sentiment=psi, beta_s=0.3)
    V, meta = build_potential_series(high, low, close, topo["members"], **kw)
    rng = np.random.default_rng(5)
    for n in (0, 40, 300):
        cut = meta["t_start"] + n + 1              # rows after t_n
        h2, l2, c2 = high.copy(), low.copy(), close.copy()
        f = np.exp(rng.normal(0, 0.1, c2[cut:].shape))
        h2[cut:] *= f * 1.3
        l2[cut:] *= f * 0.7
        c2[cut:] *= f
        V2, _m = build_potential_series(h2, l2, c2, topo["members"], **kw)
        assert np.array_equal(V2[:n + 1], V[:n + 1])
        assert not np.array_equal(V2[n + 1:], V[n + 1:])


def test_rolling_window_matches_direct_estimator(market):
    _r, high, low, close, _l = market
    D = rolling_cs_illiquidity(high, low, close, 21)
    assert np.all(np.isnan(D[:21])) and np.all(np.isfinite(D[21:]))
    for t in (21, 300, 755):
        for i in (0, 7, 33):
            direct = corwin_schultz_illiquidity(high[t - 21:t + 1, i],
                                                low[t - 21:t + 1, i],
                                                close[t - 21:t + 1, i])
            assert D[t, i] == pytest.approx(direct, rel=1e-13, abs=0)


# ── potential ────────────────────────────────────────────────────────────────
def test_potential_nonnegative_bounded_and_calibration_constants(
        market, realistic):
    _r, high, low, close, _l = market
    topo, h0 = realistic
    V, meta = build_potential_series(high, low, close, topo["members"],
                                     calib_days=252, eps_bar=h0["eps_bar"])
    assert V.shape == (close.shape[0] - 252, h0["n_vertices"])
    assert meta["t_start"] == 252
    assert np.all(np.isfinite(V)) and np.all(V >= 0)
    bound = h0["eps_bar"] / (0.05 * meta["v_max"])
    assert np.max(V) <= bound
    # fixed constants: V is the closed formula with scalar D_ref, v_max
    assert np.ndim(meta["D_ref"]) == 0 and np.ndim(meta["v_max"]) == 0
    D, D_ref = meta["D_vertex"], meta["D_ref"]
    expect = h0["eps_bar"] * (D_ref / (D + 0.05 * D_ref)) / meta["v_max"]
    np.testing.assert_allclose(V, expect, rtol=1e-15)
    # the common illiquidity level moves V: the shocked assets deepen it
    shocked = np.arange(0, 50, 7)
    assert np.ptp(V[:, shocked].mean(axis=1)) > 0.1 * h0["eps_bar"]


def test_cross_sectional_constants_vary(market, realistic):
    _r, high, low, close, _l = market
    topo, h0 = realistic
    V, meta = build_potential_series(high, low, close, topo["members"],
                                     calib_days=252, eps_bar=h0["eps_bar"],
                                     normalization="cross_sectional")
    assert meta["D_ref"].shape == (V.shape[0],)
    assert np.ptp(meta["D_ref"]) > 0 and np.ptp(meta["v_max"]) > 0
    assert np.all(V >= 0)
    # every day is renormalised to max ṽ = 1
    np.testing.assert_allclose(V.max(axis=1), h0["eps_bar"], rtol=1e-14)


def test_zero_sentiment_is_identity(market, realistic):
    _r, high, low, close, _l = market
    topo, h0 = realistic
    kw = dict(calib_days=252, eps_bar=h0["eps_bar"])
    V0, m0 = build_potential_series(high, low, close, topo["members"], **kw)
    for psi in (0.0, np.zeros(V0.shape[0])):
        V1, m1 = build_potential_series(high, low, close, topo["members"],
                                        sentiment=psi, beta_s=0.8, **kw)
        assert np.array_equal(V1, V0)
        assert m1["warnings"] == []
    V2, _m = build_potential_series(high, low, close, topo["members"],
                                    sentiment=1.0, beta_s=0.2, **kw)
    assert not np.array_equal(V2, V0)


def test_uniform_modulation_rejected_with_warning():
    _r, high, low, close, _l = synthetic_market(6, 200, seed=2)
    same = [np.repeat(a[:, :1], 6, axis=1) for a in (high, low, close)]
    members = [[i] for i in range(6)]
    kw = dict(calib_days=100, eps_bar=1.7)
    V0, _m = build_potential_series(*same, members, **kw)
    V1, meta = build_potential_series(*same, members, sentiment=0.9,
                                      beta_s=0.5, **kw)
    assert np.array_equal(V1, V0)
    assert meta["sentiment"]["rejected_days"] == V0.shape[0]
    assert any("proportional to I" in w for w in meta["warnings"])


def test_sentiment_truncation_is_reported(market, realistic):
    _r, high, low, close, _l = market
    topo, h0 = realistic
    V, meta = build_potential_series(high, low, close, topo["members"],
                                     calib_days=252, eps_bar=h0["eps_bar"],
                                     sentiment=1.0, beta_s=4.0)
    assert meta["sentiment"]["truncated_entries"] > 0
    assert any("truncated at 0" in w for w in meta["warnings"])
    assert np.all(V >= 0) and np.any(V == 0)


def test_sentiment_length_must_match_dynamics(market, realistic):
    _r, high, low, close, _l = market
    topo, h0 = realistic
    with pytest.raises(ValueError):
        build_potential_series(high, low, close, topo["members"],
                               calib_days=252, eps_bar=h0["eps_bar"],
                               sentiment=np.ones(10), beta_s=0.1)


# ── time grid and providers ──────────────────────────────────────────────────
def test_time_scale_closes_one_period_in_t_gap(realistic):
    _t, h0 = realistic
    nu = time_scale(h0["lambda2"])
    assert abs(h0["lambda2"] * nu * 21 - 2 * np.pi) <= 1e-12
    with pytest.raises(ValueError):
        time_scale(0.0)


def test_zoh_provider_constant_on_each_day_and_linear_agrees_on_grid():
    rng = np.random.default_rng(11)
    A = rng.normal(size=(6, 6))
    H0 = A @ A.T
    V = rng.uniform(0, 2, (9, 6))
    nu = 0.73
    tau = tau_grid(9, nu)
    zoh, lin = ZOHProvider(H0, V, tau), LinearProvider(H0, V, tau)
    for n in range(8):
        Hn = H0 + np.diag(V[n])
        for t in (tau[n], tau[n] + 0.37 * nu,
                  np.nextafter(tau[n + 1], -np.inf)):
            np.testing.assert_array_equal(zoh(t), Hn)
        np.testing.assert_array_equal(lin(tau[n]), zoh(tau[n]))
        mid = H0 + np.diag(0.5 * (V[n] + V[n + 1]))
        np.testing.assert_allclose(lin(tau[n] + 0.5 * nu), mid, rtol=1e-15)
    np.testing.assert_array_equal(lin(tau[8]), zoh(tau[8]))
    np.testing.assert_array_equal(lin.batch(tau), zoh.batch(tau))
    E, Phi = zoh.eigensystem(tau[3] + 0.1)
    np.testing.assert_allclose(Phi @ np.diag(E) @ Phi.T,
                               H0 + np.diag(V[3]), atol=1e-12)
