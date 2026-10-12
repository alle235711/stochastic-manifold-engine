"""
Offline tests for GET /api/pde/surface and GET /api/regime/detect.

PDE: the surface must reproduce the existing Fokker–Planck solver (its day-21
column statistics equal the solver's own day-21 outputs) and every column must
be a unit-mass density. Regime: HMM + persistence topology composed from the
existing engines; the synthetic fallback basket is never reported as real.
"""

import json

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routes.pde as pde_route
import routes.regime as regime_route
import services.regime_detection_service as regime_svc
import services.screener.m0_validation as m0v
from models.fokker_planck import solve_fokker_planck
from models.parameter_field import build_parameter_field
from services.pde_surface_service import fp_density_surface

_GEO = {"obstruction_index": None, "dispersion_score": None, "max_beta1": None,
        "affine_discriminant": None, "lambda_max": None, "n_signal": None,
        "geometry_summary": {"dispersion_label": "n/d"}}


def _trapz(y, x):
    y, x = np.asarray(y, float), np.asarray(x, float)
    return float(np.sum(0.5 * (y[1:] + y[:-1]) * np.diff(x)))


# ── PDE surface ───────────────────────────────────────────────────────────
@pytest.fixture()
def pde_client(monkeypatch):
    calls = {"geo": 0}

    async def fake_price(sym, lookback_days=90):
        return np.ones(90), np.ones(90), 100.0

    async def fake_geo(sym, days, horizon):
        calls["geo"] += 1
        return dict(_GEO)

    monkeypatch.setattr(pde_route, "_current_price_and_history", fake_price)
    monkeypatch.setattr(pde_route, "_get_geometry", fake_geo)
    pde_route._RESULT_CACHE.clear()
    app = FastAPI()
    app.include_router(pde_route.router, prefix="/api")
    c = TestClient(app)
    c.calls = calls
    return c


def test_pde_surface_shape_mass_and_json(pde_client):
    r = pde_client.get("/api/pde/surface", params={"ticker": "aapl", "n_days": 10})
    assert r.status_code == 200
    body = r.json()
    json.dumps(body, allow_nan=False)
    res = body["result"]
    assert body["module"] == "pde_surface" and body["ticker"] == "AAPL"
    X, T, U = res["X"], res["T"], res["U"]
    assert T == list(range(1, 11))
    assert len(U) == len(X) and all(len(row) == 10 for row in U)
    for j in range(10):
        col = [row[j] for row in U]
        assert min(col) >= 0.0
        assert abs(_trapz(col, X) - 1.0) < 1e-5
    assert np.all(np.diff(X) > 0)
    assert "∂" in res["meta"]["equation"]


def test_pde_surface_reproduces_the_existing_solver():
    field = build_parameter_field(100.0)
    surf = fp_density_surface(field, n_days=21)
    ref = solve_fokker_planck(field)                   # the /predict/fokker-planck call
    last = surf["stats"][-1]
    assert last["T"] == 21
    assert abs(last["mean"] - ref["expected_price_t21"]) < 1e-4
    assert abs(last["prob_up"] - ref["prob_up_t21"]) < 1e-4
    # 5% quantile: the solver uses its own discrete CDF, so agree to one cell
    dx = ref["x_grid"][1] - ref["x_grid"][0]
    assert abs(last["q05"] - ref["var_95_t21"]) < dx
    day5 = surf["stats"][4]
    assert abs(day5["mean"] - ref["expected_price_t5"]) < 1e-3
    # the spread of the density grows with the horizon
    widths = [s["q95"] - s["q05"] for s in surf["stats"]]
    assert all(b > a for a, b in zip(widths, widths[1:]))


def test_pde_surface_cache_and_validation(pde_client):
    pde_client.get("/api/pde/surface", params={"n_days": 5})
    pde_client.get("/api/pde/surface", params={"n_days": 5})
    assert pde_client.calls["geo"] == 1
    assert pde_client.get("/api/pde/surface", params={"n_days": 2}).status_code == 422
    assert pde_client.get("/api/pde/surface",
                          params={"sentiment_index": 3}).status_code == 422


