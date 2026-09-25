"""
Tests for backend/routes/predict.py `_synthesize()` — the /predict/unified
composite formula.

fp_term (Fokker-Planck) and hjb_term (HJB) both derive from the same
ParameterField (kappa, theta, sigma_const, lambda_j), so they are two
mathematical transforms of the same drift/vol estimate, not independent
signals. They are averaged into drift_consensus_term and weighted once
(50%), instead of being weighted separately (30% + 35% = 65% in the old
formula), to avoid amplifying a single estimation error twice.
"""

from __future__ import annotations

from routes.predict import _synthesize


def _fp(prob_up_t5: float) -> dict:
    return {"prob_up_t5": prob_up_t5}


def _hjb(action: str) -> dict:
    return {"optimal_action": action}


def _heat(risk: float) -> dict:
    return {"cross_asset_risk_score": risk}


def _holo(sing_prob: float) -> dict:
    return {"singularity_probability": sing_prob}


def test_drift_consensus_term_is_mean_of_fp_and_hjb_terms():
    fp_term = 2.0 * 0.8 - 1.0          # = 0.6
    hjb_term = -1.0                     # SHORT

    result = _synthesize(_fp(0.8), _hjb("SHORT"), _heat(0.5), _holo(0.5))

    assert result["terms"]["fp_term"] == round(fp_term, 4)
    assert result["terms"]["hjb_term"] == round(hjb_term, 4)
    assert result["terms"]["drift_consensus_term"] == round((fp_term + hjb_term) / 2.0, 4)


def test_weights_sum_to_one_and_use_new_keys():
    result = _synthesize(_fp(0.5), _hjb("FLAT"), _heat(0.5), _holo(0.5))
    weights = result["weights"]
    assert set(weights) == {"drift_consensus", "heat_kernel", "holomorphic"}
    assert abs(sum(weights.values()) - 1.0) < 1e-9
    assert weights == {"drift_consensus": 0.50, "heat_kernel": 0.20, "holomorphic": 0.30}


def test_composite_score_stays_in_unit_range_under_extreme_inputs():
    extremes = [0.0, 1.0]
    actions = ["STRONG_LONG", "STRONG_SHORT", "FLAT"]
    risks = [0.0, 1.0]
    sings = [0.0, 1.0]
    for p in extremes:
        for a in actions:
            for r in risks:
                for s in sings:
                    result = _synthesize(_fp(p), _hjb(a), _heat(r), _holo(s))
                    assert -1.0 <= result["composite_score"] <= 1.0
                    assert result["signal"] in {
                        "STRONG_LONG", "LONG", "FLAT", "SHORT", "STRONG_SHORT",
                    }


def test_payload_exposes_individual_terms_weights_and_methodology_note():
    result = _synthesize(_fp(0.6), _hjb("LONG"), _heat(0.4), _holo(0.2))
    terms = result["terms"]
    for key in ("fp_term", "hjb_term", "drift_consensus_term", "heat_term", "holo_term"):
        assert key in terms
    # legacy fields kept for backward compat with existing UI tiles
    for key in ("fp_prob_up_t5", "hjb_action", "cross_asset_risk", "singularity_probability"):
        assert key in terms
    assert "methodology_note" in result
    assert "drift_consensus_term" in result["methodology_note"]
    assert set(result["contributions"]) == {"fokker_planck", "hjb", "heat_kernel", "holomorphic"}


def test_contributions_sum_to_composite_before_clip():
    result = _synthesize(_fp(0.9), _hjb("LONG"), _heat(0.2), _holo(0.1))
    contrib_sum = sum(result["contributions"].values())
    assert abs(contrib_sum - result["composite_score"]) < 1e-3


def test_extreme_same_direction_fp_hjb_does_not_double_count():
    """
    Anti-regression: fp_term and hjb_term both maximally bullish (+1) must NOT
    push the composite beyond what a single 50%-weighted drift_consensus_term
    would produce. Under the OLD formula (fp 30% + hjb 35% weighted
    separately) this same input would have contributed 0.30*1 + 0.35*1 = 0.65
    to the composite. Under the new formula it must contribute exactly
    0.50 * drift_consensus_term = 0.50 * 1.0 = 0.50 - strictly less, and never
    more than the 50% drift_consensus weight, regardless of how extreme
    fp_term/hjb_term are individually.
    """
    # heat_term = 0 and holo_term = 0 (neutral) isolate the drift contribution.
    result = _synthesize(_fp(1.0), _hjb("STRONG_LONG"), _heat(0.5), _holo(0.5))

    fp_term = 1.0
    hjb_term = 1.0
    drift_consensus_term = (fp_term + hjb_term) / 2.0
    assert result["terms"]["drift_consensus_term"] == round(drift_consensus_term, 4)

    expected_composite = 0.50 * drift_consensus_term  # heat/holo terms are 0
    assert abs(result["composite_score"] - expected_composite) < 1e-6
    assert result["composite_score"] == 0.5

    old_formula_equivalent = 0.30 * fp_term + 0.35 * hjb_term  # = 0.65
    assert result["composite_score"] < old_formula_equivalent

    # The drift block can never exceed the 50% weight, however extreme
    # fp_term/hjb_term get (both are bounded in [-1, 1]).
    assert abs(result["composite_score"]) <= 0.50 + 1e-9


def test_extreme_opposite_direction_fp_hjb_cancels_in_consensus():
    """When fp_term and hjb_term disagree in direction, drift_consensus_term
    should reflect that disagreement (partial cancellation), not amplify
    whichever one is more extreme."""
    result = _synthesize(_fp(1.0), _hjb("STRONG_SHORT"), _heat(0.5), _holo(0.5))
    fp_term = 1.0
    hjb_term = -1.0
    assert result["terms"]["drift_consensus_term"] == round((fp_term + hjb_term) / 2.0, 4)
    assert result["terms"]["drift_consensus_term"] == 0.0
    assert result["composite_score"] == 0.0
