"""
Contract test for the HJB block of services.oraculum._compact_predictive.

The compact block must mirror the ACTUAL keys returned by models.hjb_solver.
solve_hjb (value_at_current_price / risk_aversion_used / confidence /
hamiltonian), not the value_at_spot / gamma aliases that never existed — those
made the LLM see None for the HJB value and risk aversion on every advisor call.

The test runs the real solver on a real (non-degraded) ParameterField, nests
the result exactly the way routes.predict._compute_unified does
(payload["result"]["modules"]["hjb"]), and asserts every key of the compact
block is non-None and equals its source. It FAILS against the pre-fix mapping
(value_at_spot / gamma) and passes after it.
"""

from __future__ import annotations

from models.hjb_solver import solve_hjb
from models.parameter_field import build_parameter_field
from services.oraculum import _compact_predictive


def _real_hjb_result():
    # Non-degraded geometry so the behavioral channel and jump law are live —
    # same inputs shape as tests/test_predict_sentiment_api.py's GEO.
    field = build_parameter_field(
        200.0,
        obstruction_index=0.6,
        convergence_score=0.25,
        max_beta1=3.0,
        affine_discriminant=0.4,
        lambda_max=2.5,
        n_signal=4,
        sentiment_index=0.0,
    )
    assert field.degraded is False
    # Mirror _compute_unified: solve_hjb(field, gamma=..., horizon=...). The
    # compact block keys are independent of `downsample` (grid-only), so the
    # default full-resolution solve is faithful.
    return solve_hjb(field, gamma=2.0, horizon="medium"), field


def _payload_like_compute_unified(hjb_result, field):
    """Same envelope shape as routes.predict._compute_unified()."""
    return {
        "status": "ok",
        "module": "unified_predict",
        "ticker": "TEST",
        "result": {
            "parameter_field": field.to_dict(),
            "modules": {
                "fokker_planck": {},
                "hjb": hjb_result,
                "heat_kernel": {},
                "holomorphic": {},
            },
        },
    }


def test_compact_hjb_mirrors_solver_keys_and_is_never_none():
    hjb_result, field = _real_hjb_result()
    block = _compact_predictive(_payload_like_compute_unified(hjb_result, field))["hjb"]

    # The renamed aliases must be gone (they are what produced the None bug).
    assert "value_at_spot" not in block
    assert "gamma" not in block

    scalar_keys = ("optimal_action", "value_at_current_price", "risk_aversion_used", "confidence")
    for key in scalar_keys:
        assert block[key] is not None, f"{key} leaked through as None"
        assert block[key] == hjb_result[key], f"{key} does not match the solver"

    # Compact Hamiltonian: certainty_equivalent + jump_higher_order per side,
    # coinciding with the source decomposition and never None.
    for side in ("long", "short"):
        src = hjb_result["hamiltonian"][side]
        got = block["hamiltonian"][side]
        for key in ("certainty_equivalent", "jump_higher_order"):
            assert got[key] is not None, f"hamiltonian.{side}.{key} leaked through as None"
            assert got[key] == src[key], f"hamiltonian.{side}.{key} does not match the solver"
