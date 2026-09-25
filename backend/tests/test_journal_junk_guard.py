"""
Tests for the journal "junk response" guard (journal_store.is_junk_response)
and its wiring into:
  - services/advisor_journal.py::log_prediction() (write-side guard)
  - journal_store.compute_advisor_stats() (defensive read-side exclusion)
  - journal_store.list_pending_advisor_predictions() (defensive read-side
    exclusion, so the verification job never wastes an OHLC fetch on junk)

Offline: isolated entries.json via monkeypatched ENTRIES_PATH, no network,
no Gemini.
"""

from __future__ import annotations

import journal.journal_store as journal_store
import services.advisor_journal as advisor_journal


def _isolate_journal(monkeypatch, tmp_path):
    monkeypatch.setattr(journal_store, "ENTRIES_PATH", tmp_path / "entries.json")


def _fake_context(current_price=100.0):
    return {
        "predictive": {
            "current_price": current_price, "composite_score": 0.1, "signal": "FLAT",
            "dispersion_score": 0.2, "dispersion_label": "LOW",
        },
        "sandbox_backtest": {"status": "skipped"},
    }


# ── journal_store.is_junk_response ─────────────────────────────────────────

def test_is_junk_response_true_for_short_unstructured():
    assert journal_store.is_junk_response("non_strutturato", "Hello world") is True


def test_is_junk_response_false_for_long_unstructured():
    long_text = "Questa e' un'analisi lunga ma senza un verdetto chiaro. " * 3
    assert len(long_text.strip()) >= journal_store.JUNK_RESPONSE_MIN_LENGTH
    assert journal_store.is_junk_response("non_strutturato", long_text) is False


def test_is_junk_response_false_for_short_but_structured():
    # Short text that DOES carry a real verdict must never be treated as junk.
    assert journal_store.is_junk_response("DA SCARTARE", "VERDETTO: DA SCARTARE") is False


def test_is_junk_response_handles_none_response_text():
    assert journal_store.is_junk_response("non_strutturato", None) is True


# ── log_prediction() write-side guard ──────────────────────────────────────

def test_log_prediction_skips_hello_world(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    advisor_journal.log_prediction("AAPL", None, _fake_context(), "Hello world", False)
    entries = journal_store.list_entries(entry_type="advisor_prediction")
    assert entries == []


def test_log_prediction_skips_short_unstructured_text(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    advisor_journal.log_prediction("AAPL", None, _fake_context(), "ok", False)
    entries = journal_store.list_entries(entry_type="advisor_prediction")
    assert entries == []


def test_log_prediction_still_writes_genuine_long_response(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    real_text = (
        "VERDETTO: DA SCARTARE\n\n"
        "Il segnale predittivo e' FLAT con alta dispersione tra i modelli di "
        "geometria, e non ci sono livelli puliti supportati dai dati per "
        "un'operazione di swing trading in questo momento."
    )
    advisor_journal.log_prediction("AAPL", None, _fake_context(), real_text, False)
    entries = journal_store.list_entries(entry_type="advisor_prediction")
    assert len(entries) == 1
    assert entries[0]["verdict"] == "DA SCARTARE"
    assert entries[0]["response_text"] == real_text


def test_log_prediction_writes_genuine_unstructured_long_response(monkeypatch, tmp_path):
    # Unstructured but long (a real analysis that simply forgot the VERDETTO
    # line) must still be logged — the guard is verdict+length, not verdict alone.
    _isolate_journal(monkeypatch, tmp_path)
    long_unstructured = "Questo e' un testo lungo che pero' non segue il formato richiesto. " * 2
    advisor_journal.log_prediction("AAPL", None, _fake_context(), long_unstructured, False)
    entries = journal_store.list_entries(entry_type="advisor_prediction")
    assert len(entries) == 1
    assert entries[0]["verdict"] == "non_strutturato"


# ── compute_advisor_stats() defensive exclusion ────────────────────────────

def test_compute_advisor_stats_ignores_junk_entries_mixed_into_a_set(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)

    # A genuine verified DA SCARTARE entry.
    real = journal_store.create_advisor_prediction_entry(
        ticker="AAPL", query="default", price_at_creation=100.0,
        response_text="VERDETTO: DA SCARTARE\n...", verdict="DA SCARTARE",
    )
    journal_store.set_advisor_verification(real["id"], {
        "status": "ok", "variazione_pct": -1.0, "direzione_corretta": True,
        "benchmark_6d_return": -0.015,
    })

    # A junk entry that somehow slipped past the write-side guard (e.g. a
    # pre-existing one, or written directly via create_advisor_prediction_entry
    # bypassing log_prediction) — same shape as the real "Hello world" leak.
    junk = journal_store.create_advisor_prediction_entry(
        ticker="AAPL", query="default", price_at_creation=None,
        response_text="Hello world", verdict="non_strutturato",
    )
    journal_store.set_advisor_verification(junk["id"], {
        "status": "ok", "variazione_pct": None, "direzione_corretta": None,
        "benchmark_6d_return": None,
    })

    stats = journal_store.compute_advisor_stats()

    assert stats["n_total_logged"] == 1  # junk excluded even from the raw count
    assert stats["n_total_verified"] == 1
    assert stats["da_scartare"]["n"] == 1


def test_list_pending_advisor_predictions_excludes_junk(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    from datetime import datetime, timedelta, timezone

    old = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%S")
    journal_store.create_advisor_prediction_entry(
        ticker="AAPL", query="default", price_at_creation=None,
        response_text="Hello world", verdict="non_strutturato",
        horizon_days=6, created_at=old,
    )
    pending = journal_store.list_pending_advisor_predictions()
    assert pending == []
