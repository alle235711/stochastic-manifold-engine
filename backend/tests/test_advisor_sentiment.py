"""
sentiment_index on the Quant Advisor path:
  POST /quant-agent/advisor → advisor_stream → get_systemic_context
  → _fetch_predictive → routes.predict._compute_unified.

Offline: Gemini, the systemic context and the journal file are all faked.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import journal.journal_store as journal_store
import routes.quant_agent as quant_agent_route
import services.oraculum as oraculum_mod
import services.quant_agent as quant_agent_mod
from services.quant_agent import QuantAgentService

VERDICT_TEXT = (
    "VERDETTO: INTERESSANTE\n\n"
    "Suggerisco un ordine limite di entry a 14.00 EUR, con take-profit a "
    "16.50 EUR e invalidazione sotto 13.20 EUR."
)


class _Chunk:
    def __init__(self, text):
        self.text = text


class _Resp:
    def __aiter__(self):
        async def gen():
            yield _Chunk(VERDICT_TEXT)
        return gen()


class _Model:
    async def generate_content_async(self, prompt, stream=True):
        return _Resp()


def _service(monkeypatch, captured):
    async def fake_ctx(ticker, **kwargs):
        captured.update(kwargs)
        return {"ticker": ticker, "timestamp_utc": "2026-01-01T00:00:00+00:00",
                "modules_ok": 1, "modules_total": 1,
                "predictive": {"current_price": 100.0, "composite_score": -0.2, "signal": "SHORT"}}

    monkeypatch.setattr(quant_agent_mod, "get_systemic_context", fake_ctx)
    svc = QuantAgentService.__new__(QuantAgentService)
    svc._configured = True
    svc._model_name = "test-model"
    monkeypatch.setattr(svc, "_advisor_model", lambda: _Model())
    return svc


def _run(svc, **kw):
    async def go():
        events = [ev async for ev in svc.advisor_stream("MARA", capital_eur=1000.0, **kw)]
        pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        if pending:
            await asyncio.gather(*pending)
        return events
    return asyncio.run(go())


@pytest.mark.parametrize("psi, logged", [(0.0, 1), (-0.7, 0), (0.3, 0)])
def test_sentiment_forwarded_and_counterfactuals_not_journaled(monkeypatch, tmp_path, psi, logged):
    monkeypatch.setattr(journal_store, "ENTRIES_PATH", tmp_path / "entries.json")
    captured = {}
    events = _run(_service(monkeypatch, captured), sentiment_index=psi)
    assert events[-1]["type"] == "done"
    assert captured["sentiment_index"] == psi
    assert len(journal_store.list_entries(entry_type="advisor_prediction")) == logged


def test_systemic_context_forwards_sentiment_only_to_predictive(monkeypatch):
    seen = {}

    async def fake_predictive(sym, days, horizon, sentiment_index=0.0):
        seen["psi"] = sentiment_index
        return {"status": "ok"}

    async def ok(*a, **k):
        return {"status": "ok"}

    for name in ("_fetch_convergence", "_fetch_screener", "_fetch_regime", "_fetch_backtest",
                 "_fetch_ensemble_sde", "_fetch_historical_supports", "_fetch_risk_alerts"):
        monkeypatch.setattr(oraculum_mod, name, ok)
    monkeypatch.setattr(oraculum_mod, "_fetch_predictive", fake_predictive)
    asyncio.run(oraculum_mod.get_systemic_context("AAPL", sentiment_index=-0.4))
    assert seen["psi"] == -0.4


def test_behavioral_scenario_block_only_when_applied():
    neutral = {"behavioral": {"sentiment_index": 0.0, "applied": False}}
    assert oraculum_mod._behavioral_scenario(neutral) == {}
    panic = {"kappa": 7.0, "lambda_j": 3.4, "jump_mu": -0.1, "jump_sigma": 0.09,
             "behavioral": {"sentiment_index": -1.0, "applied": True, "kappa_geom": 7.0}}
    block = oraculum_mod._behavioral_scenario(panic)["behavioral_scenario"]
    assert block["sentiment_index"] == -1.0 and "COUNTERFACTUAL" in block["note"]
    assert block["jump_mu"] == -0.1


@pytest.mark.parametrize("bad", [-1.5, 1.01, "x"])
def test_advisor_request_rejects_out_of_domain_sentiment(bad):
    app = FastAPI()
    app.include_router(quant_agent_route.router, prefix="/api")
    r = TestClient(app).post("/api/quant-agent/advisor", json={"ticker": "AAPL", "sentiment_index": bad})
    assert r.status_code == 422
