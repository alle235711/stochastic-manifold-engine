"""
eigensolver.py — smallest eigenpairs of (K + W) u = λ M u with Richardson.
================================================================================
Principal path: eigsh(K+W, k, M=M, sigma=-1, which='LM') shift-invert; a dense
scipy.linalg.eigh is used instead when N_dof <= DENSE_MAX. The problem is solved
component by component (the operator is block diagonal) and merged. Eigenvectors
are M-normalised (uᵀMu = 1); the residual and M-orthonormality are checked and a
breach raises an explicit warning rather than a silent result.

Richardson: with the coarse mesh at n_e elements/edge and the fine mesh at 2·n_e
(so h_fine = h_coarse/2 exactly), λ_R = (4 λ_{h/2} − λ_h)/3, coupled by index on
simple eigenvalues and by cluster mean on degenerate ones; |λ_{h/2} − λ_R| is the
reported error estimator, flagged when it exceeds τ.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import scipy.linalg as sla
from scipy.sparse import csr_matrix
from scipy.sparse.linalg import eigsh

from .core import MetricGraph
from .fem import FemSystem, assemble, mesh_elements

# Dense generalised eigh is O(N_dof³): ~10 s already at N_dof≈2200, which blows
# the <2 s budget (and makes the test suite impractical), while sparse
# shift-invert solves the same problem in ~0.07 s and agrees to ~1e-15. So the
# dense path — the exact/robust one the spec keeps for small systems — is capped
# well below the spec's 2500; shift-invert (the spec's primary "risolutore") is
# the workhorse for everything larger. See report §Deviations.
DENSE_MAX = 1000
CLUSTER_REL = 1e-8
RESIDUAL_TOL = 1e-10
ORTHO_TOL = 1e-10


def default_h(graph: MetricGraph, k: int, tol: float) -> float:
    """h <= (L_tot/(π k))·√(12 τ)  and  h·√V_max <= 0.25."""
    h_acc = (graph.L_tot / (np.pi * max(k, 1))) * np.sqrt(12.0 * tol)
    vmax = graph.V_max
    h_pot = 0.25 / np.sqrt(vmax) if vmax > 0 else np.inf
    return float(min(h_acc, h_pot))


def _solve_block(A: csr_matrix, M: csr_matrix, k: int, dense: bool
                 ) -> Tuple[np.ndarray, np.ndarray]:
    """Smallest `k` eigenpairs of A u = λ M u for one component."""
    n = A.shape[0]
    kk = min(k, n)
    if dense or kk >= n - 1 or n <= 64:
        w, V = sla.eigh(A.toarray(), M.toarray())
        return w[:kk], V[:, :kk]
    # Request a margin of extra eigenpairs with a generous Krylov subspace:
    # a degenerate cluster sitting at the k-th boundary can otherwise lose a
    # copy (eigsh returns the next distinct eigenvalue), which then wrecks the
    # index-wise Richardson pairing. The caller truncates back to k.
    kk_ext = min(2 * kk + 8, n - 1)
    ncv = min(n, max(2 * kk_ext + 1, 40))
    # fixed ARPACK start vector → deterministic output across runs
    v0 = np.random.default_rng(0).standard_normal(n)
    w, V = eigsh(A, k=kk_ext, M=M, sigma=-1.0, which="LM", ncv=ncv, tol=1e-10, v0=v0)
    order = np.argsort(w)
    return w[order], V[:, order]


def solve_fem(system: FemSystem, k: int, dense: Optional[bool] = None) -> Dict[str, Any]:
    """Smallest k eigenpairs of (K+W)u = λ M u on an assembled mesh.

    `dense` overrides the automatic choice (N_dof <= DENSE_MAX → dense), used by
    the principal-vs-dense agreement test.
    """
    A = system.A
    M = system.M
    n_dof = system.n_dof
    if dense is None:
        dense = n_dof <= DENSE_MAX

    comps = np.unique(system.dof_component)
    evals: List[float] = []
    evecs: List[np.ndarray] = []
    for comp in comps:
        idx = np.where(system.dof_component == comp)[0]
        A_sub = A[idx][:, idx]
        M_sub = M[idx][:, idx]
        w, V = _solve_block(A_sub, M_sub, k, dense)
        for j in range(w.size):
            vec = np.zeros(n_dof)
            vec[idx] = V[:, j]
            # M-normalise: uᵀMu = 1
            nrm = float(vec @ (M @ vec))
            if nrm > 0:
                vec = vec / np.sqrt(nrm)
            evals.append(float(w[j]))
            evecs.append(vec)

    order = np.argsort(evals)[:k]
    lam = np.array([evals[i] for i in order])
    U = np.column_stack([evecs[i] for i in order]) if len(order) else np.zeros((n_dof, 0))

    # systematic controls: normwise backward error (well-defined at λ=0, unlike
    # ‖Av-λMv‖/‖Av‖ which is 0/0 for the constant mode).
    A_scale = float(abs(A).max()) if A.nnz else 1.0
    M_scale = float(abs(M).max()) if M.nnz else 1.0
    residual_max = 0.0
    for j in range(lam.size):
        v = U[:, j]
        Av = A @ v
        Mv = M @ v
        num = float(np.linalg.norm(Av - lam[j] * Mv))
        den = (A_scale + abs(lam[j]) * M_scale) * float(np.linalg.norm(v)) + 1e-300
        residual_max = max(residual_max, num / den)
    if U.shape[1]:
        G = U.T @ (M @ U)
        ortho_err = float(np.max(np.abs(G - np.eye(U.shape[1]))))
    else:
        ortho_err = 0.0

    warnings: List[str] = []
    if residual_max > RESIDUAL_TOL:
        warnings.append(f"residual {residual_max:.2e} exceeds {RESIDUAL_TOL:.0e}")
    if ortho_err > ORTHO_TOL:
        warnings.append(f"M-orthonormality error {ortho_err:.2e} exceeds {ORTHO_TOL:.0e}")

    return {
        "eigenvalues": lam,
        "eigenvectors": U,
        "residual_max": residual_max,
        "ortho_err": ortho_err,
        "n_dof": n_dof,
        "warnings": warnings,
    }


def _cluster(lam: np.ndarray, rel: float = CLUSTER_REL) -> List[List[int]]:
    """Group indices of `lam` (ascending) into |Δλ| <= rel·max(1,λ) clusters."""
    groups: List[List[int]] = []
    for i in range(lam.size):
        if groups and abs(lam[i] - lam[groups[-1][-1]]) <= rel * max(1.0, abs(lam[i])):
            groups[-1].append(i)
        else:
            groups.append([i])
    return groups


def solve_metric_graph(
    graph: MetricGraph,
    k: int,
    *,
    h: Optional[float] = None,
    tol: float = 1e-4,
    richardson: bool = True,
) -> Dict[str, Any]:
    """Assemble, solve and (optionally) Richardson-extrapolate the smallest k."""
    if h is None:
        h = default_h(graph, k, tol)
    n_coarse = mesh_elements(graph, h)

    fine_sys = assemble(graph, 2 * n_coarse)
    fine = solve_fem(fine_sys, k)
    lam_fine = fine["eigenvalues"]
    warnings = list(fine["warnings"])

    diagnostics = {
        "n_dof": fine["n_dof"],
        "h": float(np.max(fine_sys.edge_h)) if graph.n_edges else 0.0,
        "residual_max": fine["residual_max"],
        "ortho_err": fine["ortho_err"],
        "tol": tol,
    }

    if not richardson:
        groups = _cluster(lam_fine)
        mult = np.zeros(lam_fine.size, dtype=int)
        for g in groups:
            for i in g:
                mult[i] = len(g)
        diagnostics["error_estimator"] = 0.0
        return {
            "eigenvalues_raw": lam_fine,
            "eigenvalues": lam_fine,
            "multiplicities": mult,
            "eigenvectors": fine["eigenvectors"],
            "system": fine_sys,
            "diagnostics": diagnostics,
            "warnings": warnings,
        }

    coarse_sys = assemble(graph, n_coarse)
    coarse = solve_fem(coarse_sys, k)
    lam_coarse = coarse["eigenvalues"]
    n = min(lam_fine.size, lam_coarse.size)
    lam_fine = lam_fine[:n]
    lam_coarse = lam_coarse[:n]

    groups = _cluster(lam_fine)
    lam_R = np.empty(n)
    mult = np.zeros(n, dtype=int)
    est = 0.0
    for g in groups:
        gf = lam_fine[g]
        gc = lam_coarse[g]
        # cluster-structure mismatch check on the coarse mesh
        if len(g) > 1:
            span = float(gc.max() - gc.min())
            if span > CLUSTER_REL * max(1.0, float(gc.max())):
                warnings.append(
                    f"cluster structure differs between meshes near λ≈{gf.mean():.6g}")
        mf, mc = float(gf.mean()), float(gc.mean())
        lr = (4.0 * mf - mc) / 3.0
        for i in g:
            lam_R[i] = lr
            mult[i] = len(g)
        est = max(est, abs(mf - lr) / max(1.0, abs(lr)))   # relative estimator

    if est > tol:
        warnings.append(f"Richardson error estimator {est:.2e} exceeds tau={tol:.0e}")
    diagnostics["error_estimator"] = float(est)
    diagnostics["n_dof_coarse"] = coarse["n_dof"]

    return {
        "eigenvalues_raw": lam_fine,          # raw on the h/2 mesh
        "eigenvalues": lam_R,                 # Richardson-extrapolated
        "multiplicities": mult,
        "eigenvectors": fine["eigenvectors"],  # on the h/2 mesh
        "system": fine_sys,                    # fine FemSystem (for observables)
        "diagnostics": diagnostics,
        "warnings": warnings,
    }
