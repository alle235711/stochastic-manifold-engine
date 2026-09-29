"""
routes.rough_volatility — Hurst exponents of returns (H_ret) and of
log-volatility increments (H_vol), with causal regime alarms.
================================================================================
Thin HTTP layer over services.rough_volatility_service (I/O) and
models.rough_volatility (pure math). The analysis takes a few seconds, so it
runs in a worker thread and is cached for 600 s on every parameter.
"""

from __future__ import annotations

import asyncio
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query

from routes._common import DATE_PATTERN, TTLCache, normalize_symbol
from services.rough_volatility_service import run_rough_volatility_for_ticker

router = APIRouter(prefix="/rough-volatility", tags=["rough-volatility"])

_RESULT_CACHE = TTLCache(ttl=600.0)


@router.get("/analysis")
async def rough_volatility_analysis(
    ticker: str = Query("SPY"),
    lookback_days: int = Query(1260, ge=400, le=2520),
    window: int = Query(126, ge=63, le=252),
    proxy: Literal["parkinson", "garman_klass", "rogers_satchell"] = Query("parkinson"),
    mode: Literal["trailing", "centered"] = Query("trailing"),
    standardize_returns: bool = Query(False),
    as_of_date: Optional[str] = Query(None, pattern=DATE_PATTERN),
):
    """Global and local Hurst estimates, identifiability, alarms and metrics."""
    sym = normalize_symbol(ticker)
    key = (sym, int(lookback_days), int(window), proxy, mode,
           bool(standardize_returns), as_of_date)
    cached = _RESULT_CACHE.get(key)
    if cached is not None:
        return cached

    params = {"window": int(window), "proxy": proxy, "mode": mode,
              "standardize_returns": bool(standardize_returns)}
    try:
        result = await asyncio.to_thread(
            run_rough_volatility_for_ticker, sym, lookback_days=int(lookback_days),
            as_of_date=as_of_date, params=params)
    except Exception as exc:                                    # pragma: no cover
        raise HTTPException(status_code=500,
                            detail=f"rough-volatility error: {exc}") from exc

    payload = {"status": "ok", "module": "rough_volatility", "ticker": sym,
               "result": result}
    _RESULT_CACHE.set(key, payload)
    return payload
