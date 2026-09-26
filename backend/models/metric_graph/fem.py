"""
fem.py — P1 finite-element assembly for H = -d²/dx² + V on a metric graph.
================================================================================
Continuous P1 elements with a CONSISTENT mass matrix. One degree of freedom per
vertex (shared by every incident edge; a self-loop maps both of its ends to that
single vertex DOF) plus one DOF per interior mesh node of each edge. The mesh is
uniform on every edge with a caller-supplied element count n_e per edge.

Element matrices on an element of length h:
    K_el = (1/h)[[1,-1],[-1,1]]
    M_el = (h/6)[[2,1],[1,2]]
    W_el[a,b] = ∫ V φ_a φ_b     (2-point Gauss–Legendre, exact for V affine)

The Kirchhoff–Neumann vertex condition is natural to the form, so it is NOT
imposed — sharing the vertex DOF between incident edges realises it exactly.

Assembly is COO → CSR. Every element block is computed once and its off-diagonal
value is written into BOTH (a,b) and (b,a) in the same element order, and CSR
duplicate summation is order-stable, so K, M and W come out symmetric bit for
bit. The generalised problem is (K + W) u = λ M u.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

import numpy as np
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import connected_components

from .core import MetricGraph

# 2-point Gauss–Legendre on [0, 1]: nodes and weights (scaled per element).
_GAUSS_XI = np.array([0.5 - 0.5 / np.sqrt(3.0), 0.5 + 0.5 / np.sqrt(3.0)])
_GAUSS_W = np.array([0.5, 0.5])


@dataclass
class FemSystem:
    K: csr_matrix
    M: csr_matrix
    W: csr_matrix
    n_dof: int
    edge_dofs: List[np.ndarray]     # DOF sequence [u_e, interior…, v_e] per edge
    edge_h: np.ndarray              # element length per edge
    n_elems: np.ndarray             # element count per edge
    dof_component: np.ndarray       # connected-component label per DOF

    @property
    def A(self) -> csr_matrix:
        return (self.K + self.W).tocsr()


def mesh_elements(graph: MetricGraph, h: float) -> np.ndarray:
    """n_e = max(2, ⌈L_e / h⌉) per edge (uniform mesh, at least 2 elements)."""
    h = float(h)
    return np.maximum(2, np.ceil(graph.lengths / h)).astype(np.int64)


def _endpoint_potentials(graph: MetricGraph):
    """(V0, V1) per edge — endpoint values of the affine potential on the edge."""
    return np.asarray(graph.potential_v0, float), np.asarray(graph.potential_v1, float)


def _element_W(h: float, v_left: float, v_right: float, s0: float, L: float) -> np.ndarray:
    """∫ V φ_a φ_b over one element via 2-point Gauss (V affine on the edge)."""
    xi = _GAUSS_XI * h                       # local coords in [0, h]
    w = _GAUSS_W * h
    x = s0 + xi                              # edge parameter at the Gauss points
    Vg = v_left + (v_right - v_left) * (x / L)
    phi0 = 1.0 - xi / h
    phi1 = xi / h
    W = np.zeros((2, 2))
    W[0, 0] = np.sum(w * Vg * phi0 * phi0)
    W[0, 1] = np.sum(w * Vg * phi0 * phi1)
    W[1, 1] = np.sum(w * Vg * phi1 * phi1)
    W[1, 0] = W[0, 1]
    return W


def assemble(graph: MetricGraph, n_elems) -> FemSystem:
    """Assemble K, M, W for the given per-edge element counts (scalar broadcasts)."""
    E = graph.n_edges
    if np.isscalar(n_elems):
        n_elems = np.full(E, int(n_elems), dtype=np.int64)
    n_elems = np.asarray(n_elems, dtype=np.int64)
    n_elems = np.maximum(n_elems, 1)

    # DOF layout: vertices first, then interior nodes edge by edge.
    edge_dofs: List[np.ndarray] = []
    next_dof = graph.n_vertices
    for e in range(E):
        ne = int(n_elems[e])
        interior = np.arange(next_dof, next_dof + ne - 1, dtype=np.int64)
        seq = np.empty(ne + 1, dtype=np.int64)
        seq[0] = graph.u[e]
        seq[-1] = graph.v[e]
        seq[1:-1] = interior
        edge_dofs.append(seq)
        next_dof += ne - 1
    n_dof = next_dof

    V0, V1 = _endpoint_potentials(graph)
    edge_h = graph.lengths / n_elems

    rows: List[int] = []
    cols: List[int] = []
    kv: List[float] = []
    mv: List[float] = []
    wv: List[float] = []

    for e in range(E):
        ne = int(n_elems[e])
        h = float(edge_h[e])
        L = float(graph.lengths[e])
        seq = edge_dofs[e]
        k00 = 1.0 / h
        m_diag = h / 3.0
        m_off = h / 6.0
        for j in range(ne):
            gi, gj = int(seq[j]), int(seq[j + 1])
            We = _element_W(h, V0[e], V1[e], j * h, L)
            # (gi,gi),(gi,gj),(gj,gi),(gj,gj) — off-diagonals written identically
            rows += [gi, gi, gj, gj]
            cols += [gi, gj, gi, gj]
            kv += [k00, -k00, -k00, k00]
            mv += [m_diag, m_off, m_off, m_diag]
            wv += [We[0, 0], We[0, 1], We[1, 0], We[1, 1]]

    shape = (n_dof, n_dof)
    K = coo_matrix((kv, (rows, cols)), shape=shape).tocsr()
    M = coo_matrix((mv, (rows, cols)), shape=shape).tocsr()
    W = coo_matrix((wv, (rows, cols)), shape=shape).tocsr()
    K.sum_duplicates()
    M.sum_duplicates()
    W.sum_duplicates()

    # DOF-component labels: interior DOFs inherit their edge's vertex component.
    vcomp = graph.components()
    dof_component = np.empty(n_dof, dtype=np.int64)
    dof_component[: graph.n_vertices] = vcomp
    for e in range(E):
        seq = edge_dofs[e]
        if seq.size > 2:
            dof_component[seq[1:-1]] = vcomp[graph.u[e]]
    # isolated interior-free consistency via csgraph on the sparsity as a fallback
    if n_dof > graph.n_vertices:
        _, lab = connected_components((K + M), directed=False)
        dof_component = lab

    return FemSystem(K=K, M=M, W=W, n_dof=n_dof, edge_dofs=edge_dofs,
                     edge_h=edge_h, n_elems=n_elems, dof_component=dof_component)
