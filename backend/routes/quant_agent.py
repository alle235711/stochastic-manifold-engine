"""
routes.quant_agent — Gemini-powered Senior Quant Researcher endpoint.

Wired with the M3 Topological Screener context auto-injected on every call.
Strictly INFORMATIONAL — the agent must not derive position sizes or order
intents from the screener block (enforced via SYSTEM_INSTRUCTION).
"""

from __future__ import annotations

import json
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from services.backtester import DEFAULT_COMMISSION_PER_TRADE_EUR
from services.quant_agent import quant_agent

logger = logging.getLogger("quant.agent.routes")

router = APIRouter(prefix="/quant-agent", tags=["quant-agent"])


class AnalyzeRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=12)
    query: str = Field(..., min_length=4, max_length=2000)
    lookback_days: int = Field(252, ge=60, le=1260)
    session_id: Optional[str] = None
    backtest: Optional[dict] = Field(
        None,
        description="Optional backtest payload from /api/sandbox/backtest. "
                    "When present the agent enters Risk Manager mode.",
    )
    tier_c: Optional[dict] = Field(
        None,
        description="Optional Tier C validation result from /api/screener/tier-c "
                    "for this session (included in M3 LLM context when present).",
    )


class SystemicAnalyzeRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=12)
    query: str = Field(..., min_length=4, max_length=2000)
    horizon: str = Field("medium", pattern="^(short|medium|long)$")
    days: int = Field(90, ge=30, le=365)
    lookback_days: int = Field(252, ge=60, le=1260)
    include_backtest: bool = True


class AdvisorRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=12)
    query: Optional[str] = Field(
        None,
        description="Optional specific question (no length limit). When "
                    "omitted, a default request for concrete operational "
                    "levels (sized to capital_eur) is used.",
    )
    capital_eur: Optional[float] = Field(
        None,
        gt=0,
        le=1_000_000,
        description="Trading capital in EUR to calibrate position size and "
                    "level realism against (default ~1000 EUR if omitted).",
    )
    horizon: str = Field("medium", pattern="^(short|medium|long)$")
    days: int = Field(90, ge=30, le=365)
    lookback_days: int = Field(252, ge=60, le=1260)
    tier_c: Optional[dict] = Field(
        None,
        description="Optional Tier C validation result from /api/screener/tier-c "
                    "for this session (included in the systemic context when present).",
    )
    include_rd_models: bool = Field(
        False,
        description="Opt-in: include the 5 experimental R&D geometry models "
                    "(Clique/Sheaf/Affine/Hodge/Quantum). Off by default — "
                    "slower and voluminous; the user enables it explicitly "
                    "from the UI for a deeper analysis.",
    )
    commission_per_trade_eur: Optional[float] = Field(
        None,
        ge=0,
        le=100,
        description="Override the sandbox backtest's flat per-order commission "
                    "(default services.backtester.DEFAULT_COMMISSION_PER_TRADE_EUR "
                    "when omitted) — reflects the user's actual broker cost, e.g. "
                    "0 EUR while inside a free-order package.",
    )
    sentiment_index: float = Field(
        0.0,
        ge=-1.0,
        le=1.0,
        description="Collective sentiment ψ ∈ [-1, 1] applied to the unified "
                    "predictive engine's ParameterField (-1 panic, 0 neutral, "
                    "+1 exuberance). ψ ≠ 0 makes the analysis a counterfactual "
                    "scenario: it is flagged as such in the context and is NOT "
                    "logged to the empirical advisor journal.",
    )


@router.get("/status")
async def agent_status():
    """Lightweight probe for the frontend to detect agent availability."""
    return {
        "configured": quant_agent.configured,
        "model": quant_agent.model,
        "default_commission_per_trade_eur": DEFAULT_COMMISSION_PER_TRADE_EUR,
    }


@router.post("/analyze")
async def analyze(req: AnalyzeRequest):
    """
    Build the live mathematical state (Module 3 screener context auto-included)
    and ask Gemini for a topological commentary.
    """
    if not quant_agent.configured:
        raise HTTPException(
            status_code=503,
            detail="Quant agent is not configured. GEMINI_API_KEY missing.",
        )
    try:
        return await quant_agent.analyze(
            ticker=req.ticker,
            query=req.query,
            lookback_days=req.lookback_days,
            session_id=req.session_id,
            backtest=req.backtest,
            tier_c=req.tier_c,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("[quant-agent] analyze failed")
        raise HTTPException(status_code=500, detail=f"Agent error: {exc}") from exc


@router.post("/stream")
async def analyze_stream(req: AnalyzeRequest):
    """
    Server-Sent Events stream of the agent's response. Emits typed JSON
    events (`context`, `delta`, `done`, `error`) over the SSE channel so
    the frontend can render Gemini tokens as they arrive.
    """
    if not quant_agent.configured:
        raise HTTPException(
            status_code=503,
            detail="Quant agent is not configured. GEMINI_API_KEY missing.",
        )

    async def event_source():
        try:
            async for event in quant_agent.analyze_stream(
                ticker=req.ticker,
                query=req.query,
                lookback_days=req.lookback_days,
                session_id=req.session_id,
                backtest=req.backtest,
                tier_c=req.tier_c,
            ):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as exc:
            logger.exception("[quant-agent] stream failed")
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post("/systemic-analysis")
async def systemic_analysis(req: SystemicAnalyzeRequest):
    """
    Systemic Oraculum — aggregates snapshots from every quantitative engine
    (screener, convergence, predictive PDE, walk-forward backtest, regime)
    and asks Gemini to analyze cross-module signal convergence.
    """
    if not quant_agent.configured:
        raise HTTPException(
            status_code=503,
            detail="Quant agent is not configured. GEMINI_API_KEY missing.",
        )
    try:
        return await quant_agent.systemic_analyze(
            ticker=req.ticker,
            query=req.query,
            horizon=req.horizon,
            days=req.days,
            lookback_days=req.lookback_days,
            include_backtest=req.include_backtest,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("[oraculum] systemic-analysis failed")
        raise HTTPException(status_code=500, detail=f"Oraculum error: {exc}") from exc


@router.post("/advisor")
async def advisor(req: AdvisorRequest):
    """
    Server-Sent Events stream of the Quant Advisor's response.

    Aggregates the FULL systemic context (geometry/convergence, screener
    M0-M2 + optional Tier C, unified predictive engine, support-probability
    matrix, HMM regime, 3-strategy sandbox backtest, Ensemble SDE forecast,
    pure technical pivot levels, and configured risk-alert rules) for one
    ticker, plus the 5 experimental R&D geometry models when
    `include_rd_models=True`, and asks Gemini to evaluate it for a ~1000 EUR
    retail account using limit buy + take-profit orders. Separate endpoint
    from /systemic-analysis — opts into support_matrix/sandbox_backtest/
    rd_models that /systemic-analysis does not request by default.
    """
    if not quant_agent.configured:
        raise HTTPException(
            status_code=503,
            detail="Quant agent is not configured. GEMINI_API_KEY missing.",
        )

    async def event_source():
        try:
            async for event in quant_agent.advisor_stream(
                ticker=req.ticker,
                query=req.query,
                capital_eur=req.capital_eur,
                horizon=req.horizon,
                days=req.days,
                lookback_days=req.lookback_days,
                tier_c=req.tier_c,
                include_rd_models=req.include_rd_models,
                commission_per_trade_eur=req.commission_per_trade_eur,
                sentiment_index=req.sentiment_index,
            ):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as exc:
            logger.exception("[quant-agent] advisor stream failed")
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)})}\n\n"

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
