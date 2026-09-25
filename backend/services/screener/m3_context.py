"""
services.screener.m3_context
=============================
M3 — LLM context injection for the Senior Quant Researcher Gemini agent.

Builds a compact, deterministic, JSON-serializable "topological screener
state" block that can be appended to the agent's LIVE MATHEMATICAL STATE
prompt. The block is INFORMATIONAL — the agent must treat it as a side
channel of cross-sectional manifold structure, not as a trading signal.

Strict contract:
    • Runs M0 → M1 → M2 internally, reusing the validated distance matrix.
    • If M0 fails, returns a degraded block with available diagnostics so
      the agent can reason conservatively.
    • Truncates verbose payloads (no full distance matrix, no full diagrams).
    • Exposes both a structured dict and a markdown/plain-text rendering
      suitable for direct prompt injection.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from services.screener.m0_validation import run_m0_validation
from services.screener.m1_persistence import run_m1_persistence
from services.screener.m2_ranking import run_m2_ranking
from services.screener.m0_tier_c import run_tier_c_validation

logger = logging.getLogger("quant.screener.m3")


# Module-level constant describing the screener for the LLM agent.
# Appended verbatim to the agent's system instruction by callers.
SCREENER_SYSTEM_BRIEFING = """\

=== MODULE 3 — TOPOLOGICAL QUANT SCREENER (EXPLORATORY) ===
A topological cross-sectional screener is attached as an INFORMATIONAL side
channel. It computes, on a hardcoded basket of liquid US equities/ETFs:

  • the correlation-distance manifold  d_ij = sqrt(2*(1 - rho_ij)) on
    daily log-returns,
  • persistent homology (H0, H1) via Ripser on the precomputed distance
    matrix, with Betti-number sanity checks and Cohen-Steiner stability,
  • cross-sectional ranking per ticker: eccentricity, mean distance,
    closeness, spectral centrality, and a composite outlier z-score.

M0 validation confirms: (1) data quality of the input basket, (2) topological
math sanity (Betti numbers, Cohen-Steiner stability bound). M0 does NOT confirm
that persistence entropy is statistically informative beyond realized volatility —
no correlation test, causality test, or event study has been run on this signal.
Treat entropy and Betti numbers as descriptive topological features of current
price geometry, not as validated predictive signals. Never describe entropy
changes as 'predicting' or 'signaling' a regime change — describe them as 'the
topological structure has changed in a way that has not yet been validated against
subsequent volatility or drawdown events'.

You MUST treat the SCREENER STATE block as informational only:
  - Do not derive position sizes, entry/exit, or order intents from it.
  - Use it strictly to qualify the cross-sectional regime (clustered vs
    dispersed), identify topological outliers in the cohort, and explain
    when the primary ticker's behaviour is consistent with — or atypical
    of — the surrounding manifold.
  - When `screener.status` is degraded or blocked, state the limitation
    explicitly and reason without the screener.
  - When `data_source` is `synthetic_fallback` or `data_warning` is present,
    state clearly that metrics are illustrative (not live market prices).
  - When `tier_c_validation` is present, it reports an on-demand 1-year
    econometric check (Pearson/Spearman vs realized vol, Granger lags 1/3/5,
    drawdown event study). Quote the raw numbers (correlation, p-value, N
    events) and the `relationship_strength` label (`none_detected`, `weak`,
    `moderate` — never `strong` or `validated`). The sample is short (~252
    trading days); state that results are indicative, not long-term proof.
