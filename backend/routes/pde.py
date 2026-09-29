"""
routes.pde — space-time density surface u(X, T) of the geometry-conditioned
Fokker–Planck equation.
================================================================================
Thin HTTP layer. The ParameterField is built exactly as for
/api/predict/fokker-planck (same price fetch, same cached geometry, same
behavioural ψ), then services.pde_surface_service resamples the existing
solver's densities for T = 1 … n_days onto a common price grid. Cached for
300 s.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Query

from routes._common import TTLCache, normalize_symbol
from routes.predict import (
    _build_field,
    _current_price_and_history,
    _get_geometry,
    _psi_key,
    _sentiment_query,
)
from services.pde_surface_service import fp_density_surface

router = APIRouter(prefix="/pde", tags=["pde"])

_RESULT_CACHE = TTLCache(ttl=300.0)


@router.get("/surface")
async def pde_surface(
    ticker: str = Query("AAPL"),
    horizon: str = Query("medium"),
    days: int = Query(90, ge=30, le=365),
    n_days: int = Query(21, ge=5, le=42),
    sentiment_index: float = _sentiment_query(),
):
    """u(X, T) for T = 1 … n_days trading days, plus per-day mean and quantiles."""
    sym = normalize_symbol(ticker, default="AAPL")
    psi = _psi_key(sentiment_index)
    key = (sym, horizon, int(days), int(n_days), psi)
    cached = _RESULT_CACHE.get(key)
    if cached is not None:
        return cached

    _close, _vol, price = await _current_price_and_history(sym, lookback_days=90)
    geo = await _get_geometry(sym, days, horizon)
    field = _build_field(price, geo, psi)
    try:
        result = await asyncio.to_thread(
            fp_density_surface, field, horizon=horizon, n_days=int(n_days))
    except Exception as exc:                                    # pragma: no cover
        raise HTTPException(status_code=500, detail=f"pde surface error: {exc}") from exc
    result["geometry_summary"] = geo.get("geometry_summary")

    payload = {"status": "ok", "module": "pde_surface", "ticker": sym, "result": result}
    _RESULT_CACHE.set(key, payload)
    return payload
