"""
metric_graph — Schrödinger operator H = -d²/dx² + V on a metric graph of
correlations. Pure math (no I/O); the OHLCV plumbing lives in
services/metric_graph_service.py.

Phase 1 exposes the exact reference solver (core + secular); fem/eigensolver
(phase 2) and potential/graph/observables + run_metric_graph_spectrum (phase 3)
are added on top.
"""

from typing import Any, Dict, List, Optional

import numpy as np

from .core import MetricGraph, POTENTIAL_EDGE_CONSTANT, POTENTIAL_LINEAR
from .secular import secular_spectrum, vertex_matrix, vertex_sigma
from .fem import assemble, mesh_elements, FemSystem
from .eigensolver import solve_fem, solve_metric_graph, default_h
from .graph import build_metric_graph_topology
from .potential import (
    corwin_schultz_illiquidity,
    normalized_potential_weights,
    vertex_potential_values,
    edge_potentials_from_vertices,
)
from . import observables as _obs

__all__ = [
    "MetricGraph",
    "POTENTIAL_EDGE_CONSTANT",
    "POTENTIAL_LINEAR",
    "secular_spectrum",
    "vertex_matrix",
    "vertex_sigma",
    "assemble",
    "mesh_elements",
    "FemSystem",
    "solve_fem",
    "solve_metric_graph",
    "default_h",
    "run_metric_graph_spectrum",
]

_DEFAULTS = {
    "k": 20,
    "tol": 1e-4,
    "delta": 0.02,
    "m": None,               # None → ⌈N/5⌉
    "mp_clip": True,
    "epsilon": 0.05,
    "Lambda": 1.0,
    "use_median": False,
    "potential_mode": POTENTIAL_LINEAR,
    "max_samples_per_edge": 11,
    "n_sample_modes": 3,
}


def _clean(obj: Any) -> Any:
    """Recursively make JSON-serialisable: numpy → python, NaN/Inf → None."""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return None if not np.isfinite(f) else round(f, 10)
    if isinstance(obj, np.ndarray):
        return _clean(obj.tolist())
    return obj


def _clusters(eigenvalues: np.ndarray, rel: float = 1e-8) -> List[List[int]]:
    groups: List[List[int]] = []
    for i in range(eigenvalues.size):
        if groups and abs(eigenvalues[i] - eigenvalues[groups[-1][-1]]) <= rel * max(1.0, abs(eigenvalues[i])):
            groups[-1].append(i)
        else:
            groups.append([i])
    return groups


def _degraded(reason: str, warnings: Optional[List[str]] = None) -> Dict[str, Any]:
    return {
        "status": "degraded",
        "reason": reason,
        "warnings": warnings or [reason],
        "graph": None,
        "potential": None,
        "spectrum": None,
        "modes": [],
    }


