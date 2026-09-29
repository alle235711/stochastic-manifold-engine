"""
Offline tests for the non-stationary routers:
    GET /api/wavelet/cwt
    GET /api/rough-volatility/analysis
    GET /api/quantum-dynamics/evolve

fetch_ohlcv is mocked in each service with a synthetic universe; no network.
The routers must be thin: the payload's ``result`` must be exactly what the
existing service returns for the same inputs.
"""

import json

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routes.quantum_dynamics as qd_route
import routes.rough_volatility as rv_route
import routes.wavelet as wv_route
import services.metric_graph_service as mg_svc
import services.rough_volatility_service as rv_svc
import services.wavelet_service as wv_svc

_DATES = pd.date_range("2020-01-01", periods=1320, freq="B")
_SYMBOLS = ["SPY", "AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH", "III"]


def _build_universe():
    rng = np.random.default_rng(20260929)
    n = len(_DATES)
    factors = rng.normal(0.0, 0.01, (n, 3))
    frames = {}
    for i, sym in enumerate(_SYMBOLS):
        ret = 0.7 * factors[:, i % 3] + rng.normal(0.0, 0.008, n)
        close = 100.0 * np.exp(np.cumsum(ret))
        rng_hl = np.abs(rng.normal(0.0, 0.006, n)) + 0.002
        high = close * (1.0 + rng_hl)
        low = close * (1.0 - rng_hl)
        opn = np.concatenate([[close[0]], close[:-1]])
        frames[sym] = pd.DataFrame(
            {"Open": opn, "High": np.maximum(high, np.maximum(opn, close)),
             "Low": np.minimum(low, np.minimum(opn, close)), "Close": close,
             "Volume": rng.uniform(1e6, 2e6, n)},
            index=_DATES)
    return frames


_FRAMES = _build_universe()


def _fake_fetch_factory(counter):
    def fake_fetch(sym, lookback_days=252, buffer_days=30, as_of_date=None):
        counter["n"] += 1
        if sym not in _FRAMES:
            raise ValueError(f"no data for {sym}")
        df = _FRAMES[sym]
        if lookback_days < len(df):
            df = df.iloc[-lookback_days:]
        return df, len(df)
    return fake_fetch


@pytest.fixture()
def client(monkeypatch):
    counter = {"n": 0}
    fake = _fake_fetch_factory(counter)
    monkeypatch.setattr(wv_svc, "fetch_ohlcv", fake)
    monkeypatch.setattr(rv_svc, "fetch_ohlcv", fake)
    monkeypatch.setattr(mg_svc, "fetch_ohlcv", fake)
    monkeypatch.setattr(qd_route, "resolve_peers_safe",
                        lambda t, n: (_SYMBOLS[:n], None))
    for mod in (wv_route, rv_route, qd_route):
        mod._RESULT_CACHE.clear()

    app = FastAPI()
    for mod in (wv_route, rv_route, qd_route):
        app.include_router(mod.router, prefix="/api")
    c = TestClient(app)
    c.counter = counter
    return c


def _strict(body):
    json.dumps(body, allow_nan=False)            # raises on NaN / Inf


# ── wavelet ───────────────────────────────────────────────────────────────
def test_wavelet_envelope_matches_service(client):
    r = client.get("/api/wavelet/cwt", params={"ticker": "spy", "lookback_days": 504})
    assert r.status_code == 200
    body = r.json()
    _strict(body)
    assert body["status"] == "ok" and body["module"] == "wavelet_cwt"
    assert body["ticker"] == "SPY"
    res = body["result"]
    assert res["status"] == "ok"
    direct = wv_svc.run_wavelet_for_ticker(
        "SPY", lookback_days=504, params={"series_mode": "returns", "n_ridges": 1})
    assert json.dumps(res, sort_keys=True) == json.dumps(
        json.loads(json.dumps(direct)), sort_keys=True)
    n = res["diagnostics"]["N"]
    assert len(res["power"]) == len(res["periods"]) == res["diagnostics"]["J"]
    assert all(len(row) == n for row in res["power"])
    assert len(res["coi_period"]) == n


def test_wavelet_params_forwarded_and_cached(client):
    p = {"ticker": "SPY", "series_mode": "abs_returns", "n_ridges": 2}
    r1 = client.get("/api/wavelet/cwt", params=p)
    calls = client.counter["n"]
    r2 = client.get("/api/wavelet/cwt", params=p)
    assert r1.json() == r2.json()
    assert client.counter["n"] == calls                        # served from cache
    res = r1.json()["result"]
    assert res["series_mode"] == "abs_returns"
    assert len(res["ridges"]) <= 2


