"""
Block 3 tests — run_rough_volatility entry point (strict JSON, keys,
degraded payloads) and the OHLCV service with fetch_ohlcv mocked. Offline.
"""

import json

import numpy as np
import pandas as pd
import pytest

import services.rough_volatility_service as svc
from models.rough_volatility import CAVEATS, TOP_KEYS, run_rough_volatility
from models.rough_volatility.fgn import davies_harte


def _ohlc(n, seed, vol_of_vol=0.25):
    rng = np.random.default_rng(seed)
    x = np.log(0.012) + np.cumsum(vol_of_vol * davies_harte(n, 0.1, rng=rng))
    steps = rng.standard_normal((n, 390)) * (np.exp(x) / np.sqrt(390))[:, None]
    path = np.cumsum(steps, axis=1)
    lvl = np.concatenate([[0.0], np.cumsum(path[:, -1])[:-1]])
    o = 100.0 * np.exp(lvl)
    return (o, o * np.exp(np.maximum(path.max(axis=1), 0.0)),
            o * np.exp(np.minimum(path.min(axis=1), 0.0)),
            o * np.exp(path[:, -1]))


def _strict(out):
    return json.loads(json.dumps(out, allow_nan=False))


@pytest.fixture(scope="module")
def ok_payload():
    o, h, lo, c = _ohlc(640, 21)
    h[100] = lo[100]                           # one invalid proxy day
    return run_rough_volatility(o, h, lo, c, {"mode": "centered"})


def test_entry_strict_json_and_keys(ok_payload):
    out = _strict(ok_payload)
    assert out["status"] == "ok" and out["reason"] is None
    assert set(TOP_KEYS) <= set(out)
    assert out["n_days"] == 640
    assert out["caveats"] == CAVEATS and len(CAVEATS) == 4

    ret = out["H_ret"]
    assert {"H", "se", "identifiable"} <= set(ret["global"])
    for block in (ret["trailing"], ret["centered"]):
        assert len(block["H"]) == len(block["se"]) == 640
    assert all(v is None for v in ret["trailing"]["H"][:126])

    vol = out["H_vol"]
    assert set(vol["global"]) == {"theoretical", "free", "none"}
    for variant in vol["global"].values():
        assert {"H", "se", "A", "snr", "identifiable",
                "sigma_eps"} <= set(variant)
    assert vol["global"]["theoretical"]["sigma_eps"] == pytest.approx(
        out["diagnostics"]["sigma_eps"])
    assert vol["global"]["none"]["sigma_eps"] == 0.0
    assert len(vol["trailing"]["identifiable"]) == 640

    reg = out["regimes"]
    assert set(reg["thresholds"]) == {"z_in", "m", "z_out"}
    for key in ("H_ret", "H_vol"):
        assert {"h_ref", "z", "state", "alarms", "segments"} <= set(reg[key])
        assert len(reg[key]["state"]) == 640
    assert reg["calibration"]["arl0_days"] >= 252

    assert set(out["mdd"]) == {"window", "z_in", "H_ret", "H_vol"}
    assert out["mdd"]["H_ret"] > 0
    assert set(out["metrics"]) == {"horizon_factor", "vol_of_vol"}
    assert set(out["metrics"]["horizon_factor"]) == {"5", "21"}

    diag = out["diagnostics"]
    assert diag["excluded_days"] == [100]
    assert diag["increment_breaks"] == [100, 101]
    assert diag["scales_trailing"] and max(diag["scales_trailing"]) <= 31.5
    assert any("invalid proxy day" in w for w in out["warnings"])


def test_vol_of_vol_null_iff_not_identifiable(ok_payload):
    vt = ok_payload["H_vol"]["global"]["theoretical"]
    vv = ok_payload["metrics"]["vol_of_vol"]
    assert (vv is None) == (not vt["identifiable"])


@pytest.mark.parametrize("case", ["short", "nan", "proxy", "noise", "close",
                                  "length"])
def test_entry_degraded_payloads(case):
    o, h, lo, c = _ohlc(420, 5)
    params = None
    if case == "short":
        o, h, lo, c = (a[:300] for a in (o, h, lo, c))
    elif case == "nan":
        h = h.copy()
        h[50] = np.nan
    elif case == "proxy":
        params = {"proxy": "yang_zhang"}
    elif case == "noise":
        params = {"noise": "free"}
    elif case == "close":
        c = c.copy()
        c[10] = -1.0
    elif case == "length":
        lo = lo[:-1]
    out = _strict(run_rough_volatility(o, h, lo, c, params))
    assert out["status"] == "degraded" and out["reason"]
    assert set(TOP_KEYS) <= set(out)
    assert out["H_ret"] is None and out["regimes"] is None
    assert out["warnings"] == [out["reason"]]


def test_entry_needs_252_plus_window_valid_days():
    o, h, lo, c = _ohlc(378, 6)
    assert run_rough_volatility(o, h, lo, c)["status"] == "ok"
    h = h.copy()
    h[200] = lo[200]                           # 377 valid days < 252 + 126
    assert run_rough_volatility(o, h, lo, c)["status"] == "degraded"


# -- service ------------------------------------------------------------------
def test_service_with_mocked_fetch(monkeypatch):
    o, h, lo, c = _ohlc(400, 8)
    idx = pd.bdate_range("2023-01-02", periods=400)
    df = pd.DataFrame({"Open": o, "High": h, "Low": lo, "Close": c,
                       "Volume": 1e6}, index=idx)
    seen = {}

    def fake_fetch(sym, lookback_days, buffer_days=30, as_of_date=None):
        seen.update(sym=sym, lookback=lookback_days, as_of=as_of_date)
        return df, len(df)

    monkeypatch.setattr(svc, "fetch_ohlcv", fake_fetch)
    out = _strict(svc.run_rough_volatility_for_ticker(
        " aapl ", as_of_date="2024-07-01"))
    assert seen == {"sym": "AAPL", "lookback": 1260, "as_of": "2024-07-01"}
    assert out["status"] == "ok"
    assert out["meta"]["ticker"] == "AAPL"
    assert out["meta"]["dates"][0] == "2023-01-02"
    assert len(out["meta"]["dates"]) == out["n_days"] == 400


def test_service_fetch_failure_is_degraded(monkeypatch):
    def boom(*_a, **_k):
        raise ValueError("No OHLCV data for ZZZZ.")

    monkeypatch.setattr(svc, "fetch_ohlcv", boom)
    out = _strict(svc.run_rough_volatility_for_ticker("zzzz"))
    assert out["status"] == "degraded"
    assert set(TOP_KEYS) <= set(out)
    assert "ZZZZ" in out["reason"]
