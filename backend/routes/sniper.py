"""
routes.sniper — control panel of the Intraday Sniper runner and its
simulated signals (Entry / TP / SL). Thin HTTP layer.
================================================================================
Process control: services.sniper_supervisor (Linux only, 501 elsewhere).
Reads: services.sniper_query over the sniper database in SQLite mode=ro.
Every response — errors included — carries the fixed `disclaimer` field and
contains no NaN. Parameters are validated here (not by FastAPI) so that the
422 answers carry the disclaimer too.

    GET  /api/sniper/status
    POST /api/sniper/activate     {ticker, interval, replace?}
    POST /api/sniper/deactivate
    GET  /api/sniper/signals      ?ticker&limit&since
    GET  /api/sniper/stats        ?ticker&rule&interval
    GET  /api/sniper/bars         ?ticker&interval
    GET  /api/sniper/log          ?ticker   (127.0.0.1 only)

No order is ever sent: the runner manages simulated books and signals.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from routes._common import normalize_symbol
from services import sniper_query as q
from services.sniper_supervisor import (
    INTERVALS, SupervisorConflict, UnsupportedPlatform, get_supervisor,
)

log = logging.getLogger("routes.sniper")

router = APIRouter(prefix="/sniper", tags=["sniper"])

RULES = ("breakout_z", "reversion_z", "s0_filter")
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _err(status: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status,
                        content=q.envelope(detail=detail))


def _symbol(raw: Optional[str], fallback: Optional[str]) -> Optional[str]:
    if raw is None or not str(raw).strip():
        return fallback
    return normalize_symbol(str(raw))          # HTTPException 422


def _status_dict() -> Dict[str, Any]:
    store = q.open_ro()
    try:
        return q.assemble_status(get_supervisor().status(), store)
    finally:
        if store is not None:
            store.close()


def adopt_sniper_runner() -> Optional[Dict[str, Any]]:
    """Backend startup hook: adopt a live runner, record an orphan as
    crashed. Never raises."""
    try:
        return get_supervisor().adopt()
    except Exception:
        log.exception("sniper runner adoption failed")
        return None


@router.get("/status")
def sniper_status():
    return q.envelope(**_status_dict())


@router.post("/activate")
async def sniper_activate(request: Request):
    try:
        body = await request.json()
    except Exception:
        return _err(422, "body must be JSON {ticker, interval, replace?}")
    if not isinstance(body, dict):
        return _err(422, "body must be a JSON object")
    raw = body.get("ticker")
    if not isinstance(raw, str) or not raw.strip():
        return _err(422, "ticker is required")   # no default symbol here
    try:
        ticker = normalize_symbol(raw)
    except HTTPException as exc:
        return _err(422, str(exc.detail))
    interval = body.get("interval") or "5m"
    if interval not in INTERVALS:
        return _err(422, f"interval must be one of {list(INTERVALS)}")
    replace = body.get("replace", False)
    if not isinstance(replace, bool):
        return _err(422, "replace must be a boolean")
    try:
        proc = await asyncio.to_thread(get_supervisor().start, ticker,
                                       interval, replace)
    except UnsupportedPlatform as exc:
        return _err(501, str(exc))
    except SupervisorConflict as exc:
        return _err(409, str(exc))
    except Exception as exc:
        log.exception("sniper activation failed")
        return _err(500, f"activation failed: {type(exc).__name__}")
    st = await asyncio.to_thread(_status_dict)
    return q.envelope(**st, already_running=proc.get("already_running"))


@router.post("/deactivate")
async def sniper_deactivate():
    try:
        await asyncio.to_thread(get_supervisor().stop)
    except UnsupportedPlatform as exc:
        return _err(501, str(exc))
    st = await asyncio.to_thread(_status_dict)
    return q.envelope(**st)


@router.get("/signals")
def sniper_signals(ticker: Optional[str] = None, limit: Optional[str] = None,
                   since: Optional[str] = None,
                   interval: Optional[str] = None):
    sup = get_supervisor().status()
    try:
        tk = _symbol(ticker, sup.get("ticker"))
    except HTTPException as exc:
        return _err(422, str(exc.detail))
    try:
        n = 100 if limit in (None, "") else int(limit)
    except ValueError:
        return _err(422, "limit must be an integer")
    if not 1 <= n <= 1000:
        return _err(422, "limit must lie in [1, 1000]")
    if interval is not None and interval not in INTERVALS:
        return _err(422, f"interval must be one of {list(INTERVALS)}")
    store = q.open_ro()
    try:
        return q.envelope(**q.list_signals(store, tk, n, since, interval))
    finally:
        if store is not None:
            store.close()


@router.get("/stats")
def sniper_stats(ticker: Optional[str] = None, rule: Optional[str] = None,
                 interval: Optional[str] = None):
    sup = get_supervisor().status()
    try:
        tk = _symbol(ticker, sup.get("ticker"))
    except HTTPException as exc:
        return _err(422, str(exc.detail))
    if rule is not None and rule not in RULES:
        return _err(422, f"rule must be one of {list(RULES)}")
    if interval is not None and interval not in INTERVALS:
        return _err(422, f"interval must be one of {list(INTERVALS)}")
    store = q.open_ro()
    try:
        return q.envelope(**q.signal_stats(store, tk, rule, interval or
                                           sup.get("interval")))
    finally:
        if store is not None:
            store.close()


@router.get("/bars")
def sniper_bars(ticker: Optional[str] = None,
                interval: Optional[str] = None):
    sup = get_supervisor().status()
    try:
        tk = _symbol(ticker, sup.get("ticker"))
    except HTTPException as exc:
        return _err(422, str(exc.detail))
    iv = interval or sup.get("interval") or "5m"
    if iv not in INTERVALS:
        return _err(422, f"interval must be one of {list(INTERVALS)}")
    store = q.open_ro()
    try:
        return q.envelope(**q.session_bars(store, tk, iv))
    finally:
        if store is not None:
            store.close()


@router.get("/log")
def sniper_log(request: Request, ticker: Optional[str] = None):
    host = request.client.host if request.client else None
    if host not in LOOPBACK:
        return _err(403, "the runner log is served to 127.0.0.1 only")
    sup = get_supervisor()
    st = sup.status()
    try:
        tk = _symbol(ticker, st.get("ticker"))
    except HTTPException as exc:
        return _err(422, str(exc.detail))
    path = str(sup.log_path(tk)) if tk else None
    return q.envelope(ticker=tk, path=path, lines=q.log_tail(path, 50))
