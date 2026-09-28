"""
Block 3 of models.quantum_dynamics: adiabatic diagnostics (Landau–Zener,
adiabatic theorem, tracked near-crossing) and asset-basis observables
(populations, PR, work identity, Feynman–Kac, transitions).
"""

import numpy as np
import pytest

from models.quantum_dynamics import ZOHProvider, propagate, tau_grid
from models.quantum_dynamics.adiabatic import (
    adiabatic_populations,
    adiabaticity,
    gap,
    near_crossings,
    track_levels,
)
from models.quantum_dynamics.observables import (
    asset_populations,
    dominance,
    feynman_kac,
    participation_ratio,
    transition_matrix,
    work_identity,
)

SX = np.array([[0, 1], [1, 0]], dtype=complex)
SZ = np.diag([1.0 + 0j, -1.0])


class LandauZener:
    """H(t) = (vt/2)σ_z + (g/2)σ_x."""
    n = 2

    def __init__(self, v=1.0, g=0.6):
        self.v, self.g = v, g

    def batch(self, t):
        t = np.asarray(t, dtype=float)[:, None, None]
        return 0.5 * self.v * t * SZ + 0.5 * self.g * SX

    def __call__(self, t):
        return self.batch(np.array([t]))[0]


@pytest.mark.parametrize("T,tol", [(120, 1e-5), (240, 1e-7)])
def test_landau_zener_diabatic_probability(T, tol):
    lz = LandauZener()
    n = 8 * T * T
    _E0, Phi0 = np.linalg.eigh(lz(-float(T)))
    _E1, Phi1 = np.linalg.eigh(lz(float(T)))
    r = propagate(lz, np.linspace(-T, T, n + 1), psi0=Phi0[:, 1],
                  method="magnus4", track_unitary=False)
    assert r["diagnostics"]["guard_max"] <= 1.0
    # adiabatic basis at +T: staying diabatic = ending in the LOWER level
    c = adiabatic_populations(Phi1[None], r["states"][-1:])[0]
    P_D = c[0]
    assert abs(P_D - np.exp(-np.pi * lz.g ** 2 / (2 * lz.v))) <= tol
    # norm drift of 8T² un-renormalised steps: rounding, ~n·ε
    assert abs(c.sum() - 1.0) <= n * 1e-15


def _random_zoh(n=10, T=300, seed=0, nu=0.9):
    rng = np.random.default_rng(seed)
    A = rng.normal(size=(n, n))
    H0 = A @ A.T / n
    V = np.cumsum(rng.normal(0, 0.05, (T, n)), axis=0) ** 2
    tau = tau_grid(T, nu)
    return H0, V, tau, ZOHProvider(H0, V, tau)


def test_population_sums_and_participation_ratio():
    H0, V, tau, prov = _random_zoh()
    E, Phi = prov.eigensystems()
    psi0 = np.zeros(10, dtype=complex)
    psi0[4] = 1.0
    r = propagate(prov, tau, psi0=psi0, method="zoh")
    p = asset_populations(r["states"])
    assert np.max(np.abs(p.sum(axis=1) - 1.0)) <= 1e-12
    c_all = adiabatic_populations(Phi, r["states"])
    assert np.max(np.abs(c_all.sum(axis=1) - 1.0)) <= 1e-12
    pr = participation_ratio(p)
    assert pr[0] == 1.0
    assert np.all(pr >= 1.0) and np.all(pr <= 10)
    P = transition_matrix(r["U"])
    assert np.max(np.abs(P.sum(axis=1) - 1.0)) <= 1e-12


def test_work_identity_is_exact_for_zoh():
    H0, V, tau, prov = _random_zoh(seed=4)
    psi0 = np.linalg.eigh(H0 + np.diag(V[0]))[1][:, 0].astype(complex)
    r = propagate(prov, tau, psi0=psi0, method="zoh")
    w = work_identity(r["states"], H0, V)
    assert w["relative_residual"] <= 1e-10
    assert w["step_conservation_max"] <= 1e-12
    assert np.any(np.abs(w["work"]) > 1e-3)       # the switches do work
    same = work_identity(r["states"], H0, V, h_norms=prov.grid_norms())
    np.testing.assert_allclose(same["step_conservation"],
                               w["step_conservation"], rtol=1e-12)


