"""
/api/predict/* — sentiment_index query parameter.

Network-free: geometry, market data, the heat kernel and the metric recorder
are monkeypatched, so only the routing, validation, caching and the
ParameterField → solver chain are exercised.
"""

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routes.predict as predict

PRICE = 200.0
GEO = {
    "obstruction_index": 0.6, "dispersion_score": 0.25, "max_beta1": 3.0,
    "affine_discriminant": 0.4, "lambda_max": 2.5, "n_signal": 4,
    "eigenvalues": [2.5, 1.1, 0.7, 0.4], "any_degraded": False,
    "geometry_summary": {}, "dispersion_label": "LOW_DISPERSION",
}


@pytest.fixture()
def client(monkeypatch):
    rng = np.random.default_rng(0)
    close = PRICE * np.exp(np.cumsum(rng.normal(0.0, 0.01, 260)))
    close[-1] = PRICE
    vol = rng.uniform(1e6, 2e6, 260)

    async def fake_geo(ticker, days, horizon):
        return dict(GEO)

    async def fake_px(ticker, lookback_days=260):
        return close, vol, PRICE

    async def fake_heat(ticker, days, horizon, geo):
        return {"cross_asset_risk_score": 0.5}

    monkeypatch.setattr(predict, "_get_geometry", fake_geo)
    monkeypatch.setattr(predict, "_current_price_and_history", fake_px)
    monkeypatch.setattr(predict, "_compute_heat", fake_heat)
    monkeypatch.setattr(predict, "_record_predictive_metric", lambda *a, **k: None)
    predict._CACHE.clear()
    app = FastAPI()
    app.include_router(predict.router, prefix="/api")
    yield TestClient(app)
    predict._CACHE.clear()


def _pf(body, module=None):
    res = body["result"]
    return res["parameter_field"]


@pytest.mark.parametrize("path", ["/api/predict/fokker-planck", "/api/predict/hjb", "/api/predict/unified"])
def test_default_is_neutral(client, path):
    pf = _pf(client.get(path, params={"ticker": "TEST"}).json())
    assert pf["behavioral"]["sentiment_index"] == 0.0
    assert pf["behavioral"]["applied"] is False
    assert pf["jump_mu"] == -0.02 and pf["jump_sigma"] == 0.03


@pytest.mark.parametrize("path", ["/api/predict/fokker-planck", "/api/predict/hjb", "/api/predict/unified"])
@pytest.mark.parametrize("bad", [-1.0001, 1.5, "abc"])
def test_out_of_domain_rejected(client, path, bad):
    r = client.get(path, params={"ticker": "TEST", "sentiment_index": bad})
    assert r.status_code == 422


def test_panic_reaches_the_solver(client):
    pf = _pf(client.get("/api/predict/fokker-planck",
                        params={"ticker": "TEST", "sentiment_index": -1.0}).json())
    b = pf["behavioral"]
    assert b["applied"] is True and b["sentiment_index"] == -1.0
    assert pf["kappa"] == b["kappa_geom"]                 # no κ decay in panic
    assert pf["jump_mu"] == pytest.approx(-0.10)
    assert pf["jump_sigma"] == pytest.approx(0.09)
    assert pf["lambda_j"] > b["lambda_j_geom"]


def test_exuberance_decays_kappa(client):
    pf = _pf(client.get("/api/predict/hjb", params={"ticker": "TEST", "sentiment_index": 0.5}).json())
    assert pf["kappa"] == pytest.approx(pf["behavioral"]["kappa_geom"] * (1 - 0.8 * 0.5), abs=1e-6)
    assert pf["jump_mu"] == -0.02 and pf["jump_sigma"] == 0.03


def test_cache_is_keyed_on_sentiment(client):
    neutral = client.get("/api/predict/unified", params={"ticker": "TEST"}).json()
    panic = client.get("/api/predict/unified", params={"ticker": "TEST", "sentiment_index": -1}).json()
    assert _pf(neutral)["behavioral"]["sentiment_index"] == 0.0
    assert _pf(panic)["behavioral"]["sentiment_index"] == -1.0
    fp_n = neutral["result"]["modules"]["fokker_planck"]
    fp_p = panic["result"]["modules"]["fokker_planck"]
    assert fp_p["var_95_t21"] < fp_n["var_95_t21"]


def test_sentiment_quantized_consistently(client):
    a = _pf(client.get("/api/predict/fokker-planck",
                       params={"ticker": "TEST", "sentiment_index": -0.300004}).json())
    b = _pf(client.get("/api/predict/fokker-planck",
                       params={"ticker": "TEST", "sentiment_index": -0.3}).json())
    assert a == b and a["behavioral"]["sentiment_index"] == -0.3