def test_wavelet_validation_and_degraded(client):
    assert client.get("/api/wavelet/cwt", params={"ticker": "B@D"}).status_code == 422
    assert client.get("/api/wavelet/cwt",
                      params={"series_mode": "prices"}).status_code == 422
    body = client.get("/api/wavelet/cwt", params={"ticker": "ZZZZ"}).json()
    _strict(body)
    assert body["result"]["status"] == "degraded"
    assert "ZZZZ" in body["result"]["reason"]


# ── rough volatility ──────────────────────────────────────────────────────
def test_rough_volatility_envelope_and_params(client):
    r = client.get("/api/rough-volatility/analysis",
                   params={"ticker": "AAA", "window": 63, "proxy": "garman_klass"})
    assert r.status_code == 200
    body = r.json()
    _strict(body)
    res = body["result"]
    assert body["module"] == "rough_volatility" and res["status"] == "ok"
    assert res["params"]["window"] == 63
    assert res["params"]["proxy"] == "garman_klass"
    n = res["n_days"]
    assert len(res["meta"]["dates"]) == n
    assert len(res["H_ret"]["trailing"]["H"]) == n
    assert len(res["H_vol"]["trailing"]["identifiable"]) == n
    assert 0.0 < res["H_ret"]["global"]["H"] < 1.0


def test_rough_volatility_validation(client):
    assert client.get("/api/rough-volatility/analysis",
                      params={"proxy": "yang_zhang"}).status_code == 422
    assert client.get("/api/rough-volatility/analysis",
                      params={"window": 20}).status_code == 422
    body = client.get("/api/rough-volatility/analysis",
                      params={"ticker": "SPY", "lookback_days": 400}).json()
    _strict(body)
    assert body["result"]["status"] in ("ok", "degraded")


# ── quantum dynamics ──────────────────────────────────────────────────────
def test_quantum_dynamics_explicit_basket(client):
    syms = ",".join(_SYMBOLS[:8])
    r = client.get("/api/quantum-dynamics/evolve",
                   params={"ticker": "SPY", "symbols": syms, "n_track": 3})
    assert r.status_code == 200
    body = r.json()
    _strict(body)
    res = body["result"]
    assert body["basket"] == _SYMBOLS[:8]
    assert res["status"] == "ok", res.get("reason")
    assert res["adiabatic"]["n_track"] == 3
    energies = res["adiabatic"]["energies"]
    assert len(energies) == res["meta"]["T_dyn"]
    assert all(len(row) == 3 for row in energies)
    assert res["meta"]["symbols_used"] == sorted(_SYMBOLS[:8]) or \
        set(res["meta"]["symbols_used"]) == set(_SYMBOLS[:8])
    # populations are probabilities
    pops = np.asarray(res["populations"], dtype=float)
    assert np.allclose(pops.sum(axis=1), 1.0, atol=1e-5)


def test_quantum_dynamics_peer_basket_and_cache(client):
    p = {"ticker": "SPY", "n_peers": 6, "Lambda_V": 0.5}
    b1 = client.get("/api/quantum-dynamics/evolve", params=p).json()
    calls = client.counter["n"]
    b2 = client.get("/api/quantum-dynamics/evolve", params=p).json()
    assert b1 == b2 and client.counter["n"] == calls
    assert b1["basket"] == _SYMBOLS[:6]
    assert b1["result"]["meta"]["Lambda_V"] == 0.5


def test_quantum_dynamics_validation(client):
    assert client.get("/api/quantum-dynamics/evolve",
                      params={"symbols": "SPY,AAA"}).status_code == 422
    assert client.get("/api/quantum-dynamics/evolve",
                      params={"n_track": 12}).status_code == 422
    body = client.get("/api/quantum-dynamics/evolve",
                      params={"symbols": "Q1,Q2,Q3,Q4,Q5"}).json()
    _strict(body)
    assert body["result"]["status"] == "degraded"


# ── wiring ────────────────────────────────────────────────────────────────
def test_server_registers_the_new_routers():
    pytest.importorskip("motor")                 # server.py imports the Mongo stack
    import server
    paths = {getattr(r, "path", "") for r in server.app.routes}
    for p in ("/api/wavelet/cwt", "/api/rough-volatility/analysis",
              "/api/quantum-dynamics/evolve", "/api/pde/surface", "/api/regime/detect"):
        assert p in paths, p
