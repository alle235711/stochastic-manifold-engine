"""
Service, adapter and route tests for M-SSA (offline, no network):

  * GET /api/mssa/analysis with a mocked fetcher: envelope, 422s, JSON
    without NaN, data cache reused when only computation parameters change
  * MSSAPanel: zero-variance / non-positive channels dropped with warnings
  * to_llm_payload: anonymous ids only, no ticker / date / price, chunks
  * pulse_snapshot: frozen EOD reference
  * the adapter is NOT wired into the Elfo v2 epoch
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routes.mssa as mssa_route
from models.mssa import (MSSABreakParams, MSSAParamError, MSSAParams,
                         feature_vector_from_result)
from models.mssa.breaks import z_from_reference
from services.mssa_service import MSSAPanel, MSSAService

BACKEND = Path(__file__).resolve().parents[1]
_SYMS = ["SPY", "AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]
_DATES = pd.date_range("2022-01-03", periods=700, freq="B")


def _universe(seed=20261007):
    r = np.random.default_rng(seed)
    n, M = len(_DATES), len(_SYMS)
    f = r.normal(0, 0.01, (n, 2))
    ret = f @ r.uniform(0.3, 1.0, (2, M)) + r.normal(0, 0.007, (n, M))
    return pd.DataFrame(100 * np.exp(np.cumsum(ret, axis=0)),
                        index=_DATES, columns=_SYMS)


_CLOSES = _universe()


def _fake_fetcher(counter):
    def fetch(symbols, lookback_days, buffer_days=60, min_rows=60,
              as_of_date=None):
        counter["n"] += 1
        cols = [s for s in symbols if s in _CLOSES.columns]
        if len(cols) < 3:
            raise ValueError("Could not fetch at least 3 symbols")
        df = _CLOSES[cols].iloc[-lookback_days:]
        return df, cols, len(df)
    return fetch


@pytest.fixture
def client(monkeypatch):
    counter = {"n": 0}
    monkeypatch.setattr(mssa_route._SERVICE, "_fetch",
                        _fake_fetcher(counter))
    mssa_route._DATA_CACHE.clear()
    mssa_route._RESULT_CACHE.clear()
    app = FastAPI()
    app.include_router(mssa_route.router, prefix="/api")
    return TestClient(app), counter


SYM_Q = ",".join(_SYMS[:6])


def test_route_envelope_json_and_data_cache(client):
    c, counter = client
    r = c.get("/api/mssa/analysis", params={
        "ticker": "SPY", "symbols": SYM_Q, "lookback_days": 504, "L": 30,
        "analysis_length": 200, "n_surrogates": 99})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["module"] == "mssa"
    assert body["ticker"] == "SPY" and body["basket"] == _SYMS[:6]
    res = body["result"]
    assert res["status"] == "ok", res.get("reason")
    json.dumps(res, allow_nan=False)
    assert len(res["spectrum"]["eigenvalues"]) <= 50
    assert len(res["breaks"]["S"]) <= 252
    assert res["features"]["schema"] == "mssa.v1"
    assert res["meta"]["noise_method"] == "montecarlo"
    assert counter["n"] == 1
    # change only a computation parameter: no new download
    r2 = c.get("/api/mssa/analysis", params={
        "ticker": "SPY", "symbols": SYM_Q, "lookback_days": 504, "L": 25,
        "analysis_length": 200, "n_surrogates": 99})
    assert r2.status_code == 200 and counter["n"] == 1
    assert r2.json()["result"]["dimensions"]["L"] == 25
    # n_surrogates = 0 -> declared heuristic
    r3 = c.get("/api/mssa/analysis", params={
        "symbols": SYM_Q, "lookback_days": 504, "L": 25,
        "analysis_length": 200, "n_surrogates": 0})
    assert r3.json()["result"]["meta"]["noise_method"] == \
        "cumulative_energy"


def test_route_validation_422(client):
    c, _ = client
    assert c.get("/api/mssa/analysis",
                 params={"ticker": "bad ticker!"}).status_code == 422
    assert c.get("/api/mssa/analysis", params={
        "symbols": SYM_Q, "n_surrogates": 10}).status_code == 422
    assert c.get("/api/mssa/analysis", params={
        "symbols": SYM_Q, "transform": "price"}).status_code == 422
    assert c.get("/api/mssa/analysis", params={
        "symbols": "SPY,AAA"}).status_code == 422          # < 5 symbols
    assert c.get("/api/mssa/analysis", params={
        "symbols": SYM_Q, "L": 63,
        "analysis_length": 40}).status_code == 422          # N <= L


def test_route_degraded_payload(client):
    c, _ = client
    r = c.get("/api/mssa/analysis", params={
        "symbols": "ZZZ1,ZZZ2,ZZZ3,ZZZ4,ZZZ5", "n_surrogates": 99})
    assert r.status_code == 200
    assert r.json()["result"]["status"] == "degraded"


def test_panel_drops_constant_and_nonpositive_channels():
    df = _CLOSES.iloc[-300:, :5].copy()
    df["FLAT"] = 42.0
    df["NEG"] = -df["AAA"]
    panel = MSSAPanel.from_frame(df)
    assert "FLAT" in panel.dropped and "NEG" in panel.dropped
    assert panel.channels == tuple(_SYMS[:5])
    assert any("zero variance" in w for w in panel.warnings)
    with pytest.raises(ValueError):
        MSSAPanel.from_frame(df.iloc[::-1])                  # decreasing


def _service_result(transform="log_price"):
    svc = MSSAService(fetcher=_fake_fetcher({"n": 0}))
    panel = svc.load_daily_panel(_SYMS, 400)
    p = MSSAParams(window_length=25, analysis_length=200, n_surrogates=99,
                   mc_components=10, transform=transform)
    bp = MSSABreakParams(base_length=60, test_length=30, break_rank=2,
                         z_window=80, z_min_obs=20)
    return svc, panel, svc.analyze_panel(panel, p, bp)


def test_llm_payload_is_anonymous():
    _svc, panel, res = _service_result()
    fv = feature_vector_from_result(res)
    ids = {t: f"A{i + 1:03d}" for i, t in enumerate(panel.channels)}
    pay = fv.to_llm_payload(ids)
    text = json.dumps(pay)
    for t in panel.channels:
        assert re.search(rf"\b{t}\b", text) is None
    assert re.search(r"\d{4}-\d{2}-\d{2}", text) is None
    assert pay["family"] == "risk_context" and pay["schema"] == "mssa.v1"
    assert {a["id"] for a in pay["assets"]} == set(ids.values())
    # no price-like level: every number is a share, ratio, count, z or
    # period, all far below the synthetic price levels (~100)
    nums = [v for v in pay["global"].values() if v is not None]
    for a in pay["assets"]:
        nums += [v for k, v in a.items() if k != "id" and v is not None]
    assert max(abs(v) for v in nums) < 50
    with pytest.raises(MSSAParamError):
        fv.to_llm_payload({t: t for t in panel.channels})
    with pytest.raises(MSSAParamError):
        fv.to_llm_payload(ids, asset_ids=["A999"])
    many = [f"T{i}" for i in range(45)]
    from models.mssa.features import MSSAFeatureVector
    big = MSSAFeatureVector(values=fv.values, statuses=fv.statuses,
                            asset_values=np.zeros((45, 3)),
                            channels=tuple(many), z_in=2.0,
                            params_hash="x", break_params_hash=None)
    chunks = big.llm_payload_chunks({t: f"A{i:03d}"
                                     for i, t in enumerate(many)})
    assert [len(ch["assets"]) for ch in chunks] == [20, 20, 5]


def _h60_panel(N=420, M=6, seed=71):
    idx = pd.date_range("2026-06-01 13:30", periods=N, freq="h", tz="UTC")
    r = np.random.default_rng(seed)
    ret = r.normal(0, 0.003, (N, M))
    ret += 0.002 * np.cos(2 * np.pi * np.arange(N)[:, None] / 14
                          + r.uniform(0, 6, M))
    df = pd.DataFrame(100 * np.exp(np.cumsum(ret, axis=0)), index=idx,
                      columns=[f"H{i}" for i in range(M)])
    return MSSAPanel.from_frame(df)


def test_pulse_snapshot_uses_frozen_reference():
    svc = MSSAService(fetcher=_fake_fetcher({"n": 0}))
    panel = _h60_panel()
    p = MSSAParams(window_length=14, analysis_length=140, n_surrogates=99,
                   mc_components=8)
    bp = MSSABreakParams(base_length=56, test_length=28, break_rank=2,
                         z_window=100, z_min_obs=30, m=3)
    ref = svc.eod_break_reference(panel, p, bp)
    assert ref.n_obs >= bp.z_min_obs
    snap = svc.pulse_snapshot(panel, ref, p, bp)
    assert snap.bar_end_utc.endswith("+00:00")
    assert snap.global_vector.shape == (13,) and snap.asset_matrix.shape == \
        (6, 3)
    fv = snap.feature_vector
    S_last = fv.get("mssa_break_s")
    z = fv.get("mssa_break_z")
    assert np.isclose(z, z_from_reference(np.array([S_last]), ref)[0])
    # older history changes after the EOD: same reference, same snapshot
    vals = panel.values.copy()
    vals[:40] *= 1.3
    panel2 = MSSAPanel(values=vals, channels=panel.channels,
                       index=panel.index)
    snap2 = svc.pulse_snapshot(panel2, ref, p, bp)
    assert snap2.feature_vector.get("mssa_break_z") == z
    assert snap2.reference_hash == snap.reference_hash
    with pytest.raises(MSSAParamError):
        svc.pulse_snapshot(panel, ref, MSSAParams(
            window_length=15, analysis_length=140, n_surrogates=99), bp)


def test_adapter_not_wired_into_epoch_v2():
    offenders = [str(f.relative_to(BACKEND))
                 for f in (BACKEND / "agent").rglob("*")
                 if f.is_file() and f.suffix in (".py", ".json", ".md",
                                                 ".csv", ".txt")
                 and "mssa" in f.read_text(errors="ignore").lower()]
    assert offenders == []
    code = ("import sys, agent.daemon, agent.cycle_v2, agent.pulse; "
            "print(any(m.startswith('models.mssa') or "
            "m == 'services.mssa_service' for m in sys.modules))")
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().splitlines()[-1] == "False"


def test_route_cache_key_includes_ticker(client):
    c, _ = client
    q = {"symbols": SYM_Q, "lookback_days": 504, "L": 30,
         "analysis_length": 200, "n_surrogates": 99}
    a = c.get("/api/mssa/analysis", params={**q, "ticker": "SPY"}).json()
    b = c.get("/api/mssa/analysis", params={**q, "ticker": "AAA"}).json()
    assert a["ticker"] == "SPY" and b["ticker"] == "AAA"
    assert c.get("/api/mssa/analysis",
                 params={**q, "L": 85}).status_code == 422


def test_service_drops_channel_flat_in_the_analysis_window_only():
    df = _CLOSES.iloc[-504:, :5].copy()
    df.iloc[-200:, 2] = 77.0                # suspended recently
    svc = MSSAService(fetcher=_fake_fetcher({"n": 0}))
    panel = MSSAPanel.from_frame(df)
    assert _SYMS[2] in panel.channels       # varies over the whole history
    out = svc.run_for_symbols(_SYMS[:5], 504, params=MSSAParams(
        window_length=25, analysis_length=150, n_surrogates=99),
        panel=panel)
    assert out["status"] == "ok", out.get("reason")
    assert _SYMS[2] in out["meta"]["dropped"]
    assert _SYMS[2] not in out["channels"]
    assert any("analysis window" in w for w in out["warnings"])


def test_pulse_alarm_uses_break_stride():
    from models.mssa import eod_reference, pulse_snapshot
    panel = _h60_panel(N=460, seed=72)
    p = MSSAParams(window_length=14, analysis_length=140, n_surrogates=99,
                   mc_components=8)
    bp = MSSABreakParams(base_length=56, test_length=28, break_rank=2,
                         break_stride=2, z_window=60, z_min_obs=20, m=3)
    _res, ref = eod_reference(panel.values, p, bp, panel.channels)
    snap = pulse_snapshot(panel.values, p, bp, ref, panel.channels)
    from models.mssa.breaks import break_series
    from models.mssa.preprocessing import transform_panel
    y = transform_panel(panel.values, "log_price")
    N = y.shape[0]
    last = [N - 5, N - 3, N - 1]
    bs = break_series(y, p, bp, eval_idx=last)
    z = z_from_reference(bs.S, ref)
    expect = float(np.all(np.isfinite(z)) and np.all(z >= bp.z_in))
    assert snap.feature_vector.get("mssa_break_alarm") == expect
    assert np.isclose(snap.feature_vector.get("mssa_break_z"), z[-1])


# ------------------------------------------- dates and reconstruction --

def _run_with_reconstruction(transform, include=True):
    svc = MSSAService(fetcher=_fake_fetcher({"n": 0}))
    panel = svc.load_daily_panel(_SYMS[:6], 400)
    p = MSSAParams(window_length=25, analysis_length=200, n_surrogates=99,
                   mc_components=10, transform=transform)
    bp = MSSABreakParams(base_length=60, test_length=30, break_rank=2,
                         z_window=80, z_min_obs=20)
    out = svc.run_for_symbols(_SYMS[:6], 400, params=p, break_params=bp,
                              panel=panel, include_reconstruction=include)
    return svc, panel, p, bp, out


@pytest.mark.parametrize("transform,offset", [("log_price", 0),
                                              ("log_return", 1)])
def test_meta_dates_index_the_full_transformed_series(transform, offset):
    _svc, panel, _p, _bp, out = _run_with_reconstruction(transform)
    assert out["status"] == "ok", out.get("reason")
    dates = out["meta"]["dates"]
    assert len(dates) == panel.n_obs - offset
    assert dates == [str(d.date()) for d in panel.index[offset:]]
    assert all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) for d in dates)
    assert dates[-1] == out["meta"]["last_date"]
    eval_idx = out["breaks"]["eval_idx"]
    assert eval_idx and max(eval_idx) < len(dates)
    assert eval_idx[-1] == len(dates) - 1          # last closed bar
    assert out["dimensions"]["N"] <= len(dates)


@pytest.mark.parametrize("transform", ["log_price", "log_return"])
def test_reconstruction_noise_is_y_minus_signal(transform):
    svc, panel, p, bp, out = _run_with_reconstruction(transform)
    rec = out["reconstruction"]
    M, N = out["dimensions"]["M"], out["dimensions"]["N"]
    assert rec["units"] == transform
    assert rec["channels"] == out["channels"]
    assert "noise" not in rec
    for key in ("y", "trend", "oscillatory", "signal"):
        arr = np.asarray(rec[key], dtype=float)
        assert arr.shape == (M, N), key
        assert np.all(np.isfinite(arr)), key
    res = svc.analyze_panel(panel, p, bp)
    s = res.preprocessed.scale[:, None]
    lhs = np.asarray(rec["y"]) - np.asarray(rec["signal"])
    assert np.allclose(lhs, s * res.reconstruction.noise, rtol=0,
                       atol=1e-10)
    np.testing.assert_allclose(np.asarray(rec["y"]), res.preprocessed.y.T,
                               rtol=0, atol=0)


def test_reconstruction_absent_by_default():
    _svc, _panel, _p, _bp, out = _run_with_reconstruction(
        "log_price", include=False)
    assert out["status"] == "ok"
    assert "reconstruction" not in out
    assert "dates" in out["meta"]


def test_route_include_reconstruction_size_and_cache_key(client):
    c, counter = client
    q = {"ticker": "SPY", "symbols": SYM_Q, "lookback_days": 504, "L": 30,
         "analysis_length": 200, "n_surrogates": 99}
    plain = c.get("/api/mssa/analysis", params=q).json()["result"]
    assert "reconstruction" not in plain
    full = c.get("/api/mssa/analysis",
                 params={**q, "include_reconstruction": "true"}).json()
    res = full["result"]
    assert res["status"] == "ok", res.get("reason")
    assert counter["n"] == 1                       # same data, new result
    rec = res["reconstruction"]
    assert len(rec["channels"]) == 6
    assert np.asarray(rec["y"]).shape == (6, 200)
    assert len(res["meta"]["dates"]) == 504
    text = json.dumps(full, allow_nan=False)
    assert len(text.encode("utf-8")) < 1_000_000
