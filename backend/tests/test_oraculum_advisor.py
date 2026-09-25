"""
Tests for the Quant Advisor feature:
  - backend/services/oraculum.py: _compact_support_matrix, _compact_sandbox_backtest,
    the _fetch_screener positional-args bug fix + tier_c passthrough, and
    get_systemic_context()'s new opt-in blocks (backward-compat with the
    existing /quant-agent/systemic-analysis call shape).
  - backend/services/quant_agent.py: advisor_stream() event sequence and that
    it requests a strictly richer context than systemic_analyze().

All tests are offline (no network, no Gemini API key) via monkeypatching.
"""

from __future__ import annotations

import asyncio

import numpy as np

import services.oraculum as oraculum_mod
from services.oraculum import (
    _compact_sandbox_backtest,
    _compact_support_matrix,
    get_systemic_context,
)
import services.quant_agent as quant_agent_mod
from services.quant_agent import QuantAgentService


# ── _compact_support_matrix ────────────────────────────────────────────────

def test_compact_support_matrix_labels_sides_and_drops_nan_probabilities():
    result = {
        "levels": [100.0, 90.0, 110.0],
        "T_horizons": [1, 5],
        "P_KM": [[0.2, 0.3], [0.5, 0.6], [np.nan, 0.1]],
        "n_touches": [4, 7, 2],
        "risk_score": [0.1, 0.2, 0.3],
        "level_strength": [0.5, 0.9, 0.2],
    }
    out = _compact_support_matrix(result, current_price=95.0)

    assert out["status"] == "ok"
    assert out["current_price"] == 95.0
    by_level = {row["level"]: row for row in out["levels"]}
    assert by_level[90.0]["side"] == "support"
    assert by_level[100.0]["side"] == "resistance"
    assert by_level[110.0]["side"] == "resistance"
    # NaN P_KM entries must be dropped, never propagated as NaN/None.
    assert "t1" not in by_level[110.0]["bounce_probability_km_by_horizon_days"]
    assert by_level[110.0]["bounce_probability_km_by_horizon_days"]["t5"] == 0.1
    assert "Kaplan-Meier" in out["note"]


def test_compact_support_matrix_caps_at_12_levels_closest_to_price():
    n = 20
    levels = list(np.linspace(50, 150, n))
    result = {
        "levels": levels,
        "T_horizons": [1],
        "P_KM": [[0.5]] * n,
        "n_touches": [1] * n,
        "risk_score": [0.1] * n,
        "level_strength": [0.5] * n,
    }
    out = _compact_support_matrix(result, current_price=100.0)
    assert len(out["levels"]) == 12
    # Sorted by distance to current price - first row must be the closest level.
    closest = min(levels, key=lambda lv: abs(lv - 100.0))
    assert out["levels"][0]["level"] == round(closest, 4)


# ── _compact_sandbox_backtest ───────────────────────────────────────────────

def test_compact_sandbox_backtest_shapes_strategies_and_regime_stats():
    payload = {
        "ticker": "AAPL",
        "start_date": "2024-01-01",
        "end_date": "2026-01-01",
        "initial_capital": 1000.0,
        "bid_ask_bps": 5.0,
        "base_gamma": 2.0,
        "n_bars": 500,
        "risk_free_rate": 0.04,
        "strategies": {
            "buy_and_hold": {
                "label": "Buy & Hold", "metrics": {"sharpe": 1.2},
                "equity": [1000.0, 1100.0, 1490.0],
            },
            "static_hjb": {
                "label": "Static HJB", "metrics": {"sharpe": 0.6},
                "equity": [1000.0, 1050.0, 1160.0],
            },
        },
        "regimes": {
            "n_states": 2,
            "high_vol_state_index": 1,
            "regime_path": [0, 0, 1, 1, 1],
            "transition_matrix": [[0.9, 0.1], [0.2, 0.8]],
            "converged": True,
            "fallback": False,
        },
    }
    out = _compact_sandbox_backtest(payload)

    assert out["status"] == "ok"
    assert "only module with actual historical out-of-sample" in out["note"]
    assert out["strategies"]["buy_and_hold"]["final_equity"] == 1490.0
    assert out["strategies"]["buy_and_hold"]["initial_equity"] == 1000.0
    assert out["strategies"]["static_hjb"]["label"] == "Static HJB"
    assert out["regimes"]["high_vol_days"] == 3
    assert out["regimes"]["high_vol_fraction"] == round(3 / 5, 4)


