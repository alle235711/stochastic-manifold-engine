"""
Block 3 of models.quantum_dynamics: the pure entry point
run_quantum_dynamics (strict JSON, degraded payloads, initial state,
sentiment, end-to-end causality, relabelling) and the service with a mocked
fetch_ohlcv (offline).
"""

import json

import numpy as np
import pandas as pd
import pytest

import services.metric_graph_service as mg_svc
from models.quantum_dynamics import run_quantum_dynamics
from services.quantum_dynamics_service import run_quantum_dynamics_analysis
from test_qdyn_hamiltonian import synthetic_market

CALIB = 252
SECTIONS = ("meta", "populations", "participation_ratio", "dominance",
            "adiabatic", "expectations", "work", "transition_matrices",
            "feynman_kac", "sensitivity", "diagnostics")


@pytest.fixture(scope="module")
def data():
    return synthetic_market(12, CALIB + 120, seed=1)


@pytest.fixture(scope="module")
def base(data):
    return run_quantum_dynamics(*data, params={"sensitivity": True})


def _assert_close(a, b, tol, path="root"):
    if isinstance(a, dict):
        assert a.keys() == b.keys(), path
        for k in a:
            _assert_close(a[k], b[k], tol, f"{path}.{k}")
    elif isinstance(a, list):
        assert len(a) == len(b), path
        for i, (x, y) in enumerate(zip(a, b)):
            _assert_close(x, y, tol, f"{path}[{i}]")
    elif isinstance(a, float) or isinstance(b, float):
        assert abs(a - b) <= tol, (path, a, b)
    else:
        assert a == b, (path, a, b)


# ── contract ─────────────────────────────────────────────────────────────────
def test_strict_json_and_keys(base):
    json.dumps(base, allow_nan=False)
    assert base["status"] == "ok"
    for key in SECTIONS + ("caveats", "warnings"):
        assert key in base
    meta = base["meta"]
    for key in ("nu", "lambda2", "eps_bar", "N", "N_v", "calib_days",
                "t_start", "T_dyn", "labels"):
        assert key in meta
    T_dyn, nV = meta["T_dyn"], meta["N_v"]
    assert (meta["t_start"], T_dyn) == (CALIB, 120)
    assert np.shape(base["populations"]) == (T_dyn, nV)
    ad = base["adiabatic"]
    assert np.shape(ad["energies"]) == (T_dyn, 4)
    assert np.shape(ad["c"]) == (T_dyn, 4)
    assert len(ad["gap"]) == T_dyn and len(ad["A"]) == T_dyn - 1
    assert min(ad["instantaneous_gap"]) > 0
    assert (ad["tracked_off_ground_days"] > 0) == any(
        "instantaneous ground" in w for w in base["warnings"])
    for cross in ad["near_crossings"]:
        assert set(cross) == {"index", "gap_min", "A_max", "c0_before",
                              "c0_after"}
    for op in ("H0", "V", "H", "D"):
        assert len(base["expectations"][op]["mean"]) == T_dyn
        assert min(base["expectations"][op]["var"]) >= 0
    assert [t["index"] for t in base["transition_matrices"]] == [5, 21, 119]
    assert np.shape(base["feynman_kac"]["populations"]) == (T_dyn, nV)
    for key in ("max_abs_dp", "max_abs_dc0", "max_abs_dPR",
                "substeps_per_day_mean"):
        assert np.isfinite(base["sensitivity"][key])
    text = " ".join(base["caveats"])
    assert "does not collapse" in text and "scale choice" in text
    assert "in-sample" not in text


def test_population_identities_and_pr_range(base):
    d = base["diagnostics"]
    assert d["population_sum_error"] <= 1e-12
    assert d["level_sum_error"] <= 1e-12
    assert d["cumulative_unitarity"] <= 1e-10
    pr = np.array(base["participation_ratio"])
    assert np.all(pr >= 1.0) and np.all(pr <= base["meta"]["N_v"])
    assert base["work"]["relative_residual"] <= 1e-10
    assert base["work"]["step_conservation_max"] <= 1e-12
    for tm in base["transition_matrices"]:
        np.testing.assert_allclose(np.sum(tm["P"], axis=1), 1.0, atol=1e-5)


