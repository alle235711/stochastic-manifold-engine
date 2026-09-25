"""
Tests for automation/auto_screener.py — the opt-in Dislocation Hunter
screening job.

Offline: the Quant Advisor is fully mocked (a fake quant_agent whose
advisor_stream() never calls Gemini), journal_store.ENTRIES_PATH is isolated
to a tmp file, and find_dislocation_candidates() (the funnel — real
implementation hits the network) is mocked too. No real Gemini calls or
network fetches happen anywhere in this file.

The funnel's own math (stage 1/2 filtering, thresholds) is tested in
isolation in test_dislocation_hunter.py — this file only tests the
orchestration around it: enabled/configured gating, max_calls_per_run
capping, cohort_id sharing, per-ticker error handling, and journal writes.
"""

from __future__ import annotations

import asyncio

import automation.auto_screener as auto_screener
import journal.journal_store as journal_store


def _isolate_journal(monkeypatch, tmp_path):
    monkeypatch.setattr(journal_store, "ENTRIES_PATH", tmp_path / "entries.json")
    # Prevent paper_logger from creating ~/dislocation_paper/paper_trading.db during tests.
    monkeypatch.setattr(auto_screener.paper_logger, "log_run", lambda *a, **k: 0)


def _identity_candidates(monkeypatch):
    """Mocks hunt() to pass every universe ticker through as a survivor,
    in order — defeats the funnel so advisor-loop mechanics can be tested
    against a known, deterministic candidate list instead of real market data."""
    def _fake_hunt(universe, lookback_days=252):
        rows = [
            {
                "ticker": t, "price_drop_pct": -20.0, "outlier_zscore": 2.0,
                "stage1_passed": True, "stage2_passed": True, "current_price": 90.0,
                "holomorphic": {"singularity_type": "REGULAR", "structural_break_alert": False,
                                 "winding_number": 0, "current_residue": 0.01},
                "support_test": {"level": 90.0, "distance_pct": 1.0, "km_bounce_probability": 0.9,
                                  "n_touches": 5},
            }
            for t in universe
        ]
        return {
            "survivor_details": rows,
            "stage2_rows": rows,
            "stage1_rows": rows,
            "stage1_candidates": len(rows),
            "survivors": [r["ticker"] for r in rows],
            "universe_size": len(universe),
            "stage1_scanned": len(universe),
        }
    monkeypatch.setattr(auto_screener, "hunt", _fake_hunt)


class FakeQuantAgent:
    """Stands in for services.quant_agent.quant_agent — never touches Gemini.
    Mimics advisor_stream()'s real contract closely enough for this job's
    purposes: yields SSE-style events and, on success, writes a journal entry
    carrying cohort_id (exactly what the real fire-and-forget logging does)."""

    def __init__(self, *, configured=True, fail_tickers=None):
        self.configured = configured
        self.fail_tickers = set(fail_tickers or [])
        self.calls = []

    async def advisor_stream(self, ticker, *, query=None, capital_eur=None,
                              include_rd_models=False, cohort_id=None, **_kw):
        self.calls.append({"ticker": ticker, "query": query, "cohort_id": cohort_id})
        if ticker in self.fail_tickers:
            yield {"type": "error", "message": "429 You exceeded your current quota"}
            return
        yield {"type": "context", "ticker": ticker}
        yield {"type": "delta", "text": "VERDETTO: INTERESSANTE\n..."}
        yield {"type": "done"}
        journal_store.create_advisor_prediction_entry(
            ticker=ticker, query=query or "default", price_at_creation=100.0,
            response_text="VERDETTO: INTERESSANTE\n...", verdict="INTERESSANTE",
            cohort_id=cohort_id,
        )


def _config(**overrides):
    base = {
        "enabled": True,
        "universe": ["AAA", "BBB", "CCC", "DDD", "EEE"],
        "schedule_day_of_week": "mon",
        "schedule_hour": 8,
        "max_calls_per_run": 16,
        "include_rd_models": False,
        "capital_eur": 1000.0,
        "commission_per_order_eur": 2.95,
        "spread_bps": 5.0,
    }
    base.update(overrides)
    return base


