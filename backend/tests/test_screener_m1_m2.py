"""
Tests for the Topological Quant Screener — M1 (persistence features)
and M2 (cross-sectional ranking).
"""

from __future__ import annotations

import numpy as np
import pytest

from services.screener import (
    run_m0_validation,
    run_m1_persistence,
    run_m2_ranking,
)
from services.screener.m1_persistence import _persistence_entropy
from services.screener.m2_ranking import _spectral_centrality


# ---------------------------------------------------------------------------
# Unit checks on internal helpers
# ---------------------------------------------------------------------------

def test_persistence_entropy_uniform_vs_concentrated():
    # Uniform lifespans → maximum entropy = log(n).
    uniform = np.array([1.0, 1.0, 1.0, 1.0])
    h_uniform = _persistence_entropy(uniform)
    assert h_uniform == pytest.approx(np.log(4), abs=1e-6)

    # One dominant lifespan → entropy ~ 0.
    concentrated = np.array([100.0, 1e-3, 1e-3, 1e-3])
    h_conc = _persistence_entropy(concentrated)
    assert h_conc < 0.2

    # Empty / single feature → 0.
    assert _persistence_entropy(np.array([])) == 0.0
    assert _persistence_entropy(np.array([5.0])) == 0.0


def test_spectral_centrality_is_probability_distribution():
    # Symmetric distance matrix, 4 points roughly on a square.
    D = np.array([
        [0.0, 1.0, np.sqrt(2), 1.0],
        [1.0, 0.0, 1.0, np.sqrt(2)],
        [np.sqrt(2), 1.0, 0.0, 1.0],
        [1.0, np.sqrt(2), 1.0, 0.0],
    ])
    c = _spectral_centrality(D)
    assert c.shape == (4,)
    assert (c >= 0).all()
    assert c.sum() == pytest.approx(1.0, abs=1e-9)


# ---------------------------------------------------------------------------
# M1
# ---------------------------------------------------------------------------

def test_m1_runs_on_default_basket():
    out = run_m1_persistence(lookback_days=200, top_k=3)
    assert out["module"] == "screener_m1"
    assert out["status"] == "ok"
    assert "H0" in out["diagrams_summary"]
    assert "H1" in out["diagrams_summary"]
    h0 = out["diagrams_summary"]["H0"]
    assert h0["n_features"] == out["n_points"]
    # Total H0 finite features = n_points - 1 (the ∞ bar is excluded).
    assert h0["n_finite_features"] == out["n_points"] - 1
    assert h0["persistence_entropy"] >= 0.0
    assert out["aggregates"]["total_amplitude"] >= 0.0


def test_m1_blocked_when_m0_fails():
    # Pass m0 dict already failing → M1 must refuse to run.
    fake_m0 = {"status": "fail", "reason": "tier_a_data_quality"}
    out = run_m1_persistence(m0=fake_m0)
    assert out["status"] == "blocked_by_m0"
    assert out["m0_reason"] == "tier_a_data_quality"


def test_m1_reuses_m0_when_provided():
    m0 = run_m0_validation(lookback_days=200, run_stability=False)
    assert m0["status"] == "ok"
    out = run_m1_persistence(m0=m0)
    assert out["status"] == "ok"
    assert out["labels"] == m0["handoff"]["labels"]


# ---------------------------------------------------------------------------
# M2
# ---------------------------------------------------------------------------

def test_m2_runs_on_default_basket():
    out = run_m2_ranking(lookback_days=200)
    assert out["module"] == "screener_m2"
    assert out["status"] == "ok"
    n = out["n_points"]
    assert len(out["rows"]) == n
    assert len(out["ranked_by_outlier"]) == n
    assert len(out["ranked_by_centrality"]) == n
    for row in out["rows"]:
        assert {"ticker", "eccentricity", "mean_distance",
                "closeness", "spectral_centrality", "outlier_score"} <= set(row)
        assert row["eccentricity"] >= 0.0
        assert row["mean_distance"] >= 0.0
        assert row["closeness"] >= 0.0
        assert 0.0 <= row["spectral_centrality"] <= 1.0
    # Spectral centralities sum to 1.
    total = sum(r["spectral_centrality"] for r in out["rows"])
    assert total == pytest.approx(1.0, abs=1e-6)


def test_m2_blocked_when_m0_fails():
    fake_m0 = {"status": "fail", "reason": "tier_a_data_quality"}
    out = run_m2_ranking(m0=fake_m0)
    assert out["status"] == "blocked_by_m0"


def test_m2_ranked_lists_are_permutations_of_labels():
    out = run_m2_ranking(lookback_days=200)
    labels = set(out["labels"])
    assert set(out["ranked_by_outlier"]) == labels
    assert set(out["ranked_by_centrality"]) == labels
