"""
routes.quantum_dynamics — unitary evolution of the asset state on the
correlation metric graph, H(t) = H₀ + V(t), with adiabatic diagnostics.
================================================================================
Thin HTTP layer over services.quantum_dynamics_service (I/O + alignment) and
models.quantum_dynamics (pure math). The basket is either explicit
(``symbols``) or the anchor's peer set. Cached for 300 s on every parameter.
The model is a descriptive hypothesis, not a trading signal (see the
payload's ``caveats``).
"""

from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from routes._common import DATE_PATTERN, TTLCache, normalize_symbol, parse_symbols
from services.quantum_dynamics_service import run_quantum_dynamics_analysis
from utils.geometry_guard import resolve_peers_safe

router = APIRouter(prefix="/quantum-dynamics", tags=["quantum-dynamics"])

_RESULT_CACHE = TTLCache(ttl=300.0)


@router.get("/evolve")
async def quantum_dynamics_evolve(
    ticker: str = Query("SPY"),
    symbols: Optional[str] = Query(None),
    n_peers: int = Query(15, ge=5, le=30),
    lookback_days: int = Query(756, ge=400, le=1512),
    Lambda_V: float = Query(1.0, ge=0.0, le=10.0, alias="Lambda_V"),
    T_gap: float = Query(21.0, ge=5.0, le=126.0),
    n_track: int = Query(4, ge=2, le=8),
    initial_state: str = Query("ground", min_length=1, max_length=40),
    as_of_date: Optional[str] = Query(None, pattern=DATE_PATTERN),
):
    """Populations, adiabatic spectrum, near-crossings, work and transitions."""
    sym = normalize_symbol(ticker)
    if symbols is not None:
        basket = parse_symbols(symbols)
    else:
        basket, _err = resolve_peers_safe(sym, n_peers)
    init = initial_state.strip()
    if init.lower() == "ground":
        init = "ground"

    key = (tuple(sorted(basket)), int(lookback_days), round(float(Lambda_V), 6),
           round(float(T_gap), 6), int(n_track), init, as_of_date)
    cached = _RESULT_CACHE.get(key)
    if cached is not None:
        return cached

    params = {"Lambda_V": float(Lambda_V), "T_gap": float(T_gap),
              "n_track": int(n_track), "initial_state": init}
    try:
        result = await asyncio.to_thread(
            run_quantum_dynamics_analysis, basket, lookback_days=int(lookback_days),
            as_of_date=as_of_date, params=params)
    except Exception as exc:                                    # pragma: no cover
        raise HTTPException(status_code=500,
                            detail=f"quantum-dynamics error: {exc}") from exc

    payload = {"status": "ok", "module": "quantum_dynamics", "ticker": sym,
               "basket": basket, "result": result}
    _RESULT_CACHE.set(key, payload)
    return payload
