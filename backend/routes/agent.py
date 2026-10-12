"""
routes.agent — thin HTTP layer over the Execution Agent's ledgers (v1 and,
under /agent/v2/*, /agent/review-queue, /agent/assets, /agent/pulse,
/agent/exits and /agent/meta, the Elfo DSS v2).
================================================================================
Read-only GET endpoints (SQLite URI mode=ro, see agent/readonly.py and
agent/readonly_v2.py) and two mutations: POST /api/agent/halt with
{"book": ..., "confirm": "HALT"} (v1 books) and the analyst's action on a
review item, POST /api/agent/review-queue/{id}/action (review database
only). The daemons are separate processes; nothing here starts or schedules
them. There is no re-arm endpoint: re-arming is CLI only.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from agent import readonly, readonly_v2
from agent.config import load_config_v2

router = APIRouter(prefix="/agent", tags=["agent"])


class HaltRequest(BaseModel):
    book: str
    confirm: str
    epoch: Optional[str] = None          # "v2": a book of the v2 ledger


@router.get("/status")
async def agent_status() -> Dict[str, Any]:
    return await asyncio.to_thread(readonly.status)


@router.get("/books")
async def agent_books() -> List[Dict[str, Any]]:
    return await asyncio.to_thread(readonly.books)


@router.get("/books/{book}/nav")
async def agent_nav(book: str) -> List[Dict[str, Any]]:
    if book not in ("C", "A", "B"):
        raise HTTPException(status_code=404, detail="unknown book")
    return await asyncio.to_thread(readonly.nav, book)


@router.get("/decisions")
async def agent_decisions(limit: int = Query(50, ge=1, le=1000)
                          ) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(readonly.decisions, limit)


@router.get("/llm-calls")
async def agent_llm_calls(limit: int = Query(20, ge=1, le=500)
                          ) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(readonly.llm_calls, limit)


@router.post("/halt")
async def agent_halt(req: HaltRequest) -> Dict[str, Any]:
    if req.confirm != "HALT":
        raise HTTPException(status_code=400,
                            detail='confirm must be exactly "HALT"')
    try:
        if req.epoch == "v2":
            return await asyncio.to_thread(readonly_v2.halt_v2, req.book,
                                           load_config_v2())
        return await asyncio.to_thread(readonly.halt, req.book)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ── Elfo DSS v2: read-only views and the review action ───────────────────
# Every GET reads the v2 archives with SQLite mode=ro (agent/readonly_v2.py,
# services/elfo_context.py). The only v2 mutation is the analyst's action on
# a review item; it writes the review database alone (invariant N3).


class ReviewActionRequest(BaseModel):
    action: str
    note: Optional[str] = None


def _ro_call(fn, *args, **kwargs):
    with readonly_v2.ReadOnlyV2(load_config_v2()) as ro:
        return fn(ro, *args, **kwargs)


@router.get("/v2/overview")
async def agent_v2_overview() -> Dict[str, Any]:
    return await asyncio.to_thread(_ro_call, readonly_v2.overview)


@router.get("/v2/universe")
async def agent_v2_universe(as_of: Optional[str] = None) -> Dict[str, Any]:
    return await asyncio.to_thread(_ro_call, readonly_v2.universe, as_of)


@router.get("/v2/nav")
async def agent_v2_nav() -> Dict[str, Any]:
    return await asyncio.to_thread(_ro_call, lambda ro: ro.nav())


@router.get("/review-queue")
async def agent_review_queue(status: Optional[str] = None,
                             since: Optional[str] = None
                             ) -> List[Dict[str, Any]]:
    return await asyncio.to_thread(
        _ro_call, lambda ro: ro.review_items(status=status, since=since))


@router.post("/review-queue/{item_id}/action")
async def agent_review_action(item_id: str,
                              req: ReviewActionRequest) -> Dict[str, Any]:
    from agent.review import ACTIONS, ReviewError, open_review
    if req.action not in ACTIONS:
        raise HTTPException(status_code=422, detail="action must be one of "
                            + ", ".join(sorted(ACTIONS)))

    def act():
        store = open_review(load_config_v2())
        try:
            return store.act(item_id, req.action, req.note)
        finally:
            store.close()
    try:
        return await asyncio.to_thread(act)
    except ReviewError as exc:
        code = {"not_found": 404, "expired": 409,
                "invalid_transition": 409}.get(exc.code, 422)
        raise HTTPException(status_code=code, detail={"code": exc.code,
                                                      "message": str(exc)})


@router.get("/assets/{ticker}/explain")
async def agent_asset_explain(ticker: str, as_of: Optional[str] = None,
                              book: str = "B") -> Dict[str, Any]:
    from services.elfo_context import asset_explain
    if book not in readonly_v2.BOOKS_V2:
        raise HTTPException(status_code=404, detail="unknown book")
    try:
        return await asyncio.to_thread(asset_explain, ticker.upper(),
                                       load_config_v2(), None, as_of, book)
    except KeyError as exc:
        raise HTTPException(status_code=404,
                            detail="ticker not in the v2 universe") from exc


@router.get("/pulse")
async def agent_pulse(since: Optional[str] = None) -> Dict[str, Any]:
    def view(ro):
        return {"events": ro.pulse_events(since=since),
                "runs": ro.pulse_runs(since=since),
                "calibration": ro.calibration()}
    return await asyncio.to_thread(_ro_call, view)


@router.get("/exits")
async def agent_exits(book: Optional[str] = None) -> Dict[str, Any]:
    if book is not None and book not in readonly_v2.BOOKS_V2:
        raise HTTPException(status_code=404, detail="unknown book")
    return await asyncio.to_thread(_ro_call, readonly_v2.exits_view, book)


@router.get("/meta")
async def agent_meta() -> Dict[str, Any]:
    cfg = load_config_v2()
    return await asyncio.to_thread(
        _ro_call, lambda ro: readonly_v2.meta(cfg, ro))
