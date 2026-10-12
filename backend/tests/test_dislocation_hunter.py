"""
Tests for services/dislocation_hunter.py — the Dislocation Hunter funnel
(automation/auto_screener.py's Deep Value / Extreme Mean Reversion screen).

All external fetches (_bulk_fetch_chunk, the chunked yf.download of Stage 1,
and fetch_ohlcv), the inline Stage-1 outlier geometry (_outlier_scores) and
the two heavy already-tested math engines (detect_singularity,
build_support_probability_matrix — each has its own test coverage
elsewhere) are mocked here, so these tests focus purely on the funnel's own
orchestration logic: threshold gating, the value-trap filter, the
support-testing logic, and survivor capping/ranking. No network calls.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import services.dislocation_hunter as dh


def _closes_df(data: dict, n_rows: int) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-01", periods=n_rows)
    return pd.DataFrame(data, index=idx)


def _ohlcv_df(close: float, n: int = 60) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-01", periods=n)
    closes = np.full(n, close)
    return pd.DataFrame({
        "Open": closes, "High": closes * 1.01, "Low": closes * 0.99,
        "Close": closes, "Volume": np.full(n, 1_000_000.0),
    }, index=idx)


def _patch_holomorphic(monkeypatch, *, structural_break: bool):
    monkeypatch.setattr(dh, "detect_singularity", lambda *a, **k: {
        "singularity_type": "TOPOLOGICAL_BREAK" if structural_break else "REGULAR",
        "structural_break_alert": structural_break,
        "winding_number": 1 if structural_break else 0,
        "current_residue": 0.3 if structural_break else 0.01,
    })


def _patch_support_matrix(monkeypatch, *, level, km_prob, n_touches=4):
    def _fake(prices, highs, lows, volumes, T_horizons):
        return {
            "levels": [level],
            "T_horizons": list(T_horizons),
            "P_KM": [[km_prob] * len(T_horizons)],
            "n_touches": [n_touches],
        }
    monkeypatch.setattr(dh, "build_support_probability_matrix", _fake)


# ── _drawdown_pct ────────────────────────────────────────────────────────

def test_drawdown_pct_from_rolling_high():
    s = pd.Series([100.0] * 5 + [120.0] + [90.0] * 15)  # peak 120, last 90
    out = dh._drawdown_pct(s, lookback_days=20)
    assert out == pytest.approx(-25.0, abs=0.01)


def test_drawdown_pct_none_when_insufficient_history():
    s = pd.Series([100.0, 101.0, 99.0])
    assert dh._drawdown_pct(s, lookback_days=21) is None


# ── Stage 1 — Topological Dislocation ──────────────────────────────────────

def _patch_stage1(monkeypatch, closes, scores, seen=None):
    """Stage 1 seams: the chunk download serves `closes` columns, the
    outlier geometry returns `scores` (and records the columns it saw)."""
    monkeypatch.setattr(dh, "_bulk_fetch_chunk",
                        lambda tickers, lookback_days: closes[list(tickers)])

    def _scores(df):
        if seen is not None:
            seen.append(sorted(df.columns))
        return dict(scores)
    monkeypatch.setattr(dh, "_outlier_scores", _scores)


def test_stage1_passes_only_the_dislocated_outlier(monkeypatch):
    # AAA: massive drop + high outlier z-score -> isolated panic, should pass.
    # BBB: massive drop but LOW outlier z-score -> sector-wide beta, reject.
    # CCC: high outlier z-score but no real drop -> not even a candidate.
    n = 30
    aaa = [100.0] * 9 + list(np.linspace(100.0, 70.0, n - 9))   # ~-30% drawdown
    bbb = [100.0] * 9 + list(np.linspace(100.0, 75.0, n - 9))   # ~-25% drawdown
    ccc = [100.0] * n                                            # flat

    closes = _closes_df({"AAA": aaa, "BBB": bbb, "CCC": ccc}, n_rows=n)
    seen = []
    _patch_stage1(monkeypatch, closes, {"AAA": 1.8, "BBB": -0.4, "CCC": 1.2},
                  seen)

    out = dh._stage1_topological_dislocation(["AAA", "BBB", "CCC"], lookback_days=n)
    assert out["n_scanned"] == 3
    assert {r["ticker"] for r in out["rows"]} == {"AAA", "BBB"}
    assert seen == [["AAA", "BBB"]]          # phase B: drawdown survivors only
    passed = {r["ticker"] for r in out["rows"] if r["stage1_passed"]}
    assert passed == {"AAA"}


def test_stage1_passes_nothing_when_outlier_scores_unavailable(monkeypatch):
    # Empty scores (too few common dates) -> z = 0 for every drawdown
    # candidate -> nobody clears OUTLIER_ZSCORE_THRESHOLD.
    n = 30
    drop = [100.0] * 9 + list(np.linspace(100.0, 70.0, n - 9))
    closes = _closes_df({"AAA": drop, "BBB": drop}, n_rows=n)
    _patch_stage1(monkeypatch, closes, {})

    out = dh._stage1_topological_dislocation(["AAA", "BBB"], lookback_days=n)
    assert {r["ticker"] for r in out["rows"]} == {"AAA", "BBB"}
    assert all(r["outlier_zscore"] == 0.0 for r in out["rows"])
    assert not any(r["stage1_passed"] for r in out["rows"])


# ── Stage 2 — Value Trap Filter + Asymmetric Entry ─────────────────────────

def test_stage2_passes_clean_dislocation_on_strong_support(monkeypatch):
    monkeypatch.setattr(dh, "fetch_ohlcv", lambda *a, **k: (_ohlcv_df(100.0), 60))
    _patch_holomorphic(monkeypatch, structural_break=False)
    _patch_support_matrix(monkeypatch, level=99.0, km_prob=0.9)

    out = dh._stage2_value_trap_and_support("AAA")

    assert out["value_trap_filtered_out"] is False
    assert out["asymmetric_entry_passed"] is True
    assert out["stage2_passed"] is True


def test_stage2_rejects_structural_break_value_trap(monkeypatch):
    monkeypatch.setattr(dh, "fetch_ohlcv", lambda *a, **k: (_ohlcv_df(100.0), 60))
    _patch_holomorphic(monkeypatch, structural_break=True)
    _patch_support_matrix(monkeypatch, level=99.0, km_prob=0.95)

    out = dh._stage2_value_trap_and_support("AAA")

    assert out["value_trap_filtered_out"] is True
    assert out["asymmetric_entry_passed"] is True   # support test alone still passes
    assert out["stage2_passed"] is False             # but the value trap vetoes it


def test_stage2_rejects_weak_support_below_threshold(monkeypatch):
    monkeypatch.setattr(dh, "fetch_ohlcv", lambda *a, **k: (_ohlcv_df(100.0), 60))
    _patch_holomorphic(monkeypatch, structural_break=False)
    _patch_support_matrix(monkeypatch, level=99.0, km_prob=0.5)

    out = dh._stage2_value_trap_and_support("AAA")

    assert out["asymmetric_entry_passed"] is False
    assert out["stage2_passed"] is False


def test_stage2_rejects_support_too_far_from_price(monkeypatch):
    monkeypatch.setattr(dh, "fetch_ohlcv", lambda *a, **k: (_ohlcv_df(100.0), 60))
    _patch_holomorphic(monkeypatch, structural_break=False)
    # Support level 10% away — outside SUPPORT_TESTING_BAND_PCT (3%).
    _patch_support_matrix(monkeypatch, level=90.0, km_prob=0.95)

    out = dh._stage2_value_trap_and_support("AAA")

    assert out["support_test"] is None
    assert out["asymmetric_entry_passed"] is False


def test_stage2_ignores_resistance_above_price(monkeypatch):
    monkeypatch.setattr(dh, "fetch_ohlcv", lambda *a, **k: (_ohlcv_df(100.0), 60))
    _patch_holomorphic(monkeypatch, structural_break=False)
    # Level ABOVE current price is a resistance, not a support — must not count.
    _patch_support_matrix(monkeypatch, level=101.0, km_prob=0.95)

    out = dh._stage2_value_trap_and_support("AAA")

    assert out["support_test"] is None
    assert out["asymmetric_entry_passed"] is False


def test_stage2_data_error_is_caught_not_raised(monkeypatch):
    def _boom(*a, **k):
        raise ValueError("No OHLCV data for AAA.")
    monkeypatch.setattr(dh, "fetch_ohlcv", _boom)

    out = dh._stage2_value_trap_and_support("AAA")

    assert out["status"] == "data_error"
    assert out["stage2_passed"] is False


# ── hunt() / find_dislocation_candidates() — end-to-end wiring ────────────

def test_hunt_caps_survivors_and_ranks_by_outlier_zscore(monkeypatch):
    n = 30
    drop_series = [100.0] * 9 + list(np.linspace(100.0, 70.0, n - 9))
    closes = _closes_df({"AAA": drop_series, "BBB": drop_series, "CCC": drop_series}, n_rows=n)
    monkeypatch.setattr(dh, "CHUNK_SIZE", 2)          # two chunks: AAA,BBB + CCC
    _patch_stage1(monkeypatch, closes, {"AAA": 1.5, "BBB": 3.0, "CCC": 2.0})
    monkeypatch.setattr(dh, "fetch_ohlcv", lambda *a, **k: (_ohlcv_df(100.0), 60))
    _patch_holomorphic(monkeypatch, structural_break=False)
    _patch_support_matrix(monkeypatch, level=99.0, km_prob=0.9)

    result = dh.hunt(["AAA", "BBB", "CCC"], lookback_days=n)

    assert result["stage1_scanned"] == 3
    assert result["stage1_candidates"] == 3
    # MAX_SURVIVORS=2, ranked by outlier z-score descending: BBB(3.0) > CCC(2.0) > AAA(1.5)
    assert result["survivors"] == ["BBB", "CCC"]
    assert len(result["survivor_details"]) == dh.MAX_SURVIVORS


def test_hunt_yields_no_survivors_when_nothing_passes_stage1(monkeypatch):
    n = 30
    flat = [100.0] * n
    closes = _closes_df({"AAA": flat, "BBB": flat}, n_rows=n)
    _patch_stage1(monkeypatch, closes, {"AAA": 0.1, "BBB": -0.2})

    result = dh.hunt(["AAA", "BBB"], lookback_days=n)

    assert result["stage1_scanned"] == 2
    assert result["stage1_rows"] == []
    assert result["survivors"] == []
    assert result["stage1_candidates"] == 0


def test_find_dislocation_candidates_returns_survivor_details(monkeypatch):
    monkeypatch.setattr(dh, "hunt", lambda universe, lookback_days=252: {
        "survivor_details": [{"ticker": "AAA"}],
    })
    out = dh.find_dislocation_candidates(["AAA", "BBB"])
    assert out == [{"ticker": "AAA"}]
