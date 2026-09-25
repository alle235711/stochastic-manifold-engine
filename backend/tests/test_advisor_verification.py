"""
Tests for journal/advisor_verification.py — the scheduled job that checks
matured advisor_prediction entries against realized price action.

Offline: monkeypatches journal_store.ENTRIES_PATH (isolated entries.json) and
yfinance's Ticker.history (synthetic OHLC), so no real network/days needed.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

import journal.advisor_verification as advisor_verification
import journal.journal_store as journal_store


def _isolate_journal(monkeypatch, tmp_path):
    monkeypatch.setattr(journal_store, "ENTRIES_PATH", tmp_path / "entries.json")


def _backdated_iso(days_ago: int) -> str:
    dt = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def _make_ohlc(start_date, closes):
    """One bar per day; High/Low = close +-0.5 (touch detection band)."""
    idx = pd.date_range(start=start_date, periods=len(closes), freq="D")
    return pd.DataFrame({
        "Open": closes,
        "High": [c + 0.5 for c in closes],
        "Low": [c - 0.5 for c in closes],
        "Close": closes,
    }, index=idx)


class _FakeTicker:
    def __init__(self, df):
        self._df = df

    def history(self, start=None, end=None, interval="1d", auto_adjust=True):
        return self._df


def _patch_yf_history(monkeypatch, df):
    monkeypatch.setattr(advisor_verification.yf, "Ticker", lambda sym: _FakeTicker(df))


def _seed_entry(monkeypatch, tmp_path, **overrides):
    _isolate_journal(monkeypatch, tmp_path)
    defaults = dict(
        ticker="TST", query="default", price_at_creation=100.0,
        response_text="VERDETTO: INTERESSANTE\n...", verdict="INTERESSANTE",
        entry_price=99.0, take_profit=110.0, invalidation_level=95.0,
        horizon_days=6, composite_score=0.3, signal="LONG",
        dispersion_score=0.2, dispersion_label="LOW",
        sandbox_backtest_status="ok", sandbox_backtest_best_strategy="static_hjb",
        sandbox_backtest_concentration_flag="LOW", include_rd_models=False,
        created_at=_backdated_iso(10),
    )
    defaults.update(overrides)
    return journal_store.create_advisor_prediction_entry(**defaults)


def test_target_raggiunto_when_entry_then_tp_hit_before_invalidation(monkeypatch, tmp_path):
    entry = _seed_entry(monkeypatch, tmp_path)
    created = datetime.strptime(entry["created_at"], "%Y-%m-%dT%H:%M:%S")
    closes = [105, 99.2, 102, 106, 109, 110.3, 112]  # day1 touches entry(99), later hits TP(110)
    _patch_yf_history(monkeypatch, _make_ohlc(created.date(), closes))

    result = advisor_verification.run_verification_check()
    assert result == {"checked": 1, "ok": 1, "failed": 0}

    saved = journal_store.get_entry(entry["id"])
    assert saved["esito"]["status"] == "ok"
    assert saved["esito"]["livelli_classificazione"] == "target_raggiunto"
    assert saved["esito"]["direzione_corretta"] is True  # LONG and price went up
    # prediction fields must be untouched
    assert saved["entry_price"] == 99.0
    assert saved["verdict"] == "INTERESSANTE"


def test_invalidato_when_invalidation_hit_first(monkeypatch, tmp_path):
    entry = _seed_entry(monkeypatch, tmp_path, signal="LONG")
    created = datetime.strptime(entry["created_at"], "%Y-%m-%dT%H:%M:%S")
    closes = [105, 99.2, 96, 94.5, 93, 92, 90]  # touches entry then crashes through invalidation(95)
    _patch_yf_history(monkeypatch, _make_ohlc(created.date(), closes))

    advisor_verification.run_verification_check()
    saved = journal_store.get_entry(entry["id"])
    assert saved["esito"]["livelli_classificazione"] == "invalidato"
    assert saved["esito"]["direzione_corretta"] is False  # LONG but price fell


def test_ne_target_ne_invalidato_when_neither_hit(monkeypatch, tmp_path):
    entry = _seed_entry(monkeypatch, tmp_path)
    created = datetime.strptime(entry["created_at"], "%Y-%m-%dT%H:%M:%S")
    closes = [105, 99.2, 100, 101, 102, 103, 104]  # touches entry, stays between 95 and 110
    _patch_yf_history(monkeypatch, _make_ohlc(created.date(), closes))

    advisor_verification.run_verification_check()
    saved = journal_store.get_entry(entry["id"])
    assert saved["esito"]["livelli_classificazione"] == "ne_target_ne_invalidato"


def test_entry_mai_toccato_when_price_never_reaches_entry(monkeypatch, tmp_path):
    entry = _seed_entry(monkeypatch, tmp_path)
    created = datetime.strptime(entry["created_at"], "%Y-%m-%dT%H:%M:%S")
    closes = [105, 106, 107, 108, 109, 110, 111]  # Low always > entry(99)
    _patch_yf_history(monkeypatch, _make_ohlc(created.date(), closes))

    advisor_verification.run_verification_check()
    saved = journal_store.get_entry(entry["id"])
    assert saved["esito"]["livelli_classificazione"] == "entry_mai_toccato"


def test_da_scartare_has_no_levels_classification_but_has_direction(monkeypatch, tmp_path):
    entry = _seed_entry(
        monkeypatch, tmp_path, verdict="DA SCARTARE",
        entry_price=None, take_profit=None, invalidation_level=None,
        signal="SHORT",
    )
    created = datetime.strptime(entry["created_at"], "%Y-%m-%dT%H:%M:%S")
    closes = [100, 98, 96, 94, 92, 90, 88]  # price fell -> SHORT direction correct
    _patch_yf_history(monkeypatch, _make_ohlc(created.date(), closes))

    advisor_verification.run_verification_check()
    saved = journal_store.get_entry(entry["id"])
    assert saved["esito"]["status"] == "ok"
    assert "livelli_classificazione" not in saved["esito"]
    assert saved["esito"]["direzione_corretta"] is True
    assert saved["esito"]["variazione_pct"] < 0


def test_verifica_fallita_on_fetch_error_and_no_retry(monkeypatch, tmp_path):
    entry = _seed_entry(monkeypatch, tmp_path)

    def _raise(sym):
        class _Bad:
            def history(self, **kw):
                raise RuntimeError("network down")
        return _Bad()

    monkeypatch.setattr(advisor_verification.yf, "Ticker", _raise)

    result = advisor_verification.run_verification_check()
    assert result["failed"] == 1

    saved = journal_store.get_entry(entry["id"])
    assert saved["esito"]["status"] == "verifica_fallita"
    assert "reason" in saved["esito"]

    # esito is no longer null -> not picked up again (no infinite retry)
    pending_ids = [e["id"] for e in journal_store.list_pending_advisor_predictions()]
    assert entry["id"] not in pending_ids


def test_not_yet_matured_entries_are_skipped(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    entry = journal_store.create_advisor_prediction_entry(
        ticker="TST", query="default", price_at_creation=100.0,
        response_text="...", verdict="INTERESSANTE",
        horizon_days=6, created_at=_backdated_iso(1),  # only 1 day old, horizon 6
    )
    result = advisor_verification.run_verification_check()
    assert result == {"checked": 0, "ok": 0, "failed": 0}
    saved = journal_store.get_entry(entry["id"])
    assert saved["esito"] is None
