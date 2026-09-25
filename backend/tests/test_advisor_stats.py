"""
Tests for journal_store.compute_advisor_stats() — the aggregate empirical
validation view. The INTERESSANTE vs DA SCARTARE comparison is the key
number this whole journal exists to produce.
"""

from __future__ import annotations

import journal.journal_store as journal_store


def _isolate_journal(monkeypatch, tmp_path):
    monkeypatch.setattr(journal_store, "ENTRIES_PATH", tmp_path / "entries.json")


def _seed_verified(
    *, verdict, direzione_corretta, variazione_pct,
    livelli_classificazione=None, dispersion_label=None,
    concentration_flag=None, ticker="TST",
):
    entry = journal_store.create_advisor_prediction_entry(
        ticker=ticker, query="default", price_at_creation=100.0,
        response_text="...", verdict=verdict,
        entry_price=99.0 if verdict == "INTERESSANTE" else None,
        take_profit=110.0 if verdict == "INTERESSANTE" else None,
        invalidation_level=95.0 if verdict == "INTERESSANTE" else None,
        dispersion_label=dispersion_label,
        sandbox_backtest_concentration_flag=concentration_flag,
    )
    esito = {
        "status": "ok", "verified_at": "2026-01-01T00:00:00",
        "prezzo_a_scadenza": 100 * (1 + variazione_pct / 100),
        "variazione_pct": variazione_pct,
        "direzione_corretta": direzione_corretta,
    }
    if livelli_classificazione:
        esito["livelli_classificazione"] = livelli_classificazione
    journal_store.set_advisor_verification(entry["id"], esito)
    return entry


def test_compute_advisor_stats_empty(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    stats = journal_store.compute_advisor_stats()
    assert stats["n_total_verified"] == 0
    assert stats["interessante"]["n"] == 0
    assert stats["interessante"]["sample_size_warning"] is True
    assert stats["comparison"] is None


def test_compute_advisor_stats_basic_groups_and_comparison(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)

    # INTERESSANTE: 2 wins, 1 invalidated -> win_rate=66.67%, dir_corretta=66.67%
    _seed_verified(verdict="INTERESSANTE", direzione_corretta=True,
                    variazione_pct=8.0, livelli_classificazione="target_raggiunto",
                    dispersion_label="LOW", concentration_flag="LOW")
    _seed_verified(verdict="INTERESSANTE", direzione_corretta=True,
                    variazione_pct=5.0, livelli_classificazione="target_raggiunto",
                    dispersion_label="LOW", concentration_flag="LOW")
    _seed_verified(verdict="INTERESSANTE", direzione_corretta=False,
                    variazione_pct=-4.0, livelli_classificazione="invalidato",
                    dispersion_label="HIGH", concentration_flag="HIGH")

    # DA SCARTARE: 1 correct, 2 wrong -> pct_direzione_corretta=33.33%
    _seed_verified(verdict="DA SCARTARE", direzione_corretta=True, variazione_pct=2.0)
    _seed_verified(verdict="DA SCARTARE", direzione_corretta=False, variazione_pct=-1.0)
    _seed_verified(verdict="DA SCARTARE", direzione_corretta=False, variazione_pct=-3.0)

    stats = journal_store.compute_advisor_stats()

    assert stats["n_total_verified"] == 6
    interessante = stats["interessante"]
    assert interessante["n"] == 3
    assert interessante["win_rate"] == round(100 * 2 / 3, 2)
    assert interessante["pct_direzione_corretta"] == round(100 * 2 / 3, 2)
    assert interessante["sample_size_warning"] is True  # n=3 < 30

    scartare = stats["da_scartare"]
    assert scartare["n"] == 3
    assert "win_rate" not in scartare  # not computed for DA SCARTARE per spec
    assert scartare["pct_direzione_corretta"] == round(100 * 1 / 3, 2)

    comparison = stats["comparison"]
    assert comparison is not None
    assert comparison["discrimina"] is True  # interessante (66.67%) > scartare (33.33%)
    assert comparison["direzione_corretta_delta_pp"] > 0

    breakdown_disp = stats["breakdown_by_dispersion_label"]
    assert breakdown_disp["LOW"]["n"] == 2
    assert breakdown_disp["LOW"]["win_rate"] == 100.0
    assert breakdown_disp["HIGH"]["n"] == 1
    assert breakdown_disp["HIGH"]["win_rate"] == 0.0

    breakdown_conc = stats["breakdown_by_concentration_flag"]
    assert breakdown_conc["LOW"]["n"] == 2
    assert breakdown_conc["HIGH"]["n"] == 1


def test_compute_advisor_stats_sample_size_warning_clears_above_30(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    for _ in range(30):
        _seed_verified(verdict="INTERESSANTE", direzione_corretta=True,
                        variazione_pct=1.0, livelli_classificazione="target_raggiunto")
    stats = journal_store.compute_advisor_stats()
    assert stats["interessante"]["n"] == 30
    assert stats["interessante"]["sample_size_warning"] is False


def test_compute_advisor_stats_ignores_unverified_entries(monkeypatch, tmp_path):
    _isolate_journal(monkeypatch, tmp_path)
    journal_store.create_advisor_prediction_entry(
        ticker="TST", query="default", price_at_creation=100.0,
        response_text="...", verdict="INTERESSANTE",
    )  # esito still null
    stats = journal_store.compute_advisor_stats()
    assert stats["n_total_verified"] == 0
    assert stats["n_total_logged"] == 1
