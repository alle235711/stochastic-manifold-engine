"""
Tests for the Topological Quant Screener — M3 context injection for the
Gemini quant agent.
"""

from __future__ import annotations

import json

import pytest

from services.screener import (
    SCREENER_SYSTEM_BRIEFING,
    build_screener_context,
    format_screener_context_for_prompt,
)


def test_screener_briefing_mentions_module_3():
    assert "MODULE 3" in SCREENER_SYSTEM_BRIEFING
    assert "INFORMATIONAL" in SCREENER_SYSTEM_BRIEFING
    # Must explicitly forbid signal/order use.
    assert "Do not derive position sizes" in SCREENER_SYSTEM_BRIEFING
    assert "M0 does NOT confirm" in SCREENER_SYSTEM_BRIEFING
    assert "not as validated predictive signals" in SCREENER_SYSTEM_BRIEFING
    assert "tier_c_validation" in SCREENER_SYSTEM_BRIEFING
    assert "never `strong`" in SCREENER_SYSTEM_BRIEFING


def test_m3_context_runs_end_to_end():
    ctx = build_screener_context(lookback_days=200, primary_ticker="SPY")
    assert ctx["module"] == "screener_m3"
    assert ctx["status"] == "ok"
    assert ctx["data_source"] in ("live", "synthetic_fallback")
    assert ctx["primary_ticker"] == "SPY"
    assert ctx["primary_ticker_row"] is not None
    assert ctx["primary_ticker_row"]["ticker"] == "SPY"
    assert "betti" in ctx["validation_m0"]
    assert "aggregates" in ctx["persistence_m1"]
    assert "diagrams" in ctx["persistence_m1"]
    assert "top_outliers" in ctx["ranking_m2"]
    assert "top_central" in ctx["ranking_m2"]


def test_m3_context_is_json_serializable():
    ctx = build_screener_context(lookback_days=180, primary_ticker="NVDA")
    s = json.dumps(ctx, sort_keys=True, default=str)
    # Round-trip must succeed.
    parsed = json.loads(s)
    assert parsed["module"] == "screener_m3"


def test_m3_prompt_block_has_delimiters():
    ctx = build_screener_context(lookback_days=200)
    block = format_screener_context_for_prompt(ctx)
    assert "=== TOPOLOGICAL SCREENER STATE" in block
    assert "=== END TOPOLOGICAL SCREENER STATE ===" in block


def test_m3_with_unknown_primary_ticker_still_returns_ok():
    ctx = build_screener_context(lookback_days=200, primary_ticker="NOTINBASKET")
    assert ctx["status"] == "ok"
    assert ctx["primary_ticker"] == "NOTINBASKET"
    assert ctx["primary_ticker_row"] is None


def test_m3_includes_tier_c_when_provided():
    tier_c = {
        "status": "ok",
        "ticker": "SPY",
        "relationship_strength": "weak",
        "sample_size": 120,
        "pearson": 0.35,
        "pearson_p": 0.02,
        "spearman": 0.3,
        "spearman_p": 0.03,
        "granger": {"lag_1": {"f_stat": 2.1, "p_value": 0.09}},
        "event_study": {"n_events": 3, "status": "ok"},
        "computed_at": "2025-01-01T00:00:00+00:00",
    }
    ctx = build_screener_context(lookback_days=200, primary_ticker="SPY", tier_c=tier_c)
    assert "tier_c_validation" in ctx
    assert ctx["tier_c_validation"]["relationship_strength"] == "weak"
    assert "note" in ctx["tier_c_validation"]