# ── _fetch_screener: positional-args bug fix + tier_c passthrough ──────────

def test_fetch_screener_calls_build_screener_context_with_keyword_only_args(monkeypatch):
    """
    Regression test: build_screener_context's signature is
    (basket=None, lookback_days=252, *, primary_ticker=None,
    allow_fallback=True, tier_c=None) - primary_ticker/allow_fallback/tier_c
    are keyword-only. Calling them positionally (the pre-fix behavior) raises
    TypeError, silently swallowed by _safe() - this test pins the fix.
    """
    captured = {}

    def fake_build_screener_context(basket, lookback_days, *, primary_ticker, allow_fallback, tier_c):
        captured["args"] = (basket, lookback_days, primary_ticker, allow_fallback, tier_c)
        return {
            "status": "ok",
            "data_source": "live",
            "primary_ticker": primary_ticker,
            "primary_ticker_row": None,
            "validation_m0": {},
            "persistence_m1": {"aggregates": {}, "diagrams": {}},
            "ranking_m2": {},
            "tier_c_validation": {"status": "ok", "sample_size": 252} if tier_c else None,
        }

    monkeypatch.setattr(oraculum_mod, "build_screener_context", fake_build_screener_context)

    tier_c = {"status": "ok", "ticker": "AAPL", "sample_size": 252}
    result = asyncio.run(oraculum_mod._fetch_screener("AAPL", 120, tier_c))

    assert captured["args"] == (None, 120, "AAPL", True, tier_c)
    assert result["status"] == "ok"
    assert result["tier_c_validation"] == {"status": "ok", "sample_size": 252}


def test_fetch_screener_without_tier_c_omits_tier_c_validation(monkeypatch):
    def fake_build_screener_context(basket, lookback_days, *, primary_ticker, allow_fallback, tier_c):
        return {
            "status": "ok", "data_source": "live", "primary_ticker": primary_ticker,
            "primary_ticker_row": None, "validation_m0": {},
            "persistence_m1": {"aggregates": {}, "diagrams": {}}, "ranking_m2": {},
        }

    monkeypatch.setattr(oraculum_mod, "build_screener_context", fake_build_screener_context)
    result = asyncio.run(oraculum_mod._fetch_screener("AAPL", 120))
    assert result["tier_c_validation"] is None


# ── get_systemic_context(): backward compat + opt-in richer context ───────

