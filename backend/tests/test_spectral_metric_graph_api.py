"""
Offline tests for GET /api/spectral/metric-graph (routes.spectral).

fetch_ohlcv is mocked with a synthetic factor-model universe (planted blocks +
known High/Low spreads → known Corwin–Schultz illiquidity). No network.
"""

import json

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routes.spectral as spectral
import services.metric_graph_service as svc

_DATES = pd.date_range("2022-01-01", periods=240, freq="B")
_SYMBOLS = ["SPY", "AAA", "BBB", "CCC", "DDD", "EEE", "FFF",
            "GGG", "HHH", "III", "JJJ", "KKK", "LLL", "MMM"]
_ILLIQUID = {"AAA"}                      # large spread → high illiquidity D


def _build_universe():
    rng = np.random.default_rng(20240601)
    n_rows = len(_DATES)
    n_blocks = 3
    factors = rng.normal(0.0, 0.01, (n_rows, n_blocks))
    frames = {}
    for i, sym in enumerate(_SYMBOLS):
        b = i % n_blocks
        ret = 0.7 * factors[:, b] + rng.normal(0.0, 0.008, n_rows)
        close = 100.0 * np.exp(np.cumsum(ret))
        spread = 0.08 if sym in _ILLIQUID else 0.003
        half = close * spread / 2.0
        frames[sym] = pd.DataFrame(
            {"Open": close, "High": close + half, "Low": close - half,
             "Close": close, "Volume": rng.uniform(1e6, 2e6, n_rows)},
            index=_DATES,
        )
    return frames


_FRAMES = _build_universe()


@pytest.fixture()
def client(monkeypatch):
    counters = {"fetch": 0}

    def fake_fetch(sym, lookback_days=252, buffer_days=30, as_of_date=None):
        counters["fetch"] += 1
        if sym not in _FRAMES:
            raise ValueError(f"no data for {sym}")
        df = _FRAMES[sym]
        if lookback_days < len(df):
            df = df.iloc[-lookback_days:]
        return df, len(df)

    monkeypatch.setattr(svc, "fetch_ohlcv", fake_fetch)
    monkeypatch.setattr(spectral, "resolve_peers_safe", lambda t, n: (_SYMBOLS[:n], None))
    spectral._DATA_CACHE.clear()
    spectral._RESULT_CACHE.clear()

    app = FastAPI()
    app.include_router(spectral.router, prefix="/api")
    c = TestClient(app)
    c.counters = counters
    return c


_ALL = ",".join(_SYMBOLS)


# ── envelope + strict JSON ────────────────────────────────────────────────
def test_envelope_and_strict_json(client):
    r = client.get("/api/spectral/metric-graph", params={"ticker": "SPY", "symbols": _ALL, "k": 8})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["module"] == "metric_graph_spectrum"
    assert body["ticker"] == "SPY"
    assert set(body["basket"]) == set(_SYMBOLS)
    assert body["result"]["status"] == "ok"
    # strictly valid JSON (no NaN/Infinity tokens)
    assert "NaN" not in r.text and "Infinity" not in r.text
    json.dumps(body, allow_nan=False)


# ── structural invariants ─────────────────────────────────────────────────
def test_structural_invariants(client):
    r = client.get("/api/spectral/metric-graph",
                   params={"ticker": "SPY", "symbols": _ALL, "k": 10, "m": 3})
    res = r.json()["result"]
    g = res["graph"]
    assert g["n_edges"] == len(g["edges"])
    assert g["beta_1"] == g["n_edges"] - g["n_vertices"] + g["n_components"]
    if g["n_components"] == 1 and g["n_vertices"] == g["N"]:
        assert g["beta_1"] == 3                      # == m, connected, no contraction
    assert len(g["vertex_labels"]) == g["n_vertices"]
    for mode in res["eigenfunction_samples"]:
        assert len(mode["arcs"]) == g["n_edges"]
    for mode in res["modes"]:
        assert abs(sum(mode["mass_by_vertex"]) - 1.0) < 1e-8
    ext = res["spectrum"]["extrapolated"]
    assert all(ext[i] <= ext[i + 1] + 1e-9 for i in range(len(ext) - 1))


# ── physical contract ─────────────────────────────────────────────────────
def test_lambda_zero_is_free_reference(client):
    r = client.get("/api/spectral/metric-graph",
                   params={"ticker": "SPY", "symbols": _ALL, "k": 8, "Lambda": 0})
    res = r.json()["result"]
    assert abs(res["spectrum"]["extrapolated"][0]) < 1e-8
    assert res["modes"][0]["multiplicity"] == res["graph"]["n_components"]


def test_large_lambda_localizes_on_illiquid(client):
    r = client.get("/api/spectral/metric-graph",
                   params={"ticker": "SPY", "symbols": _ALL, "k": 6, "Lambda": 50})
    res = r.json()["result"]
    mass = np.array(res["modes"][0]["mass_by_vertex"])
    top_vertex = int(np.argmax(mass))
    members = res["graph"]["vertex_members"][top_vertex]
    D = res["potential"]["D_asset"]
    d_by_asset = sorted(D.items(), key=lambda kv: kv[1], reverse=True)
    top_illiquid = {a for a, _ in d_by_asset[:3]}
    assert any(mem in top_illiquid for mem in members)


