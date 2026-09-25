"""
services.screener.m1_persistence
=================================
M1 — Persistence Features for the Topological Quant Screener.

Strictly informational; consumes the validated handoff from M0 and
extracts scalar / vector descriptors of the persistence diagrams.

Features computed (per dimension H_k, k ∈ {0, 1}):
    • lifespans            — death − birth for each finite feature
    • persistence_entropy  — H_k = -Σ (l_i / L) log(l_i / L)
                              (Chazal, Fasy, Lecci, Rinaldo, Wasserman 2014;
                               Atienza, Gonzalez-Diaz, Soriano-Trigueros 2020)
    • lifespan_stats       — mean, std, max, sum, count
    • top_k_features       — k longest-lived bars (sorted descending)
    • amplitude            — sum of lifespans = total persistence

Output is JSON-serializable and side-effect-free.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

import numpy as np
from ripser import ripser

from services.screener.m0_validation import run_m0_validation

logger = logging.getLogger("quant.screener.m1")

DEFAULT_TOP_K = 5
# A small positive number to avoid log(0) when a feature has zero lifespan.
_EPS = 1e-12


def _persistence_entropy(lifespans: np.ndarray) -> float:
    """
    Atienza-style normalized persistence entropy.

        H = -Σ_i (l_i / L) · log(l_i / L),   L = Σ_i l_i

    Convention: empty diagram → 0.0 entropy; single feature → 0.0
    (no topological ambiguity).
    """
    lifespans = np.asarray(lifespans, dtype=np.float64)
    lifespans = lifespans[np.isfinite(lifespans) & (lifespans > 0)]
    if lifespans.size <= 1:
        return 0.0
    total = float(lifespans.sum())
    if total <= 0:
        return 0.0
    p = lifespans / total
    return float(-np.sum(p * np.log(p + _EPS)))


def _lifespan_stats(lifespans: np.ndarray) -> Dict[str, float]:
    lifespans = np.asarray(lifespans, dtype=np.float64)
    finite = lifespans[np.isfinite(lifespans)]
    if finite.size == 0:
        return {"count": 0, "mean": 0.0, "std": 0.0, "max": 0.0, "sum": 0.0}
    return {
        "count": int(finite.size),
        "mean": float(finite.mean()),
        "std": float(finite.std(ddof=0)),
        "max": float(finite.max()),
        "sum": float(finite.sum()),
    }


def _top_k_features(dgm: np.ndarray, k: int) -> List[Dict[str, float | None]]:
    """k longest-lived bars in a persistence diagram, sorted desc by lifespan."""
    if dgm.size == 0:
        return []
    rows = []
    for b, d in dgm:
        finite = np.isfinite(d)
        life = (d - b) if finite else float("inf")
        rows.append((float(b), float(d) if finite else float("inf"), float(life)))
    # Sort by lifespan descending; +inf bars come first (the connected component
    # surviving to ∞ is the most "persistent").
    rows.sort(key=lambda r: r[2], reverse=True)
    out: List[Dict[str, float | None]] = []
    for b, d, life in rows[:k]:
        out.append({
            "birth": b,
            "death": None if not np.isfinite(d) else d,
            "lifespan": None if not np.isfinite(life) else life,
        })
    return out


def _features_for_diagram(dgm: np.ndarray, *, top_k: int) -> Dict[str, Any]:
    """Compute the full feature vector for a single H_k diagram."""
    if dgm.size == 0:
        finite_life = np.array([], dtype=np.float64)
    else:
        births = dgm[:, 0].astype(np.float64)
        deaths = dgm[:, 1].astype(np.float64)
        mask = np.isfinite(deaths)
        finite_life = (deaths[mask] - births[mask])

    return {
        "n_features": int(dgm.shape[0]) if dgm.size else 0,
        "n_finite_features": int(finite_life.size),
        "persistence_entropy": _persistence_entropy(finite_life),
        "amplitude": float(finite_life.sum()) if finite_life.size else 0.0,
        "lifespan_stats": _lifespan_stats(finite_life),
        "top_k": _top_k_features(dgm, top_k),
    }


def run_m1_persistence(
    basket: List[str] | None = None,
    lookback_days: int = 252,
    *,
    top_k: int = DEFAULT_TOP_K,
    max_dim: int = 1,
    allow_fallback: bool = True,
    m0: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """
    Run M1 on the validated basket.

    If `m0` is provided (already-computed M0 dict), its distance_matrix is
    consumed directly. Otherwise this function runs `run_m0_validation`
    first and aborts with status='blocked_by_m0' if M0 did not pass.
    """
    if m0 is None:
        m0 = run_m0_validation(
            basket=basket,
            lookback_days=lookback_days,
            allow_fallback=allow_fallback,
            run_stability=True,
        )

    if m0.get("status") != "ok":
        return {
            "module": "screener_m1",
            "status": "blocked_by_m0",
            "data_source": m0.get("data_source"),
            "m0_status": m0.get("status"),
            "m0_reason": m0.get("reason"),
        }

    handoff = m0["handoff"]
    D = np.asarray(handoff["distance_matrix"], dtype=np.float64)
    labels: List[str] = list(handoff["labels"])

    # Recompute persistence on the (validated) distance matrix.
    result = ripser(D, distance_matrix=True, maxdim=max_dim)
    dgms = result["dgms"]

    per_dim: Dict[str, Any] = {}
    for k, dgm in enumerate(dgms):
        per_dim[f"H{k}"] = _features_for_diagram(np.asarray(dgm), top_k=top_k)

    # Aggregate cross-dimensional descriptors useful for the LLM agent (M3).
    total_amplitude = float(sum(v["amplitude"] for v in per_dim.values()))
    total_entropy = float(sum(v["persistence_entropy"] for v in per_dim.values()))

    return {
        "module": "screener_m1",
        "status": "ok",
        "labels": labels,
        "n_points": len(labels),
        "max_dim": int(max_dim),
        "diagrams_summary": per_dim,
        "aggregates": {
            "total_amplitude": total_amplitude,
            "total_entropy": total_entropy,
            "h0_entropy": float(per_dim.get("H0", {}).get("persistence_entropy", 0.0)),
            "h1_entropy": float(per_dim.get("H1", {}).get("persistence_entropy", 0.0)),
        },
        "lookback_days": int(lookback_days),
        "data_source": m0.get("data_source"),
    }
