"""
observables.py — spectral / localization / nodal / heat observables.
================================================================================
All quantities are computed from the FEM eigenpairs on the fine mesh together
with the assembled FemSystem (for the consistent mass and the per-edge DOF
sequences). Degenerate levels use the spectral-projector density
ρ(x) = Σ_{j∈cluster} |ψ_j(x)|² so the reported mass/IPR is basis-independent.
"""

from __future__ import annotations

from typing import List

import numpy as np

# 3-point Gauss–Legendre on [0, 1] (exact for the degree-4 integrand ψ⁴).
_G3_XI = np.array([0.5 - 0.5 * np.sqrt(3.0 / 5.0), 0.5, 0.5 + 0.5 * np.sqrt(3.0 / 5.0)])
_G3_W = np.array([5.0, 8.0, 5.0]) / 18.0


def spectral_gap(eigenvalues: np.ndarray) -> float:
    lam = np.sort(np.asarray(eigenvalues, dtype=np.float64))
    return float(lam[1] - lam[0]) if lam.size >= 2 else 0.0


def weyl_remainder(eigenvalues: np.ndarray, L_tot: float) -> List[float]:
    """N(λ_n) − (L_tot/π)√λ_n per mode (N counts with multiplicity)."""
    lam = np.sort(np.asarray(eigenvalues, dtype=np.float64))
    out = []
    for n, lv in enumerate(lam, start=1):
        out.append(float(n - (L_tot / np.pi) * np.sqrt(max(lv, 0.0))))
    return out


def vertex_mass(vec: np.ndarray, fem, n_vertices: int) -> np.ndarray:
    """Per-vertex mass: each half-arc attributed to its adjacent endpoint.

    Uses the consistent element mass, so the returned vector sums to vᵀMv.
    """
    mass = np.zeros(int(n_vertices))
    for e, seq in enumerate(fem.edge_dofs):
        ne = seq.size - 1
        h = float(fem.edge_h[e])
        ue, ve = int(seq[0]), int(seq[-1])
        for j in range(ne):
            pa, pb = vec[seq[j]], vec[seq[j + 1]]
            e_mass = (h / 6.0) * (2.0 * pa * pa + 2.0 * pa * pb + 2.0 * pb * pb)
            center = (j + 0.5) / ne
            if center < 0.5:
                mass[ue] += e_mass
            elif center > 0.5:
                mass[ve] += e_mass
            else:
                mass[ue] += 0.5 * e_mass
                mass[ve] += 0.5 * e_mass
    return mass


def _integral_psi_pow(vecs: List[np.ndarray], fem, power: int) -> float:
    """∫ (Σ_j ψ_j²)^{power/2}-style integral: power=2 → ∫ρ, power=4 → ∫ρ²,
    with ρ = Σ_j ψ_j². For a single vector this is ∫ψ² (power=2) / ∫ψ⁴ (power=4)."""
    total = 0.0
    for e, seq in enumerate(fem.edge_dofs):
        ne = seq.size - 1
        h = float(fem.edge_h[e])
        for j in range(ne):
            a, b = seq[j], seq[j + 1]
            # ρ at the Gauss points = Σ_j (ψ_j linear)²
            rho = np.zeros(_G3_XI.size)
            for vec in vecs:
                psi = vec[a] * (1.0 - _G3_XI) + vec[b] * _G3_XI
                rho += psi * psi
            integrand = rho if power == 2 else rho * rho
            total += h * float(np.sum(_G3_W * integrand))
    return total


def ipr(vecs: List[np.ndarray], fem) -> float:
    """IPR = ∫ρ² / (∫ρ)² with ρ = Σ_{j∈cluster} |ψ_j|² (single vector → ∫ψ⁴/(∫ψ²)²)."""
    denom = _integral_psi_pow(vecs, fem, 2)
    num = _integral_psi_pow(vecs, fem, 4)
    return float(num / denom ** 2) if denom > 0 else 0.0


def nodal_count(vec: np.ndarray, fem, n_vertices: int, vertex_tol: float = 1e-9):
    """Interior sign changes of ψ; None if ψ vanishes at a vertex."""
    if np.any(np.abs(vec[:int(n_vertices)]) <= vertex_tol):
        return None
    nu = 0
    for seq in fem.edge_dofs:
        vals = vec[seq]
        nu += int(np.sum(vals[:-1] * vals[1:] < 0))
    return int(nu)


def heat_trace(eigenvalues: np.ndarray, *, n_t: int = 12, trunc_tol: float = 1e-6) -> List[List[float]]:
    """Z(t) = Σ e^{−λ_n t}, only for t where e^{−λ_max t} <= trunc_tol."""
    lam = np.asarray(eigenvalues, dtype=np.float64)
    lam = lam[lam > 1e-12]                         # drop the constant (λ=0) mode
    if lam.size == 0:
        return []
    lam_max = float(lam.max())
    t_min = np.log(1.0 / trunc_tol) / lam_max
    ts = np.geomspace(t_min, t_min * 50.0, n_t)
    return [[float(t), float(np.sum(np.exp(-lam * t)))] for t in ts]
