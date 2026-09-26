"""
Phase 1 reference tests for models.metric_graph.secular — exact spectrum of
H = -d²/dx² + V (V constant per edge) via bond scattering, cross-checked
against the vertex-matrix formulation.

All closed forms must agree to relative error <= 1e-10.
"""

import numpy as np
import pytest

from models.metric_graph.core import MetricGraph
from models.metric_graph.secular import secular_spectrum, vertex_sigma

TOL = 1e-10


def _assert_matches(got, expected, tol=TOL):
    got = np.array(sorted(got), dtype=float)
    expected = np.array(sorted(expected), dtype=float)
    assert got.size == expected.size, f"count {got.size} != expected {expected.size}"
    for g, x in zip(got, expected):
        err = abs(g - x) if x == 0 else abs(g - x) / abs(x)
        assert err <= tol, f"got {g!r} vs expected {x!r}, rel err {err:.3e}"


# ── 1. interval length L (Neumann): (nπ/L)², n >= 0 ──────────────────────────
@pytest.mark.parametrize("L", [1.0, 1.3, 2.7])
def test_interval_neumann(L):
    g = MetricGraph(2, [0], [1], [L], edge_potential=[0.0])
    lam_max = (3.2 * np.pi / L) ** 2
    r = secular_spectrum(g, lam_max)
    expected = [(n * np.pi / L) ** 2 for n in range(0, 100) if (n * np.pi / L) ** 2 <= lam_max]
    _assert_matches(r["lam"], expected)


# ── 2. cycle as a self-loop: 0 simple, (2πn/L)² double ───────────────────────
@pytest.mark.parametrize("L", [1.0, 2.0])
def test_cycle_self_loop(L):
    g = MetricGraph(1, [0], [0], [L], edge_potential=[0.0])
    lam_max = (2 * np.pi * 2 / L) ** 2 + 1.0
    r = secular_spectrum(g, lam_max)
    expected = [0.0]
    for n in range(1, 100):
        val = (2 * np.pi * n / L) ** 2
        if val <= lam_max:
            expected += [val, val]                 # double
    _assert_matches(r["lam"], expected)
    # multiplicities: 0 simple, positives double
    assert r["mult"][0] == 1
    assert all(m == 2 for m in r["mult"][1:])


# ── 3. cycle as two parallel edges L1, L2: (2πn/(L1+L2))² double ──────────────
#      Together this exercises multi-edges AND degree-2 invisibility (the same
#      cycle represented with a mid-vertex must give the self-loop spectrum).
def test_cycle_two_parallel_edges():
    L1, L2 = 0.6, 0.9
    Lc = L1 + L2
    g = MetricGraph(2, [0, 0], [1, 1], [L1, L2], edge_potential=[0.0, 0.0])
    lam_max = (2 * np.pi * 2 / Lc) ** 2 + 1.0
    r = secular_spectrum(g, lam_max)
    expected = [0.0]
    for n in range(1, 100):
        val = (2 * np.pi * n / Lc) ** 2
        if val <= lam_max:
            expected += [val, val]
    _assert_matches(r["lam"], expected)

    # degree-2 invisibility: same cycle as a single self-loop of length Lc
    g_loop = MetricGraph(1, [0], [0], [Lc], edge_potential=[0.0])
    r_loop = secular_spectrum(g_loop, lam_max)
    _assert_matches(r["lam"], r_loop["lam"])


def test_degree_two_vertex_is_invisible():
    """Subdividing an edge with a degree-2 vertex leaves the spectrum unchanged."""
    g = MetricGraph(2, [0], [1], [2.0], edge_potential=[0.0])
    # subdivide into 0-2 (0.8) and 2-1 (1.2); vertex 2 has degree 2
    g_sub = MetricGraph(3, [0, 2], [2, 1], [0.8, 1.2], edge_potential=[0.0, 0.0])
    lam_max = 60.0
    _assert_matches(secular_spectrum(g, lam_max)["lam"],
                    secular_spectrum(g_sub, lam_max)["lam"])