=== END MODULE 3 BRIEFING ===
"""

_SYNTHETIC_DATA_WARNING = (
    "Synthetic GBM data used (Yahoo Finance unavailable) — all metrics below are "
    "illustrative, not derived from real market prices."
)


def _compact_diagrams(m1: Dict[str, Any]) -> Dict[str, Any]:
    """Strip top_k bars down to (birth, death) tuples for prompt economy."""
    summary = m1.get("diagrams_summary", {})
    compact = {}
    for k, v in summary.items():
        compact[k] = {
            "n_features": v.get("n_features"),
            "n_finite_features": v.get("n_finite_features"),
            "persistence_entropy": v.get("persistence_entropy"),
            "amplitude": v.get("amplitude"),
            "lifespan_stats": v.get("lifespan_stats"),
            "top_3": v.get("top_k", [])[:3],
        }
    return compact


def _compact_ranking(m2: Dict[str, Any], *, top: int = 5) -> Dict[str, Any]:
    rows = m2.get("rows", [])
    by_outlier = sorted(rows, key=lambda r: r["outlier_score"], reverse=True)[:top]
    by_central = sorted(rows, key=lambda r: r["spectral_centrality"], reverse=True)[:top]
    return {
        "n_points": m2.get("n_points"),
        "summary": m2.get("summary"),
        "top_outliers": [
            {
                "ticker": r["ticker"],
                "outlier_score": round(r["outlier_score"], 4),
                "eccentricity": round(r["eccentricity"], 4),
                "mean_distance": round(r["mean_distance"], 4),
            }
            for r in by_outlier
        ],
        "top_central": [
            {
                "ticker": r["ticker"],
                "spectral_centrality": round(r["spectral_centrality"], 4),
                "closeness": round(r["closeness"], 4),
            }
            for r in by_central
        ],
    }


def build_screener_context(
    basket: Optional[List[str]] = None,
    lookback_days: int = 252,
    *,
    primary_ticker: Optional[str] = None,
    allow_fallback: bool = True,
    tier_c: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Produce the deterministic M3 context dict.

    `primary_ticker` (optional) — if provided AND present in the basket,
    its ranking row is surfaced at the top of the response so the agent
    can ground claims about that specific symbol.
    """
    now = datetime.now(timezone.utc).isoformat()

    m0 = run_m0_validation(
        basket=basket,
        lookback_days=lookback_days,
        allow_fallback=allow_fallback,
        run_stability=True,
    )

    if m0.get("status") != "ok":
        degraded: Dict[str, Any] = {
            "module": "screener_m3",
            "status": "degraded",
            "timestamp_utc": now,
            "data_source": m0.get("data_source"),
            "primary_ticker": (primary_ticker or "").upper() or None,
            "m0": {
                "status": m0.get("status"),
                "reason": m0.get("reason"),
                "tier_a_passed": m0.get("tier_a_data_quality", {}).get("passed"),
                "tier_b_passed": m0.get("tier_b_math_sanity", {}).get("passed"),
                "labels": m0.get("labels"),
                "dropped": m0.get("dropped"),
                "rows": m0.get("rows"),
                "data_source": m0.get("data_source"),
            },
        }
        if m0.get("data_source") == "synthetic_fallback":
            degraded["data_warning"] = _SYNTHETIC_DATA_WARNING
        return degraded

    m1 = run_m1_persistence(m0=m0)
    m2 = run_m2_ranking(m0=m0)

    primary_row: Optional[Dict[str, Any]] = None
    if primary_ticker:
        sym = primary_ticker.strip().upper()
        for r in m2.get("rows", []):
            if r["ticker"] == sym:
                primary_row = r
                break

    context: Dict[str, Any] = {
        "module": "screener_m3",
        "status": "ok",
        "timestamp_utc": now,
        "data_source": m0.get("data_source"),
        "primary_ticker": (primary_ticker or "").upper() or None,
    }
    if m0.get("data_source") == "synthetic_fallback":
        context["data_warning"] = _SYNTHETIC_DATA_WARNING
    context.update({
        "primary_ticker_row": primary_row,
        "validation_m0": {
            "tier_a_passed": True,
            "tier_b_passed": True,
            "betti": m0["tier_b_math_sanity"]["betti"],
            "stability_bottleneck_h1": m0["tier_b_math_sanity"]
                                          .get("stability", {})
                                          .get("bottleneck_h1"),
            "data_source": m0.get("data_source"),
        },
        "basket": {
            "labels": m0["handoff"]["labels"],
            "n_points": len(m0["handoff"]["labels"]),
            "lookback_days": int(lookback_days),
            "data_source": m0.get("data_source"),
            "start_date": m0["handoff"]["start_date"],
            "end_date": m0["handoff"]["end_date"],
        },
        "persistence_m1": {
            "aggregates": m1.get("aggregates"),
            "diagrams": _compact_diagrams(m1),
            "data_source": m1.get("data_source"),
        },
        "ranking_m2": _compact_ranking(m2, top=5),
    })
    if isinstance(context["ranking_m2"], dict):
        context["ranking_m2"]["data_source"] = m2.get("data_source")
    if tier_c is not None:
        context["tier_c_validation"] = _compact_tier_c(tier_c)
    return context


def _compact_tier_c(tier_c: Dict[str, Any]) -> Dict[str, Any]:
    """Include raw Tier C numbers for LLM inspection (cautious language)."""
    return {
        "status": tier_c.get("status"),
        "ticker": tier_c.get("ticker"),
        "relationship_strength": tier_c.get("relationship_strength"),
        "sample_size": tier_c.get("sample_size"),
        "lookback_days": tier_c.get("lookback_days"),
        "pearson": tier_c.get("pearson"),
        "pearson_p": tier_c.get("pearson_p"),
        "spearman": tier_c.get("spearman"),
        "spearman_p": tier_c.get("spearman_p"),
        "granger": tier_c.get("granger"),
        "event_study": tier_c.get("event_study"),
        "computed_at": tier_c.get("computed_at"),
        "note": (
            "On-demand 1-year sample — short-window indicative result, "
            "not a long-term statistical guarantee."
        ),
    }


def format_screener_context_for_prompt(context: Dict[str, Any]) -> str:
    """
    Render the M3 context as a deterministic, sorted JSON block wrapped in
    explicit delimiters for the Gemini agent prompt.
    """
    payload = json.dumps(context, indent=2, sort_keys=True, default=str)
    return (
        "=== TOPOLOGICAL SCREENER STATE (Module 3 — INFORMATIONAL) ===\n"
        f"{payload}\n"
        "=== END TOPOLOGICAL SCREENER STATE ===\n"
    )
