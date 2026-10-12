"""
qd_features.py — quantum dynamics -> MODE_STRESS (S_QD) and LZ_EXP (e_i)
(blueprint §2.4). Pure. Risk only: never directional.
================================================================================
Input: a run_quantum_dynamics payload computed with
return_crossing_vectors=True (adiabatic.near_crossings_by_pair, the GATE-1
D5 extension covering every tracked pair (k, k+1)).

  * Crossings of the last l_QD sessions: index >= T_dyn - l_QD (a crossing at
    index n is known at n + 1, so n <= T_dyn - 2).
  * S_QD = max_k P_hat_k over them; 0 without crossings; None if the model
    failed.
  * non_isolated flag when P_hat/P_LZ is outside [0.5, 2] (reported only;
    S_QD is unchanged).
  * pi_v = sum_k P_hat_k (|u_k(v)|^2 + |u_{k+1}(v)|^2)/2 / sum_k P_hat_k on
    the graph vertices (each |u|^2 renormalised to sum 1, removing the
    10-digit rounding of the payload); a fused vertex splits its mass
    equally among its member tickers; e_i = N pi_i (N = tickers in the
    payload), so mean_i e_i = 1. If sum P_hat = 0, e_i = 1.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np

from .features import (
    FAILED, UNAVAILABLE, Feature, lz_exp_label, missing, mode_stress_label,
)

RATIO_BAND = (0.5, 2.0)
S_UNIT = "probability"
E_UNIT = "ratio (1 = average participation)"


def recent_crossings(payload: Dict[str, Any], l_qd: int = 21,
                     pairs: str = "all_tracked_pairs"
                     ) -> List[Dict[str, Any]]:
    t_dyn = int(payload["meta"]["T_dyn"])
    recs = payload["adiabatic"]["near_crossings_by_pair"]
    if pairs == "ground_pair":
        recs = [r for r in recs if r["pair"] == [0, 1]]
    return [r for r in recs if r["index"] >= t_dyn - int(l_qd)]


def non_isolated(rec: Dict[str, Any], band=RATIO_BAND) -> bool:
    p_lz = rec["P_LZ"]
    if not p_lz > 0:
        return True
    ratio = rec["P_hat"] / p_lz
    return not band[0] <= ratio <= band[1]


def _unit_mass(u) -> np.ndarray:
    """|u|^2 renormalised to sum 1 (payload values carry 10 digits)."""
    m = np.abs(np.asarray(u, dtype=float)) ** 2
    tot = m.sum()
    return m / tot if tot > 0 else m


def qd_features(payload: Optional[Dict[str, Any]], tickers: List[str],
                l_qd: int = 21, pairs: str = "all_tracked_pairs",
                elevated: float = 0.2, high: float = 0.5,
                lz_high: float = 2.0) -> Dict[str, Any]:
    """MODE_STRESS (global) and LZ_EXP (per ticker) with diagnostics."""
    if not payload or payload.get("status") != "ok":
        return {"MODE_STRESS": missing("MODE_STRESS", S_UNIT, FAILED),
                "LZ_EXP": {t: missing("LZ_EXP", E_UNIT, FAILED)
                           for t in tickers},
                "diagnostics": {"status": "failed", "n_recent": None}}
    recent = recent_crossings(payload, l_qd, pairs)
    s_qd = max((float(r["P_hat"]) for r in recent), default=0.0)
    stress = Feature("MODE_STRESS", s_qd, S_UNIT, reliable=True,
                     label=mode_stress_label(s_qd, elevated, high))
    members = payload["meta"]["vertex_members"]
    present = [m for mem in members for m in mem]
    n_present = len(present)
    total = float(sum(r["P_hat"] for r in recent))
    lz: Dict[str, Feature] = {}
    status = "ok"
    if total > 0 and any("u_k" not in r for r in recent):
        status = "vectors_missing"
        for t in tickers:
            lz[t] = missing("LZ_EXP", E_UNIT, UNAVAILABLE)
    else:
        mass_v = np.zeros(len(members))
        if total > 0:
            for r in recent:
                uk = _unit_mass(r["u_k"])
                uk1 = _unit_mass(r["u_k1"])
                mass_v += float(r["P_hat"]) * 0.5 * (uk + uk1)
            mass_v /= total
        e: Dict[str, float] = {}
        for v, mem in enumerate(members):
            for m in mem:
                e[m] = (n_present * mass_v[v] / len(mem)) if total > 0 \
                    else 1.0
        for t in tickers:
            if t in e:
                lz[t] = Feature("LZ_EXP", e[t], E_UNIT, reliable=True,
                                label=lz_exp_label(e[t], lz_high))
            else:
                lz[t] = missing("LZ_EXP", E_UNIT, UNAVAILABLE)
    diag = {"status": status, "n_recent": len(recent),
            "sum_P_hat": total,
            "non_isolated": [{"index": r["index"], "pair": r["pair"],
                              "P_hat": r["P_hat"], "P_LZ": r["P_LZ"]}
                             for r in recent if non_isolated(r)],
            "fidelity": payload["adiabatic"]["ground_fidelity"][-1]}
    return {"MODE_STRESS": stress, "LZ_EXP": lz, "diagnostics": diag}
