"""
routes.mssa — thin GET router for the M-SSA analysis.
================================================================================
GET /api/mssa/analysis: Multichannel SSA of a peer basket (or explicit
symbols): eigen-spectrum, Monte Carlo signal rank, trend / oscillation /
noise energy, w-correlation, channel shares, the causal structural-break
series and the mssa.v1 feature vector. Descriptive / advisory only, not a
trading signal (see the payload's ``caveats``). ``meta.dates`` always
carries the dates of the transformed series; ``include_reconstruction``
adds the per-channel y / trend / oscillatory / signal on the analysis
window (transformed units).

Two caches, as in routes/spectral.py: data 900 s keyed by (sorted symbols,
lookback_days, as_of_date) so changing a computation parameter never
re-downloads; result 60 s keyed by every parameter.
"""

from __future__ import annotations

import asyncio
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Query

from models.mssa import (PRESET_DAILY, MSSABreakParams, MSSAError,
                         MSSAParamError, MSSAParams)
from routes._common import (DATE_PATTERN, TTLCache, normalize_symbol,
                            parse_symbols)
from services.mssa_service import MSSAService, _degraded
from utils.geometry_guard import resolve_peers_safe

router = APIRouter(prefix="/mssa", tags=["mssa"])

_DATA_CACHE = TTLCache(ttl=900.0, max_entries=32)
_RESULT_CACHE = TTLCache(ttl=60.0, max_entries=64)
_SERVICE = MSSAService()


@router.get("/analysis")
async def mssa_analysis(
    ticker: str = Query("SPY"),
    symbols: Optional[str] = Query(None),
    n_peers: int = Query(15, ge=5, le=50),
    lookback_days: int = Query(504, ge=126, le=1260),
    as_of_date: Optional[str] = Query(None, pattern=DATE_PATTERN),
    L: int = Query(63, ge=4, le=84),          # N_T = 84 >= L (daily preset)
    analysis_length: int = Query(252, ge=20, le=1260),
    transform: Literal["log_price", "log_return"] = Query("log_price"),
    standardize: Literal["zscore", "scale", "demean",
                         "none"] = Query("zscore"),
    n_surrogates: int = Query(199, ge=0, le=999),
    alpha: float = Query(0.05, gt=0.0, le=0.2),
    break_rank: int = Query(3, ge=1, le=10),
    include_reconstruction: bool = Query(False),
):
    """M-SSA spectrum, signal rank, energies, breaks and feature vector."""
    sym = normalize_symbol(ticker)
    if symbols is not None:
        basket = parse_symbols(symbols)
    else:
        basket, _err = resolve_peers_safe(sym, n_peers)

    try:
        params = MSSAParams(
            window_length=int(L), transform=transform,
            standardize=standardize, analysis_length=int(analysis_length),
            noise_method=("montecarlo" if n_surrogates > 0
                          else "cumulative_energy"),
            n_surrogates=int(n_surrogates), alpha=float(alpha))
        d = PRESET_DAILY.break_params.to_dict()
        d.update(break_rank=int(break_rank))
        bp = MSSABreakParams(**d)
        bp.validate_against(params.window_length)
    except MSSAParamError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    data_key = (tuple(sorted(basket)), int(lookback_days), as_of_date,
                transform)
    result_key = (sym, data_key, params.params_hash(), bp.params_hash(),
                  bool(include_reconstruction))
    cached = _RESULT_CACHE.get(result_key)
    if cached is not None:
        return cached

    panel = _DATA_CACHE.get(data_key)
    result = None
    if panel is None:
        try:
            panel = await asyncio.to_thread(
                _SERVICE.load_daily_panel, basket, int(lookback_days),
                as_of_date, transform)
            _DATA_CACHE.set(data_key, panel)
        except (MSSAError, ValueError) as exc:
            result = _degraded(f"data load failed: {exc}")
    if result is None:
        try:
            result = await asyncio.to_thread(
                _SERVICE.run_for_symbols, basket, int(lookback_days),
                as_of_date, params, bp, panel=panel,
                include_reconstruction=bool(include_reconstruction))
        except Exception as exc:                            # pragma: no cover
            raise HTTPException(status_code=500,
                                detail=f"mssa error: {exc}") from exc

    payload = {"status": "ok", "module": "mssa", "ticker": sym,
               "basket": basket, "result": result}
    _RESULT_CACHE.set(result_key, payload)
    return payload