# ── 4. star with m equal edges: 0, (nπ/L)² simple, ((n+½)π/L)² mult m-1 ──────
@pytest.mark.parametrize("m", [3, 4, 5])
def test_star_equal_edges(m):
    L = 1.0
    u = [0] * m
    v = list(range(1, m + 1))
    g = MetricGraph(m + 1, u, v, [L] * m, edge_potential=[0.0] * m)
    lam_max = 12.0
    r = secular_spectrum(g, lam_max)
    expected = [0.0]                               # n=0 symmetric
    expected += [((0.5) * np.pi / L) ** 2] * (m - 1)   # (½π)², mult m-1
    expected += [(np.pi / L) ** 2]                 # n=1 symmetric, simple
    # next antisymmetric (1.5π)² ~ 22.2 > 12, next symmetric (2π)² ~ 39.5 > 12
    expected = [e for e in expected if e <= lam_max]
    _assert_matches(r["lam"], expected)
    # the (½π)² level must carry multiplicity m-1
    idx = int(np.argmin([abs(x - (0.5 * np.pi) ** 2) for x in r["unique"]]))
    assert r["mult"][idx] == m - 1


# ── 5. constant potential c on all edges: V=0 spectrum shifted by c ──────────
@pytest.mark.parametrize("c", [2.0, 5.0])
def test_constant_potential_shift(c):
    L = 1.0
    g0 = MetricGraph(2, [0], [1], [L], edge_potential=[0.0])
    gc = MetricGraph(2, [0], [1], [L], edge_potential=[c])
    lam_max = c + 45.0
    r0 = secular_spectrum(g0, lam_max - c)
    rc = secular_spectrum(gc, lam_max)
    expected = [mu + c for mu in r0["lam"]]
    _assert_matches(rc["lam"], expected)


# ── 6. random multigraph: two formulations agree + soft Weyl count ───────────
def _random_graph():
    rng = np.random.default_rng(20240517)
    # chain 0-1-...-7 (connected) + duplicate (0,1) [multi-edge] + (2,2) [loop]
    u = np.array([0, 1, 2, 3, 4, 5, 6, 0, 2, 1, 4, 7])
    v = np.array([1, 2, 3, 4, 5, 6, 7, 1, 2, 5, 6, 3])
    L = rng.uniform(0.5, 1.5, u.size)
    c = rng.uniform(0.0, 5.0, u.size)
    return MetricGraph(8, u, v, L, edge_potential=c)


def test_random_graph_structure():
    g = _random_graph()
    assert g.n_edges == 12 and g.n_vertices == 8
    assert np.any(g.u == g.v)                                   # a self-loop
    pairs = list(zip(g.u.tolist(), g.v.tolist()))
    assert len(pairs) != len(set(pairs))                        # a multi-edge
    assert g.n_components == 1
    assert g.beta_1 == 12 - 8 + 1


def test_random_graph_two_formulations_agree():
    g = _random_graph()
    lam_max = 25.0
    r = secular_spectrum(g, lam_max)
    checked = 0
    for lam in r["unique"]:
        if lam < 1e-6:
            continue
        smin, smax, min_abs_sin = vertex_sigma(g, lam)
        if min_abs_sin > 0.05:                     # away from vertex-matrix poles
            ratio = smin / smax
            assert ratio <= 1e-9, f"M not singular at λ={lam}: σmin/σmax={ratio:.2e}"
            checked += 1
    assert checked >= 5


def test_random_graph_weyl_soft():
    g = _random_graph()
    lam_max = 25.0
    r = secular_spectrum(g, lam_max)
    count = len(r["lam"])
    weyl = g.L_tot / np.pi * np.sqrt(lam_max)
    # soft control: the potential raises eigenvalues, so count <= Weyl, and not
    # wildly fewer.
    assert count <= weyl + 3
    assert count >= 0.5 * weyl - 3
