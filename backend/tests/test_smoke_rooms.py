"""Offline tests of scripts/smoke_rooms.py: classification with fake responses
(no network, no running backend)."""

import importlib.util
import json
from datetime import date
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "smoke_rooms", Path(__file__).resolve().parent.parent / "scripts" / "smoke_rooms.py")
sm = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sm)


def _c(http=200, body=None, elapsed=1.0, **kw):
    if body is not None and not isinstance(body, str):
        body = json.dumps(body)
    return sm.classify(http, elapsed, body, **kw)


def test_ok_payload():
    r = _c(body={"status": "ok", "module": "x", "result": {"a": 1}})
    assert r["cls"] == sm.OK and r["status"] == "ok"
    assert "result.a" in r["keys"]


def test_nan_and_infinity_are_invalid_json():
    for raw in ('{"status":"ok","x":NaN}', '{"status":"ok","x":[1,Infinity]}', '{"x":-Infinity}'):
        r = _c(body=raw)
        assert r["cls"] == sm.ERRORE and r["nonfinite"] and "NaN" in r["reason"]


def test_degraded_with_reason_is_degraded():
    r = _c(body={"status": "ok", "result": {"degraded": True, "reason": "serie troppo corta (12 < 60)"}})
    assert r["cls"] == sm.DEGRADED
    assert "troppo corta" in r["reason"]


def test_degraded_for_missing_dependency_is_local_only():
    r = _c(body={"result": {"degraded": True,
                            "reason": "torch/gpytorch not installed (backend/requirements-ml.txt)"}})
    assert r["cls"] == sm.SOLO_LOCALE


def test_not_implemented_marker_is_degraded():
    r = _c(body={"result": {"wasserstein": {"status": "not_implemented"}}})
    assert r["cls"] == sm.DEGRADED and r["not_implemented"]


def test_slow_but_ok_is_lento_and_slow_degraded_stays_degraded():
    assert _c(body={"status": "ok"}, elapsed=31.0)["cls"] == sm.LENTO
    assert _c(body={"status": "ok"}, elapsed=29.0)["cls"] == sm.OK
    assert _c(body={"degraded": True, "reason": "x"}, elapsed=99.0)["cls"] == sm.DEGRADED


def test_timeout_is_error_not_crash():
    r = sm.classify(None, 180.0, None, timed_out=True)
    assert r["cls"] == sm.ERRORE and "timeout" in r["reason"]


def test_network_errors_are_local_only():
    assert sm.classify(None, 0.1, None, error="URLError: [Errno -2] Name or service not known")["cls"] == sm.SOLO_LOCALE
    assert sm.classify(500, 2.0, json.dumps({"detail": "yfinance: no data found, symbol may be delisted"}))["cls"] == sm.SOLO_LOCALE
    assert sm.classify(503, 0.2, json.dumps({"detail": "Quant agent is not configured. GEMINI_API_KEY missing."}))["cls"] == sm.SOLO_LOCALE
    assert sm.classify(502, 0.2, "")["cls"] == sm.SOLO_LOCALE


def test_real_errors_stay_errors():
    assert sm.classify(500, 0.2, json.dumps({"detail": "KeyError: 'close'"}))["cls"] == sm.ERRORE
    assert sm.classify(422, 0.1, json.dumps({"detail": [{"loc": ["query", "ticker"], "msg": "field required"}]}))["cls"] == sm.ERRORE
    assert sm.classify(200, 0.1, "<html>oops</html>")["cls"] == sm.ERRORE


def test_status_error_in_a_200_is_error():
    assert _c(body={"status": "error"})["cls"] == sm.ERRORE


def test_catalogue_is_read_only_and_excludes_mutations():
    cat = sm.build_catalogue("SPY", today=date(2026, 11, 3))
    banned = ("/execute", "/paper/", "/agent/halt", "/action", "/sniper/activate", "/sniper/deactivate",
              "/quant-agent/stream", "/quant-agent/advisor", "/quant-agent/elfo-ask", "/api/user/", "/convergence")
    for ep in cat:
        assert not any(b in ep["path"] for b in banned), ep["path"]
        if ep["method"] != "GET":
            assert ep["path"] in ("/api/sandbox/backtest", "/api/sandbox/regimes"), ep["path"]
    assert any(e["path"] == "/api/convergence" for e in sm.build_catalogue("SPY", with_journal_writes=True))
    gem = [e["path"] for e in sm.build_catalogue("SPY", with_gemini=True) if "quant-agent" in e["path"]]
    assert "/api/quant-agent/systemic-analysis" in gem


def test_report_renders_summary_on_top():
    rows = [dict(cls=sm.OK, http=200, elapsed=1.0, size=10, keys=["a"], status="ok", reason="",
                 ep=dict(room="swda", path="/api/market/ohlc", method="GET", tag="", heavy=False)),
            dict(cls=sm.SOLO_LOCALE, http=500, elapsed=2.0, size=5, keys=[], status=None, reason="yfinance",
                 ep=dict(room="sde", path="/api/forecast/ensemble-sde", method="GET", tag="", heavy=False))]
    txt = sm.render_report(rows, dict(date="2026-11-03", base="http://x", ticker="SPY", timeout=1, skipped=[]))
    assert txt.index("## Sintesi") < txt.index("## Dettaglio")
    assert "OK: 1" in txt and "SOLO-LOCALE: 1" in txt


def test_degraded_reason_from_error_or_warnings_and_missing_data_is_local_only():
    r = _c(body={"result": {"degraded": True, "error": "Dati storici insufficienti per l'asset primario"}})
    assert r["cls"] == sm.SOLO_LOCALE
    r = _c(body={"result": {"degraded": True, "warnings": ["modello non calibrato: soglia"]}})
    assert r["cls"] == sm.DEGRADED and "non calibrato" in r["reason"]
    assert _c(body={"result": {"degraded": True}})["reason"] == "degraded senza motivo nel payload"
    assert sm.classify(404, 0.3, json.dumps({"detail": "No OHLCV data for SPY."}))["cls"] == sm.SOLO_LOCALE


def test_silent_fallbacks_with_http_200_are_not_ok():
    r = _c(body={"status": "ok", "candles": [], "count": 0, "live_source": "static-fallback"})
    assert r["cls"] == sm.SOLO_LOCALE and "ripiego" in r["reason"]
    r = _c(body={"status": "ok", "m0": {"status": "ok", "data_source": "synthetic_fallback"}})
    assert r["cls"] == sm.SOLO_LOCALE
    r = _c(body={"status": "skipped_synthetic_data", "reason": "Tier C requires live market data"})
    assert r["cls"] == sm.SOLO_LOCALE
    assert _c(body={"valid": False, "error": "Not found on Yahoo Finance"})["cls"] == sm.SOLO_LOCALE
    assert _c(body={"status": "ok", "candles": [{"c": 1}], "live_source": "yahoo"})["cls"] == sm.OK
