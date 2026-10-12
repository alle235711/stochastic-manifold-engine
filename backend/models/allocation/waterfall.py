"""
waterfall.py — decision waterfall (cascata decisionale, blueprint v2 §3.3).
Pure: builds, per (cycle, book, asset), the persisted record of how the
final weight was reached; every explanation reads this record, never a
recomputation.
================================================================================
Steps, each with its delta and its cause:

    w_core -> tilt -> haircut -> g (= w_A) -> stance or deterministic
    override (= the gate input) -> kill switch -> clip -> cluster -> gross
    -> vol -> turnover -> exits or cooldown -> minimum trade ->
    participation -> rounding = w_final -> action

(the specification's list plus the kill switch and the participation cap,
which the v1 gate already applies). Book C has no signal steps (their
deltas are 0), A and A0 have no stance step, B / X / H carry the Elfo stance
(or the analyst's choice for H). Invariant F1:
    | w_core + sum(delta) - w_final | <= 1e-12   for every record.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

F1_TOL = 1e-12
PRE_STEPS = ("tilt", "haircut", "g", "stance")
GATE_STEPS = ("kill_switch", "clip", "cluster", "gross", "vol", "turnover",
              "exits", "min_trade", "participation", "rounding")
STEPS = PRE_STEPS + GATE_STEPS


class WaterfallError(AssertionError):
    """A record violates the F1 invariant."""


def record(ticker: str, w_core: float, pre: Mapping[str, float],
           gate: Mapping[str, float], causes: Mapping[str, Any],
           w_cur: float) -> Dict[str, Any]:
    """One (book, asset) record.

    pre:  values after tilt, haircut, g and stance (the gate input);
    gate: values after each GATE_STEPS step (rounding = w_final);
    causes: step -> cause (string, list or dict), None when inactive.
    """
    steps: List[Dict[str, Any]] = []
    prev = float(w_core)
    for name in STEPS:
        val = float(pre[name] if name in PRE_STEPS else gate[name])
        steps.append({"step": name, "delta": val - prev, "value": val,
                      "cause": causes.get(name)})
        prev = val
    w_final = prev
    residual = float(w_core) + sum(s["delta"] for s in steps) - w_final
    if abs(residual) > F1_TOL:
        raise WaterfallError(f"{ticker}: F1 residual {residual:.3e}")
    diff = w_final - float(w_cur)
    action = "hold" if abs(diff) < 1e-12 else ("buy" if diff > 0
                                               else "sell")
    return {"ticker": ticker, "w_core": float(w_core), "w_cur": float(w_cur),
            "steps": steps, "w_final": w_final, "action": action,
            "residual": residual}


def check(rec: Mapping[str, Any], tol: float = F1_TOL) -> float:
    """F1 residual of a stored record (raises above tol)."""
    total = float(rec["w_core"]) + sum(float(s["delta"])
                                       for s in rec["steps"])
    residual = total - float(rec["w_final"])
    if abs(residual) > tol:
        raise WaterfallError(f"{rec['ticker']}: F1 residual {residual:.3e}")
    return residual


def pre_values(book: str, w_core: float, w_hat: Optional[float],
               haircut: Optional[float], w_a: Optional[float],
               target: float) -> Dict[str, float]:
    """The signal and stance stages of a book (C: none, A/A0: no stance)."""
    if book == "C":
        return {k: float(w_core) for k in PRE_STEPS}
    after_haircut = float(haircut) * float(w_hat)
    return {"tilt": float(w_hat), "haircut": after_haircut,
            "g": float(w_a), "stance": float(target)}


def gate_values(steps: Mapping[str, Sequence[float]], i: int
                ) -> Dict[str, float]:
    return {k: float(steps[k][i]) for k in GATE_STEPS}


def gate_causes(binding: Sequence[str], theta: float,
                exit_kind: Optional[str]) -> Dict[str, Any]:
    """Map the gate's binding constraints of one asset to its steps."""
    b = set(binding)
    return {
        "kill_switch": "kill_switch" if "kill_switch" in b else None,
        "clip": sorted(b & {"w_max", "liquidity", "loss_day"}) or None,
        "cluster": "cluster_budget" if "cluster" in b else None,
        "gross": "gross_max" if "gross" in b else None,
        "vol": "sigma_star" if "vol" in b else None,
        "turnover": ({"theta": theta} if "turnover" in b else
                     ("derisk" if "derisk" in b else None)),
        "exits": exit_kind,
        "min_trade": "min_trade" if "min_trade" in b else None,
        "participation": "participation" if "participation" in b else None,
        "rounding": "rounding" if "rounding" in b else "whole_shares",
    }