def test_feynman_kac_relaxes_to_the_ground_state():
    rng = np.random.default_rng(2)
    A = rng.normal(size=(8, 8))
    H = A @ A.T / 8 + np.diag(rng.uniform(0, 1, 8))
    T = 80
    E = np.repeat(np.linalg.eigh(H)[0][None], T, axis=0)
    Phi = np.repeat(np.linalg.eigh(H)[1][None], T, axis=0)
    phi0 = np.ones(8) / np.sqrt(8)
    phi = feynman_kac(E, Phi, phi0, nu=1.0)
    fid = np.abs(Phi[-1][:, 0] @ phi[-1]) ** 2
    assert fid >= 1 - 1e-10
    assert abs(np.linalg.norm(phi[-1]) - 1.0) <= 1e-14


def test_adiabatic_theorem_on_a_smooth_ramp():
    H0 = np.array([[1, -1, 0, 0], [-1, 2, -1, 0], [0, -1, 2, -1],
                   [0, 0, -1, 1.0]])
    Va, Vb = np.array([0.0, 0.5, 1.0, 1.5]), np.array([1.5, 1.0, 0.2, 0.0])
    losses = []
    for n in (20, 40, 80, 160):
        s = 0.5 - 0.5 * np.cos(np.pi * np.linspace(0, 1, n + 1))
        V = Va + s[:, None] * (Vb - Va)
        tau = tau_grid(n + 1, 1.0)
        prov = ZOHProvider(H0, V, tau)
        E, Phi = prov.eigensystems()
        tr = track_levels(E, Phi, 4)
        assert np.min(gap(tr["energies"])) >= 0.6
        r = propagate(prov, tau, psi0=Phi[0][:, 0].astype(complex),
                      method="zoh")
        c = adiabatic_populations(tr["vectors"], r["states"])
        losses.append(1.0 - c[-1, 0])
    losses = np.array(losses)
    assert np.all(losses[:-1] / losses[1:] >= 3.0), losses


def test_engineered_near_crossing_is_tracked_and_located():
    # levels 0-1: avoided crossing (gap g at n1 = 40.3); level 2 crosses
    # level 1 exactly (uncoupled) near n = 81
    T, s, g, n1 = 101, 0.05, 0.3, 40.3
    n = np.arange(T)
    a = s * (n - n1) / 2
    H0 = np.array([[0, g / 2, 0], [g / 2, 0, 0], [0, 0, 0.0]])
    V = np.stack([a, -a, 2.0 - 0.012 * n], axis=1)
    tau = tau_grid(T, 1.0)
    prov = ZOHProvider(H0, V, tau)
    E, Phi = prov.eigensystems()
    tr = track_levels(E, Phi, 4)
    assert tr["n_track"] == 3
    # continuous labels: every tracked vector overlaps its predecessor
    assert np.min(tr["continuity"]) >= 0.99
    en = tr["energies"]
    assert np.all(en[:75, 1] < en[:75, 2]) and np.all(en[88:, 1] > en[88:, 2])
    naive = min(abs(Phi[k - 1][:, 1] @ Phi[k][:, 1]) for k in range(1, T))
    assert naive < 0.1                          # energy order would jump
    gp = gap(en)
    A = adiabaticity(tr["vectors"], prov.H, 1.0, gp)
    r = propagate(prov, tau, psi0=Phi[0][:, 0].astype(complex),
                  method="zoh")
    c = adiabatic_populations(tr["vectors"], r["states"])
    found = near_crossings(gp, A, c[:, 0], 0.1)
    assert len(found) == 1
    assert abs(found[0]["index"] - n1) <= 1.0
    assert found[0]["gap_min"] == pytest.approx(g, rel=0.01)
    assert found[0]["A_max"] >= 0.1


def test_dominance_changes():
    p = np.array([[0.5, 0.3, 0.2], [0.2, 0.2, 0.6], [0.34, 0.33, 0.33],
                  [0.1, 0.1, 0.8], [0.8, 0.1, 0.1]])
    d = dominance(p, ["a", "b", "c"], threshold=0.35)
    assert d["dominant"] == ["a", "c", None, "c", "a"]
    assert [(ch["index"], ch["from"], ch["to"]) for ch in d["changes"]] == [
        (1, "a", "c"), (4, "c", "a")]