# ── parameter forwarding ──────────────────────────────────────────────────
def test_parameters_reach_the_model(client, monkeypatch):
    captured = {}
    real_load = svc.load_metric_graph_inputs

    def spy_load(symbols, lookback_days=252, as_of_date=None):
        captured["lookback_days"] = lookback_days
        return real_load(symbols, lookback_days, as_of_date)

    def fake_run(returns, high, low, close, labels=None, params=None):
        captured["params"] = params
        return {"status": "ok", "graph": {"n_vertices": 1}, "modes": [], "warnings": []}

    monkeypatch.setattr(spectral, "load_metric_graph_inputs", spy_load)
    monkeypatch.setattr(spectral, "run_metric_graph_spectrum", fake_run)

    client.get("/api/spectral/metric-graph", params={
        "ticker": "SPY", "symbols": _ALL, "Lambda": 3.5, "m": 4, "k": 12,
        "mp_clip": "false", "potential_mode": "edge_constant", "lookback_days": 126})
    assert captured["params"]["Lambda"] == 3.5
    assert captured["params"]["m"] == 4
    assert captured["params"]["k"] == 12
    assert captured["params"]["mp_clip"] is False
    assert captured["params"]["potential_mode"] == "edge_constant"
    assert captured["lookback_days"] == 126


# ── validation (422) ──────────────────────────────────────────────────────
@pytest.mark.parametrize("params", [
    {"symbols": _ALL, "Lambda": -0.5},
    {"symbols": _ALL, "Lambda": 100.1},
    {"symbols": _ALL, "k": 1},
    {"symbols": _ALL, "k": 51},
    {"symbols": _ALL, "m": -1},
    {"symbols": "AAA,BBB,CCC"},                          # < 5 symbols
    {"symbols": ",".join(f"S{i}" for i in range(51))},   # > 50 symbols
    {"symbols": "AAA,BB;B,CCC,DDD,EEE"},                 # invalid char
    {"symbols": _ALL, "lookback_days": 80},
    {"symbols": _ALL, "lookback_days": 2000},
])
def test_validation_422(client, params):
    r = client.get("/api/spectral/metric-graph", params={"ticker": "SPY", **params})
    assert r.status_code == 422


# ── caching ───────────────────────────────────────────────────────────────
def test_repeat_request_solves_once(client, monkeypatch):
    solves = {"n": 0}
    real_run = spectral.run_metric_graph_spectrum

    def counting_run(*a, **k):
        solves["n"] += 1
        return real_run(*a, **k)

    monkeypatch.setattr(spectral, "run_metric_graph_spectrum", counting_run)
    p = {"ticker": "SPY", "symbols": _ALL, "k": 8, "Lambda": 1.0}
    client.get("/api/spectral/metric-graph", params=p)
    client.get("/api/spectral/metric-graph", params=p)
    assert solves["n"] == 1                              # result cache hit


def test_lambda_change_reuses_data_cache(client, monkeypatch):
    solves = {"n": 0}
    real_run = spectral.run_metric_graph_spectrum
    monkeypatch.setattr(spectral, "run_metric_graph_spectrum",
                        lambda *a, **k: (solves.__setitem__("n", solves["n"] + 1) or real_run(*a, **k)))
    base = {"ticker": "SPY", "symbols": _ALL, "k": 8}
    client.get("/api/spectral/metric-graph", params={**base, "Lambda": 1.0})
    fetch_after_first = client.counters["fetch"]
    client.get("/api/spectral/metric-graph", params={**base, "Lambda": 2.0})
    assert client.counters["fetch"] == fetch_after_first     # ZERO new fetches
    assert solves["n"] == 2                                  # new solve


def test_lookback_change_refetches(client):
    base = {"ticker": "SPY", "symbols": _ALL, "k": 8}
    client.get("/api/spectral/metric-graph", params={**base, "lookback_days": 252})
    fetch_after_first = client.counters["fetch"]
    client.get("/api/spectral/metric-graph", params={**base, "lookback_days": 126})
    assert client.counters["fetch"] > fetch_after_first      # new data fetch


# ── degraded modes ────────────────────────────────────────────────────────
def test_degraded_when_too_few_symbols_fetched(client):
    # 6 valid-format symbols but only AAA exists → < 5 fetched → degraded (200)
    r = client.get("/api/spectral/metric-graph",
                   params={"ticker": "SPY", "symbols": "AAA,ZZ1,ZZ2,ZZ3,ZZ4,ZZ5"})
    assert r.status_code == 200
    assert r.json()["result"]["status"] == "degraded"


def test_anchor_dropped_adds_warning(client):
    # ticker SPY not among the requested symbols → present in no label → warning
    syms = ",".join(s for s in _SYMBOLS if s != "SPY")
    r = client.get("/api/spectral/metric-graph",
                   params={"ticker": "SPY", "symbols": syms, "k": 6})
    res = r.json()["result"]
    assert res["status"] == "ok"
    assert any("anchor" in w.lower() for w in res["warnings"])
