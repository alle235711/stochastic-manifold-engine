"""
Phase 2 tests for models.metric_graph.fem / eigensolver — the P1 finite-element
solver, validated against the exact secular spectrum of phase 1.
"""

import time

import numpy as np
import pytest
from scipy.linalg import cholesky

from models.metric_graph.core import MetricGraph
from models.metric_graph.fem import assemble
from models.metric_graph.eigensolver import solve_fem, solve_metric_graph
from models.metric_graph.secular import secular_spectrum


def _secular(g, n):
    lam_max = ((n + 4) * np.pi / g.L_tot) ** 2 + g.V_max + 5.0
    return np.array(secular_spectrum(g, lam_max)["lam"][:n])


def _interval(L=1.0, c=0.0):
    return MetricGraph(2, [0], [1], [L], edge_potential=[c])


def _selfloop(L=1.0):
    return MetricGraph(1, [0], [0], [L], edge_potential=[0.0])


def _parallel(L1=0.6, L2=0.9):
    return MetricGraph(2, [0, 0], [1, 1], [L1, L2], edge_potential=[0.0, 0.0])


def _star(m, L=1.0):
    return MetricGraph(m + 1, [0] * m, list(range(1, m + 1)), [L] * m, edge_potential=[0.0] * m)


def _random_graph():
    rng = np.random.default_rng(20240517)
    u = np.array([0, 1, 2, 3, 4, 5, 6, 0, 2, 1, 4, 7])
    v = np.array([1, 2, 3, 4, 5, 6, 7, 1, 2, 5, 6, 3])
    L = rng.uniform(0.5, 1.5, u.size)
    c = rng.uniform(0.0, 5.0, u.size)
    return MetricGraph(8, u, v, L, edge_potential=c)


# ── matrix properties ────────────────────────────────────────────────────────
def test_matrix_symmetry_and_definiteness():
    g = MetricGraph(3, [0, 1, 2], [1, 2, 0], [1.0, 1.2, 0.8],
                    potential_mode="linear",
                    potential_v0=[0.2, 1.0, 0.5], potential_v1=[3.0, 0.3, 2.0])
    sys = assemble(g, 12)
    K = sys.K.toarray()
    M = sys.M.toarray()
    W = sys.W.toarray()
    # exact (bit-for-bit) symmetry
    assert np.array_equal(K, K.T)
    assert np.array_equal(M, M.T)
    assert np.array_equal(W, W.T)
    # K annihilates constants
    ones = np.ones(sys.n_dof)
    assert np.max(np.abs(K @ ones)) <= 1e-12 * np.max(np.abs(K))
    # M positive definite (Cholesky succeeds)
    cholesky(M)
    # W positive semidefinite
    assert np.min(np.linalg.eigvalsh(W)) >= -1e-12 * max(1.0, np.max(np.abs(W)))


# ── convergence order + min-max, against the exact spectrum ─────────────────
CONV_CASES = {
    "interval": (_interval(1.0), 15),
    "selfloop": (_selfloop(1.0), 15),
    "parallel": (_parallel(), 15),
    "star5": (_star(5), 15),
    "random": (_random_graph(), 12),
}


@pytest.mark.parametrize("name", list(CONV_CASES))
def test_p1_convergence_order(name):
    g, n = CONV_CASES[name]
    exact = _secular(g, n)
    base = 40
    errs = []
    for f in (1, 2, 4):
        lam = solve_fem(assemble(g, base * f), n)["eigenvalues"]
        errs.append(np.abs(np.sort(lam)[:n] - exact) / np.maximum(1.0, exact))
    errs = np.array(errs)
    # exclude exactly-representable zero modes and roundoff-limited entries
    mask = (exact > 1e-6) & (errs[2] > 1e-11)
    o1 = np.log2(errs[0][mask] / errs[1][mask])
    o2 = np.log2(errs[1][mask] / errs[2][mask])
    assert mask.sum() >= n - 2
    assert np.all((o1 >= 1.85) & (o1 <= 2.15)), f"h->h/2 orders {o1}"
    assert np.all((o2 >= 1.85) & (o2 <= 2.15)), f"h/2->h/4 orders {o2}"


