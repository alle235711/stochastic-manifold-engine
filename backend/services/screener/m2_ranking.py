"""
services.screener.m2_ranking
=============================
M2 — Cross-sectional ranking on the corr-distance manifold.

Reads the validated distance matrix from M0 and produces a per-ticker
ranking using three complementary scalar descriptors:

    1. eccentricity        = max_j d_ij                — outlier-ness
    2. mean_distance       = (1/(n-1)) Σ_{j≠i} d_ij    — peripheral-ness
    3. closeness           = 1 / (Σ_{j≠i} d_ij + ε)    — graph centrality
    4. spectral_centrality = eigenvector centrality of similarity
                             S_ij = exp(-d_ij² / σ²),  σ = median(off-diag d)
       (the leading-eigenvector entry on the heat kernel — standard
        spectral graph centrality, see Newman 2010, ch. 7).

The composite outlier score is the z-scored mean of (eccentricity,
mean_distance, -closeness). Higher → more topologically isolated /
unusual relative to the basket cohort.

This is INFORMATIONAL ONLY. No signal, no order routing.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

import numpy as np

from services.screener.m0_validation import run_m0_validation

logger = logging.getLogger("quant.screener.m2")

_EPS = 1e-12


def _zscore(x: np.ndarray) -> np.ndarray:
    mu = float(np.mean(x))
    sd = float(np.std(x, ddof=0))
    if sd <= _EPS:
        return np.zeros_like(x, dtype=np.float64)
    return (x - mu) / sd


def _spectral_centrality(D: np.ndarray) -> np.ndarray:
    """
    Eigenvector centrality on similarity S = exp(-D² / σ²) with
    σ = median(off-diagonal D). Returns positive, L1-normalized weights.
    """
    n = D.shape[0]
    if n == 0:
        return np.zeros(0, dtype=np.float64)
    off = D[~np.eye(n, dtype=bool)]
    sigma = float(np.median(off)) if off.size else 1.0
    if sigma <= _EPS:
        sigma = 1.0
    S = np.exp(-(D ** 2) / (sigma ** 2))
    np.fill_diagonal(S, 0.0)  # remove self-loops for centrality
    # Symmetric eigendecomposition; leading eigenvector is non-negative
    # (Perron–Frobenius for positive symmetric S).
    w, V = np.linalg.eigh(S)
    leading = V[:, -1]
    # Perron eigenvector should be positive; flip sign if numerical noise
    # gave us the negated version.
    if float(leading.sum()) < 0:
        leading = -leading
    leading = np.clip(leading, 0.0, None)
    total = float(leading.sum())
    if total <= _EPS:
        return np.ones(n, dtype=np.float64) / n
    return leading / total


def run_m2_ranking(
    basket: List[str] | None = None,
    lookback_days: int = 252,
    *,
    allow_fallback: bool = True,
    m0: Dict[str, Any] | None = None,
    as_of_date: str | None = None,
) -> Dict[str, Any]:
    """
    Compute cross-sectional ranking scores from the corr-distance manifold.

    as_of_date (optional, "YYYY-MM-DD"): restrict the underlying fetch to
    data up to and including that date (no look-ahead) — for historical
    backtesting. None (default) preserves the exact current "as of now"
    behavior. Ignored if an already-computed `m0` is passed in.
    """
    if m0 is None:
        m0 = run_m0_validation(
            basket=basket,
            lookback_days=lookback_days,
            allow_fallback=allow_fallback,
            run_stability=True,
            as_of_date=as_of_date,
        )

    if m0.get("status") != "ok":
        return {
            "module": "screener_m2",
            "status": "blocked_by_m0",
            "data_source": m0.get("data_source"),
            "m0_status": m0.get("status"),
            "m0_reason": m0.get("reason"),
        }

    handoff = m0["handoff"]
    D = np.asarray(handoff["distance_matrix"], dtype=np.float64)
    labels: List[str] = list(handoff["labels"])
    n = len(labels)

    if n < 2:
        return {
            "module": "screener_m2",
            "status": "fail",
            "reason": "insufficient_points",
            "n_points": n,
        }

    # Mask the diagonal so per-point aggregates exclude self-distance.
    mask = ~np.eye(n, dtype=bool)
    D_off = np.where(mask, D, np.nan)

    eccentricity = np.nanmax(D_off, axis=1)             # (n,)
    mean_distance = np.nanmean(D_off, axis=1)           # (n,)
    sum_distance = np.nansum(D_off, axis=1)             # (n,)
    closeness = 1.0 / (sum_distance + _EPS)             # (n,)
    spectral = _spectral_centrality(D)                  # (n,)

    # Composite outlier score: high eccentricity + high mean distance +
    # low closeness ⇒ peripheral / outlier in the basket manifold.
    composite = (_zscore(eccentricity) + _zscore(mean_distance) - _zscore(closeness)) / 3.0

    rows: List[Dict[str, Any]] = []
    for i, sym in enumerate(labels):
        rows.append({
            "ticker": sym,
            "eccentricity": float(eccentricity[i]),
            "mean_distance": float(mean_distance[i]),
            "closeness": float(closeness[i]),
            "spectral_centrality": float(spectral[i]),
            "outlier_score": float(composite[i]),
        })

    # Two ranked views: most-outlier first, and most-central first.
    by_outlier = sorted(rows, key=lambda r: r["outlier_score"], reverse=True)
    by_centrality = sorted(rows, key=lambda r: r["spectral_centrality"], reverse=True)

    return {
        "module": "screener_m2",
        "status": "ok",
        "labels": labels,
        "n_points": n,
        "rows": rows,
        "ranked_by_outlier": [r["ticker"] for r in by_outlier],
        "ranked_by_centrality": [r["ticker"] for r in by_centrality],
        "summary": {
            "most_outlier": by_outlier[0]["ticker"],
            "most_central": by_centrality[0]["ticker"],
            "outlier_score_range": [
                float(min(r["outlier_score"] for r in rows)),
                float(max(r["outlier_score"] for r in rows)),
            ],
        },
        "lookback_days": int(lookback_days),
        "data_source": m0.get("data_source"),
    }
