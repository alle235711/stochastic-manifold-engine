"""
routes.screener — Topological Quant Screener (read-only, exploratory).

Exposes the M0 validation endpoint. Strictly informational: this module
does NOT modify or feed any existing signal / HJB / order logic.
"""

from __future__ import annotations

import asyncio
import logging
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query

from services.screener import (
    DEFAULT_BASKET,
    SCREENER_SYSTEM_BRIEFING,
    build_screener_context,
    format_screener_context_for_prompt,
    run_m0_validation,
    run_m1_persistence,
    run_m2_ranking,
    run_tier_c_validation,
)

logger = logging.getLogger("quant.screener.routes")

router = APIRouter(prefix="/screener", tags=["screener"])


def _parse_basket(raw: Optional[str]) -> Optional[List[str]]:
    if raw is None or raw.strip() == "":
        return None
    return [s.strip().upper() for s in raw.split(",") if s.strip()]


@router.get("/basket")
async def get_default_basket():
    """Returns the default hardcoded basket used by the screener."""
    return {"status": "ok", "basket": list(DEFAULT_BASKET), "size": len(DEFAULT_BASKET)}


@router.get("/m0")
async def endpoint_screener_m0(
    basket: Optional[str] = Query(None, description="Comma-separated override, e.g. PLTR,SPY,TQQQ"),
    lookback_days: int = Query(252, ge=60, le=1260),
    min_rows: int = Query(120, ge=30, le=1260),
    min_tickers: int = Query(5, ge=3, le=64),
    allow_fallback: bool = Query(True),
    run_stability: bool = Query(True),
):
    """
    M0 — Topological Quant Screener Validation.

    Returns a full diagnostic of:
      • Tier A — data quality on the aligned basket close-prices
      • Tier B — topological math sanity (Betti invariants + persistence
        stability under tiny Gaussian perturbation)

    The downstream M1+ modules MUST refuse to run when this endpoint
    reports status != 'ok'.
    """
    basket_list = _parse_basket(basket)
    try:
        result = run_m0_validation(
            basket=basket_list,
            lookback_days=lookback_days,
            min_rows=min_rows,
            min_tickers=min_tickers,
            allow_fallback=allow_fallback,
            run_stability=run_stability,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("[screener.m0] computation failed")
        raise HTTPException(status_code=500, detail=f"Screener M0 error: {exc}") from exc

    return result


@router.get("/m1")
async def endpoint_screener_m1(
    basket: Optional[str] = Query(None, description="Comma-separated override"),
    lookback_days: int = Query(252, ge=60, le=1260),
    top_k: int = Query(5, ge=1, le=20),
    max_dim: int = Query(1, ge=0, le=2),
    allow_fallback: bool = Query(True),
):
    """
    M1 — Persistence features (entropy, lifespans, top-k bars) per H_k.
    Returns status='blocked_by_m0' if M0 validation does not pass.
    """
    basket_list = _parse_basket(basket)
    try:
        return run_m1_persistence(
            basket=basket_list,
            lookback_days=lookback_days,
            top_k=top_k,
            max_dim=max_dim,
            allow_fallback=allow_fallback,
        )
    except Exception as exc:
        logger.exception("[screener.m1] computation failed")
        raise HTTPException(status_code=500, detail=f"Screener M1 error: {exc}") from exc


@router.get("/m2")
async def endpoint_screener_m2(
    basket: Optional[str] = Query(None, description="Comma-separated override"),
    lookback_days: int = Query(252, ge=60, le=1260),
    allow_fallback: bool = Query(True),
):
    """
    M2 — Cross-sectional ranking (eccentricity, mean distance, closeness,
    spectral centrality, composite outlier score) per ticker.
    Returns status='blocked_by_m0' if M0 validation does not pass.
    """
    basket_list = _parse_basket(basket)
    try:
        return run_m2_ranking(
            basket=basket_list,
            lookback_days=lookback_days,
            allow_fallback=allow_fallback,
        )
    except Exception as exc:
        logger.exception("[screener.m2] computation failed")
        raise HTTPException(status_code=500, detail=f"Screener M2 error: {exc}") from exc


@router.get("/full")
async def endpoint_screener_full(
    basket: Optional[str] = Query(None, description="Comma-separated override"),
    lookback_days: int = Query(252, ge=60, le=1260),
    top_k: int = Query(5, ge=1, le=20),
    max_dim: int = Query(1, ge=0, le=2),
    allow_fallback: bool = Query(True),
):
    """
    Run M0 → M1 → M2 in a single call, reusing the validated distance matrix.
    """
    basket_list = _parse_basket(basket)
    try:
        m0 = run_m0_validation(
            basket=basket_list,
            lookback_days=lookback_days,
            allow_fallback=allow_fallback,
            run_stability=True,
        )
        if m0.get("status") != "ok":
            return {"status": "fail", "stage": "m0", "m0": m0}

        m1 = run_m1_persistence(
            basket=basket_list,
            lookback_days=lookback_days,
            top_k=top_k,
            max_dim=max_dim,
            m0=m0,
        )
        m2 = run_m2_ranking(
            basket=basket_list,
            lookback_days=lookback_days,
            m0=m0,
        )
        return {
            "status": "ok",
            "stage": "complete",
            "m0": m0,
            "m1": m1,
            "m2": m2,
        }
    except Exception as exc:
        logger.exception("[screener.full] computation failed")
        raise HTTPException(status_code=500, detail=f"Screener full pipeline error: {exc}") from exc


@router.get("/tier-c")
async def endpoint_screener_tier_c(
    ticker: str = Query(..., min_length=1, max_length=12, description="Single ticker symbol"),
    lookback_days: int = Query(252, ge=60, le=1260),
):
    """
    M0 Tier C — On-demand econometric check: H1 persistence entropy vs
    realized volatility (Pearson/Spearman, Granger, drawdown event study).

    Runs in a worker thread; not part of the default M0–M3 screener load.
    Refuses ``synthetic_fallback`` data.
    """
    sym = ticker.strip().upper()
    try:
        return await asyncio.to_thread(
            run_tier_c_validation,
            sym,
            lookback_days,
        )
    except Exception as exc:
        logger.exception("[screener.tier-c] computation failed for %s", sym)
        raise HTTPException(status_code=500, detail=f"Screener Tier C error: {exc}") from exc


@router.get("/m3")
async def endpoint_screener_m3(
    basket: Optional[str] = Query(None, description="Comma-separated override"),
    lookback_days: int = Query(252, ge=60, le=1260),
    primary_ticker: Optional[str] = Query(None, description="Symbol the agent is currently analyzing"),
    allow_fallback: bool = Query(True),
    rendered: bool = Query(False, description="Also include the prompt-ready string"),
):
    """
    M3 — LLM-ready topological screener context for the Gemini quant agent.

    Returns a compact, deterministic dict (M0 status, Betti invariants, M1
    persistence aggregates, M2 ranking summary). When `rendered=true` the
    response additionally includes a `prompt_block` string ready to be
    appended to the agent's LIVE MATHEMATICAL STATE.
    """
    basket_list = _parse_basket(basket)
    try:
        ctx = build_screener_context(
            basket=basket_list,
            lookback_days=lookback_days,
            primary_ticker=primary_ticker,
            allow_fallback=allow_fallback,
        )
    except Exception as exc:
        logger.exception("[screener.m3] context build failed")
        raise HTTPException(status_code=500, detail=f"Screener M3 error: {exc}") from exc

    payload: dict = {"context": ctx, "system_briefing": SCREENER_SYSTEM_BRIEFING}
    if rendered:
        payload["prompt_block"] = format_screener_context_for_prompt(ctx)
    return payload
