"""
Block 2 of models.quantum_dynamics: unitary ZOH / Magnus-4 propagators
(Magnus-2 and Cayley as references), validated on exact identities and on
the non-commuting Rabi problem with a closed-form solution.
"""

import numpy as np
import pytest

from models.quantum_dynamics import (
    LinearProvider,
    ZOHProvider,
    h0_from_returns,
    tau_grid,
    time_scale,
)
from models.quantum_dynamics import propagators as prop
from models.quantum_dynamics.propagators import (
    MagnusGuardError,
    check_guard,
    propagate,
    spectral_norm_hermitian,
    step_magnus4,
    step_zoh,
    unitarity_error,
    unitary_exp,
)
from test_qdyn_hamiltonian import synthetic_market

SX = np.array([[0, 1], [1, 0]], dtype=complex)
SY = np.array([[0, -1j], [1j, 0]])
SZ = np.diag([1.0 + 0j, -1.0])


class Rabi:
    """H(t) = (ω₀/2)σ_z + (Ω₁/2)(cos ωt σ_x + sin ωt σ_y)."""
    n = 2
    w0, W1, w = 1.3, 0.7, 1.1

    def batch(self, t):
        t = np.asarray(t, dtype=float)[:, None, None]
        return (0.5 * self.w0 * SZ + 0.5 * self.W1
                * (np.cos(self.w * t) * SX + np.sin(self.w * t) * SY))

    def __call__(self, t):
        return self.batch(np.array([t]))[0]


class Scaled:
    """H(τ) = g(τ)·H₀ — a commuting family."""

    def __init__(self, H0, g):
        self.H0, self.g, self.n = H0, g, H0.shape[0]

    def batch(self, t):
        return np.asarray(self.g(np.asarray(t)))[:, None, None] * self.H0

    def __call__(self, t):
        return self.batch(np.array([t]))[0]


class Shifted:
    """provider(τ) + c(τ)·I."""

    def __init__(self, base, c):
        self.base, self.c, self.n = base, c, base.n

    def batch(self, t):
        t = np.asarray(t)
        return self.base.batch(t) + self.c(t)[:, None, None] * np.eye(self.n)

    def __call__(self, t):
        return self.batch(np.array([t]))[0]


def _psd(n, seed):
    A = np.random.default_rng(seed).normal(size=(n, n))
    return A @ A.T / n


@pytest.fixture(scope="module")
def big():
    """Realistic N = 50 H₀ (MST + 10) and a random non-negative V."""
    ret, *_rest, labels = synthetic_market(50, 400, seed=0)
    _t, h0 = h0_from_returns(ret, labels, calib_days=252)
    V = np.random.default_rng(3).uniform(0, 2 * h0["eps_bar"], (1261, 50))
    return h0, V, time_scale(h0["lambda2"])


def _small(n=8, T=41, seed=0, dt=0.37):
    H0 = _psd(n, seed)
    V = np.random.default_rng(seed + 1).uniform(0, 1.5, (T, n))
    tau = tau_grid(T, dt)
    return H0, V, tau


