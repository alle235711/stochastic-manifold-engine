"""
routes.regime — regime detection from the existing engines.
================================================================================
Thin HTTP layer over services.regime_detection_service: Gaussian-HMM
volatility regime of the ticker (posterior at the last bar, Viterbi timeline)
plus the persistence topology (H₀/H₁ entropy) of the ticker's basket
correlation network. Cached for 600 s.
"""

from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from routes._common import DATE_PATTERN, TTLCache, normalize_symbol
from services.regime_detection_service import detect_regime

router = APIRouter(prefix="/regime", tags=["regime"])

_RESULT_CACHE = TTLCache(ttl=600.0)


@router.get("/detect")
async def regime_detect(
    ticker: str = Query("SPY"),
    n_states: int = Query(3, ge=2, le=4),
    lookback_days: int = Query(504, ge=252, le=1260),
    basket_lookback_days: int = Query(252, ge=126, le=756),
    timeline_days: int = Query(60, ge=20, le=252),
    as_of_date: Optional[str] = Query(None, pattern=DATE_PATTERN),
):
    """HMM regime posterior + basket persistence topology."""
    sym = normalize_symbol(ticker)
    key = (sym, int(n_states), int(lookback_days), int(basket_lookback_days),
           int(timeline_days), as_of_date)
    cached = _RESULT_CACHE.get(key)
    if cached is not None:
        return cached

    try:
        result = await asyncio.to_thread(
            detect_regime, sym, n_states=int(n_states), lookback_days=int(lookback_days),
            basket_lookback_days=int(basket_lookback_days),
            timeline_days=int(timeline_days), as_of_date=as_of_date)
    except Exception as exc:                                    # pragma: no cover
        raise HTTPException(status_code=500, detail=f"regime error: {exc}") from exc

    payload = {"status": "ok", "module": "regime_detection", "ticker": sym,
               "result": result}
    _RESULT_CACHE.set(key, payload)
    return payload
