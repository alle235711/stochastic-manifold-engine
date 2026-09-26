"""
Phase 2 invariance tests for the metric-graph FEM solver: vertex renumbering,
degree-2 vertex insertion, potential shift, multiplicities, and the V=0
Nicaise gap / Weyl sanity.
"""

import numpy as np

from models.metric_graph.core import MetricGraph
from models.metric_graph.fem import assemble
from models.metric_graph.eigensolver import solve_fem, solve_metric_graph


def _lin_triangle(u=None, v=None):
    u = [0, 1, 2] if u is None else u
    v = [1, 2, 0] if v is None else v
    return MetricGraph(3, u, v, [1.0, 1.2, 0.8], potential_mode="linear",
                       potential_v0=[0.2, 1.0, 0.5], potential_v1=[3.0, 0.3, 2.0])


def test_vertex_renumbering_invariance():
    g = _lin_triangle()
    perm = np.array([2, 0, 1])
    inv = np.argsort(perm)
    g2 = MetricGraph(3, inv[np.array(g.u)], inv[np.array(g.v)], g.lengths.copy(),
                     potential_mode="linear",
                     potential_v0=g.potential_v0.copy(), potential_v1=g.potential_v1.copy())
    a = np.sort(solve_fem(assemble(g, 16), 6)["eigenvalues"])
    b = np.sort(solve_fem(assemble(g2, 16), 6)["eigenvalues"])
    rel = np.max(np.abs(a - b) / np.maximum(1e-6, np.abs(a)))
    assert rel <= 1e-12, f"renumber rel diff {rel:.2e}"


def test_degree_two_vertex_insertion_invariance():
    """A degree-2 vertex placed on a mesh node leaves the spectrum unchanged."""
    g = MetricGraph(2, [0], [1], [2.0], edge_potential=[0.0])
    # insert vertex 2 at the midpoint; with ne=16 on the whole edge and ne=8 on
    # each half, all mesh nodes coincide.
    g_sub = MetricGraph(3, [0, 2], [2, 1], [1.0, 1.0], edge_potential=[0.0, 0.0])
    a = np.sort(solve_fem(assemble(g, 16), 8)["eigenvalues"])
    b = np.sort(solve_fem(assemble(g_sub, [8, 8]), 8)["eigenvalues"])
    assert np.max(np.abs(a - b)) <= 1e-12


def test_potential_shift_by_constant():
    g = MetricGraph(3, [0, 1, 2], [1, 2, 0], [1.0, 1.2, 0.8], edge_potential=[0.5, 1.0, 2.0])
    c = 3.7
    gc = MetricGraph(3, [0, 1, 2], [1, 2, 0], [1.0, 1.2, 0.8],
                     edge_potential=[0.5 + c, 1.0 + c, 2.0 + c])
    a = np.sort(solve_fem(assemble(g, 60), 6)["eigenvalues"])
    b = np.sort(solve_fem(assemble(gc, 60), 6)["eigenvalues"])
    rel = np.max(np.abs((a + c) - b) / np.maximum(1.0, np.abs(b)))
    assert rel <= 1e-12, f"shift rel diff {rel:.2e}"


def test_star_multiplicity_detected():
    m = 5
    g = MetricGraph(m + 1, [0] * m, list(range(1, m + 1)), [1.0] * m, edge_potential=[0.0] * m)
    r = solve_metric_graph(g, 10)
    lam = r["eigenvalues"]
    mult = r["multiplicities"]
    idx = int(np.argmin(np.abs(lam - (0.5 * np.pi) ** 2)))
    assert mult[idx] == m - 1                       # (½π)² level is (m-1)-fold


def test_cycle_multiplicity_detected():
    g = MetricGraph(1, [0], [0], [1.0], edge_potential=[0.0])   # self-loop cycle
    r = solve_metric_graph(g, 6)
    lam = r["eigenvalues"]
    mult = r["multiplicities"]
    # first positive level (2π)² is a double
    idx = int(np.argmin(np.abs(lam - (2 * np.pi) ** 2)))
    assert mult[idx] == 2


def test_v0_nicaise_gap_and_weyl():
    # connected V=0 star: λ_2 >= π²/L_tot² (Nicaise) and a sane Weyl count
    g = MetricGraph(6, [0] * 5, [1, 2, 3, 4, 5], [1.0] * 5, edge_potential=[0.0] * 5)
    r = solve_metric_graph(g, 12)
    lam = np.sort(r["eigenvalues"])
    assert abs(lam[0]) <= 1e-8                        # λ_1 = 0 (connected)
    assert lam[1] >= np.pi ** 2 / g.L_tot ** 2 - 1e-9  # Nicaise lower bound
    # Weyl: N(λ) ≈ (L_tot/π)√λ — soft two-sided sanity at the largest λ found
    lam_max = lam[-1]
    weyl = g.L_tot / np.pi * np.sqrt(lam_max)
    count = int(np.sum(lam <= lam_max + 1e-9))
    assert 0.4 * weyl - 3 <= count <= weyl + 3
