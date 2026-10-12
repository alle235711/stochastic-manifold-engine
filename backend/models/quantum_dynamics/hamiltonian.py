"""
hamiltonian.py — free Hamiltonian H₀ of the correlation metric graph.
================================================================================
Vertex (lumped-mass) Laplacian of the metric graph built by
models.metric_graph.build_metric_graph_topology, in the mass-weighted basis:

    K  = Σ_e (1/L_e)(e_u − e_v)(e_u − e_v)ᵀ   self-loops add nothing,
                                              multi-edges add their weights
    M  = diag(m_v),  m_v = ½ Σ_{e∋v} L_e      a self-loop adds L_e to m_v
    H₀ = M^{-1/2} K M^{-1/2}                  real, symmetric, PSD

The state ψ_v = m_v^{1/2}·u_v lives in the asset (vertex) basis, so
p_v = |ψ_v|² is the mass on vertex v (fused vertices are labelled "A+B").
The kernel of H₀ is spanned by m^{1/2} restricted to each component.
Scales: ε̄ = tr(H₀)/N_v and λ₂ = second eigenvalue (connected graph).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from models.metric_graph import build_metric_graph_topology

H0_MODES = ("calibration", "full")
_LAMBDA1_FLOOR = -1e-12


def _components(n: int, u: np.ndarray, v: np.ndarray):
    """Connected components of the vertex graph (self-loops ignored)."""
    keep = u != v
    adj = coo_matrix((np.ones(int(keep.sum())), (u[keep], v[keep])),
                     shape=(n, n))
    return connected_components(adj, directed=False)


def build_h0(topology: Dict[str, Any]) -> Dict[str, Any]:
    """Assemble H₀ = M^{-1/2} K M^{-1/2} from a metric-graph topology.

    ``topology`` needs ``n_vertices``, ``u``, ``v``, ``lengths``; the
    optional ``vertex_labels`` / ``member_labels`` / ``members`` are carried
    through. Raises ValueError on invalid geometry or if H₀ fails validation
    (exact symmetry, finiteness, λ₁ ≥ −1e-12).
    """
    n = int(topology["n_vertices"])
    u = np.asarray(topology["u"], dtype=np.int64).ravel()
    v = np.asarray(topology["v"], dtype=np.int64).ravel()
    lengths = np.asarray(topology["lengths"], dtype=np.float64).ravel()
    if n < 1:
        raise ValueError("n_vertices must be positive")
    if not (u.size == v.size == lengths.size):
        raise ValueError("u, v and lengths must have the same length")
    if u.size and (min(u.min(), v.min()) < 0 or max(u.max(), v.max()) >= n):
        raise ValueError("edge endpoint out of range")
    if not np.all(np.isfinite(lengths)) or np.any(lengths <= 0):
        raise ValueError("edge lengths must be finite and > 0")

    # stiffness: np.add.at accumulates multi-edges; the (u, v) and (v, u)
    # entries receive the same summands in the same order → exact symmetry
    link = u != v
    lu, lv, w = u[link], v[link], 1.0 / lengths[link]
    K = np.zeros((n, n))
    np.add.at(K, (lu, lu), w)
    np.add.at(K, (lv, lv), w)
    np.add.at(K, (lu, lv), -w)
    np.add.at(K, (lv, lu), -w)

    # lumped mass: half of every incident edge end (a loop has two ends)
    mass = 0.5 * (np.bincount(u, weights=lengths, minlength=n)
                  + np.bincount(v, weights=lengths, minlength=n))
    if np.any(mass <= 0):
        raise ValueError("every vertex needs at least one incident edge")

    s = 1.0 / np.sqrt(mass)
    H0 = K * np.outer(s, s)          # s_i s_j == s_j s_i → exactly symmetric
    if not np.all(np.isfinite(H0)):
        raise ValueError("H0 is not finite")
    if not np.array_equal(H0, H0.T):
        raise ValueError("H0 is not exactly symmetric")

    evals, evecs = np.linalg.eigh(H0)
    if evals[0] < _LAMBDA1_FLOOR:
        raise ValueError(f"H0 is not PSD: lambda_1 = {evals[0]:.3e}")

    n_comp, comp = _components(n, u, v)
    labels: List[str] = list(topology.get("vertex_labels")
                             or [f"V{i}" for i in range(n)])
    members = topology.get("member_labels") or [[lab] for lab in labels]
    return {
        "H0": H0,
        "K": K,
        "M": np.diag(mass),
        "mass": mass,
        "sqrt_mass": np.sqrt(mass),
        "L_tot": float(lengths.sum()),
        "n_vertices": n,
        "labels": labels,
        "member_labels": [list(m) for m in members],
        "members": topology.get("members"),
        "eps_bar": float(np.trace(H0) / n),
        "lambda2": float(evals[1]) if n > 1 else float("nan"),
        "eigenvalues": evals,
        "eigenvectors": evecs,
        "norm2": float(max(abs(evals[0]), abs(evals[-1]))),
        "n_components": int(n_comp),
        "component_labels": comp,
    }


def h0_from_returns(
    returns: np.ndarray,
    labels: Optional[List[str]] = None,
    *,
    calib_days: int,
    h0_mode: str = "calibration",
    m: Optional[int] = None,
    delta: float = 0.02,
):
    """Topology + H₀ from returns: calibration rows only unless h0_mode="full".

    The Marchenko–Pastur cleaning inside build_metric_graph_topology sees the
    same rows, so with "calibration" nothing after ``calib_days`` enters H₀.
    """
    if h0_mode not in H0_MODES:
        raise ValueError(f"h0_mode must be one of {H0_MODES}")
    R = np.asarray(returns, dtype=np.float64)
    rows = R[:int(calib_days)] if h0_mode == "calibration" else R
    topo = build_metric_graph_topology(rows, labels, mp_clip=True, m=m,
                                       delta=float(delta))
    return topo, build_h0(topo)
