"""
propagators.py — unitary propagators for i dψ/dτ = H(τ)ψ.
================================================================================
Every exponential of a Hermitian generator is exp(−i h A) = Q e^{−i h w} Q^H
with (w, Q) = numpy.linalg.eigh((A + A^H)/2). Nothing is ever renormalised:
unitarity is measured and reported, not imposed.

* ZOH (exact for piecewise-constant H): U = exp(−i H(τ_left) h), τ_left the
  earlier end of the interval in forward time, so a backward step is the
  exact inverse. A provider with ``eigensystem_batch`` supplies its cached
  eigendecompositions (shared with the adiabatic diagnostics).
* Magnus-4 (Gauss–Legendre, c_{a,b} = ½ ∓ √3/6):
      K = (h/2)(H_a + H_b) + i (√3/12) h² [H_a, H_b]   (Hermitian),
      U = exp(−iK)
  with the convergence guard h·max(‖H_a‖₂, ‖H_b‖₂) ≤ θ (Moan–Niesen's
  sufficient bound is π); each grid interval is split into
  ⌈|Δτ|·max‖H‖₂/θ⌉ sub-steps, refined further if a Gauss point violates it.
* Test references only: Magnus-2 U = exp(−i H(τ + h/2) h) and Cayley
  U = (I + i h H_mid/2)^{-1}(I − i h H_mid/2).

Providers are callables H(τ); optional hooks: ``batch(taus)`` (stacked H),
``norm2(taus)`` (rigorous upper bound of ‖H(τ)‖₂; exact eigvalsh otherwise)
and ``eigensystem_batch(taus)``.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, Optional

import numpy as np

METHODS = ("zoh", "magnus2", "magnus4", "cayley")
_C1 = 0.5 - math.sqrt(3.0) / 6.0
_C2 = 0.5 + math.sqrt(3.0) / 6.0
_CM4 = math.sqrt(3.0) / 12.0
_CHUNK_ELEMS = 2 ** 21            # complex entries per work array
_MAX_REFINE = 40


class MagnusGuardError(ValueError):
    """Raised when a Magnus sub-step violates h·max‖H‖₂ ≤ θ."""


def _dagger(A: np.ndarray) -> np.ndarray:
    return np.swapaxes(A.conj(), -1, -2)


def hermitian_part(A: np.ndarray) -> np.ndarray:
    """(A + A^H)/2 — explicit symmetrisation before every eigh."""
    A = np.asarray(A)
    return 0.5 * (A + _dagger(A))


def spectral_norm_hermitian(H: np.ndarray) -> np.ndarray:
    """‖H‖₂ = max |eig| of the Hermitian part (stack-aware)."""
    w = np.linalg.eigvalsh(hermitian_part(H))
    return np.max(np.abs(w), axis=-1)


def _exp_from_eig(w: np.ndarray, Q: np.ndarray, h) -> np.ndarray:
    """Q e^{−i h w} Q^H; a real Q uses two real products (cos and sin)."""
    x = np.asarray(h, dtype=np.float64)[..., None] * w
    if np.isrealobj(Q):
        Qt = np.swapaxes(Q, -1, -2)
        U = np.empty(Q.shape[:-2] + Q.shape[-2:], dtype=np.complex128)
        U.real = (Q * np.cos(x)[..., None, :]) @ Qt
        U.imag = -((Q * np.sin(x)[..., None, :]) @ Qt)
        return U
    return (Q * np.exp(-1j * x)[..., None, :]) @ _dagger(Q)


def unitary_exp(A: np.ndarray, h=1.0) -> np.ndarray:
    """exp(−i h A) for Hermitian A (stack-aware, h scalar or per matrix)."""
    w, Q = np.linalg.eigh(hermitian_part(A))
    return _exp_from_eig(w, Q, h)


def unitarity_error(U: np.ndarray) -> np.ndarray:
    """‖U^H U − I‖₂ (stack-aware)."""
    U = np.asarray(U)
    D = _dagger(U) @ U
    idx = np.arange(U.shape[-1])
    D[..., idx, idx] -= 1.0
    return spectral_norm_hermitian(D)


def magnus4_generator(Ha: np.ndarray, Hb: np.ndarray, h) -> np.ndarray:
    """K = (h/2)(H_a + H_b) + i (√3/12) h² [H_a, H_b] (stack-aware)."""
    h = np.asarray(h, dtype=np.float64)[..., None, None]
    comm = Ha @ Hb - Hb @ Ha
    return 0.5 * h * (Ha + Hb) + 1j * _CM4 * h * h * comm


def check_guard(h, norm_a, norm_b, theta: float) -> float:
    """Internal assertion of the Magnus guard; returns max h·max‖H‖₂."""
    g = np.abs(np.asarray(h, dtype=np.float64)) * np.maximum(norm_a, norm_b)
    worst = float(np.max(g)) if g.size else 0.0
    if not worst <= theta:
        raise MagnusGuardError(
            f"Magnus convergence guard violated: h*max||H||_2 = {worst:.6g}"
            f" > theta = {theta:g}")
    return worst


# ── provider helpers ─────────────────────────────────────────────────────────
def _batch(provider, taus: np.ndarray) -> np.ndarray:
    fn = getattr(provider, "batch", None)
    if fn is not None:
        return np.asarray(fn(taus))
    return np.stack([np.asarray(provider(float(t))) for t in taus])


def _norms(provider, taus: np.ndarray) -> np.ndarray:
    fn = getattr(provider, "norm2", None)
    if fn is not None:
        return np.asarray(fn(taus), dtype=np.float64)
    out = np.empty(taus.size)
    step = max(1, _CHUNK_ELEMS // max(1, _dim(provider, taus[:1]) ** 2))
    for s in range(0, taus.size, step):
        out[s:s + step] = spectral_norm_hermitian(
            _batch(provider, taus[s:s + step]))
    return out


def _dim(provider, tau0: np.ndarray) -> int:
    n = getattr(provider, "n", None)
    if n is not None:
        return int(n)
    return int(np.asarray(provider(float(tau0[0]))).shape[0])


# ── single steps ─────────────────────────────────────────────────────────────
def step_zoh(provider, tau: float, h: float) -> np.ndarray:
    return unitary_exp(np.asarray(provider(min(tau, tau + h))), h)


def step_magnus2(provider, tau: float, h: float) -> np.ndarray:
    return unitary_exp(np.asarray(provider(tau + 0.5 * h)), h)


def step_magnus4(provider, tau: float, h: float,
                 theta: float = 1.0) -> np.ndarray:
    Ha = np.asarray(provider(tau + _C1 * h))
    Hb = np.asarray(provider(tau + _C2 * h))
    check_guard(h, spectral_norm_hermitian(Ha), spectral_norm_hermitian(Hb),
                theta)
    return unitary_exp(magnus4_generator(Ha, Hb, h), 1.0)


def step_cayley(provider, tau: float, h: float) -> np.ndarray:
    Hm = np.asarray(provider(tau + 0.5 * h))
    eye = np.eye(Hm.shape[0])
    return np.linalg.solve(eye + 0.5j * h * Hm, eye - 0.5j * h * Hm)


# ── sub-step planning (Magnus guard) ─────────────────────────────────────────
def _substep_points(a, d, nsub):
    """Flattened sub-steps: (start τ, signed h, owning interval)."""
    owner = np.repeat(np.arange(nsub.size), nsub)
    first = np.concatenate(([0], np.cumsum(nsub)[:-1]))
    j = np.arange(owner.size) - first[owner]
    h = d[owner] / nsub[owner]
    return a[owner] + j * h, h, owner


def _gauss_nodes(method: str):
    return (0.5,) if method == "magnus2" else (_C1, _C2)


def _plan_substeps(provider, a, d, theta, method):
    b = a + d
    probe = np.concatenate((a, a + 0.5 * d, b))
    nrm = _norms(provider, probe).reshape(3, -1).max(axis=0)
    nsub = np.maximum(1, np.ceil(np.abs(d) * nrm / theta)).astype(np.int64)
    nodes = _gauss_nodes(method)
    refinements = 0
    while True:
        start, h, owner = _substep_points(a, d, nsub)
        g = np.zeros(h.size)
        for c in nodes:
            g = np.maximum(g, _norms(provider, start + c * h))
        worst = np.zeros(nsub.size)
        np.maximum.at(worst, owner, g)
        bad = np.abs(d) / nsub * worst > theta
        if not np.any(bad):
            return nsub, float(np.max(np.abs(h) * g)), refinements
        refinements += 1
        if refinements > _MAX_REFINE:
            raise MagnusGuardError("guard refinement did not converge")
        need = np.ceil(np.abs(d[bad]) * worst[bad] / theta).astype(np.int64)
        nsub[bad] = np.maximum(2 * nsub[bad], need)


# ── batched sub-step exponentials ───────────────────────────────────────────
def _substep_factors(provider, start, h, left, method, theta):
    """Sub-step propagators in factored form (w, Q, t): U = Q e^{−i t w} Q^H.

    Cayley has no such form: it returns (None, U, None).
    """
    if method == "zoh":
        eig = getattr(provider, "eigensystem_batch", None)
        if eig is not None:
            E, Phi = eig(left)
            return E, Phi, h
        w, Q = np.linalg.eigh(hermitian_part(_batch(provider, left)))
        return w, Q, h
    if method == "magnus2":
        w, Q = np.linalg.eigh(hermitian_part(
            _batch(provider, start + 0.5 * h)))
        return w, Q, h
    if method == "cayley":
        Hm = _batch(provider, start + 0.5 * h)
        eye = np.eye(Hm.shape[-1])
        x = 0.5j * h[:, None, None] * Hm
        return None, np.linalg.solve(eye + x, eye - x), None
    ta, tb = start + _C1 * h, start + _C2 * h
    check_guard(h, _norms(provider, ta), _norms(provider, tb), theta)
    K = magnus4_generator(_batch(provider, ta), _batch(provider, tb), h)
    w, Q = np.linalg.eigh(hermitian_part(K))
    return w, Q, np.ones_like(h)


def _interval_products(U_sub, owner, n_int):
    """Ordered product of each interval's sub-steps (later on the left)."""
    counts = np.bincount(owner, minlength=n_int)
    if np.all(counts == 1):
        return U_sub
    first = np.concatenate(([0], np.cumsum(counts)[:-1]))
    P = U_sub[first].copy()
    for j in range(1, int(counts.max())):
        live = np.nonzero(counts > j)[0]
        P[live] = U_sub[first[live] + j] @ P[live]
    return P