def test_in_sample_and_cross_sectional_caveats(data):
    out = run_quantum_dynamics(*data, params={
        "h0_mode": "full", "normalization": "cross_sectional"})
    text = " ".join(out["caveats"])
    assert "in-sample" in text and "common illiquidity level" in text


# ── degraded payloads ────────────────────────────────────────────────────────
def _variants(data):
    ret, high, low, close, labels = data
    nan_ret = ret.copy()
    nan_ret[10, 3] = np.nan
    inf_high = high.copy()
    inf_high[300, 1] = np.inf
    short = CALIB + 62
    return {
        "few_assets": ((ret[:, :4], high[:, :4], low[:, :4], close[:, :4],
                        labels[:4]), {}),
        "short_calibration": (data, {"calib_days": 59}),
        "short_dynamics": ((ret[:short], high[:short], low[:short],
                            close[:short], labels), {}),
        "nan_returns": ((nan_ret, high, low, close, labels), {}),
        "inf_high": ((ret, inf_high, low, close, labels), {}),
        "shape_mismatch": ((ret, high[:-1], low, close, labels), {}),
        "unknown_initial_state": (data, {"initial_state": "NOPE"}),
        "bad_method": (data, {"method": "rk4"}),
        "bad_sentiment_length": (data, {"sentiment": [0.1, 0.2]}),
    }


@pytest.mark.parametrize("case", ["few_assets", "short_calibration",
                                  "short_dynamics", "nan_returns",
                                  "inf_high", "shape_mismatch",
                                  "unknown_initial_state", "bad_method",
                                  "bad_sentiment_length"])
def test_degraded_payloads(data, case):
    args, params = _variants(data)[case]
    out = run_quantum_dynamics(*args, params=params)
    json.dumps(out, allow_nan=False)
    assert out["status"] == "degraded" and out["reason"]
    assert all(out[k] is None for k in SECTIONS)


# ── initial state and sentiment ──────────────────────────────────────────────
def test_initial_state_asset_label(data):
    out = run_quantum_dynamics(*data, params={"initial_state": "S07"})
    assert out["status"] == "ok"
    v = out["meta"]["labels"].index("S07")
    first = np.array(out["populations"][0])
    assert first[v] == 1.0 and np.sum(first) == 1.0
    assert out["participation_ratio"][0] == 1.0


def test_uniform_sentiment_warns_and_changes_nothing(data):
    ret, high, low, close, labels = data
    same = [np.repeat(a[:, :1], a.shape[1], axis=1)
            for a in (high, low, close)]
    ref = run_quantum_dynamics(ret, *same, labels,
                               params={"sentiment": 0.0})
    mod = run_quantum_dynamics(ret, *same, labels,
                               params={"sentiment": 0.8, "beta_s": 0.5})
    assert ref["warnings"] == []
    assert any("proportional to I" in w for w in mod["warnings"])
    for out in (ref, mod):
        out.pop("warnings")
        out["meta"]["potential"].pop("sentiment")
    _assert_close(mod, ref, 1e-13)


