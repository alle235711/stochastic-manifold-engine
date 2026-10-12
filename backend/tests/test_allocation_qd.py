"""
Phase 2.4 / 2.8 — quantum dynamics -> MODE_STRESS (S_QD) and LZ_EXP (e_i):
mean e_i = 1, S_QD = 0 without crossings, None propagation, fused vertices,
non_isolated flags.
"""

import copy

import numpy as np
import pytest

from models.allocation.features import FAILED, UNAVAILABLE
from models.allocation.qd_features import non_isolated, qd_features
from models.quantum_dynamics import run_quantum_dynamics
from test_qdyn_hamiltonian import synthetic_market

CALIB = 252


@pytest.fixture(scope="module")
def run():
    data = synthetic_market(12, CALIB + 120, seed=3)
    out = run_quantum_dynamics(*data, params={
        "return_crossing_vectors": True, "a_threshold": 0.0})
    return data[4], out


def test_mean_participation_is_one(run):
    labels, out = run
    t_dyn = out["meta"]["T_dyn"]
    res = qd_features(out, labels, l_qd=t_dyn)
    assert res["diagnostics"]["n_recent"] > 0
    e = np.array([res["LZ_EXP"][t].value for t in labels])
    assert abs(e.mean() - 1.0) <= 1e-12
    assert np.all(e >= 0)
    s = res["MODE_STRESS"]
    assert s.value == pytest.approx(max(
        r["P_hat"] for r in out["adiabatic"]["near_crossings_by_pair"]))
    assert s.label in ("low", "elevated", "high")


def test_no_recent_crossings_gives_zero_stress_and_unit_exposure(run):
    labels, out = run
    quiet = copy.deepcopy(out)
    quiet["adiabatic"]["near_crossings_by_pair"] = []
    res = qd_features(quiet, labels)
    assert res["MODE_STRESS"].value == 0.0
    assert res["MODE_STRESS"].label == "low"
    assert all(res["LZ_EXP"][t].value == 1.0 for t in labels)
    res0 = qd_features(out, labels, l_qd=0)
    assert res0["MODE_STRESS"].value == 0.0


def test_failed_model_propagates_none(run):
    labels, _out = run
    for bad in (None, {"status": "degraded"}):
        res = qd_features(bad, labels)
        assert res["MODE_STRESS"].value is None
        assert res["MODE_STRESS"].status == FAILED
        assert all(res["LZ_EXP"][t].value is None for t in labels)


def test_missing_vectors_make_exposure_unavailable(run):
    labels, out = run
    stripped = copy.deepcopy(out)
    for r in stripped["adiabatic"]["near_crossings_by_pair"]:
        r.pop("u_k", None)
        r.pop("u_k1", None)
    res = qd_features(stripped, labels, l_qd=out["meta"]["T_dyn"])
    assert res["MODE_STRESS"].value is not None       # S_QD still defined
    assert all(res["LZ_EXP"][t].status == UNAVAILABLE for t in labels)


def _toy_payload():
    """3 vertices, vertex 1 fuses tickers B and C."""
    u0 = np.array([0.8, 0.6, 0.0])
    u1 = np.array([0.0, 0.0, 1.0])
    return {"status": "ok",
            "meta": {"T_dyn": 100,
                     "vertex_members": [["A"], ["B", "C"], ["D"]]},
            "adiabatic": {"ground_fidelity": [0.9],
                          "near_crossings_by_pair": [
                              {"index": 95, "pair": [0, 1], "P_hat": 0.2,
                               "P_LZ": 0.3, "u_k": u0.tolist(),
                               "u_k1": u1.tolist()},
                              {"index": 50, "pair": [1, 2], "P_hat": 0.9,
                               "P_LZ": 0.9, "u_k": u0.tolist(),
                               "u_k1": u1.tolist()}]}}


def test_fused_vertices_split_mass_and_window():
    res = qd_features(_toy_payload(), ["A", "B", "C", "D", "E"], l_qd=21)
    assert res["MODE_STRESS"].value == 0.2            # index 50 too old
    e = {t: res["LZ_EXP"][t].value for t in "ABCD"}
    # pi_v = (|u0|^2 + |u1|^2)/2 -> (0.32, 0.18, 0.5); N = 4 tickers present
    assert e["A"] == pytest.approx(4 * 0.32)
    assert e["B"] == pytest.approx(4 * 0.09) == e["C"]
    assert e["D"] == pytest.approx(4 * 0.5)
    assert np.mean(list(e.values())) == pytest.approx(1.0, abs=1e-12)
    assert res["LZ_EXP"]["E"].status == UNAVAILABLE   # not in the graph
    assert res["LZ_EXP"]["D"].label == "normal"


def test_non_isolated_flag_is_reported_only():
    pay = _toy_payload()
    rec = pay["adiabatic"]["near_crossings_by_pair"][0]
    assert not non_isolated(rec)                      # ratio 0.67
    rec["P_LZ"] = 0.05                                # ratio 4
    assert non_isolated(rec)
    res = qd_features(pay, ["A", "B", "C", "D"], l_qd=21)
    assert res["MODE_STRESS"].value == 0.2
    assert len(res["diagnostics"]["non_isolated"]) == 1
    rec["P_LZ"] = 0.0
    assert non_isolated(rec)