def _patch_all_fetchers(monkeypatch, *, support_matrix_fails=False, sandbox_fails=False):
    async def fake_convergence(*a, **k):
        return {"status": "ok", "dispersion_score": 0.1, "geometry_tda": {}}

    async def fake_screener(*a, **k):
        return {"status": "ok", "m1": {"persistence_entropy": {}, "aggregates": {}}}

    async def fake_predictive(*a, **k):
        return {"status": "ok", "composite_score": 0.2}

    async def fake_regime(*a, **k):
        return {"status": "ok"}

    async def fake_backtest(*a, **k):
        return {"status": "ok", "sharpe_ratio": 1.0}

    async def fake_support_matrix_ok(*a, **k):
        return {"status": "ok", "levels": []}

    async def fake_support_matrix_fail(*a, **k):
        raise RuntimeError("support matrix boom")

    async def fake_sandbox_ok(*a, **k):
        return {"status": "ok", "strategies": {}}

    async def fake_sandbox_fail(*a, **k):
        raise RuntimeError("sandbox boom")

    async def fake_ensemble_sde(*a, **k):
        return {"status": "ok", "median_price_by_horizon": {}}

    async def fake_historical_supports(*a, **k):
        return {"status": "ok", "levels": []}

    async def fake_risk_alerts(*a, **k):
        return {"status": "no_rules_defined", "active_rules": 0}

    async def fake_rd_models(*a, **k):
        return {"status": "ok", "note": "...", "sheaf_cohomology": {"status": "ok"}}

    monkeypatch.setattr(oraculum_mod, "_fetch_convergence", fake_convergence)
    monkeypatch.setattr(oraculum_mod, "_fetch_screener", fake_screener)
    monkeypatch.setattr(oraculum_mod, "_fetch_predictive", fake_predictive)
    monkeypatch.setattr(oraculum_mod, "_fetch_regime", fake_regime)
    monkeypatch.setattr(oraculum_mod, "_fetch_backtest", fake_backtest)
    monkeypatch.setattr(
        oraculum_mod, "_fetch_support_matrix",
        fake_support_matrix_fail if support_matrix_fails else fake_support_matrix_ok,
    )
    monkeypatch.setattr(
        oraculum_mod, "_fetch_sandbox_backtest",
        fake_sandbox_fail if sandbox_fails else fake_sandbox_ok,
    )
    monkeypatch.setattr(oraculum_mod, "_fetch_ensemble_sde", fake_ensemble_sde)
    monkeypatch.setattr(oraculum_mod, "_fetch_historical_supports", fake_historical_supports)
    monkeypatch.setattr(oraculum_mod, "_fetch_risk_alerts", fake_risk_alerts)
    monkeypatch.setattr(oraculum_mod, "_fetch_rd_geometry_models", fake_rd_models)


def test_get_systemic_context_default_flags_skip_new_blocks(monkeypatch):
    """The existing /systemic-analysis call (no new kwargs) keeps support_matrix/
    sandbox_backtest/rd_geometry_models skipped, but now ALSO gets the 3
    always-on blocks (ensemble_sde, historical_supports, risk_alerts), which
    default to True for every caller including /systemic-analysis."""
    _patch_all_fetchers(monkeypatch)
    ctx = asyncio.run(get_systemic_context("AAPL", days=60, lookback_days=120))

    assert ctx["support_matrix"] == {"status": "skipped"}
    assert ctx["sandbox_backtest"] == {"status": "skipped"}
    assert ctx["rd_geometry_models"] == {"status": "skipped"}
    assert ctx["ensemble_sde"]["status"] == "ok"
    assert ctx["historical_supports"]["status"] == "ok"
    assert ctx["risk_alerts"]["status"] == "no_rules_defined"
    # convergence, screener, predictive, regime, backtest, ensemble_sde,
    # historical_supports, risk_alerts = 8
    assert ctx["modules_total"] == 8
    assert ctx["modules_ok"] == 7  # risk_alerts' "no_rules_defined" != "ok"


def test_get_systemic_context_advisor_flags_include_new_blocks(monkeypatch):
    """The /advisor call opts into support_matrix/sandbox_backtest/rd_models -
    strictly richer context than the default /systemic-analysis call."""
    _patch_all_fetchers(monkeypatch)
    ctx = asyncio.run(get_systemic_context(
        "AAPL", days=60, lookback_days=120,
        include_backtest=True, include_support_matrix=True,
        include_sandbox_backtest=True, include_rd_models=True, capital_eur=1000.0,
    ))

    assert ctx["support_matrix"]["status"] == "ok"
    assert ctx["sandbox_backtest"]["status"] == "ok"
    assert ctx["rd_geometry_models"]["status"] == "ok"
    assert ctx["ensemble_sde"]["status"] == "ok"
    assert ctx["historical_supports"]["status"] == "ok"
    # 4 base + backtest + support_matrix + sandbox_backtest + ensemble_sde +
    # historical_supports + risk_alerts + rd_geometry_models = 11
    assert ctx["modules_total"] == 11
    assert ctx["modules_ok"] == 10  # risk_alerts' "no_rules_defined" != "ok"


