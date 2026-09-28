"""
routes.agent — thin HTTP layer over the Execution Agent's ledger.
================================================================================
Read-only GET endpoints (SQLite URI mode=ro, see agent/readonly.py) and one
mutation, POST /api/agent/halt with {"book": ..., "confirm": "HALT"}. The
daemon is a separate process (python -m agent.daemon); nothing here starts
or schedules it. There is no re-arm endpoint: re-arming is CLI only.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from agent import readonly

router = APIRouter(prefix="/agent", tags=["agent"])


class HaltRequest(BaseModel):
    book: str
    confirm: str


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
        return await asyncio.to_thread(readonly.halt, req.book)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
