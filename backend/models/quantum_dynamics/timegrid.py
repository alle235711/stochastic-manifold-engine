"""
timegrid.py — time scale, τ grid and H(τ) providers.
================================================================================
τ = ν·t with ν = 2π/(λ₂·T_gap): one trading day is Δτ = ν, and the slowest
free mode (λ₂) completes one period in T_gap days (default 21).

Providers are callables H(τ) → (N × N) Hermitian matrix; ``batch(taus)``
returns the stacked matrices. Both providers below share the grid
τ_n = n·ν and the diagonal potentials V_n (one row per dynamics day):

* ZOHProvider (default, causal): H(τ) = H₀ + diag(V_n) on [τ_n, τ_{n+1}).
  ``eigensystem(τ)`` exposes the cached eigendecomposition of each H_n, so
  the exact ZOH propagator and the adiabatic diagnostics share one eigh.
* LinearProvider: V interpolated linearly between V_n and V_{n+1} inside the
  day — for the Magnus-4 sensitivity analysis only (it uses V_{n+1} during
  day n, hence it is not causal inside the day).
"""

from __future__ import annotations

from typing import Optional

import numpy as np

T_GAP_DEFAULT = 21


def time_scale(lambda2: float, T_gap: float = T_GAP_DEFAULT) -> float:
    """ν = 2π/(λ₂·T_gap) — Δτ of one trading day."""
    lam = float(lambda2)
    if not np.isfinite(lam) or lam <= 0.0:
        raise ValueError(f"lambda2 must be finite and > 0, got {lam}")
    if not float(T_gap) > 0.0:
        raise ValueError("T_gap must be > 0")
    return 2.0 * np.pi / (lam * float(T_gap))


def tau_grid(n_days: int, nu: float) -> np.ndarray:
    """τ_n = n·ν, n = 0 … n_days − 1."""
    return float(nu) * np.arange(int(n_days), dtype=np.float64)


def _hamiltonian_stack(H0: np.ndarray, V: np.ndarray) -> np.ndarray:
    """H_n = H₀ + diag(V_n), stacked (T × N × N)."""
    H = np.repeat(np.asarray(H0, dtype=np.float64)[None], V.shape[0], axis=0)
    idx = np.arange(H.shape[1])
    H[:, idx, idx] += V
    return H


class _GridProvider:
    def __init__(self, H0, V, tau):
        self.H0 = np.asarray(H0, dtype=np.float64)
        self.V = np.asarray(V, dtype=np.float64)
        self.tau = np.asarray(tau, dtype=np.float64)
        if self.V.ndim != 2 or self.V.shape[1] != self.H0.shape[0]:
            raise ValueError("V must be (T × N) with N = dim(H0)")
        if self.tau.shape != (self.V.shape[0],):
            raise ValueError("tau must have one entry per row of V")
        if self.tau.size > 1 and not np.all(np.diff(self.tau) > 0):
            raise ValueError("tau must be strictly increasing")
        self.n = self.H0.shape[0]

    def segment(self, tau) -> np.ndarray:
        """Index n of the segment [τ_n, τ_{n+1}) containing τ (clipped)."""
        k = np.searchsorted(self.tau, tau, side="right") - 1
        return np.clip(k, 0, self.tau.size - 1)

    def __call__(self, tau: float) -> np.ndarray:
        return self.batch(np.asarray([tau], dtype=np.float64))[0]


class ZOHProvider(_GridProvider):
    """Piecewise-constant H(τ) = H₀ + diag(V_n) on [τ_n, τ_{n+1})."""

    def __init__(self, H0, V, tau):
        super().__init__(H0, V, tau)
        self.H = _hamiltonian_stack(self.H0, self.V)
        self.H.flags.writeable = False
        self._E: Optional[np.ndarray] = None
        self._Phi: Optional[np.ndarray] = None

    def batch(self, taus) -> np.ndarray:
        return self.H[self.segment(np.asarray(taus, dtype=np.float64))]

    def eigensystems(self):
        """(E[T, N], Φ[T, N, N]) of every H_n — computed once, then cached."""
        if self._E is None:
            E, Phi = np.linalg.eigh(self.H)
            E.flags.writeable = False
            Phi.flags.writeable = False
            self._E, self._Phi = E, Phi
        return self._E, self._Phi

    def eigensystem(self, tau: float):
        E, Phi = self.eigensystems()
        n = int(self.segment(tau))
        return E[n], Phi[n]


class LinearProvider(_GridProvider):
    """H(τ) = H₀ + diag((1 − w)V_n + w V_{n+1}), w = (τ − τ_n)/(τ_{n+1} − τ_n).

    At the grid points it coincides exactly with ZOHProvider; beyond the last
    point it stays at V_{T−1}.
    """

    def batch(self, taus) -> np.ndarray:
        taus = np.asarray(taus, dtype=np.float64)
        T = self.tau.size
        if T == 1:
            V = np.broadcast_to(self.V[0], taus.shape + (self.n,))
        else:
            k = np.clip(self.segment(taus), 0, T - 2)
            t0, t1 = self.tau[k], self.tau[k + 1]
            w = np.clip((taus - t0) / (t1 - t0), 0.0, 1.0)[..., None]
            V = (1.0 - w) * self.V[k] + w * self.V[k + 1]
        H = np.repeat(self.H0[None], V.shape[0], axis=0)
        idx = np.arange(self.n)
        H[:, idx, idx] += V
        return H