def run_metric_graph_spectrum(
    returns,
    high,
    low,
    close,
    labels: Optional[List[str]] = None,
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Schrödinger spectrum of the correlation metric graph (pure, JSON-safe).

    returns : (T × N) aligned log-returns.  high/low/close : (T' × N) OHLC used
    only for the Corwin–Schultz potential (per column). Returns a dict with the
    graph summary, the potential summary, the raw/extrapolated spectrum with
    multiplicities, per-mode observables, sub-sampled eigenfunctions, diagnostics
    and warnings — or an explicit degraded payload if the data is insufficient.
    """
    p = dict(_DEFAULTS)
    if params:
        p.update({k: v for k, v in params.items() if v is not None})

    R = np.asarray(returns, dtype=np.float64)
    if R.ndim != 2:
        return _degraded("returns must be 2-D (T × N)")
    T, N = R.shape
    if N < 5 or T < 60:
        return _degraded(f"insufficient data: need N>=5, T>=60 (got N={N}, T={T})")

    warnings: List[str] = []
    try:
        topo = build_metric_graph_topology(
            R, labels, mp_clip=bool(p["mp_clip"]), m=p["m"], delta=float(p["delta"]))
    except ValueError as exc:
        return _degraded(str(exc))

    nV = topo["n_vertices"]
    u, v, lengths = topo["u"], topo["v"], topo["lengths"]
    if u.size == 0:
        return _degraded("graph has no edges after contraction", warnings)

    # ── potential from Corwin–Schultz illiquidity ──────────────────────────
    high = np.asarray(high, dtype=np.float64)
    low = np.asarray(low, dtype=np.float64)
    close = np.asarray(close, dtype=np.float64)
    D_asset = np.array([
        corwin_schultz_illiquidity(high[:, i], low[:, i], close[:, i], bool(p["use_median"]))
        for i in range(N)
    ])
    # fused vertices average their members' illiquidity
    D_vertex = np.array([float(np.mean(D_asset[members])) for members in topo["members"]])
    weights = normalized_potential_weights(D_vertex, eps=float(p["epsilon"]))
    v_tilde = weights["v_tilde"]
    pvals = vertex_potential_values(v_tilde, float(p["Lambda"]), topo["L_bar"])

    mode = p["potential_mode"]
    if mode == POTENTIAL_EDGE_CONSTANT:
        c_e = edge_potentials_from_vertices(u, v, pvals, POTENTIAL_EDGE_CONSTANT)
        mg = MetricGraph(nV, u, v, lengths, potential_mode=POTENTIAL_EDGE_CONSTANT,
                         edge_potential=c_e, vertex_labels=topo["vertex_labels"],
                         vertex_members=topo["member_labels"])
    else:
        V0, V1 = edge_potentials_from_vertices(u, v, pvals, POTENTIAL_LINEAR)
        mg = MetricGraph(nV, u, v, lengths, potential_mode=POTENTIAL_LINEAR,
                         potential_v0=V0, potential_v1=V1,
                         vertex_labels=topo["vertex_labels"],
                         vertex_members=topo["member_labels"])

    # ── solve ──────────────────────────────────────────────────────────────
    k = int(p["k"])
    try:
        sol = solve_metric_graph(mg, k, tol=float(p["tol"]))
    except Exception as exc:                                   # pragma: no cover
        return _degraded(f"eigensolve failed: {exc}", warnings)
    warnings += sol["warnings"]

    lam_raw = sol["eigenvalues_raw"]
    lam_ext = sol["eigenvalues"]
    mult = sol["multiplicities"]
    U = sol["eigenvectors"]
    fem = sol["system"]                                         # exact fine mesh

    # ── observables per mode (projector density on degenerate clusters) ────
    L_tot = mg.L_tot
    weyl = _obs.weyl_remainder(lam_ext, L_tot)
    groups = _clusters(lam_ext)
    mass_by_mode: Dict[int, np.ndarray] = {}
    ipr_by_mode: Dict[int, float] = {}
    for g in groups:
        vecs = [U[:, j] for j in g]
        cluster_mass = sum(_obs.vertex_mass(vecs[t], fem, nV) for t in range(len(g))) / len(g)
        cluster_ipr = _obs.ipr(vecs, fem)
        for j in g:
            mass_by_mode[j] = cluster_mass
            ipr_by_mode[j] = cluster_ipr

    modes: List[Dict[str, Any]] = []
    for j in range(lam_ext.size):
        simple = int(mult[j]) == 1
        nu = _obs.nodal_count(U[:, j], fem, nV) if simple else None
        surplus = None
        if nu is not None:
            surplus = int(nu - j)                              # ν_n − (n−1), n=j+1
        modes.append({
            "index": j + 1,
            "eigenvalue_raw": float(lam_raw[j]),
            "eigenvalue": float(lam_ext[j]),
            "multiplicity": int(mult[j]),
            "weyl_remainder": weyl[j],
            "ipr": ipr_by_mode[j],
            "mass_by_vertex": mass_by_mode[j],
            "nodal_count": nu,
            "nodal_surplus": surplus,
        })

    # ── sub-sampled eigenfunctions (bounded) ───────────────────────────────
    n_sample_modes = int(min(p["n_sample_modes"], lam_ext.size))
    max_pts = int(p["max_samples_per_edge"])
    samples = []
    for j in range(n_sample_modes):
        vec = U[:, j]
        edges_samp = []
        for e, seq in enumerate(fem.edge_dofs):
            vals = vec[seq]
            if vals.size > max_pts:
                idx = np.linspace(0, vals.size - 1, max_pts).round().astype(int)
                vals = vals[idx]
            edges_samp.append([round(float(x), 8) for x in vals])
        samples.append({"index": j + 1, "arcs": edges_samp})

    result = {
        "status": "ok",
        "graph": {
            "N": N,
            "n_vertices": nV,
            "n_edges": int(u.size),
            "beta_1": mg.beta_1,
            "L_tot": L_tot,
            "n_components": mg.n_components,
            "contracted_pairs": topo["fused_pairs"],
            "vertex_members": topo["member_labels"],
            "vertex_labels": topo["vertex_labels"],
            # edges in the SAME order as eigenfunction_samples[].arcs
            "edges": [
                {"u": int(u[e]), "v": int(v[e]), "length": float(lengths[e]),
                 "is_tree": bool(topo["is_tree"][e])}
                for e in range(int(u.size))
            ],
            "mp_clip": topo["mp_clip"],
            "q": topo["q"],
            "sigma2": topo["sigma2"],
            "lambda_plus": topo["lam_plus"],
            "n_tree_edges": topo["n_tree"],
            "n_extra_edges": topo["n_extra"],
        },
        "potential": {
            "mode": mode,
            "Lambda": float(p["Lambda"]),
            "epsilon": float(p["epsilon"]),
            "L_bar": topo["L_bar"],
            "D_asset": {labels[i] if labels else f"A{i}": float(D_asset[i]) for i in range(N)},
            "D_vertex": D_vertex,
            "v_tilde": v_tilde,
            "D_ref": weights["D_ref"],
        },
        "spectrum": {
            "raw": lam_raw,
            "extrapolated": lam_ext,
            "multiplicities": mult,
        },
        "modes": modes,
        "eigenfunction_samples": samples,
        "heat_trace": _obs.heat_trace(lam_ext),
        "spectral_gap": _obs.spectral_gap(lam_ext),
        "diagnostics": sol["diagnostics"],
        "warnings": warnings,
    }
    return _clean(result)
