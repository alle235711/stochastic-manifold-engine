"""
adiabatic.py — instantaneous eigensystems, level tracking and adiabaticity.
================================================================================
The eigensystems (E_n, Φ_n) of H_n are the ones the ZOH propagator already
uses (ZOHProvider.eigensystems): computed once, reused here.

* Tracking: between consecutive days the labels follow the eigenvectors,
  not the energy order — linear_sum_assignment on |⟨φ_i(t_{n−1})|φ_j(t_n)⟩|²
  (tracked labels × all levels), then the phase is fixed so that
  ⟨φ(t_{n−1})|φ(t_n)⟩ is real and positive.
* Gap Δ_n = E₁ − E₀ on the tracked levels.
* Adiabaticity A_n = |⟨φ₁(t_n)|(H_{n+1} − H_n)|φ₀(t_n)⟩| / (ν Δ_n²), one
  value per switch n → n+1 (it uses H_{n+1}: known at t_{n+1}).
* Near-crossings: local minima Δ_k with max(A_{k−1}, A_k) ≥ a_threshold,
  reported with c₀ one day before and one day after.
* Populations c_m(t_n) = |⟨φ_m(t_n)|ψ(t_n)⟩|²; c₀ is the fidelity to the
  instantaneous ground state.
"""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
from scipy.optimize import linear_sum_assignment


def _phase_of(z: np.ndarray) -> np.ndarray:
    """Unit factor that makes z real and positive (1 where z == 0)."""
    mag = np.abs(z)
    safe = np.where(mag > 0, mag, 1.0)
    return np.where(mag > 0, np.conj(z) / safe, 1.0)


def _initial_phase(vecs: np.ndarray) -> np.ndarray:
    """Deterministic start: the largest-modulus component real and > 0."""
    k = np.argmax(np.abs(vecs), axis=0)
    return _phase_of(vecs[k, np.arange(vecs.shape[1])])


def track_levels(E: np.ndarray, Phi: np.ndarray,
                 n_track: int = 4) -> Dict[str, Any]:
    """Follow the lowest ``n_track`` levels of day 0 through the sequence.

    E : (T, N) ascending eigenvalues, Phi : (T, N, N) eigenvectors (columns).
    Returns index (T, K) of the eigh column carried by each label, the
    phase-fixed tracked vectors (T, N, K), their energies (T, K) and the
    day-to-day continuity |⟨φ_k(t_{n−1})|φ_k(t_n)⟩| (T, K; 1 at n = 0).
    """
    E = np.asarray(E)
    Phi = np.asarray(Phi)
    T, N = E.shape
    K = int(min(max(int(n_track), 1), N))
    real = np.isrealobj(Phi)
    index = np.empty((T, K), dtype=np.int64)
    vecs = np.empty((T, N, K), dtype=Phi.dtype if real else np.complex128)
    cont = np.ones((T, K))

    index[0] = np.arange(K)
    ph = _initial_phase(Phi[0][:, :K])
    vecs[0] = Phi[0][:, :K] * (np.real(ph) if real else ph)
    for n in range(1, T):
        ovl = vecs[n - 1].conj().T @ Phi[n]                 # (K, N)
        rows, cols = linear_sum_assignment(-(np.abs(ovl) ** 2))
        order = np.argsort(rows)
        rows, cols = rows[order], cols[order]
        ov = ovl[rows, cols]
        ph = _phase_of(ov)
        index[n] = cols
        vecs[n] = Phi[n][:, cols] * (np.real(ph) if real else ph)
        cont[n] = np.abs(ov)
    energies = np.take_along_axis(E, index, axis=1)
    return {"index": index, "vectors": vecs, "energies": energies,
            "continuity": cont, "n_track": K}


def gap(energies: np.ndarray) -> np.ndarray:
    """Δ_n = E₁ − E₀ on the tracked levels (NaN with a single level)."""
    energies = np.asarray(energies)
    if energies.shape[1] < 2:
        return np.full(energies.shape[0], np.nan)
    return energies[:, 1] - energies[:, 0]


def adiabaticity(vectors: np.ndarray, H: np.ndarray, nu: float,
                 gaps: np.ndarray) -> np.ndarray:
    """A_n = |⟨φ₁(t_n)|(H_{n+1} − H_n)|φ₀(t_n)⟩| / (ν Δ_n²), n = 0…T−2."""
    H = np.asarray(H)
    if vectors.shape[2] < 2 or H.shape[0] < 2:
        return np.full(max(H.shape[0] - 1, 0), np.nan)
    phi0 = vectors[:-1, :, 0]
    phi1 = vectors[:-1, :, 1]
    dH = H[1:] - H[:-1]
    amp = np.einsum("ni,nij,nj->n", phi1.conj(), dH, phi0)
    return np.abs(amp) / (float(nu) * np.asarray(gaps)[:-1] ** 2)


def adiabatic_populations(vectors: np.ndarray,
                          states: np.ndarray) -> np.ndarray:
    """c_m(t_n) = |⟨φ_m(t_n)|ψ(t_n)⟩|² for the given basis (T, N, M)."""
    amp = np.einsum("nim,ni->nm", np.asarray(vectors).conj(), states)
    return np.abs(amp) ** 2


def near_crossings(gaps: np.ndarray, A: np.ndarray, c0: np.ndarray,
                   a_threshold: float = 0.1) -> List[Dict[str, Any]]:
    """Local minima of Δ where the neighbouring switches are non-adiabatic.

    A day k (0 < k < T−1) qualifies if Δ_k < Δ_{k−1}, Δ_k ≤ Δ_{k+1} and
    A_max = max(A_{k−1}, A_k) ≥ a_threshold. Everything reported for k is
    known at t_{k+1}.
    """
    g = np.asarray(gaps, dtype=np.float64)
    out: List[Dict[str, Any]] = []
    for k in range(1, g.size - 1):
        if not (g[k] < g[k - 1] and g[k] <= g[k + 1]):
            continue
        a_max = float(max(A[k - 1], A[k]))
        if a_max >= a_threshold:
            out.append({"index": k, "gap_min": float(g[k]), "A_max": a_max,
                        "c0_before": float(c0[k - 1]),
                        "c0_after": float(c0[k + 1])})
    return out
