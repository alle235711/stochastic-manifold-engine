"""
observables.py — asset-basis observables of the evolved state.
================================================================================
Nothing here renormalises ψ: quantities are evaluated on the propagated
state as it is, and norm drift is reported separately.

* p_i(t) = |ψ_i(t)|²; participation ratio PR = 1/Σp² evaluated in the
  scale-invariant form (Σp)²/Σp² (identical at ‖ψ‖ = 1, and within [1, N_v]
  without touching ψ); dominant vertex when p_max ≥ threshold.
* Transition matrices P_{a→b} = |U(t, t₀)_{ba}|².
* ⟨A⟩ = ψ^H A ψ and Var A = ‖(A − ⟨A⟩)ψ‖² for H₀, V(t), H(t), D(t).
* Work identity (exact for ZOH): ⟨H_n⟩ is conserved inside day n, then
      ⟨ψ_{n+1}|H_{n+1}|ψ_{n+1}⟩ − ⟨ψ_n|H_n|ψ_n⟩
          = ⟨ψ_{n+1}|(V_{n+1} − V_n)|ψ_{n+1}⟩.
* Feynman–Kac comparison: φ_{n+1} = e^{−H_n ν}φ_n / ‖·‖ — the only
  normalisation in the package, part of the definition of that classical
  (imaginary-time) model.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np


def asset_populations(states: np.ndarray) -> np.ndarray:
    return np.abs(np.asarray(states)) ** 2


def participation_ratio(p: np.ndarray) -> np.ndarray:
    """PR = (Σp)²/Σp² per row (= 1/Σp² for a normalised state)."""
    p = np.asarray(p, dtype=np.float64)
    return p.sum(axis=-1) ** 2 / np.sum(p * p, axis=-1)


def dominance(p: np.ndarray, labels: Sequence[str],
              threshold: float = 0.3) -> Dict[str, Any]:
    """Dominant vertex per day (None below threshold) and its changes.

    A change is recorded when a dominant vertex differs from the previous
    dominant one (days without dominance are skipped over).
    """
    p = np.asarray(p)
    arg = np.argmax(p, axis=1)
    pmax = p[np.arange(p.shape[0]), arg]
    dominant: List[Optional[str]] = [
        labels[a] if m >= threshold else None for a, m in zip(arg, pmax)]
    changes: List[Dict[str, Any]] = []
    last: Optional[str] = None
    for n, lab in enumerate(dominant):
        if lab is None:
            continue
        if last is not None and lab != last:
            changes.append({"index": n, "from": last, "to": lab,
                            "p_max": float(pmax[n])})
        last = lab
    return {"threshold": float(threshold), "dominant": dominant,
            "p_max": pmax, "changes": changes}


def transition_matrix(U: np.ndarray) -> np.ndarray:
    """P[a, b] = |U_{ba}|² — probability a → b (rows sum to ‖U e_a‖²)."""
    return np.abs(np.asarray(U).T) ** 2


def expectation_dense(A: np.ndarray, states: np.ndarray):
    """⟨A⟩ and Var A for a fixed Hermitian matrix A over all states."""
    Apsi = states @ np.asarray(A).T
    mean = np.real(np.einsum("ni,ni->n", states.conj(), Apsi))
    dev = Apsi - mean[:, None] * states
    return mean, np.real(np.einsum("ni,ni->n", dev.conj(), dev))


def expectation_diagonal(d: np.ndarray, states: np.ndarray):
    """⟨diag(d_n)⟩ and its variance, d given per state (rows)."""
    p = asset_populations(states)
    mean = np.sum(p * d, axis=1)
    var = np.sum(p * (d - mean[:, None]) ** 2, axis=1)
    return mean, var


def work_identity(states: np.ndarray, H0: np.ndarray, V: np.ndarray,
                  h_norms: Optional[np.ndarray] = None) -> Dict[str, Any]:
    """Energy bookkeeping of the ZOH evolution ψ_{n+1} = e^{−iH_nν}ψ_n.

    W[n] = ⟨ψ_n|(V_n − V_{n−1})|ψ_n⟩ (W[0] = 0) is the work of the switch at
    τ_n. Returns the energies ⟨H_n⟩, the in-step conservation error
    |⟨ψ_{n+1}|H_n|ψ_{n+1}⟩ − ⟨ψ_n|H_n|ψ_n⟩| / ‖H_n‖₂, and the cumulative
    residual r_n = (E_n − E_0) − Σ_{k≤n} W_k, relative to |E_0| + Σ|W|.
    ``h_norms`` (‖H_n‖₂ per day) avoids recomputing them when known.
    """
    states = np.asarray(states)
    p = asset_populations(states)
    h0psi = states @ np.asarray(H0).T
    e0 = np.real(np.einsum("ni,ni->n", states.conj(), h0psi))
    E = e0 + np.sum(p * V, axis=1)                          # ⟨ψ_n|H_n|ψ_n⟩
    W = np.zeros(E.size)
    W[1:] = np.sum(p[1:] * (V[1:] - V[:-1]), axis=1)
    post = e0[1:] + np.sum(p[1:] * V[:-1], axis=1)          # ⟨ψ_{n+1}|H_n|…⟩
    if h_norms is None:
        Hn = np.repeat(np.asarray(H0)[None], V.shape[0], axis=0)
        idx = np.arange(Hn.shape[1])
        Hn[:, idx, idx] += V
        w = np.linalg.eigvalsh(Hn)
        h_norms = np.maximum(np.abs(w[:, 0]), np.abs(w[:, -1]))
    conservation = np.abs(post - E[:-1]) / np.asarray(h_norms)[:-1]
    resid = (E - E[0]) - np.cumsum(W)
    scale = abs(E[0]) + float(np.sum(np.abs(W)))
    return {
        "energy": E,
        "work": W,
        "cumulative_work": np.cumsum(W),
        "residual": resid,
        "relative_residual": float(np.max(np.abs(resid)) / scale)
        if scale > 0 else 0.0,
        "step_conservation": conservation,
        "step_conservation_max": float(np.max(conservation))
        if conservation.size else 0.0,
    }


def feynman_kac(E: np.ndarray, Phi: np.ndarray, phi0: np.ndarray,
                nu: float) -> np.ndarray:
    """Imaginary-time chain φ_{n+1} = e^{−H_nν}φ_n / ‖e^{−H_nν}φ_n‖ via eigh.

    The spectrum is shifted by E_n[0] before exponentiating (a scalar factor
    that the normalisation removes) to avoid underflow.
    """
    T = E.shape[0]
    out = np.empty((T, Phi.shape[1]), dtype=np.complex128)
    phi = np.asarray(phi0, dtype=np.complex128)
    out[0] = phi
    for n in range(T - 1):
        decay = np.exp(-(E[n] - E[n, 0]) * float(nu))
        phi = Phi[n] @ (decay * (Phi[n].T.conj() @ phi))
        phi = phi / np.linalg.norm(phi)
        out[n + 1] = phi
    return out
