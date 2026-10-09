"""
Tests for M0 Tier C — on-demand econometric validation.
"""

from __future__ import annotations

from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from services.screener.m0_tier_c import (
    classify_relationship_strength,
    run_tier_c_validation,
)


def test_relationship_strength_never_strong_in_classifier():
    """relationship_strength must never be 'strong' — sample too short."""
    granger_sig = {
        "lag_1": {"f_stat": 10.0, "p_value": 0.001},
        "lag_3": {"f_stat": 8.0, "p_value": 0.002},
        "lag_5": {"f_stat": 7.0, "p_value": 0.003},
    }
    for pearson in [0.0, 0.3, 0.6, 0.99, -0.9]:
        label = classify_relationship_strength(
            pearson,
            granger_sig,
            has_data=True,
            sample_size=200,
        )
        assert label != "strong"
        assert label in {"none_detected", "weak", "moderate", "insufficient_sample", "no_data"}


def test_classify_none_detected():
    granger = {f"lag_{k}": {"f_stat": 0.5, "p_value": 0.5} for k in (1, 3, 5)}
    assert classify_relationship_strength(0.1, granger, has_data=True, sample_size=150) == "none_detected"


def test_classify_weak_via_pearson():
    granger = {f"lag_{k}": {"f_stat": 0.5, "p_value": 0.5} for k in (1, 3, 5)}
    assert classify_relationship_strength(0.35, granger, has_data=True, sample_size=150) == "weak"


def test_classify_weak_via_granger():
    granger = {
        "lag_1": {"f_stat": 3.0, "p_value": 0.08},
        "lag_3": {"f_stat": 1.0, "p_value": 0.4},
        "lag_5": {"f_stat": 1.0, "p_value": 0.4},
    }
    assert classify_relationship_strength(0.05, granger, has_data=True, sample_size=150) == "weak"


def test_classify_moderate():
    granger = {
        "lag_1": {"f_stat": 5.0, "p_value": 0.02},
        "lag_3": {"f_stat": 1.0, "p_value": 0.3},
        "lag_5": {"f_stat": 1.0, "p_value": 0.3},
    }
    assert classify_relationship_strength(0.55, granger, has_data=True, sample_size=150) == "moderate"


def test_classify_insufficient_sample():
    granger = {f"lag_{k}": {"f_stat": 5.0, "p_value": 0.01} for k in (1, 3, 5)}
    assert classify_relationship_strength(0.9, granger, has_data=True, sample_size=50) == "insufficient_sample"


def test_run_tier_c_refuses_synthetic_fallback():
    dates = pd.bdate_range(end="2025-06-01", periods=260)
    rng = np.random.default_rng(42)
    closes = pd.DataFrame(
        {"SPY": 100 * np.exp(np.cumsum(rng.normal(0, 0.01, size=len(dates))))},
        index=dates,
    )
    fetched = {
        "closes": closes,
        "labels": ["SPY"],
        "rows": len(closes),
        "data_source": "synthetic_fallback",
        "requested": ["SPY"],
        "dropped": [],
    }
    with patch("services.screener.m0_tier_c.fetch_basket_closes", return_value=fetched):
        result = run_tier_c_validation("SPY", lookback_days=200, use_cache=False)

    assert result["status"] == "skipped_synthetic_data"
    assert result["relationship_strength"] == "no_data"
    assert result["relationship_strength"] != "strong"


def test_run_tier_c_result_never_contains_strong_label(monkeypatch):
    """End-to-end mock: relationship_strength in response is never 'strong'.
    No wall-clock budget: under load the Ripser loop would be truncated."""
    monkeypatch.setattr("services.screener.m0_tier_c.TIER_C_TIMEOUT_S", float("inf"))
    n = 200
    dates = pd.bdate_range(end="2025-06-01", periods=n)
    rng = np.random.default_rng(7)
    log_ret = rng.normal(0, 0.012, size=n)
    prices = 100 * np.exp(np.cumsum(log_ret))
    closes = pd.DataFrame({"SPY": prices}, index=dates)

    fetched = {
        "closes": closes,
        "labels": ["SPY"],
        "rows": len(closes),
        "data_source": "live",
        "requested": ["SPY"],
        "dropped": [],
    }

    with patch("services.screener.m0_tier_c.fetch_basket_closes", return_value=fetched):
        result = run_tier_c_validation("SPY", lookback_days=180, use_cache=False)

    assert result["relationship_strength"] != "strong"
    assert "pearson" in result
    assert "granger" in result
    assert "event_study" in result
