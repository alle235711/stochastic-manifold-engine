"""
routes.neural_operator_gp — HG-GFNO + non-stationary GP analysis (nogp.v1).
================================================================================
Thin HTTP layer over services.neural_operator_gp_service. Inference only:
training is CLI-only and never runs inside a request. Without the ML extra
(backend/requirements-ml.txt) or without a trained checkpoint the payload is
degraded (HTTP 200, ``result.status == "degraded"``) and nothing is
downloaded. Two caches: data 900 s keyed by (checkpoint symbols,
lookback_days, as_of_date); result 60 s keyed by every request parameter.

Descriptive context under the physical measure, not a trading signal.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from routes._common import (DATE_PATTERN, TTLCache, normalize_symbol,
                            parse_symbols)
from services import neural_operator_gp_service as nogp

router = APIRouter(prefix="/neural-operator-gp", tags=["neural-operator-gp"])

_DATA_CACHE = TTLCache(ttl=900.0, max_entries=8)
_RESULT_CACHE = TTLCache(ttl=60.0)
_SERVICE = nogp.NeuralOperatorGPService()


def _plan(symbols: List[str]) -> Dict[str, Any]:
    """ML availability and checkpoint lookup, before any download."""
    if not nogp.ml_available():
        return nogp.degraded(nogp.ML_MISSING_REASON)
    ck = _SERVICE.checkpoint_dir(symbols, _SERVICE.params)
    if not (ck / "params.json").exists():
        return _SERVICE.analyze(symbols)          # degraded, no download
    return {"status": "ok", "trained": _SERVICE.trained_symbols(ck)}


@router.get("/analysis")
async def neural_operator_gp_analysis(
    ticker: str = Query("SPY"),
    symbols: Optional[str] = Query(None),
    lookback_days: int = Query(504, ge=504, le=1260),
    as_of_date: Optional[str] = Query(None, pattern=DATE_PATTERN),
):
    """Spectrum, covariance summary and nogp.v1 features from a checkpoint."""
    sym = normalize_symbol(ticker)
    if symbols:
        basket = parse_symbols(symbols, min_n=nogp.MIN_SYMBOLS, max_n=200)
    else:
        basket = await asyncio.to_thread(nogp.read_symbols_file,
                                         nogp.DEFAULT_UNIVERSE)
    key = (tuple(sorted(basket)), int(lookback_days), as_of_date, sym)
    cached = _RESULT_CACHE.get(key)
    if cached is not None:
        return cached

    try:
        plan = await asyncio.to_thread(_plan, basket)
        if plan["status"] != "ok":
            result = plan
        else:
            trained = plan["trained"]
            data_key = (tuple(trained), int(lookback_days), as_of_date)
            closes = _DATA_CACHE.get(data_key)
            if closes is None:
                closes = await asyncio.to_thread(
                    _SERVICE.load_closes, trained, int(lookback_days),
                    as_of_date)
                if set(trained) <= set(closes.columns):   # complete only
                    _DATA_CACHE.set(data_key, closes)
            result = await asyncio.to_thread(
                _SERVICE.analyze, basket, None, as_of_date,
                int(lookback_days), closes, sym)
    except (nogp.NOGPError, ValueError) as exc:
        result = nogp.degraded(f"data load failed: {exc}")
    except Exception as exc:                                # pragma: no cover
        raise HTTPException(status_code=500,
                            detail=f"neural-operator-gp error: {exc}") from exc

    payload = {"status": "ok", "module": "neural_operator_gp", "ticker": sym,
               "result": result}
    _RESULT_CACHE.set(key, payload)
    return payload