# ── end-to-end causality and relabelling ─────────────────────────────────────
def test_end_to_end_causality(data):
    ret, high, low, close, labels = data
    ref = run_quantum_dynamics(ret, high, low, close, labels)
    n = 40
    cut = CALIB + n + 1                              # first row after t_n
    rng = np.random.default_rng(8)
    r2, h2, l2, c2 = ret.copy(), high.copy(), low.copy(), close.copy()
    r2[cut:] = rng.normal(0, 0.03, r2[cut:].shape)
    f = np.exp(rng.normal(0, 0.2, c2[cut:].shape))
    h2[cut:] *= 1.2 * f
    l2[cut:] *= 0.8 * f
    c2[cut:] *= f
    alt = run_quantum_dynamics(r2, h2, l2, c2, labels)

    for key in ("nu", "lambda2", "eps_bar", "labels"):
        assert alt["meta"][key] == ref["meta"][key]

    def head(out):
        ad, ex, w = out["adiabatic"], out["expectations"], out["work"]
        return {
            "p": out["populations"][:n + 1],
            "pr": out["participation_ratio"][:n + 1],
            "dominant": out["dominance"]["dominant"][:n + 1],
            "changes": [c for c in out["dominance"]["changes"]
                        if c["index"] <= n],
            "energies": ad["energies"][:n + 1],
            "gap": ad["gap"][:n + 1],
            "A": ad["A"][:n],                        # A[k] needs H_{k+1}
            "c": ad["c"][:n + 1],
            "ground": ad["ground_fidelity"][:n + 1],
            "igap": ad["instantaneous_gap"][:n + 1],
            "crossings": [c for c in ad["near_crossings"]
                          if c["index"] <= n - 1],
            "expect": {k: {s: v[s][:n + 1] for s in v}
                       for k, v in ex.items()},
            "work": {k: w[k][:n + 1] for k in ("W", "cumulative", "energy")},
            "transitions": [t for t in out["transition_matrices"]
                            if t["index"] <= n],
            "fk_p": out["feynman_kac"]["populations"][:n + 1],
            "fk_g": out["feynman_kac"]["ground_fidelity"][:n + 1],
        }

    assert head(alt) == head(ref)                    # exact equality
    assert len(head(ref)["transitions"]) == 2
    assert alt["populations"][n + 5] != ref["populations"][n + 5]


def test_relabelling_permutes_observables_coherently(data, base):
    ret, high, low, close, labels = data
    perm = np.random.default_rng(4).permutation(len(labels))
    out = run_quantum_dynamics(ret[:, perm], high[:, perm], low[:, perm],
                               close[:, perm], [labels[i] for i in perm],
                               params={"sensitivity": True})
    # results are keyed by vertex label: same labels, same observables
    _assert_close(out, base, 1e-12)
    v = base["meta"]["labels"].index("S03")
    np.testing.assert_allclose(np.array(out["populations"])[:, v],
                               np.array(base["populations"])[:, v],
                               atol=1e-12)


# ── service (fetch mocked, offline) ──────────────────────────────────────────
def _frames(n_assets=8, n_rows=400, seed=6):
    ret, high, low, close, labels = synthetic_market(n_assets, n_rows, seed)
    idx = pd.date_range("2022-01-03", periods=n_rows, freq="B")
    return {lab: pd.DataFrame({"Open": close[:, i], "High": high[:, i],
                               "Low": low[:, i], "Close": close[:, i],
                               "Volume": 1e6}, index=idx)
            for i, lab in enumerate(labels)}


def test_service_with_mocked_fetch(monkeypatch):
    frames = _frames()
    calls = []

    def fake_fetch(sym, lookback_days=252, buffer_days=30, as_of_date=None):
        calls.append(lookback_days)
        if sym not in frames:
            raise ValueError(f"no data for {sym}")
        return frames[sym], len(frames[sym])

    monkeypatch.setattr(mg_svc, "fetch_ohlcv", fake_fetch)
    out = run_quantum_dynamics_analysis(list(frames) + ["BADTICKER"])
    json.dumps(out, allow_nan=False)
    assert out["status"] == "ok"
    assert set(calls) == {756}                        # 252 + 504 default
    meta = out["meta"]
    assert "BADTICKER" not in meta["symbols_used"]
    assert meta["N"] == 8 and meta["n_rows"] == 399
    assert meta["T_dyn"] == 399 - CALIB


def test_service_degrades_when_fetch_fails(monkeypatch):
    def fake_fetch(sym, lookback_days=252, buffer_days=30, as_of_date=None):
        raise ValueError("no data")

    monkeypatch.setattr(mg_svc, "fetch_ohlcv", fake_fetch)
    out = run_quantum_dynamics_analysis(["A", "B", "C", "D", "E"])
    json.dumps(out, allow_nan=False)
    assert out["status"] == "degraded"
    assert all(out[k] is None for k in SECTIONS if k != "meta")
