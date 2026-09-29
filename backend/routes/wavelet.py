"""
routes.wavelet — Morlet CWT (Torrence & Compo) of a ticker's log-returns.
================================================================================
Thin HTTP layer over services.wavelet_service (I/O) and
models.wavelet_transform (pure math). The whole analysis is fetched and
computed in a worker thread; results are cached for 300 s on every parameter
that changes them.
"""

from __future__ import annotations

import asyncio
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query

from routes._common import DATE_PATTERN, TTLCache, normalize_symbol
from services.wavelet_service import run_wavelet_for_ticker

router = APIRouter(prefix="/wavelet", tags=["wavelet"])

_RESULT_CACHE = TTLCache(ttl=300.0)


@router.get("/cwt")
async def wavelet_cwt(
    ticker: str = Query("SPY"),
    lookback_days: int = Query(504, ge=160, le=2520),
    series_mode: Literal["returns", "abs_returns"] = Query("returns"),
    n_ridges: int = Query(1, ge=1, le=3),
    as_of_date: Optional[str] = Query(None, pattern=DATE_PATTERN),
):
    """Scalogram, COI, AR(1) significance, band variances and ridges."""
    sym = normalize_symbol(ticker)
    key = (sym, int(lookback_days), series_mode, int(n_ridges), as_of_date)
    cached = _RESULT_CACHE.get(key)
    if cached is not None:
        return cached

    params = {"series_mode": series_mode, "n_ridges": int(n_ridges)}
    try:
        result = await asyncio.to_thread(
            run_wavelet_for_ticker, sym, lookback_days=int(lookback_days),
            as_of_date=as_of_date, params=params)
    except Exception as exc:                                    # pragma: no cover
        raise HTTPException(status_code=500, detail=f"wavelet error: {exc}") from exc

    payload = {"status": "ok", "module": "wavelet_cwt", "ticker": sym, "result": result}
    _RESULT_CACHE.set(key, payload)
    return payload