def test_disabled_by_default_makes_zero_calls(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    fake = FakeQuantAgent()
    monkeypatch.setattr(auto_screener, "quant_agent", fake)
    monkeypatch.setattr(auto_screener, "load_automation_config", lambda: _config(enabled=False))

    result = asyncio.run(auto_screener.run_auto_screening())

    assert result["status"] == "disabled"
    assert fake.calls == []
    assert journal_store.list_entries(entry_type="advisor_prediction") == []


def test_not_configured_makes_zero_calls(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    fake = FakeQuantAgent(configured=False)
    monkeypatch.setattr(auto_screener, "quant_agent", fake)
    monkeypatch.setattr(auto_screener, "load_automation_config", lambda: _config(enabled=True))

    result = asyncio.run(auto_screener.run_auto_screening())

    assert result["status"] == "not_configured"
    assert fake.calls == []


def test_max_calls_per_run_caps_the_universe(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    _identity_candidates(monkeypatch)
    fake = FakeQuantAgent()
    monkeypatch.setattr(auto_screener, "quant_agent", fake)
    monkeypatch.setattr(
        auto_screener, "load_automation_config",
        lambda: _config(enabled=True, max_calls_per_run=2),
    )

    result = asyncio.run(auto_screener.run_auto_screening())

    assert result["screened"] == 2
    assert len(fake.calls) == 2
    assert [c["ticker"] for c in fake.calls] == ["AAA", "BBB"]


def test_cohort_id_is_set_and_shared_across_the_run(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    _identity_candidates(monkeypatch)
    fake = FakeQuantAgent()
    monkeypatch.setattr(auto_screener, "quant_agent", fake)
    monkeypatch.setattr(
        auto_screener, "load_automation_config",
        lambda: _config(enabled=True, universe=["AAA", "BBB"]),
    )

    result = asyncio.run(auto_screener.run_auto_screening())

    cohort = result["cohort_id"]
    assert cohort is not None
    entries = journal_store.list_entries(entry_type="advisor_prediction")
    assert len(entries) == 2
    assert all(e["cohort_id"] == cohort for e in entries)
    assert all(c["cohort_id"] == cohort for c in fake.calls)


def test_error_on_one_ticker_is_logged_and_skipped_not_crashing(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    _identity_candidates(monkeypatch)
    fake = FakeQuantAgent(fail_tickers={"BBB"})
    monkeypatch.setattr(auto_screener, "quant_agent", fake)
    monkeypatch.setattr(
        auto_screener, "load_automation_config",
        lambda: _config(enabled=True, universe=["AAA", "BBB", "CCC"]),
    )

    result = asyncio.run(auto_screener.run_auto_screening())

    assert result["status"] == "ok"
    assert result["screened"] == 2
    assert result["errors"] == 1
    # the failed ticker must NOT have produced a journal entry
    entries = journal_store.list_entries(entry_type="advisor_prediction")
    assert {e["ticker"] for e in entries} == {"AAA", "CCC"}


def test_universe_above_quota_threshold_logs_a_warning(monkeypatch, tmp_path, caplog):
    _isolate_journal(monkeypatch, tmp_path)
    _identity_candidates(monkeypatch)
    big_universe = [f"T{i}" for i in range(20)]  # > _GEMINI_FREE_TIER_DAILY_QUOTA (18)
    fake = FakeQuantAgent()
    monkeypatch.setattr(auto_screener, "quant_agent", fake)
    monkeypatch.setattr(
        auto_screener, "load_automation_config",
        lambda: _config(enabled=True, universe=big_universe, max_calls_per_run=20),
    )

    with caplog.at_level("WARNING", logger="quant.automation.auto_screener"):
        asyncio.run(auto_screener.run_auto_screening())

    assert any("free-tier quota" in r.message for r in caplog.records)


def test_universe_at_or_below_quota_threshold_logs_no_warning(monkeypatch, tmp_path, caplog):
    _isolate_journal(monkeypatch, tmp_path)
    _identity_candidates(monkeypatch)
    fake = FakeQuantAgent()
    monkeypatch.setattr(auto_screener, "quant_agent", fake)
    monkeypatch.setattr(
        auto_screener, "load_automation_config",
        lambda: _config(enabled=True, universe=["AAA", "BBB"], max_calls_per_run=16),
    )

    with caplog.at_level("WARNING", logger="quant.automation.auto_screener"):
        asyncio.run(auto_screener.run_auto_screening())

    assert not any("free-tier quota" in r.message for r in caplog.records)


def test_fixed_screening_query_is_used():
    q = auto_screener.FIXED_SCREENING_QUERY.lower()
    assert "dislocation hunter" in q
    assert "mean-reversion" in q
    assert "kaplan-meier" in q
    assert "fineco" in q
    assert "INTERESSANTE" in auto_screener.FIXED_SCREENING_QUERY
    assert "DA SCARTARE" in auto_screener.FIXED_SCREENING_QUERY


def test_no_candidates_makes_zero_calls_but_status_ok(monkeypatch, tmp_path):
    """When the funnel finds nothing (the common case — this is a strict
    filter by design), the run must not error, just report zero screened."""
    _isolate_journal(monkeypatch, tmp_path)
    monkeypatch.setattr(auto_screener, "hunt", lambda universe, lookback_days=252: {
        "survivor_details": [], "stage2_rows": [], "stage1_rows": [],
        "stage1_candidates": 0, "survivors": [], "universe_size": len(universe),
        "stage1_scanned": len(universe),
    })
    fake = FakeQuantAgent()
    monkeypatch.setattr(auto_screener, "quant_agent", fake)
    monkeypatch.setattr(auto_screener, "load_automation_config", lambda: _config(enabled=True))

    result = asyncio.run(auto_screener.run_auto_screening())

    assert result["status"] == "ok"
    assert result["screened"] == 0
    assert result["candidates_found"] == 0
    assert fake.calls == []


def test_hunt_failure_is_caught_and_reported(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)

    def _boom(universe, lookback_days=252):
        raise RuntimeError("network unreachable")

    monkeypatch.setattr(auto_screener, "hunt", _boom)
    fake = FakeQuantAgent()
    monkeypatch.setattr(auto_screener, "quant_agent", fake)
    monkeypatch.setattr(auto_screener, "load_automation_config", lambda: _config(enabled=True))

    result = asyncio.run(auto_screener.run_auto_screening())

    assert result["status"] == "hunt_failed"
    assert fake.calls == []


def test_only_funnel_survivors_are_screened_not_the_full_universe(monkeypatch, tmp_path):
    """The whole point of the Dislocation Hunter pivot: a broad universe must
    funnel down to only the candidates hunt() returns, not be screened
    ticker-by-ticker like the old swing-momentum job did."""
    _isolate_journal(monkeypatch, tmp_path)
    seen_args = {}

    detail = {
        "ticker": "XYZ", "price_drop_pct": -18.0, "outlier_zscore": 1.7,
        "stage1_passed": True, "stage2_passed": True, "current_price": 42.0,
        "holomorphic": {"singularity_type": "REGULAR", "structural_break_alert": False,
                         "winding_number": 0, "current_residue": 0.02},
        "support_test": {"level": 42.0, "distance_pct": 0.5, "km_bounce_probability": 0.85,
                          "n_touches": 4},
    }

    def _fake_hunt(universe, lookback_days=252):
        seen_args["universe"] = universe
        seen_args["lookback_days"] = lookback_days
        return {
            "survivor_details": [detail],
            "stage2_rows": [detail],
            "stage1_rows": [detail],
            "stage1_candidates": 1,
            "survivors": ["XYZ"],
            "universe_size": len(universe),
            "stage1_scanned": len(universe),
        }

    monkeypatch.setattr(auto_screener, "hunt", _fake_hunt)
    fake = FakeQuantAgent()
    monkeypatch.setattr(auto_screener, "quant_agent", fake)
    big_universe = [f"T{i}" for i in range(60)]
    monkeypatch.setattr(
        auto_screener, "load_automation_config",
        lambda: _config(enabled=True, universe=big_universe, lookback_days=120),
    )

    result = asyncio.run(auto_screener.run_auto_screening())

    assert seen_args["universe"] == big_universe
    assert seen_args["lookback_days"] == 120
    assert result["screened"] == 1
    assert [c["ticker"] for c in fake.calls] == ["XYZ"]
    # the per-ticker evidence (drop %, z-score, KM probability) must be
    # grounded in the query Gemini actually receives
    query = fake.calls[0]["query"]
    assert "-18.0" in query
    assert "1.7" in query
    assert "0.85" in query
