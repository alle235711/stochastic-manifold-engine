"""
D5 additive extension — quantum_dynamics near_crossings_by_pair: pair (0,1)
reproduces near_crossings, the LZ sweep is exact on a hyperbolic gap, the
records are well-formed and the entry point stays JSON-safe.
"""

import json

import numpy as np
import pytest

from models.quantum_dynamics import run_quantum_dynamics
from models.quantum_dynamics.adiabatic import (
    adiabatic_populations, adiabaticity, gap, near_crossings,
    near_crossings_by_pair, pair_adiabaticity, track_levels,
)
from test_qdyn_hamiltonian import synthetic_market

CALIB = 252


def _two_level(n_days=41, nu=0.05, v=2.0, delta=0.3):
    """H(τ) = [[vτ/2, Δ/2], [Δ/2, −vτ/2]] with the crossing on a node."""
    tau = nu * (np.arange(n_days) - n_days // 2)
    H = np.zeros((n_days, 2, 2))
    H[:, 0, 0], H[:, 1, 1] = v * tau / 2, -v * tau / 2
    H[:, 0, 1] = H[:, 1, 0] = delta / 2
    E, Phi = np.linalg.eigh(H)
    return H, E, Phi, nu, v, delta


def test_lz_sweep_rate_is_exact_on_hyperbolic_gap():
    H, E, Phi, nu, v, delta = _two_level()
    tr = track_levels(E, Phi, 2)
    psi = np.tile(np.array([1.0, 0.0], dtype=complex), (E.shape[0], 1))
    c = adiabatic_populations(tr["vectors"], psi)
    recs = near_crossings_by_pair(tr["energies"], tr["vectors"], H, E, Phi,
                                  nu, c, a_threshold=0.0)
    assert len(recs) == 1
    r = recs[0]
    assert r["index"] == E.shape[0] // 2 and r["pair"] == [0, 1]
    assert r["gap_min"] == pytest.approx(delta, rel=1e-12)
    assert r["v"] == pytest.approx(v, rel=1e-9)
    assert r["P_LZ"] == pytest.approx(np.exp(-np.pi * delta ** 2 / (2 * v)),
                                      rel=1e-9)
    assert 0.0 <= r["P_hat"] <= 1.0


def test_sudden_switch_gives_larger_p_hat_than_slow_one():
    slow = _two_level(nu=0.01, v=0.5)
    fast = _two_level(nu=0.5, v=20.0)
    ps = []
    for H, E, Phi, nu, _v, _d in (slow, fast):
        tr = track_levels(E, Phi, 2)
        c = np.ones((E.shape[0], 2)) / 2
        r = near_crossings_by_pair(tr["energies"], tr["vectors"], H, E, Phi,
                                   nu, c, a_threshold=0.0)[0]
        ps.append(r["P_hat"])
    assert ps[1] > ps[0]


@pytest.fixture(scope="module")
def market_run():
    data = synthetic_market(12, CALIB + 120, seed=3)
    return data, run_quantum_dynamics(
        *data, params={"return_crossing_vectors": True, "a_threshold": 0.0})


def test_pair_zero_reproduces_near_crossings(market_run):
    _data, out = market_run
    ad = out["adiabatic"]
    base = [(c["index"], c["gap_min"], c["A_max"])
            for c in ad["near_crossings"]]
    pair0 = [(c["index"], c["gap_min"], c["A_max"])
             for c in ad["near_crossings_by_pair"] if c["pair"] == [0, 1]]
    assert base and base == pair0
    assert any(c["pair"][0] >= 1 for c in ad["near_crossings_by_pair"])


def test_records_are_well_formed(market_run):
    _data, out = market_run
    json.dumps(out, allow_nan=False)
    n_v = out["meta"]["N_v"]
    for r in out["adiabatic"]["near_crossings_by_pair"]:
        assert 0.0 <= r["P_hat"] <= 1.0 + 1e-12
        assert 0.0 <= r["P_LZ"] <= 1.0 and r["v"] >= 0.0
        for key in ("u_k", "u_k1"):
            u = np.asarray(r[key])
            assert u.shape == (n_v,)
            assert np.sum(u ** 2) == pytest.approx(1.0, abs=1e-8)


def test_vectors_absent_by_default_and_existing_keys_unchanged():
    data = synthetic_market(10, CALIB + 80, seed=5)
    out = run_quantum_dynamics(*data)
    recs = out["adiabatic"]["near_crossings_by_pair"]
    assert all("u_k" not in r for r in recs)
    assert set(out["adiabatic"]) >= {"near_crossings", "gap", "A", "c"}


def test_pair_adiabaticity_matches_adiabaticity():
    data = synthetic_market(8, CALIB + 60, seed=2)
    from models.quantum_dynamics.hamiltonian import h0_from_returns
    from models.quantum_dynamics.potential import build_potential_series
    from models.quantum_dynamics.timegrid import (
        ZOHProvider, tau_grid, time_scale,
    )
    R, Hi, Lo, Cl, labels = data
    topo, h0 = h0_from_returns(R, labels, calib_days=CALIB)
    nu = time_scale(h0["lambda2"], 21.0)
    V, _m = build_potential_series(Hi, Lo, Cl, topo["members"],
                                   calib_days=CALIB, eps_bar=h0["eps_bar"])
    zoh = ZOHProvider(h0["H0"], V, tau_grid(R.shape[0] - CALIB, nu))
    E, Phi = zoh.eigensystems()
    tr = track_levels(E, Phi, 4)
    a0 = adiabaticity(tr["vectors"], zoh.H, nu, gap(tr["energies"]))
    np.testing.assert_allclose(
        pair_adiabaticity(tr["vectors"], zoh.H, nu, tr["energies"], 0), a0,
        rtol=1e-12)
    assert near_crossings(gap(tr["energies"]), a0, np.ones(E.shape[0]),
                          0.0) is not None