# ── unitarity ────────────────────────────────────────────────────────────────
def test_step_unitarity_zoh_and_magnus4_n50(big):
    h0, V, nu = big
    tau = tau_grid(6, nu)
    zoh = ZOHProvider(h0["H0"], V[:6], tau)
    lin = LinearProvider(h0["H0"], V[:6], tau)
    for n in range(5):
        assert unitarity_error(step_zoh(zoh, tau[n], nu)) <= 1e-13
        nsub = int(np.ceil(nu * lin.grid_norms()[n:n + 2].max()))
        h = nu / nsub
        for j in (0, nsub // 2, nsub - 1):
            U = step_magnus4(lin, tau[n] + j * h, h)
            assert unitarity_error(U) <= 1e-13
    rz = propagate(zoh, tau, method="zoh")
    assert rz["diagnostics"]["max_step_unitarity"] <= 1e-13
    r4 = propagate(lin, tau[:3], method="magnus4")
    assert r4["diagnostics"]["max_step_unitarity"] <= 1e-13


def test_cumulative_unitarity_1260_zoh_steps_n50(big):
    h0, V, nu = big
    tau = tau_grid(V.shape[0], nu)
    zoh = ZOHProvider(h0["H0"], V, tau)
    psi0 = np.zeros(50, dtype=complex)
    psi0[0] = 1.0
    r = propagate(zoh, tau, psi0=psi0, method="zoh")
    assert r["diagnostics"]["n_steps"] == 1260
    U = r["U"]
    assert unitarity_error(U) <= 1e-10
    assert r["diagnostics"]["cumulative_unitarity"] <= 1e-10
    assert abs(np.linalg.norm(r["states"][-1]) - 1.0) <= 1e-11
    np.testing.assert_allclose(r["states"][-1], U[:, 0], atol=1e-12)


# ── exact identities ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("method", ["zoh", "magnus4"])
def test_composition(method):
    H0, V, tau = _small()
    prov = (ZOHProvider if method == "zoh" else LinearProvider)(H0, V, tau)
    full = propagate(prov, tau, method=method, checkpoints=[17])
    first = propagate(prov, tau[:18], method=method)["U"]
    second = propagate(prov, tau[17:], method=method)["U"]
    assert np.linalg.norm(full["U"] - second @ first, 2) <= 1e-12
    assert np.linalg.norm(full["checkpoints"][17] - first, 2) <= 1e-12


@pytest.mark.parametrize("method", ["zoh", "magnus4", "magnus2", "cayley"])
def test_time_reversal(method):
    H0, V, tau = _small()
    prov = (ZOHProvider if method == "zoh" else LinearProvider)(H0, V, tau)
    fwd = propagate(prov, tau, method=method)["U"]
    bwd = propagate(prov, tau[::-1], method=method)["U"]
    assert np.linalg.norm(bwd @ fwd - np.eye(8), 2) <= 1e-10
    psi0 = np.linalg.eigh(H0)[1][:, 2].astype(complex)
    back = propagate(prov, tau[::-1], psi0=fwd @ psi0, method=method)
    assert np.linalg.norm(back["states"][-1] - psi0) <= 1e-10


def test_commuting_family_matches_exact_exponential():
    H0 = _psd(8, 4)
    tau = tau_grid(31, 0.41)
    f = np.random.default_rng(9).uniform(-0.5, 0.8, 30)

    def piecewise(t):
        k = np.clip(np.searchsorted(tau, t, side="right") - 1, 0, 29)
        return 1.0 + f[k]

    exact = unitary_exp(H0, float(np.sum(1.0 + f) * 0.41))
    for m in ("zoh", "magnus2", "magnus4"):
        U = propagate(Scaled(H0, piecewise), tau, method=m)["U"]
        assert np.linalg.norm(U - exact, 2) <= 1e-12

    T = tau[-1]
    lin = Scaled(H0, lambda t: 1.0 + 0.3 * t / T)
    cub = Scaled(H0, lambda t: 1.0 + 0.3 * (t / T) ** 3 - 0.2 * (t / T) ** 2)
    U2 = propagate(lin, tau, method="magnus2")["U"]
    assert np.linalg.norm(U2 - unitary_exp(H0, T * 1.15), 2) <= 1e-12
    U4 = propagate(cub, tau, method="magnus4")["U"]
    G = T * (1.0 + 0.3 / 4 - 0.2 / 3)
    assert np.linalg.norm(U4 - unitary_exp(H0, G), 2) <= 1e-12


@pytest.mark.parametrize("method", ["zoh", "magnus4"])
def test_static_hamiltonian_keeps_eigenstates(big, method):
    h0, V, nu = big
    n_days = 200 if method == "zoh" else 6
    Vs = np.repeat(V[:1], n_days, axis=0)
    tau = tau_grid(n_days, nu)
    prov = (ZOHProvider if method == "zoh" else LinearProvider)(h0["H0"],
                                                                Vs, tau)
    _E, Phi = np.linalg.eigh(h0["H0"] + np.diag(V[0]))
    for k in (0, 1, 25):
        r = propagate(prov, tau, psi0=Phi[:, k].astype(complex),
                      method=method, track_unitary=False)
        fid = np.abs(Phi[:, k] @ r["states"][-1]) ** 2
        assert fid >= 1.0 - 1e-12


@pytest.mark.parametrize("method", ["zoh", "magnus4"])
def test_gauge_shift_leaves_probabilities_invariant(method):
    H0, V, tau = _small(n=10, T=121, seed=5, dt=0.1)
    base = (ZOHProvider if method == "zoh" else LinearProvider)(H0, V, tau)
    if method == "zoh":
        cn = np.random.default_rng(2).uniform(-1, 1, tau.size)

        def c(t):
            return cn[base.segment(t)]
    else:
        def c(t):
            return 0.8 * np.sin(0.7 * np.asarray(t)) + 0.3
    psi0 = np.zeros(10, dtype=complex)
    psi0[3] = 1.0
    r0 = propagate(base, tau, psi0=psi0, method=method)
    r1 = propagate(Shifted(base, c), tau, psi0=psi0, method=method)
    np.testing.assert_array_equal(r0["diagnostics"]["substeps"],
                                  r1["diagnostics"]["substeps"])
    p0, p1 = np.abs(r0["states"]) ** 2, np.abs(r1["states"]) ** 2
    assert np.max(np.abs(p0 - p1)) <= 1e-13


# ── Rabi: observed orders against the exact propagator ──────────────────────
def _rabi_exact(T=20.0):
    r = Rabi
    H_rot = 0.5 * (r.w0 - r.w) * SZ + 0.5 * r.W1 * SX
    U = unitary_exp(SZ, 0.5 * r.w * T) @ unitary_exp(H_rot, T)
    om = np.hypot(r.W1, r.w - r.w0)
    return U, (r.W1 / om) ** 2 * np.sin(om * T / 2) ** 2


@pytest.mark.parametrize("method,order", [("magnus4", 4), ("magnus2", 2),
                                          ("cayley", 2), ("zoh", 1)])
def test_rabi_observed_order(method, order):
    U_ex, P_ex = _rabi_exact()
    assert abs(abs(U_ex[1, 0]) ** 2 - P_ex) <= 1e-14
    errs, dP = [], None
    for n in (100, 200, 400, 800):
        U = propagate(Rabi(), np.linspace(0.0, 20.0, n + 1),
                      method=method)["U"]
        errs.append(np.linalg.norm(U - U_ex, 2))
        dP = abs(abs(U[1, 0]) ** 2 - P_ex)
    observed = np.log2(np.array(errs[:-1]) / np.array(errs[1:]))
    assert np.all(np.abs(observed - order) <= 0.1), observed
    if method == "magnus4":
        assert dP <= 1e-8


# ── Magnus convergence guard ─────────────────────────────────────────────────
def test_guard_is_asserted_on_every_substep():
    H = _psd(6, 1)
    nH = float(spectral_norm_hermitian(H))

    def const(t):
        return H

    step_magnus4(const, 0.0, 0.99 / nH)
    with pytest.raises(MagnusGuardError):
        step_magnus4(const, 0.0, 1.01 / nH)
    with pytest.raises(MagnusGuardError):
        check_guard(np.array([0.1, 0.5]), np.array([1.0, 1.0]),
                    np.array([1.0, 2.1]), 1.0)
    # sub-steps per interval = ⌈Δτ·max‖H‖₂/θ⌉
    tau = np.linspace(0.0, 3.0, 4)
    r = propagate(const, tau, method="magnus4")
    assert np.all(r["diagnostics"]["substeps"] == int(np.ceil(nH)))
    assert r["diagnostics"]["guard_max"] <= 1.0


def test_guard_refines_on_hidden_norm_spike():
    H = 0.1 * _psd(4, 2) / float(spectral_norm_hermitian(_psd(4, 2)))
    spike = np.diag([30.0, 0, 0, 0])

    class Spiky:
        n = 4

        def batch(self, t):
            t = np.asarray(t, dtype=float)
            bump = np.exp(-0.5 * ((t - prop._C1) / 0.02) ** 2)
            return H + bump[:, None, None] * spike

        def __call__(self, t):
            return self.batch(np.array([t]))[0]

    # probes at 0, 0.5, 1 see ‖H‖ ≈ 0.1 → one sub-step, whose first Gauss
    # point sits on the spike: the guard must refine that interval
    tau = np.array([0.0, 1.0, 2.0])
    r = propagate(Spiky(), tau, method="magnus4")
    d = r["diagnostics"]
    assert d["guard_refinements"] >= 1 and d["guard_max"] <= 1.0
    assert d["substeps"][0] >= 30 and d["substeps"][1] == 1
    for k, n in enumerate(d["substeps"]):
        h = 1.0 / n
        starts = tau[k] + h * np.arange(n)
        for c in (prop._C1, prop._C2):
            nrm = spectral_norm_hermitian(Spiky().batch(starts + c * h))
            assert np.all(h * nrm <= 1.0)


def test_internal_guard_assertion_in_batched_path(monkeypatch):
    H = _psd(5, 3)
    tau = np.linspace(0.0, 4.0, 3)

    def too_few(provider, a, d, theta, method):
        return np.ones(d.size, dtype=np.int64), 0.0, 0

    monkeypatch.setattr(prop, "_plan_substeps", too_few)
    with pytest.raises(MagnusGuardError):
        propagate(lambda t: 3.0 * H, tau, method="magnus4")


def test_initial_unitary_and_checkpoints():
    H0, V, tau = _small(n=6, T=12, seed=8)
    prov = ZOHProvider(H0, V, tau)
    U0 = unitary_exp(_psd(6, 11), 0.7)
    r = propagate(prov, tau, U0=U0, method="zoh", checkpoints=[0, 4, 11])
    plain = propagate(prov, tau, method="zoh", checkpoints=[4])
    np.testing.assert_allclose(r["U"], plain["U"] @ U0, atol=1e-14)
    np.testing.assert_allclose(r["checkpoints"][4],
                               plain["checkpoints"][4] @ U0, atol=1e-14)
    np.testing.assert_allclose(r["checkpoints"][0], U0, atol=0)
    assert r["states"] is None
