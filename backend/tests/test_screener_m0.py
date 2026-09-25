"""
Tests for the Topological Quant Screener — M0 validation.

These tests run fully offline using the deterministic JSON fallback so
they pass in sandboxed CI where yfinance is blocked.
"""

from __future__ import annotations

import numpy as np
import pytest

from services.screener import DEFAULT_BASKET, run_m0_validation
from services.screener.basket import fetch_basket_closes, load_fallback_basket


# ---------------------------------------------------------------------------
# Basket fetcher
# ---------------------------------------------------------------------------

def test_default_basket_contains_user_required_tickers():
    required = {"PLTR", "SOFI", "MARA", "RIOT", "SOXL", "TQQQ", "SPY"}
    assert required.issubset(set(DEFAULT_BASKET))


def test_fallback_basket_returns_aligned_frame():
    df, labels = load_fallback_basket(["PLTR", "SPY", "QQQ", "MARA", "TQQQ"], lookback_days=200)
    assert df.shape[0] >= 150
    assert set(labels) == {"PLTR", "SPY", "QQQ", "MARA", "TQQQ"}
    assert df.isna().sum().sum() == 0
    assert (df.to_numpy() > 0).all()


def test_fetch_basket_falls_back_when_live_disabled():
    # Force fallback by passing allow_fallback=True with an unreachable basket.
    # In a sandbox env yfinance will fail quickly and we should still get data.
    out = fetch_basket_closes(DEFAULT_BASKET, lookback_days=180, allow_fallback=True)
    assert out["rows"] >= 120
    assert len(out["labels"]) >= 5
    assert out["data_source"] in ("live", "synthetic_fallback")


# ---------------------------------------------------------------------------
# M0 — full pipeline
# ---------------------------------------------------------------------------

def test_m0_validation_passes_on_default_basket():
    result = run_m0_validation(lookback_days=200, run_stability=True)
    assert result["module"] == "screener_m0"
    assert result["status"] == "ok", result
    assert result["tier_a_data_quality"]["passed"] is True
    assert result["tier_b_math_sanity"]["passed"] is True
    assert result["tier_b_math_sanity"]["betti"]["b0_at_inf"] == 1
    assert result["tier_b_math_sanity"]["betti"]["b0_at_zero"] == len(result["labels"])
    assert "handoff" in result
    D = np.array(result["handoff"]["distance_matrix"])
    n = len(result["labels"])
    assert D.shape == (n, n)
    assert np.allclose(np.diag(D), 0.0)
    assert np.allclose(D, D.T, atol=1e-9)


def test_m0_validation_with_custom_basket():
    result = run_m0_validation(
        basket=["PLTR", "SOFI", "MARA", "RIOT", "SOXL", "TQQQ", "SPY", "QQQ"],
        lookback_days=180,
    )
    assert result["status"] == "ok"
    assert set(result["labels"]) >= {"PLTR", "SPY"}


def test_m0_fails_on_too_few_tickers():
    result = run_m0_validation(
        basket=["SPY", "QQQ"],
        lookback_days=180,
        min_tickers=5,
    )
    assert result["status"] == "fail"
    assert result["reason"] == "tier_a_data_quality"


def test_m0_stability_check_bottleneck_bounded():
    result = run_m0_validation(lookback_days=200, run_stability=True)
    assert result["status"] == "ok"
    stab = result["tier_b_math_sanity"]["stability"]
    assert stab["passed"] is True
    # bottleneck_h1 may be None if persim missing, else must be bounded.
    if stab["bottleneck_h1"] is not None:
        assert stab["bottleneck_h1"] <= stab["bound"]