# ── regime detection ──────────────────────────────────────────────────────
_DATES = pd.date_range("2023-01-02", periods=560, freq="B")


def _frame(seed=7, switch=True):
    rng = np.random.default_rng(seed)
    sig = np.where(np.arange(len(_DATES)) > 440, 0.04, 0.008) if switch \
        else np.full(len(_DATES), 0.01)
    close = 100.0 * np.exp(np.cumsum(rng.standard_normal(len(_DATES)) * sig))
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99,
                         "Close": close, "Volume": 1e6}, index=_DATES)


def _fake_basket(basket, lookback_days=252, allow_fallback=True, as_of_date=None):
    assert allow_fallback is False                      # never the synthetic basket
    f = np.random.default_rng(3).standard_normal(lookback_days) * 0.01
    cl = pd.DataFrame(
        {s: 100 * np.exp(np.cumsum(0.6 * f + np.random.default_rng(i).standard_normal(
            lookback_days) * 0.008)) for i, s in enumerate(basket)},
        index=_DATES[-lookback_days:])
    return {"closes": cl, "labels": list(cl.columns), "rows": len(cl),
            "data_source": "live", "requested": list(basket), "dropped": []}


@pytest.fixture()
def regime_client(monkeypatch):
    def fake_fetch(sym, lookback_days=504, buffer_days=30, as_of_date=None):
        if sym == "NODATA":
            raise ValueError("no data")
        df = _frame()
        return df.iloc[-lookback_days:], lookback_days

    monkeypatch.setattr(regime_svc, "fetch_ohlcv", fake_fetch)
    monkeypatch.setattr(m0v, "fetch_basket_closes", _fake_basket)
    regime_route._RESULT_CACHE.clear()
    app = FastAPI()
    app.include_router(regime_route.router, prefix="/api")
    return TestClient(app)


def test_regime_detect_hmm_and_topology(regime_client):
    r = regime_client.get("/api/regime/detect", params={"ticker": "SPY", "n_states": 2})
    assert r.status_code == 200
    body = r.json()
    json.dumps(body, allow_nan=False)
    res = body["result"]
    assert res["status"] == "ok"
    hmm = res["hmm"]
    assert hmm["n_states"] == 2 and len(hmm["states"]) == 2
    post = [s["posterior"] for s in hmm["states"]]
    assert abs(sum(post) - 1.0) < 1e-6
    assert hmm["p_high_vol"] == pytest.approx(post[-1])
    # states ordered by volatility; the planted high-vol tail is detected
    vols = [s["mean_realized_vol_ann"] for s in hmm["states"]]
    assert vols[0] < vols[1]
    assert hmm["active_label"] == "high_vol"
    dates = [d["date"] for d in hmm["timeline"]]
    assert 0 < len(dates) <= 60 and dates == sorted(dates)
    topo = res["topology"]
    assert topo["status"] == "ok" and topo["data_source"] == "live"
    corr = np.asarray(topo["corr"])
    assert corr.shape == (len(topo["labels"]),) * 2
    assert np.allclose(corr, corr.T) and np.allclose(np.diag(corr), 1.0)
    assert topo["h0_entropy"] is not None
    assert set(res["not_implemented"]) == {"wasserstein_drift", "naive_bayes_classifier"}


def test_regime_detect_partial_and_degraded(regime_client, monkeypatch):
    def failing_basket(*a, **k):
        raise RuntimeError("offline")

    monkeypatch.setattr(m0v, "fetch_basket_closes", failing_basket)
    res = regime_client.get("/api/regime/detect", params={"ticker": "QQQ"}).json()["result"]
    assert res["status"] == "ok"
    assert res["topology"]["status"] == "unavailable"
    assert any("topology" in w for w in res["warnings"])

    bad = regime_client.get("/api/regime/detect", params={"ticker": "NODATA"}).json()
    json.dumps(bad, allow_nan=False)
    assert bad["result"]["status"] == "degraded"
    assert regime_client.get("/api/regime/detect", params={"n_states": 7}).status_code == 422
