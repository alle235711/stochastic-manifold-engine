"""
Tests for services/advisor_journal.py (parsing + auto-logging) and its wiring
into QuantAgentService.advisor_stream() (services/quant_agent.py).

Offline: monkeypatches journal_store.ENTRIES_PATH to a tmp file so these
tests never touch the real journal/entries.json.
"""

from __future__ import annotations

import asyncio

import journal.journal_store as journal_store
import services.advisor_journal as advisor_journal


def _isolate_journal(monkeypatch, tmp_path):
    monkeypatch.setattr(journal_store, "ENTRIES_PATH", tmp_path / "entries.json")


def _fake_context(current_price=14.22):
    return {
        "predictive": {
            "current_price": current_price,
            "composite_score": -0.2375,
            "signal": "SHORT",
            "dispersion_score": 0.233,
            "dispersion_label": "MODERATE",
        },
        "sandbox_backtest": {
            "status": "ok",
            "strategies": {
                "buy_and_hold": {"metrics": {"total_return": 6.46}},
                "static_hjb": {
                    "metrics": {"total_return": 0.293},
                    "concentration": {"return_concentration_flag": "HIGH"},
                },
                "regime_aware_hjb": {
                    "metrics": {"total_return": 0.207},
                    "concentration": {"return_concentration_flag": "HIGH"},
                },
            },
        },
    }


INTERESSANTE_TEXT = (
    "VERDETTO: INTERESSANTE\n\n"
    "Suggerisco un ordine limite di entry a 14.00 EUR, con take-profit a "
    "16.50 EUR e invalidazione sotto 13.20 EUR. Il composite_score..."
)

SCARTARE_TEXT = (
    "VERDETTO: DA SCARTARE\n\n"
    "Il segnale predittivo è SHORT ma la concentrazione del backtest è "
    "HIGH, quindi si sconsiglia un'operatività attiva su questo ticker."
)

# Deliberately well over journal_store.JUNK_RESPONSE_MIN_LENGTH (50 chars) so
# this exercises "genuine analysis that forgot the VERDETTO line", not the
# separate non-genuine-probe guard covered in test_journal_junk_guard.py.
UNSTRUCTURED_TEXT = (
    "Questa risposta non segue il formato richiesto: e' un'analisi vera e "
    "abbastanza lunga, ma priva della riga VERDETTO iniziale richiesta."
)


def test_log_prediction_interessante_extracts_all_fields(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    ctx = _fake_context()

    advisor_journal.log_prediction("MARA", None, ctx, INTERESSANTE_TEXT, False)

    entries = journal_store.list_entries(entry_type="advisor_prediction")
    assert len(entries) == 1
    e = entries[0]
    assert e["ticker"] == "MARA"
    assert e["type"] == "advisor_prediction"
    assert e["trigger"] == "advisor_auto"
    assert e["query"] == "default"
    assert e["price_at_creation"] == 14.22
    assert e["response_text"] == INTERESSANTE_TEXT
    assert e["verdict"] == "INTERESSANTE"
    assert e["entry_price"] == 14.00
    assert e["take_profit"] == 16.50
    assert e["invalidation_level"] == 13.20
    assert e["horizon_days"] == 6
    assert e["composite_score"] == -0.2375
    assert e["signal"] == "SHORT"
    assert e["dispersion_score"] == 0.233
    assert e["dispersion_label"] == "MODERATE"
    assert e["sandbox_backtest_status"] == "ok"
    assert e["sandbox_backtest_best_strategy"] == "buy_and_hold"
    assert e["sandbox_backtest_concentration_flag"] is None  # buy_and_hold has no concentration field
    assert e["include_rd_models"] is False
    assert e["esito"] is None


def test_log_prediction_da_scartare_has_no_levels(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    ctx = _fake_context()

    advisor_journal.log_prediction("HUT", "query specifica", ctx, SCARTARE_TEXT, True)

    entries = journal_store.list_entries(entry_type="advisor_prediction")
    assert len(entries) == 1
    e = entries[0]
    assert e["ticker"] == "HUT"
    assert e["verdict"] == "DA SCARTARE"
    assert e["query"] == "query specifica"
    assert e["entry_price"] is None
    assert e["take_profit"] is None
    assert e["invalidation_level"] is None
    assert e["include_rd_models"] is True


def test_log_prediction_unstructured_does_not_block_save(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    ctx = _fake_context()

    advisor_journal.log_prediction("AAPL", None, ctx, UNSTRUCTURED_TEXT, False)

    entries = journal_store.list_entries(entry_type="advisor_prediction")
    assert len(entries) == 1
    assert entries[0]["verdict"] == "non_strutturato"


def test_log_prediction_never_raises_on_malformed_context(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    # Should not raise even with a missing/malformed context.
    advisor_journal.log_prediction("XYZ", None, {}, INTERESSANTE_TEXT, False)
    entries = journal_store.list_entries(entry_type="advisor_prediction")
    assert len(entries) == 1
    assert entries[0]["price_at_creation"] is None


def test_advisor_stream_schedules_background_log(monkeypatch, tmp_path):
    """Integration: advisor_stream() must fire the background logging task
    after 'done' without the caller having to wait for it explicitly."""
    _isolate_journal(monkeypatch, tmp_path)

    from services.quant_agent import QuantAgentService

    service = QuantAgentService.__new__(QuantAgentService)
    service._configured = True
    service._model_name = "test-model"

    async def fake_get_systemic_context(*a, **k):
        return {
            "ticker": "MARA", "timestamp_utc": "2026-01-01T00:00:00+00:00",
            "modules_ok": 1, "modules_total": 1,
            **_fake_context(),
        }
    monkeypatch.setattr("services.quant_agent.get_systemic_context", fake_get_systemic_context)
    monkeypatch.setattr(service, "_default_advisor_query", lambda capital_eur: "default query")
    monkeypatch.setattr(service, "_build_systemic_prompt", lambda context, q: "prompt")

    class FakeChunk:
        def __init__(self, text):
            self.text = text

    class FakeResponse:
        def __aiter__(self):
            async def gen():
                yield FakeChunk(INTERESSANTE_TEXT)
            return gen()

    class FakeModel:
        async def generate_content_async(self, prompt, stream=True):
            return FakeResponse()

    monkeypatch.setattr(service, "_advisor_model", lambda: FakeModel())

    async def run():
        events = []
        async for ev in service.advisor_stream("MARA", capital_eur=1000.0):
            events.append(ev)
        # Flush the fire-and-forget background task scheduled inside the
        # generator (it runs on the same loop, just not awaited by the caller).
        pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        if pending:
            await asyncio.gather(*pending)
        return events

    events = asyncio.run(run())
    assert events[-1]["type"] == "done"

    entries = journal_store.list_entries(entry_type="advisor_prediction")
    assert len(entries) == 1
    assert entries[0]["ticker"] == "MARA"
    assert entries[0]["verdict"] == "INTERESSANTE"
