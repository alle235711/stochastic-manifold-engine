"""
Phase 2 integration — Feature Compiler on synthetic market data and real
model payloads: scalar-only features, strict JSON, None propagation, data
gate, gate inputs, and the chain compiler -> allocator -> risk gate ending
in K. Structural purity of models/allocation.
"""

import ast
import json
from pathlib import Path

import numpy as np
import pytest

from models.allocation.allocator import AllocatorParams, data_gate, propose
from models.allocation.compiler import (
    MarketSlice, compile_cycle, features_as_dict,
)
from models.allocation.features import FAILED, Feature
from models.allocation.risk_gate import GateLimits, in_k, run_gate
from models.metric_graph import run_metric_graph_spectrum
from models.quantum_dynamics import run_quantum_dynamics
from test_qdyn_hamiltonian import synthetic_market

BACKEND = Path(__file__).resolve().parents[1]
N_T, N_DAYS, SESSION = 8, 640, "2026-09-25"


def _rough_payload(h):
    n = 400
    return {"status": "ok",
            "H_ret": {"trailing": {"H": [None] * (n - 1) + [h],
                                   "se": [None] * (n - 1) + [0.055]}},
            "H_vol": {"trailing": {"snr": list(np.linspace(0.2, 1.0, n)),
                                   "identifiable": [True] * n}},
            "diagnostics": {"sigma_eps": 0.3},
            "regimes": {"H_vol": {"state": [0] * n},
                        "H_ret": {"state": [0] * n}}}


@pytest.fixture(scope="module")
def cycle():
    ret, high, low, close, labels = synthetic_market(N_T, N_DAYS, seed=4,
                                                     n_sectors=2)
    rng = np.random.default_rng(4)
    opens = np.vstack([close[:1], close[:-1]])
    vol = rng.uniform(1e5, 1e7, close.shape)
    market = {t: MarketSlice(opens[:, i], high[:, i], low[:, i],
                             close[:, i], vol[:, i], SESSION)
              for i, t in enumerate(labels)}
    rough = {t: _rough_payload(0.45 + 0.02 * i)
             for i, t in enumerate(labels)}
    rough[labels[-1]] = {"status": "degraded"}
    tail = slice(N_DAYS - 372, N_DAYS)
    qd = run_quantum_dynamics(ret[tail], high[tail], low[tail], close[tail],
                              labels=labels,
                              params={"return_crossing_vectors": True})
    w252 = slice(N_DAYS - 252, N_DAYS)
    g1 = run_metric_graph_spectrum(ret[w252], high[w252], low[w252],
                                   close[w252], labels=labels)
    g0 = run_metric_graph_spectrum(ret[w252], high[w252], low[w252],
                                   close[w252], labels=labels,
                                   params={"Lambda": 0.0,
                                           "n_sample_modes": 6})
    ref = list(np.linspace(0.5, 1.5, 36))
    comp = compile_cycle(SESSION, labels, market, rough, qd, g1, g0, ref,
                         aligned_returns=ret)
    return labels, market, comp


def test_features_are_scalars_and_json_safe(cycle):
    labels, _m, comp = cycle
    for t in labels:
        for name, f in comp["features"][t].items():
            assert isinstance(f, Feature) and f.name == name
            assert f.value is None or type(f.value) is float
            assert f.value is None or np.isfinite(f.value)
    for f in comp["global"].values():
        assert f.value is None or type(f.value) is float
    doc = features_as_dict(comp)
    json.dumps(doc, allow_nan=False)
    assert set(doc["features"][labels[0]]) == {
        "S_H", "S_C", "VOL_H", "RV_ALARM", "NU_TOP", "LZ_EXP", "ILLIQ",
        "HF_Z"}


def test_none_propagation_for_a_failed_model(cycle):
    labels, _m, comp = cycle
    bad = comp["features"][labels[-1]]
    assert bad["S_H"].value is None and bad["S_H"].status == FAILED
    assert bad["RV_ALARM"].status == FAILED
    assert bad["VOL_H"].value is not None           # sigma_hat_1 still known
    good = comp["features"][labels[0]]
    assert good["S_H"].value is not None and good["S_H"].tag is not None


def test_global_features_and_risk_inputs(cycle):
    labels, _m, comp = cycle
    assert comp["global"]["MODE_STRESS"].value is not None
    assert comp["global"]["GAP_Z"].value is not None
    risk = comp["risk"]
    cov = np.asarray(risk["sigma_daily"])
    assert cov.shape == (N_T, N_T)
    assert np.min(np.linalg.eigvalsh(cov)) > -1e-12
    assert all(s >= 5e-4 for s in risk["spreads"])
    assert comp["data_session"] == SESSION
    assert comp["clusters"]["labels"] is None or set(
        comp["clusters"]["labels"]) == set(labels)


def test_data_gate_on_compiled_cycle(cycle):
    labels, market, comp = cycle
    ok = data_gate(comp["features"], comp["global"], comp["data_session"],
                   SESSION)
    assert ok["ok"]
    stale = dict(market)
    first = labels[0]
    m = stale[first]
    stale[first] = MarketSlice(m.open, m.high, m.low, m.close, m.volume,
                               "2026-09-24")
    rough = {t: _rough_payload(0.5) for t in labels}
    comp2 = compile_cycle(SESSION, labels, stale, rough, None, None, None,
                          None, aligned_returns=None)
    assert comp2["data_session"] is None
    res = data_gate(comp2["features"], comp2["global"],
                    comp2["data_session"], SESSION)
    assert not res["ok"] and res["reason"] == "stale_data"
    assert comp2["global"]["MODE_STRESS"].status == FAILED
    assert comp2["risk"]["sigma_daily"] is None


def test_chain_compiler_allocator_gate_ends_in_k(cycle):
    labels, market, comp = cycle
    prop = propose(labels, comp["features"], comp["global"],
                   AllocatorParams())
    lim = GateLimits()
    risk = comp["risk"]
    cl = comp["clusters"]["labels"]
    clusters = None if cl is None else [cl[t] for t in labels]
    prices = np.array(risk["closes"])
    out = run_gate(np.array([prop["w_A"][t] for t in labels]),
                   np.zeros(N_T), np.zeros(N_T), prices, 50_000.0,
                   np.asarray(risk["sigma_daily"]), clusters,
                   risk["spreads"], risk["adv_usd"], commission_usd=3.4,
                   lim=lim)
    assert in_k(out["w_final"], out["upper_bounds"], clusters, lim,
                np.asarray(risk["sigma_daily"]), out["gross_max"])
    assert np.all(out["shares"] >= 0)
    assert len(out["binding"]) == N_T


def test_models_allocation_is_pure():
    forbidden = {"sqlite3", "requests", "httpx", "yfinance", "socket",
                 "urllib", "openai", "ib_insync", "subprocess"}
    for f in sorted((BACKEND / "models" / "allocation").glob("*.py")):
        tree = ast.parse(f.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = {node.module.split(".")[0]}
            else:
                continue
            assert not names & forbidden, (f.name, names)
        # the only file read is the static gate-table constant
        if "read_text" in f.read_text():
            assert f.name == "cwt_signal.py"
