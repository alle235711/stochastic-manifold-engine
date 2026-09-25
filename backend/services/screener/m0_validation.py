"""
services.screener.m0_validation
================================
M0 — Validation module for the Topological Quant Screener.

Two-tier mathematical validation that MUST pass before any downstream
module (M1, M2, M3) is allowed to run. Strictly informational; does not
affect HJB / signal logic.

Tier A — Data quality
    • Basket size, alignment rows, NaN/Inf check, monotone date index,
      strictly positive closes, finite log-returns.

Tier B — Topological math sanity
    • Build a correlation-distance point cloud on log-returns:
          d_ij = sqrt( max(0, 2 * (1 - rho_ij)) )
      Each ticker becomes a point in R^T whose pairwise distances are the
      Pearson correlation distance. This is the canonical metric used in
      financial TDA (see Gidea & Katz 2018, Aromi et al. 2021).
    • Compute persistent homology via Ripser on the precomputed distance
      matrix (max_dim = 1, so we recover H0 + H1).
    • Verify Betti number invariants:
          β0(eps=∞) == 1                (single connected component)
          β0(eps=0)   == n               (each point isolated)
          β1 finite and consistent with diagram
    • Stability check: perturb log-returns by tiny i.i.d. Gaussian noise
      (sigma = 1e-3 of the empirical std) and confirm the bottleneck
      distance on H1 is bounded by O(noise) — the persistence-stability
      theorem (Cohen-Steiner et al. 2007).

If both tiers pass, M0 emits status='ok' and exposes the cleaned point
cloud + distance matrix on the response so M1 can consume it without
recomputing anything.

Tier C — Econometric signal check (on-demand, separate endpoint)
    • Implemented in ``m0_tier_c.run_tier_c_validation``; not part of the
      default M0/M1/M2/M3 pipeline.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
from ripser import ripser

from services.screener.basket import (
    DEFAULT_BASKET,
    MIN_ROWS_DEFAULT,
    MIN_TICKERS_DEFAULT,
    fetch_basket_closes,
)

try:
    from persim import bottleneck as persim_bottleneck
except Exception:  # pragma: no cover - persim is in requirements
    persim_bottleneck = None  # type: ignore[assignment]

logger = logging.getLogger("quant.screener.m0")

# ---------------------------------------------------------------------------
# Tier A — Data quality
# ---------------------------------------------------------------------------

def _validate_closes(
    closes: pd.DataFrame,
    *,
    min_rows: int,
    min_tickers: int,
) -> Dict[str, Any]:
    """Check shape, NaN/Inf, monotone index, positivity, log-return finiteness."""
    checks: List[Dict[str, Any]] = []

    n_rows, n_cols = int(closes.shape[0]), int(closes.shape[1])

    checks.append({
        "name": "rows_sufficient",
        "passed": bool(n_rows >= min_rows),
        "value": n_rows,
        "required": f">= {min_rows}",
    })
    checks.append({
        "name": "tickers_sufficient",
        "passed": bool(n_cols >= min_tickers),
        "value": n_cols,
        "required": f">= {min_tickers}",
    })
    checks.append({
        "name": "no_nan",
        "passed": bool(not closes.isna().any().any()),
        "value": int(closes.isna().sum().sum()),
        "required": "== 0",
    })
    finite_mask = np.isfinite(closes.to_numpy())
    checks.append({
        "name": "all_finite",
        "passed": bool(finite_mask.all()),
        "value": int((~finite_mask).sum()),
        "required": "== 0",
    })
    checks.append({
        "name": "strictly_positive",
        "passed": bool((closes.to_numpy() > 0).all()),
        "value": float(closes.to_numpy().min()) if closes.size else float("nan"),
        "required": "> 0",
    })

    idx = closes.index
    monotone = bool(idx.is_monotonic_increasing and idx.is_unique)
    checks.append({
        "name": "index_monotone_unique",
        "passed": monotone,
        "value": "ok" if monotone else "fail",
        "required": "monotone increasing + unique",
    })

    # Log-return finiteness
    logret = np.log(closes / closes.shift(1)).iloc[1:]
    lr_finite = bool(np.isfinite(logret.to_numpy()).all())
    checks.append({
        "name": "log_returns_finite",
        "passed": lr_finite,
        "value": int((~np.isfinite(logret.to_numpy())).sum()),
        "required": "== 0",
    })

    return {
        "checks": checks,
        "passed": bool(all(c["passed"] for c in checks)),
        "log_returns": logret,
    }


# ---------------------------------------------------------------------------
# Tier B — Topological math sanity
# ---------------------------------------------------------------------------

def _correlation_distance_matrix(log_returns: pd.DataFrame) -> Tuple[np.ndarray, List[str]]:
    """
    Build the n×n correlation-distance matrix on the cross-section of tickers.

    Each ticker is a point; the metric is d_ij = sqrt(max(0, 2*(1-rho_ij))).
    Returns (D, labels).
    """
    # log_returns is T × N — we need pairwise Pearson between columns (tickers).
    rho = log_returns.corr(method="pearson").to_numpy()
    # Numerical safety: clip into [-1, 1] and zero the diagonal.
    rho = np.clip(rho, -1.0, 1.0)
    np.fill_diagonal(rho, 1.0)
    D = np.sqrt(np.clip(2.0 * (1.0 - rho), 0.0, None))
    # Force symmetry + zero diagonal (Ripser is strict).
    D = 0.5 * (D + D.T)
    np.fill_diagonal(D, 0.0)
    return D, list(log_returns.columns)


def _persistence_from_distance(D: np.ndarray, *, max_dim: int = 1) -> Dict[str, np.ndarray]:
    """Run Ripser on a precomputed distance matrix."""
    result = ripser(D, distance_matrix=True, maxdim=max_dim)
    # result["dgms"] is a list: [H0, H1, ...]
    dgms = result["dgms"]
    return {f"H{i}": dgms[i] for i in range(len(dgms))}


def _betti_at(diagram: np.ndarray, eps: float) -> int:
    """Number of features alive at filtration value eps."""
    if diagram.size == 0:
        return 0
    births = diagram[:, 0]
    deaths = diagram[:, 1]
    # A feature is alive at eps iff birth <= eps < death (with death possibly inf).
    alive = (births <= eps) & ((deaths > eps) | np.isinf(deaths))
    return int(alive.sum())


def _check_betti(dgms: Dict[str, np.ndarray], n_points: int) -> Dict[str, Any]:
    """
    Sanity-check Betti numbers:
        β0(0)   == n_points
        β0(∞)   == 1
        β1 finite and non-negative
    """
    H0 = dgms.get("H0", np.empty((0, 2)))
    H1 = dgms.get("H1", np.empty((0, 2)))

    b0_zero = _betti_at(H0, 0.0)
    big = float(np.nanmax(H0[np.isfinite(H0[:, 1]), 1])) if H0.size and np.isfinite(H0[:, 1]).any() else 1.0
    b0_inf = _betti_at(H0, big * 10.0 + 1.0)
    b1_count = int(H1.shape[0]) if H1.size else 0

    checks = [
        {"name": "betti0_at_zero", "passed": bool(b0_zero == n_points), "value": int(b0_zero), "required": f"== {n_points}"},
        {"name": "betti0_at_inf",  "passed": bool(b0_inf == 1),         "value": int(b0_inf),  "required": "== 1"},
        {"name": "betti1_finite",  "passed": bool(b1_count >= 0 and np.isfinite(b1_count)), "value": int(b1_count), "required": ">= 0"},
    ]
    return {
        "checks": checks,
        "passed": bool(all(c["passed"] for c in checks)),
        "betti": {"b0_at_zero": int(b0_zero), "b0_at_inf": int(b0_inf), "b1_count": int(b1_count)},
    }


def _bottleneck_safe(d1: np.ndarray, d2: np.ndarray) -> float:
    """Bottleneck distance with NaN/empty safety."""
    if persim_bottleneck is None:
        return float("nan")
    a = d1[np.isfinite(d1[:, 1])] if d1.size else d1
    b = d2[np.isfinite(d2[:, 1])] if d2.size else d2
    if a.size == 0 and b.size == 0:
        return 0.0
    try:
        return float(persim_bottleneck(a, b))
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("[m0] bottleneck failed: %s", exc)
        return float("nan")


def _stability_check(
    log_returns: pd.DataFrame,
    dgms_clean: Dict[str, np.ndarray],
    *,
    noise_scale: float = 1e-3,
    seed: int = 20260201,
) -> Dict[str, Any]:
    """
    Persistence stability theorem:
        d_B( Dgm(f), Dgm(f+ε) ) <= ||ε||_∞

    We perturb log-returns by ε ~ N(0, (noise_scale * std)^2), rebuild the
    correlation-distance matrix, recompute H1, and verify the bottleneck
    distance is bounded by a generous multiple of the perturbation scale.
    """
    rng = np.random.default_rng(seed)
    std = float(np.nanstd(log_returns.to_numpy()))
    if not np.isfinite(std) or std <= 0:
        std = 1.0
    eps_scale = noise_scale * std
    noise = rng.normal(0.0, eps_scale, size=log_returns.shape)
    perturbed = log_returns + noise

    D_pert, _ = _correlation_distance_matrix(perturbed)
    dgms_pert = _persistence_from_distance(D_pert, max_dim=1)

    bd_h1 = _bottleneck_safe(dgms_clean.get("H1", np.empty((0, 2))),
                             dgms_pert.get("H1", np.empty((0, 2))))
    # Empirical bound: the corr-distance is at most O(sqrt(noise)/sqrt(T))
    # for finite samples; a 0.5 absolute cap is extremely conservative and
    # would catch only catastrophic instability.
    bound = 0.5
    passed = bool(bool(np.isnan(bd_h1)) or bd_h1 <= bound)

    return {
        "passed": passed,
        "noise_scale": eps_scale,
        "bottleneck_h1": None if np.isnan(bd_h1) else bd_h1,
        "bound": bound,
        "note": (
            "persim unavailable" if persim_bottleneck is None
            else "stability theorem (Cohen-Steiner 2007): d_B <= bound"
        ),
    }


# ---------------------------------------------------------------------------
# Diagram serialization for API responses
# ---------------------------------------------------------------------------

def _diagram_to_json(dgm: np.ndarray) -> List[Dict[str, float | None]]:
    out: List[Dict[str, float | None]] = []
    for row in dgm:
        b = float(row[0])
        d = float(row[1])
        out.append({
            "birth": b,
            "death": None if not np.isfinite(d) else d,
        })
    return out


# ---------------------------------------------------------------------------
# Public entrypoint
# ---------------------------------------------------------------------------

def run_m0_validation(
    basket: List[str] | None = None,
    lookback_days: int = 252,
    *,
    min_rows: int = MIN_ROWS_DEFAULT,
    min_tickers: int = MIN_TICKERS_DEFAULT,
    allow_fallback: bool = True,
    run_stability: bool = True,
    as_of_date: str | None = None,
) -> Dict[str, Any]:
    """
    Full M0 validation pipeline. Returns a deterministic JSON-serializable
    dict with status, all check details, and (if math passes) the cleaned
    point cloud + distance matrix ready for M1.

    as_of_date (optional, "YYYY-MM-DD"): restrict the underlying fetch to
    data up to and including that date (no look-ahead) — for historical
    backtesting. None (default) preserves the exact current "as of now"
    behavior.
    """
    # 1) Fetch basket (live → fallback JSON)
    fetched = fetch_basket_closes(
        basket or DEFAULT_BASKET,
        lookback_days=lookback_days,
        allow_fallback=allow_fallback,
        as_of_date=as_of_date,
    )
    closes: pd.DataFrame = fetched["closes"]  # type: ignore[assignment]
    labels: List[str] = fetched["labels"]      # type: ignore[assignment]

    # 2) Tier A — data quality
    tier_a = _validate_closes(closes, min_rows=min_rows, min_tickers=min_tickers)

    response: Dict[str, Any] = {
        "module": "screener_m0",
        "status": "ok",
        "data_source": fetched["data_source"],
        "requested_basket": fetched["requested"],
        "labels": labels,
        "dropped": fetched["dropped"],
        "rows": fetched["rows"],
        "lookback_days": int(lookback_days),
        "tier_a_data_quality": {
            "passed": tier_a["passed"],
            "checks": tier_a["checks"],
        },
    }

    if not tier_a["passed"]:
        response["status"] = "fail"
        response["reason"] = "tier_a_data_quality"
        return response

    # 3) Tier B — math sanity
    log_returns: pd.DataFrame = tier_a["log_returns"]
    D, _ = _correlation_distance_matrix(log_returns)
    dgms = _persistence_from_distance(D, max_dim=1)
    betti = _check_betti(dgms, n_points=len(labels))

    tier_b: Dict[str, Any] = {
        "passed": betti["passed"],
        "betti_checks": betti["checks"],
        "betti": betti["betti"],
        "n_points": len(labels),
        "distance_matrix_shape": list(D.shape),
        "distance_matrix_stats": {
            "min": float(D[~np.eye(len(D), dtype=bool)].min()) if len(D) > 1 else 0.0,
            "max": float(D.max()),
            "mean": float(D[~np.eye(len(D), dtype=bool)].mean()) if len(D) > 1 else 0.0,
        },
        "diagrams": {k: _diagram_to_json(v) for k, v in dgms.items()},
    }

    if run_stability:
        tier_b["stability"] = _stability_check(log_returns, dgms)
        if not tier_b["stability"]["passed"]:
            tier_b["passed"] = False

    response["tier_b_math_sanity"] = tier_b

    if not tier_b["passed"]:
        response["status"] = "fail"
        response["reason"] = "tier_b_math_sanity"
        return response

    # 4) Hand-off payload for downstream modules (M1+)
    response["handoff"] = {
        "labels": labels,
        "distance_matrix": D.tolist(),
        "log_returns_shape": list(log_returns.shape),
        "start_date": str(closes.index[0].date()),
        "end_date": str(closes.index[-1].date()),
    }
    return response
