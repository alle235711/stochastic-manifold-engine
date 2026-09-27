"""
routes.spectral — Schrödinger operator on the correlation metric graph.
================================================================================
Thin HTTP layer over models.metric_graph (pure math) and
services.metric_graph_service (I/O). All CPU/I/O work runs in
asyncio.to_thread. Two caches, matching predict.py's pattern:

  * data cache   (900 s): keyed by (sorted symbols, lookback_days) — moving the
    Λ slider must NOT re-download 20–50 tickers.
  * result cache (60 s):  keyed by every parameter that changes the solve.

The existing /api/spectral/quantum-graph endpoint (in server.py) is left alone;
this router adds /api/spectral/metric-graph.
"""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query

from models.metric_graph import run_metric_graph_spectrum
from services.metric_graph_service import load_metric_graph_inputs
from utils.geometry_guard import anchor_in_labels, resolve_peers_safe

router = APIRouter(prefix="/spectral", tags=["spectral"])

_SYMBOL_RE = re.compile(r"^[A-Z0-9.\-^=]+$")

_DATA_CACHE: Dict[Any, Tuple[float, Any]] = {}
_DATA_TTL = 900.0
_RESULT_CACHE: Dict[Any, Tuple[float, Any]] = {}
_RESULT_TTL = 60.0


def _cache_get(cache: Dict[Any, Tuple[float, Any]], key: Any, ttl: float) -> Optional[Any]:
    hit = cache.get(key)
    if hit and (time.time() - hit[0]) < ttl:
        return hit[1]
    return None


def _cache_set(cache: Dict[Any, Tuple[float, Any]], key: Any, value: Any) -> None:
    cache[key] = (time.time(), value)


def _parse_symbols(symbols: str) -> List[str]:
    """Comma-separated → deduped, upper-cased, validated list of 5–50 symbols."""
    out: List[str] = []
    seen = set()
    for tok in symbols.split(","):
        s = tok.strip().upper()
        if not s:
            continue
        if not _SYMBOL_RE.match(s):
            raise HTTPException(status_code=422, detail=f"invalid symbol: {s!r}")
        if s not in seen:
            seen.add(s)
            out.append(s)
    if not (5 <= len(out) <= 50):
        raise HTTPException(status_code=422,
                            detail=f"symbols must number between 5 and 50 (got {len(out)})")
    return out


def _degraded_result(reason: str) -> Dict[str, Any]:
    return {"status": "degraded", "reason": reason, "warnings": [reason],
            "graph": None, "potential": None, "spectrum": None, "modes": []}


@router.get("/metric-graph")
async def metric_graph_spectrum(
    ticker: str = Query("SPY"),
    symbols: Optional[str] = Query(None),
    n_peers: int = Query(20, ge=5, le=50),
    Lambda: float = Query(1.0, ge=0.0, le=100.0, alias="Lambda"),
    m: Optional[int] = Query(None, ge=0, le=200),
    k: int = Query(20, ge=2, le=50),
    lookback_days: int = Query(252, ge=90, le=1260),
    mp_clip: bool = Query(True),
    potential_mode: Literal["linear", "edge_constant"] = Query("linear"),
):
    """Metric-graph Schrödinger spectrum over a peer basket (or explicit symbols)."""
    sym = (ticker or "SPY").strip().upper()

    # 1. resolve the basket
    if symbols is not None:
        basket = _parse_symbols(symbols)
    else:
        basket, _err = resolve_peers_safe(sym, n_peers)

    # 2. data (slow, I/O) — cached 900 s on (sorted symbols, lookback)
    data_key = (tuple(sorted(basket)), int(lookback_days))
    inputs = _cache_get(_DATA_CACHE, data_key, _DATA_TTL)
    if inputs is None:
        try:
            inputs = await asyncio.to_thread(load_metric_graph_inputs, basket, lookback_days)
        except Exception as exc:                                    # pragma: no cover
            raise HTTPException(status_code=500,
                                detail=f"metric-graph data load error: {exc}") from exc
        _cache_set(_DATA_CACHE, data_key, inputs)

    # 3. solve (CPU) — cached 60 s on every parameter that changes it
    result_key = (data_key, round(float(Lambda), 6), m, int(k), bool(mp_clip), potential_mode)
    result = _cache_get(_RESULT_CACHE, result_key, _RESULT_TTL)
    if result is None:
        if inputs.get("status") == "degraded":
            result = _degraded_result(inputs["reason"])
        else:
            params = {
                "Lambda": float(Lambda), "m": m, "k": int(k),
                "mp_clip": bool(mp_clip), "potential_mode": potential_mode,
            }
            try:
                result = await asyncio.to_thread(
                    run_metric_graph_spectrum,
                    inputs["returns"], inputs["high"], inputs["low"], inputs["close"],
                    inputs["labels"], params)
            except Exception as exc:                                # pragma: no cover
                raise HTTPException(status_code=500,
                                    detail=f"metric-graph spectrum error: {exc}") from exc
            # anchor survival is a warning, not a degraded state
            if not anchor_in_labels(sym, inputs["labels"]):
                result.setdefault("warnings", []).append(
                    f"anchor {sym} did not survive alignment; basket-only spectrum")
        _cache_set(_RESULT_CACHE, result_key, result)

    return {"status": "ok", "module": "metric_graph_spectrum",
            "ticker": sym, "basket": basket, "result": result}
