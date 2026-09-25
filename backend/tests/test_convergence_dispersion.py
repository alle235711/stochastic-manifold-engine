"""
Tests for backend/models/convergence.py dispersion_score naming.

dispersion_score (formerly convergence_score) is the population stddev of the
5 normalized geometry model outputs. HIGH dispersion = the models disagree.
These tests verify the threshold labeling, the deprecated alias contract
(convergence_score/convergence_label still present with the same/legacy
value), and that the rename did not change the underlying math.
"""

from __future__ import annotations

import asyncio

import models.convergence as convergence_mod
from models.convergence import _LEGACY_LABEL, _dispersion_label, compute_convergence


def test_dispersion_label_thresholds():
    label, desc = _dispersion_label(0.0)
    assert label == "LOW_DISPERSION"
    assert "accordo" in desc

    label, _ = _dispersion_label(0.11)
    assert label == "LOW_DISPERSION"

    label, _ = _dispersion_label(0.12)
    assert label == "MEDIUM_DISPERSION"

    label, _ = _dispersion_label(0.21)
    assert label == "MEDIUM_DISPERSION"

    label, desc = _dispersion_label(0.22)
    assert label == "HIGH_DISPERSION"
    assert "diverse" in desc

    label, _ = _dispersion_label(0.5)
    assert label == "HIGH_DISPERSION"


def test_legacy_label_mapping_is_exhaustive_and_correct():
    """The deprecated alias must keep returning the OLD 3-letter enum so any
    caller still matching `== "LOW"` / `== "HIGH"` does not break."""
    assert _LEGACY_LABEL == {
        "LOW_DISPERSION": "LOW",
        "MEDIUM_DISPERSION": "MEDIUM",
        "HIGH_DISPERSION": "HIGH",
    }


def _patch_runners(monkeypatch, raws):
    """Replace the 5 network-calling model runners with deterministic stubs
    that drive each model's normalized `raw` signal to the requested value,
    and silence the on-disk metric-range cache (no side effects on the real
    journal/metric_ranges.json during tests)."""

    def sheaf(ticker, days, horizon, as_of_date=None):
        return {"degraded": False, "metrics": {"obstruction_index": raws["sheaf"]}}

    def clique(ticker, days, horizon, as_of_date=None):
        # _extract_signal: raw = clamp01(max_beta1 / (n_peers / 2))
        return {"degraded": False, "max_beta1": raws["clique"] * 5.0, "n_peers": 10}

    def affine(ticker, days, horizon, as_of_date=None):
        return {"degraded": False, "smoothness_score": raws["affine"], "singularity_type": "smooth"}

    def hodge(ticker, days, horizon, as_of_date=None):
        return {"degraded": False, "solenoidal_pct": raws["hodge"], "interpretation": "equilibrium"}

    def quantum(ticker, days, horizon, as_of_date=None):
        # _extract_signal: raw = clamp01(n_signal / n_assets)
        return {"degraded": False, "n_signal": int(round(raws["quantum"] * 10)), "n_assets": 10}

    monkeypatch.setattr(convergence_mod, "_run_sheaf", sheaf)
    monkeypatch.setattr(convergence_mod, "_run_clique", clique)
    monkeypatch.setattr(convergence_mod, "_run_affine", affine)
    monkeypatch.setattr(convergence_mod, "_run_hodge", hodge)
    monkeypatch.setattr(convergence_mod, "_run_quantum", quantum)
    monkeypatch.setattr(convergence_mod, "record_metric_reading", lambda *a, **k: None)


def test_compute_convergence_low_dispersion_payload(monkeypatch):
    """All 5 models agree (raw=0.5 each) -> stddev=0 -> LOW_DISPERSION."""
    _patch_runners(monkeypatch, {
        "sheaf": 0.5, "clique": 0.5, "affine": 0.5, "hodge": 0.5, "quantum": 0.5,
    })
    payload = asyncio.run(compute_convergence(ticker="TEST_DISPERSION_LOW", days=30))

    assert payload["dispersion_score"] == 0.0
    assert payload["dispersion_label"] == "LOW_DISPERSION"
    assert payload["dispersion_description"]

    # Deprecated alias: same value, old 3-letter enum - must not break old callers.
    assert payload["convergence_score"] == payload["dispersion_score"]
    assert payload["convergence_label"] == "LOW"
    assert payload["convergence_label"] == _LEGACY_LABEL[payload["dispersion_label"]]


def test_compute_convergence_high_dispersion_payload(monkeypatch):
    """Models alternate between 0.0 and 1.0 -> high stddev -> HIGH_DISPERSION,
    i.e. the models DISAGREE - not a confirmation/strength signal."""
    _patch_runners(monkeypatch, {
        "sheaf": 0.0, "clique": 1.0, "affine": 0.0, "hodge": 1.0, "quantum": 0.0,
    })
    payload = asyncio.run(compute_convergence(ticker="TEST_DISPERSION_HIGH", days=30))

    assert payload["dispersion_score"] > 0.22
    assert payload["dispersion_label"] == "HIGH_DISPERSION"

    assert payload["convergence_score"] == payload["dispersion_score"]
    assert payload["convergence_label"] == "HIGH"
    assert payload["convergence_label"] == _LEGACY_LABEL[payload["dispersion_label"]]
