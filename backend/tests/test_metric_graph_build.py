"""
Phase 3 tests for the graph-building pipeline and the observables/entry point:
Marchenko–Pastur clipping, correlation distance, β_1, MST block structure,
determinism, and the localization / nodal-surplus observables.
"""

import json

import numpy as np

from models.metric_graph import run_metric_graph_spectrum, MetricGraph
from models.metric_graph.graph import (
    clip_correlation_mp,
    correlation_distance,
    contract_short_edges,
    mst_plus_extra_edges,
    build_metric_graph_topology,
)


def _factor_returns(N=18, T=200, B=3, seed=3, rho=0.75):
    rng = np.random.default_rng(seed)
    block = np.repeat(np.arange(B), N // B)
    f = rng.normal(0, 0.01, (T, B))
    R = np.zeros((T, N))
    for i in range(N):
        R[:, i] = rho * f[:, block[i]] + rng.normal(0, 0.008, T)
    return R, block


def _ohlc_from_returns(R, illiquid=(0,), spread_liq=0.002, spread_ill=0.06):
    T, N = R.shape
    close = 100 * np.exp(np.cumsum(R, axis=0))
    spread = np.full(N, spread_liq)
    for i in illiquid:
        spread[i] = spread_ill
    half = close * spread[None, :] / 2
    return close + half, close - half, close        # high, low, close


# ── Marchenko–Pastur clipping ────────────────────────────────────────────────
def test_clip_conserves_trace_unit_diag_psd():
    R, _ = _factor_returns()
    N = R.shape[1]
    corr = np.corrcoef(R.T)
    C, sigma2, lam_plus = clip_correlation_mp(corr, N / R.shape[0])
    assert abs(np.trace(C) - N) < 1e-8               # trace conserved (= N)
    assert np.allclose(np.diag(C), 1.0)              # unit diagonal
    assert np.min(np.linalg.eigvalsh(C)) >= -1e-10   # PSD
    assert np.all(np.abs(C) <= 1.0 + 1e-12)


# ── distance metric axioms ───────────────────────────────────────────────────
def test_distance_metric_axioms():
    R, _ = _factor_returns()
    C, _, _ = clip_correlation_mp(R.T @ R * 0 + np.corrcoef(R.T), R.shape[1] / R.shape[0])
    D = correlation_distance(C)
    assert np.allclose(D, D.T)                        # symmetry
    assert np.allclose(np.diag(D), 0.0)               # identity
    assert np.all(D >= 0.0)                           # non-negativity
    n = D.shape[0]
    for i in range(0, n, 4):
        for j in range(0, n, 4):
            for k in range(0, n, 4):
                assert D[i, k] <= D[i, j] + D[j, k] + 1e-9    # triangle


# ── β_1 = m on a connected graph, preserved by contraction ──────────────────
def test_beta1_equals_m_connected():
    R, _ = _factor_returns()
    topo = build_metric_graph_topology(R)
    g = MetricGraph(topo["n_vertices"], topo["u"], topo["v"], topo["lengths"],
                    edge_potential=np.zeros(topo["u"].size))
    assert g.n_components == 1
    assert g.beta_1 == topo["m"] == topo["n_extra"]


def test_contraction_preserves_beta1_and_makes_self_loop():
    n = 4
    u, v, L = [0, 1, 2, 2], [1, 2, 0, 3], [0.01, 0.01, 0.01, 1.0]  # short triangle + long
    before = MetricGraph(n, u, v, L, edge_potential=[0.0] * 4)
    c = contract_short_edges(n, u, v, L, 0.02)
    after = MetricGraph(c["n_vertices"], c["u"], c["v"], c["lengths"],
                        edge_potential=np.zeros(c["u"].size))
    assert after.beta_1 == before.beta_1
    assert np.any(c["u"] == c["v"])                   # a self-loop resulted


# ── factor block structure → MST links same-block members ───────────────────
def test_mst_links_same_block_members():
    R, block = _factor_returns(N=18, B=3)
    corr = np.corrcoef(R.T)
    C, _, _ = clip_correlation_mp(corr, R.shape[1] / R.shape[0])
    D = correlation_distance(C)
    mst = mst_plus_extra_edges(D, 0)["edges"]
    same = sum(1 for i, j, _ in mst if block[i] == block[j])
    # a spanning tree over B blocks needs exactly B-1 cross-block bridges;
    # every other edge should stay within a block.
    assert same >= (len(mst) - (3 - 1))


# ── determinism ──────────────────────────────────────────────────────────────
def test_determinism_same_seed():
    R, _ = _factor_returns()
    hi, lo, cl = _ohlc_from_returns(R)
    a = run_metric_graph_spectrum(R, hi, lo, cl, params={"k": 8})
    b = run_metric_graph_spectrum(R, hi, lo, cl, params={"k": 8})
    assert json.dumps(a) == json.dumps(b)


# ── observables ──────────────────────────────────────────────────────────────
def test_masses_sum_to_one():
    R, _ = _factor_returns()
    hi, lo, cl = _ohlc_from_returns(R)
    out = run_metric_graph_spectrum(R, hi, lo, cl, params={"k": 8})
    for mode in out["modes"]:
        assert abs(sum(mode["mass_by_vertex"]) - 1.0) < 1e-6


def test_ground_state_localizes_on_illiquid_when_lambda_large():
    R, _ = _factor_returns()
    hi, lo, cl = _ohlc_from_returns(R, illiquid=(0,), spread_ill=0.06)
    out = run_metric_graph_spectrum(R, hi, lo, cl, labels=[f"S{i}" for i in range(R.shape[1])],
                                    params={"k": 6, "Lambda": 50.0})
    mass = np.array(out["modes"][0]["mass_by_vertex"])
    ill_vert = next(i for i, m in enumerate(out["graph"]["vertex_members"]) if "S0" in m)
    assert mass[ill_vert] > 0.5                       # ground state sits in the well
    assert mass[ill_vert] == mass.max()


def test_nodal_surplus_zero_on_tree_and_bounded_on_random():
    R, _ = _factor_returns()
    hi, lo, cl = _ohlc_from_returns(R)
    # tree (m=0 → β_1=0): every defined surplus must be 0
    tree = run_metric_graph_spectrum(R, hi, lo, cl, params={"k": 8, "m": 0})
    assert tree["graph"]["beta_1"] == 0
    for mode in tree["modes"]:
        if mode["nodal_surplus"] is not None:
            assert mode["nodal_surplus"] == 0
    # random graph: 0 <= surplus <= β_1
    rnd = run_metric_graph_spectrum(R, hi, lo, cl, params={"k": 8})
    b1 = rnd["graph"]["beta_1"]
    for mode in rnd["modes"]:
        if mode["nodal_surplus"] is not None:
            assert 0 <= mode["nodal_surplus"] <= b1


# ── phase-A additions: explicit edges + vertex labels ───────────────────────
def test_graph_exposes_edges_and_vertex_labels():
    R, _ = _factor_returns()
    hi, lo, cl = _ohlc_from_returns(R)
    labels = [f"S{i}" for i in range(R.shape[1])]
    out = run_metric_graph_spectrum(R, hi, lo, cl, labels, params={"k": 8})
    g = out["graph"]

    # edges aligned with n_edges and with eigenfunction_samples arcs
    assert len(g["edges"]) == g["n_edges"]
    for e in g["edges"]:
        assert set(e) == {"u", "v", "length", "is_tree"}
        assert 0 <= e["u"] < g["n_vertices"] and 0 <= e["v"] < g["n_vertices"]
        assert e["length"] > 0
    for mode in out["eigenfunction_samples"]:
        assert len(mode["arcs"]) == g["n_edges"]
    # is_tree consistent with the reported tree-edge count
    assert sum(1 for e in g["edges"] if e["is_tree"]) == g["n_tree_edges"]

    # one vertex_label per vertex, aligned with mass_by_vertex
    assert len(g["vertex_labels"]) == g["n_vertices"]
    for mode in out["modes"]:
        assert len(mode["mass_by_vertex"]) == g["n_vertices"]


def test_fused_vertex_label_joins_members_with_plus():
    # near-duplicate assets → a short edge → contraction → a fused vertex whose
    # label joins its members with "+".
    rng = np.random.default_rng(11)
    T, N = 200, 12
    base = rng.normal(0, 0.01, (T, N))
    base[:, 1] = base[:, 0] + 1e-6 * rng.normal(0, 1, T)   # asset 1 ≈ asset 0
    labels = [f"S{i}" for i in range(N)]
    hi, lo, cl = _ohlc_from_returns(base, illiquid=())
    # mp_clip off: keep the raw ρ≈1 so the near-duplicate makes a sub-δ edge
    out = run_metric_graph_spectrum(base, hi, lo, cl, labels, params={"k": 6, "mp_clip": False})
    fused = [lab for lab in out["graph"]["vertex_labels"] if "+" in lab]
    assert fused, "expected at least one fused vertex label"
    assert out["graph"]["n_vertices"] < out["graph"]["N"]
