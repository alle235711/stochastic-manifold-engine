r"""
secular.py — Exact spectrum of H = -d²/dx² + V on a metric graph, V constant
per edge (Kirchhoff–Neumann vertex conditions).
================================================================================
Primary formulation: bond scattering (Kottos–Smilansky). With 2|E| directed
bonds, propagation D(λ) = diag(e^{i k_e L_e}) and Kirchhoff vertex scattering

    σ^{(v)}_{b'b} = 2 k_b / (Σ_{f∋v} k_f) − δ_{b' = \hat b}      (\hat b = reverse of b)

λ is an eigenvalue iff  I − U(λ),  U(λ) = D(λ)·S,  is singular; the multiplicity
is dim ker(I − U). k_e = √(λ − c_e) on the principal branch (imaginary when
λ < c_e). This is pole-free at sin(k_e L_e) = 0, which is exactly where the
symmetric star modes live — that is why scattering, not the vertex matrix, is
primary.

A self-loop of length L at v contributes BOTH its directed bonds to v (two
ends), so it adds 2k to Σ_{f∋v} k_f and can back-scatter into either of its
two bonds.

Secondary formulation (cross-check only, valid away from the poles
sin(k_e L_e) = 0): the vertex matrix

    M_uu(λ) = −Σ_{e∋u} k_e cot(k_e L_e),   M_uv(λ) = Σ_{e=(u,v)} k_e csc(k_e L_e)

with a self-loop of length L at u adding −2k cot(kL) + 2k csc(kL) to M_uu. At an
eigenvalue (away from poles) M(λ) is singular.

Special points handled analytically instead of by the scan:
* λ = 0 for V ≡ 0 (constant per component): multiplicity = number of components.
* globally-uniform potential c* > 0: reduced to the V ≡ 0 problem by the shift
  μ = λ − c*, so the branch point at λ = c* (where every k_e = 0 and the vertex
  sums vanish) is never evaluated numerically.
For heterogeneous potentials a single edge hitting k_e = 0 keeps the vertex sums
strictly positive (other edges contribute), so no scan exclusion is needed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy.optimize import minimize_scalar

from .core import MetricGraph, POTENTIAL_EDGE_CONSTANT


@dataclass
class _Bonds:
    be: np.ndarray      # edge index per bond            (2E,)
    orig: np.ndarray    # origin vertex per bond         (2E,)
    term: np.ndarray    # terminus vertex per bond       (2E,)
    rev: np.ndarray     # reverse-bond index             (2E,)
    outs: List[np.ndarray]   # bonds originating at each vertex


def _build_bonds(graph: MetricGraph) -> _Bonds:
    E = graph.n_edges
    u, v = graph.u, graph.v
    idx = np.arange(E, dtype=np.int64)
    be = np.repeat(idx, 2)
    orig = np.empty(2 * E, dtype=np.int64)
    term = np.empty(2 * E, dtype=np.int64)
    orig[0::2], orig[1::2] = u, v
    term[0::2], term[1::2] = v, u
    rev = np.empty(2 * E, dtype=np.int64)
    rev[0::2] = 2 * idx + 1
    rev[1::2] = 2 * idx
    outs = [np.where(orig == vtx)[0] for vtx in range(graph.n_vertices)]
    return _Bonds(be, orig, term, rev, outs)


def _wavenumbers(lam: float, c: np.ndarray) -> np.ndarray:
    """k_e = √(λ − c_e), principal branch (imaginary when λ < c_e)."""
    return np.sqrt((lam - c).astype(np.complex128))


def _scattering_U(graph: MetricGraph, lam: float, bonds: _Bonds
                  ) -> Tuple[np.ndarray, np.ndarray]:
    """U(λ) = D(λ)·S and the per-vertex wavenumber sums K_v (for the guard)."""
    c = graph.edge_constant_potential()
    L = graph.lengths
    k = _wavenumbers(lam, c)
    kb = k[bonds.be]                    # wavenumber carried by each bond
    Lb = L[bonds.be]
    n = graph.n_vertices
    K = np.zeros(n, dtype=np.complex128)
    np.add.at(K, bonds.orig, kb)        # Σ over edge-ends at each vertex

    nb = 2 * graph.n_edges
    S = np.zeros((nb, nb), dtype=np.complex128)
    for b in range(nb):
        v_t = bonds.term[b]
        outs = bonds.outs[v_t]
        S[outs, b] = 2.0 * kb[b] / K[v_t]
        S[bonds.rev[b], b] -= 1.0
    D = np.exp(1j * kb * Lb)
    U = D[:, None] * S                  # (D · S)[b',b] = D_{b'} S_{b'b}
    return U, K


def _singular_values(mat: np.ndarray) -> np.ndarray:
    return np.linalg.svd(mat, compute_uv=False)


def _sigma_min_at(graph: MetricGraph, lam: complex, bonds: _Bonds,
                  k_floor: float = 1e-9) -> Tuple[float, Optional[np.ndarray]]:
    U, K = _scattering_U(graph, lam, bonds)
    if np.min(np.abs(K)) < k_floor:
        return np.inf, None             # uniform-vertex branch point → skip
    sv = _singular_values(np.eye(U.shape[0]) - U)
    return float(sv[-1]), sv


def _near_zero_eig(A: np.ndarray, ref: Optional[complex]) -> complex:
    """Eigenvalue of A nearest 0 (or nearest `ref`, for continuation)."""
    ev = np.linalg.eigvals(A)
    j = int(np.argmin(np.abs(ev))) if ref is None else int(np.argmin(np.abs(ev - ref)))
    return complex(ev[j])


def _refine_root(graph: MetricGraph, lam0: float, bonds: _Bonds,
                 iters: int = 60) -> Tuple[float, float, float]:
    """Newton iteration on the near-zero eigenvalue μ(λ) of A = I − U(λ).

    A(λ) is analytic and singular exactly at eigenvalues, so μ(λ) → 0 with
    μ ≈ μ'(λ*)(λ − λ*). Complex Newton converges quadratically to the (real)
    root — unlike σ_min minimisation, which fminbound caps at √eps.

    Returns (λ*, |μ(λ*)|, |Im λ*|).
    """
    nb = 2 * graph.n_edges
    eye = np.eye(nb)
    lam = complex(lam0)
    mu = None
    for _ in range(iters):
        U0, _ = _scattering_U(graph, lam, bonds)
        mu = _near_zero_eig(eye - U0, mu)
        h = 1e-7 * max(1.0, abs(lam))
        U1, _ = _scattering_U(graph, lam + h, bonds)
        mu1 = _near_zero_eig(eye - U1, mu)
        dmu = (mu1 - mu) / h
        if abs(dmu) < 1e-300:
            break
        step = mu / dmu
        lam = lam - step
        if abs(step) <= 1e-15 * max(1.0, abs(lam)):
            break
    U0, _ = _scattering_U(graph, lam, bonds)
    mu = _near_zero_eig(eye - U0, mu)
    return float(lam.real), float(abs(mu)), float(abs(lam.imag))


# ── secondary (vertex-matrix) formulation ────────────────────────────────────
def vertex_matrix(graph: MetricGraph, lam: float) -> np.ndarray:
    c = graph.edge_constant_potential()
    L = graph.lengths
    k = _wavenumbers(lam, c)
    n = graph.n_vertices
    M = np.zeros((n, n), dtype=np.complex128)
    for e in range(graph.n_edges):
        a, b = int(graph.u[e]), int(graph.v[e])
        z = k[e] * L[e]
        sin_z = np.sin(z)
        cot = np.cos(z) / sin_z
        csc = 1.0 / sin_z
        if a != b:
            M[a, a] += -k[e] * cot
            M[b, b] += -k[e] * cot
            M[a, b] += k[e] * csc
            M[b, a] += k[e] * csc
        else:
            M[a, a] += -2.0 * k[e] * cot + 2.0 * k[e] * csc
    return M


def vertex_sigma(graph: MetricGraph, lam: float) -> Tuple[float, float, float]:
    """(σ_min(M), σ_max(M), min_e |sin(k_e L_e)|) — the last flags pole proximity."""
    c = graph.edge_constant_potential()
    k = _wavenumbers(lam, c)
    min_abs_sin = float(np.min(np.abs(np.sin(k * graph.lengths)))) if graph.n_edges else 1.0
    M = vertex_matrix(graph, lam)
    sv = _singular_values(M)
    return float(sv[-1]), float(sv[0]), min_abs_sin


def refine_vertex_root(graph: MetricGraph, lam0: float, window: float) -> float:
    """Locate the σ_min(M) minimum near lam0 (for the two-formulation check)."""
    lo, hi = max(1e-12, lam0 - window), lam0 + window
    res = minimize_scalar(lambda x: vertex_sigma(graph, x)[0],
                          bounds=(lo, hi), method="bounded",
                          options={"xatol": 1e-13})
    return float(res.x)


# ── zero-energy / constant modes ─────────────────────────────────────────────
def _constant_modes(graph: MetricGraph, ctol: float) -> Dict[float, int]:
    """λ = c₀ eigenvalues from components whose edges all share potential c₀.

    Returns {c₀: multiplicity}. For V ≡ 0 this is {0.0: n_components}.
    """
    c = graph.edge_constant_potential()
    labels = graph.components()
    modes: Dict[float, int] = {}
    for comp in range(labels.max() + 1 if graph.n_vertices else 0):
        verts = np.where(labels == comp)[0]
        emask = np.isin(graph.u, verts) | np.isin(graph.v, verts)
        if not np.any(emask):
            continue                     # isolated vertex carries no L² space
        cvals = c[emask]
        if np.ptp(cvals) <= ctol:
            c0 = round(float(cvals[0]), 12)
            modes[c0] = modes.get(c0, 0) + 1
    return modes


# ── main entry point ─────────────────────────────────────────────────────────
def secular_spectrum(
    graph: MetricGraph,
    lam_max: float,
    *,
    ds: Optional[float] = None,
    tol: float = 1e-8,
    mult_tol: float = 1e-6,
    ctol: float = 1e-12,
    xatol: float = 1e-12,
) -> Dict[str, Any]:
    """Exact spectrum in [0, lam_max] for an edge-constant potential.

    Returns a dict with sorted `unique` eigenvalues, per-value `mult`, the flat
    `lam` list (each eigenvalue repeated by multiplicity), and `warnings`.
    """
    if graph.potential_mode != POTENTIAL_EDGE_CONSTANT:
        raise ValueError("secular_spectrum requires edge_constant potential mode")
    if graph.n_edges == 0:
        return {"unique": [], "mult": [], "lam": [], "warnings": ["no edges"]}

    c = graph.edge_constant_potential()
    warnings: List[str] = []

    # Globally-uniform c* > 0: shift μ = λ − c* onto the V ≡ 0 problem.
    if np.ptp(c) <= ctol and float(c[0]) > ctol:
        c0 = float(c[0])
        base = MetricGraph(
            n_vertices=graph.n_vertices, u=graph.u.copy(), v=graph.v.copy(),
            lengths=graph.lengths.copy(), potential_mode=POTENTIAL_EDGE_CONSTANT,
            edge_potential=np.zeros(graph.n_edges),
        )
        sub = secular_spectrum(base, max(0.0, lam_max - c0), ds=ds, tol=tol,
                               mult_tol=mult_tol, ctol=ctol, xatol=xatol)
        unique = [round(mu + c0, 12) for mu in sub["unique"]]
        return {"unique": unique, "mult": sub["mult"],
                "lam": [mu + c0 for mu in sub["lam"]],
                "warnings": sub["warnings"] + ["uniform potential: shifted V≡0 spectrum"]}

    bonds = _build_bonds(graph)

    # analytic zero-energy modes
    modes = _constant_modes(graph, ctol)
    found: List[Tuple[float, int]] = []
    for c0, m in modes.items():
        if c0 <= lam_max + 1e-12:
            found.append((float(c0), int(m)))

    # positive scan on s = √λ
    L_tot = graph.L_tot
    if ds is None:
        ds = np.pi / (60.0 * L_tot)
    s_max = np.sqrt(max(lam_max, 0.0))
    if s_max > ds:
        s_grid = np.arange(ds, s_max + ds, ds)
        f = np.empty(s_grid.size)
        for i, s in enumerate(s_grid):
            f[i], _ = _sigma_min_at(graph, float(s) ** 2, bonds)
        # local minima among finite points → Newton-refine each candidate
        for i in range(1, s_grid.size - 1):
            fi = f[i]
            if not np.isfinite(fi):
                continue
            if fi <= f[i - 1] and fi <= f[i + 1]:
                lam0 = float(s_grid[i]) ** 2
                lam_star, mu_abs, im_abs = _refine_root(graph, lam0, bonds)
                if mu_abs >= tol:
                    continue                         # spurious (non-root) minimum
                if im_abs > 1e-7 * max(1.0, abs(lam_star)):
                    continue                         # off the real axis
                if lam_star < -1e-9 or lam_star > lam_max + 1e-9:
                    continue
                _, sv = _sigma_min_at(graph, lam_star, bonds)
                if sv is None:
                    continue
                mult = int(np.sum(sv < mult_tol))
                found.append((max(lam_star, 0.0), max(mult, 1)))

    # merge roots that coincide (adjacent brackets can both catch one root)
    found.sort()
    unique: List[float] = []
    mult: List[int] = []
    for lam_star, m in found:
        if unique and abs(lam_star - unique[-1]) <= 1e-7 * max(1.0, lam_star):
            mult[-1] = max(mult[-1], m)          # same eigenvalue, keep multiplicity
        else:
            unique.append(lam_star)
            mult.append(m)

    # quasi-degeneracy warnings
    for i in range(1, len(unique)):
        gap = unique[i] - unique[i - 1]
        if gap <= 1e-6 * max(1.0, unique[i]):
            prev = unique[i - 1]
            warnings.append(
                f"quasi-degeneracy: λ={prev:.8g} and λ={unique[i]:.8g} (gap {gap:.2e})")

    lam_flat: List[float] = []
    for lam_star, m in zip(unique, mult):
        lam_flat.extend([lam_star] * m)

    return {"unique": unique, "mult": mult, "lam": lam_flat, "warnings": warnings}