# ── driver ───────────────────────────────────────────────────────────────────
def propagate(
    provider,
    tau_grid,
    psi0: Optional[np.ndarray] = None,
    U0: Optional[np.ndarray] = None,
    method: str = "zoh",
    theta: float = 1.0,
    checkpoints: Iterable[int] = (),
    track_unitary: bool = True,
) -> Dict[str, Any]:
    """Ordered product of step propagators along ``tau_grid``.

    tau_grid may be increasing (forward) or decreasing (backward). Returns
    ``states`` (ψ at every grid point, if psi0 is given), ``U`` =
    U(τ_last, τ_0)·U0, ``checkpoints`` {k: U(τ_k, τ_0)·U0} and
    ``diagnostics`` (sub-steps per interval, max per-step and cumulative
    unitarity error, norm drift, Magnus guard). With track_unitary=False
    only ψ is propagated, sub-step by sub-step in factored form (no U, no
    unitarity checks) — the cheap path for long Magnus runs.
    """
    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    tau = np.asarray(tau_grid, dtype=np.float64).ravel()
    if tau.size < 1 or not np.all(np.isfinite(tau)):
        raise ValueError("tau_grid must be finite and non-empty")
    d = np.diff(tau)
    if d.size and not (np.all(d > 0) or np.all(d < 0)):
        raise ValueError("tau_grid must be strictly monotonic")
    if psi0 is None and not track_unitary:
        raise ValueError("track_unitary=False needs psi0")
    N = _dim(provider, tau[:1])
    n_int = d.size
    a = tau[:-1]
    lo = np.minimum(tau[:-1], tau[1:])       # ZOH sample: exact grid point

    if method in ("magnus2", "magnus4") and n_int:
        nsub, guard_max, refinements = _plan_substeps(provider, a, d,
                                                      float(theta), method)
    else:
        nsub = np.ones(n_int, dtype=np.int64)
        guard_max, refinements = None, 0

    psi = None if psi0 is None else np.asarray(psi0, dtype=np.complex128)
    states = None
    if psi is not None:
        states = np.empty((tau.size, N), dtype=np.complex128)
        states[0] = psi
    ucum = np.eye(N, dtype=np.complex128) if track_unitary else None
    marks = sorted({int(k) for k in checkpoints})
    if any(k < 0 or k >= tau.size for k in marks):
        raise ValueError("checkpoint index out of range")
    saved: Dict[int, np.ndarray] = {}
    if track_unitary and 0 in marks:
        saved[0] = ucum.copy()
    step_err = 0.0

    # chunks of whole intervals with a bounded number of sub-steps
    per_chunk = max(1, _CHUNK_ELEMS // (N * N))
    ends = np.cumsum(nsub)
    k0 = 0
    while k0 < n_int:
        base = ends[k0 - 1] if k0 else 0
        k1 = int(np.searchsorted(ends, base + per_chunk, side="right"))
        k1 = min(max(k1, k0 + 1), n_int)
        start, h, owner = _substep_points(a[k0:k1], d[k0:k1], nsub[k0:k1])
        w, Q, t = _substep_factors(provider, start, h, lo[k0:k1][owner],
                                   method, float(theta))
        if track_unitary:
            U_sub = Q if w is None else _exp_from_eig(w, Q, t)
            U_int = _interval_products(U_sub, owner, k1 - k0)
            step_err = max(step_err, float(np.max(unitarity_error(U_int))))
            for j in range(k1 - k0):
                ucum = U_int[j] @ ucum
                if psi is not None:
                    psi = U_int[j] @ psi
                    states[k0 + j + 1] = psi
                if k0 + j + 1 in marks:
                    saved[k0 + j + 1] = ucum.copy()
        else:
            ph = None if w is None else np.exp(-1j * t[:, None] * w)
            Qh = None if w is None else _dagger(Q)
            for s in range(h.size):
                if w is None:
                    psi = Q[s] @ psi
                else:
                    psi = Q[s] @ (ph[s] * (Qh[s] @ psi))
                states[k0 + owner[s] + 1] = psi   # last write = interval end
        k0 = k1

    diag: Dict[str, Any] = {
        "method": method,
        "n_steps": int(n_int),
        "substeps": nsub,
        "total_substeps": int(nsub.sum()),
        "theta": float(theta),
        "guard_max": guard_max,
        "guard_refinements": int(refinements),
    }
    out: Dict[str, Any] = {"tau": tau, "states": states, "diagnostics": diag}
    if track_unitary:
        diag["max_step_unitarity"] = step_err
        diag["cumulative_unitarity"] = float(unitarity_error(ucum))
        right = np.eye(N) if U0 is None else np.asarray(U0)
        out["U"] = ucum @ right
        out["checkpoints"] = {k: M @ right for k, M in saved.items()}
    if states is not None:
        norms = np.linalg.norm(states, axis=1)
        diag["norm_drift"] = float(np.max(np.abs(norms - 1.0)))
        diag["final_norm_error"] = float(abs(norms[-1] - 1.0))
    return out