def test_get_systemic_context_counts_degraded_optional_block(monkeypatch):
    _patch_all_fetchers(monkeypatch, support_matrix_fails=True)
    ctx = asyncio.run(get_systemic_context(
        "AAPL", include_backtest=False, include_support_matrix=True,
        include_sandbox_backtest=False,
    ))
    assert ctx["support_matrix"]["status"] == "degraded"
    # convergence, screener, predictive, regime, support_matrix, ensemble_sde,
    # historical_supports, risk_alerts = 8 (include_backtest=False)
    assert ctx["modules_total"] == 8
    assert ctx["modules_ok"] == 6  # support_matrix degraded + risk_alerts "no_rules_defined"


# ── advisor_stream() ─────────────────────────────────────────────────────

class _FakeChunk:
    def __init__(self, text: str) -> None:
        self.text = text


class _FakeStreamResponse:
    def __init__(self, chunks: list[str]) -> None:
        self._chunks = chunks

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for c in self._chunks:
            yield _FakeChunk(c)


class _FakeModel:
    async def generate_content_async(self, prompt, stream=False):
        assert stream is True
        return _FakeStreamResponse(["Hello ", "world"])


async def _collect(agen):
    out = []
    async for ev in agen:
        out.append(ev)
    return out


def test_advisor_stream_not_configured_yields_single_error():
    svc = QuantAgentService.__new__(QuantAgentService)
    svc._configured = False
    events = asyncio.run(_collect(svc.advisor_stream("AAPL")))
    assert events == [{"type": "error", "message": "GEMINI_API_KEY is not configured."}]


def test_advisor_stream_requests_richer_context_than_systemic_analyze(monkeypatch):
    captured_kwargs = {}

    async def fake_get_systemic_context(ticker, **kwargs):
        captured_kwargs.update(kwargs)
        return {
            "ticker": ticker,
            "timestamp_utc": "2026-01-01T00:00:00+00:00",
            "modules_ok": 7,
            "modules_total": 7,
        }

    monkeypatch.setattr(quant_agent_mod, "get_systemic_context", fake_get_systemic_context)

    svc = QuantAgentService.__new__(QuantAgentService)
    svc._configured = True
    svc._model_name = "gemini-test"
    monkeypatch.setattr(svc, "_advisor_model", lambda: _FakeModel())

    events = asyncio.run(_collect(svc.advisor_stream("AAPL", capital_eur=1000.0)))

    # Strictly richer than systemic_analyze()'s call (which omits these two).
    assert captured_kwargs["include_support_matrix"] is True
    assert captured_kwargs["include_sandbox_backtest"] is True
    assert captured_kwargs["include_backtest"] is True
    assert captured_kwargs["capital_eur"] == 1000.0

    assert events[0]["type"] == "context"
    assert events[0]["modules_total"] == 7
    deltas = "".join(e["text"] for e in events if e["type"] == "delta")
    assert deltas == "Hello world"
    assert events[-1]["type"] == "done"


def test_advisor_stream_uses_default_query_when_none_given(monkeypatch):
    captured = {}

    async def fake_get_systemic_context(ticker, **kwargs):
        return {"ticker": ticker, "timestamp_utc": "t", "modules_ok": 1, "modules_total": 1}

    monkeypatch.setattr(quant_agent_mod, "get_systemic_context", fake_get_systemic_context)

    svc = QuantAgentService.__new__(QuantAgentService)
    svc._configured = True
    svc._model_name = "gemini-test"

    def fake_build_systemic_prompt(self_or_ctx, query=None):
        # _build_systemic_prompt is an instance method: (self, context, query)
        captured["query"] = query
        return "prompt"

    monkeypatch.setattr(svc, "_advisor_model", lambda: _FakeModel())
    monkeypatch.setattr(
        svc, "_build_systemic_prompt",
        lambda context, query: captured.update(query=query) or "prompt",
    )

    asyncio.run(_collect(svc.advisor_stream("AAPL", query=None, capital_eur=500.0)))
    assert "500" in captured["query"]
    assert "EUR" in captured["query"]