@pytest.mark.parametrize("name", list(CONV_CASES))
def test_minmax_from_above(name):
    g, n = CONV_CASES[name]
    exact = _secular(g, n)
    lam = np.sort(solve_fem(assemble(g, 80), n)["eigenvalues"])[:n]
    # P1 consistent mass is a min-max method: λ_h >= λ_exact (up to roundoff)
    assert np.all(lam >= exact - 1e-10)


@pytest.mark.parametrize("name", list(CONV_CASES))
def test_richardson_accuracy_default_h(name):
    g, n = CONV_CASES[name]
    exact = _secular(g, n)
    r = solve_metric_graph(g, n)
    lam = np.sort(r["eigenvalues"])[:n]
    rel = np.abs(lam - exact) / np.maximum(1.0, exact)
    assert rel.max() <= 1e-6, f"{name}: max rel err {rel.max():.2e}"
    assert r["diagnostics"]["residual_max"] <= 1e-10
    assert r["diagnostics"]["ortho_err"] <= 1e-10


# ── completeness: dense finds all and only the phase-1 eigenvalues below Λ ───
def test_completeness_random_dense():
    g = _random_graph()
    Lam = 15.0                                   # in a wide gap (14.02 .. 16.90)
    sec = _secular(g, 20)
    sec_below = sec[sec <= Lam]
    lam = np.sort(solve_fem(assemble(g, 50), 20, dense=True)["eigenvalues"])
    fem_below = lam[lam <= Lam]
    assert fem_below.size == sec_below.size
    # each FEM eigenvalue matches its secular partner within the P1 error
    assert np.max(np.abs(fem_below - sec_below)) <= 0.05


# ── principal (shift-invert) vs dense on the same moderate mesh ─────────────
def test_principal_vs_dense_agreement():
    g = _random_graph()
    sys = assemble(g, 120)                        # n_dof > DENSE_MAX (=1000)
    assert sys.n_dof > 1000
    rd = solve_fem(sys, 12, dense=True)
    rs = solve_fem(sys, 12, dense=False)
    ld, ls = np.sort(rd["eigenvalues"]), np.sort(rs["eigenvalues"])
    rel = np.max(np.abs(ld - ls) / np.maximum(1.0, np.abs(ls)))
    assert rel <= 1e-9
    for r in (rd, rs):
        assert r["residual_max"] <= 1e-10
        assert r["ortho_err"] <= 1e-10


# ── V linear (no closed form): self-convergence ratios 4 (P1) and 16 (Rich) ──
def test_v_linear_autoconvergence():
    g = MetricGraph(3, [0, 1, 2], [1, 2, 0], [1.0, 1.2, 0.8],
                    potential_mode="linear",
                    potential_v0=[0.2, 1.0, 0.5], potential_v1=[3.0, 0.3, 2.0])
    k = 6
    lam = {ne: np.sort(solve_fem(assemble(g, ne), k)["eigenvalues"])[:k]
           for ne in (20, 40, 80, 160)}
    # reference-free successive-difference ratios
    p1 = (lam[20] - lam[40]) / (lam[40] - lam[80])
    assert np.all((p1 > 3.6) & (p1 < 4.4)), f"P1 ratios {p1}"

    def R(nc):
        return (4 * lam[2 * nc] - lam[nc]) / 3
    rr = (R(20) - R(40)) / (R(40) - R(80))
    assert np.all((rr > 12.0) & (rr < 20.0)), f"Richardson ratios {rr}"


# ── performance: 50 vertices, MST(49) + 10 = 59 edges, k=20, Richardson ─────
def test_performance_50v_59e():
    rng = np.random.default_rng(7)
    V = 50
    edges = [(i, i + 1) for i in range(V - 1)]        # spanning path
    have = {tuple(sorted(e)) for e in edges}
    while len(edges) < 59:
        a, b = sorted(int(x) for x in rng.integers(0, V, 2))
        if a != b and (a, b) not in have:
            have.add((a, b))
            edges.append((a, b))
    u = np.array([e[0] for e in edges])
    v = np.array([e[1] for e in edges])
    Le = rng.uniform(0.3, 1.2, len(edges))
    ce = rng.uniform(0.0, 3.0, len(edges))
    g = MetricGraph(V, u, v, Le, edge_potential=ce)
    t0 = time.perf_counter()
    r = solve_metric_graph(g, 20)
    dt = time.perf_counter() - t0
    assert r["eigenvalues"].size == 20
    assert dt < 2.0, f"took {dt:.2f}s"
