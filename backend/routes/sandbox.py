"""
routes.sandbox — backtesting & portfolio sandbox (informational).

Exposes:
    GET  /api/sandbox/regimes      → quick regime probe (HMM only)
    POST /api/sandbox/backtest     → full 3-strategy backtest payload
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from services.backtester import (
    DEFAULT_BID_ASK_BPS,
    DEFAULT_COMMISSION_PER_TRADE_EUR,
    DEFAULT_GAMMA,
    DEFAULT_REBALANCE_THRESHOLD,
    DEFAULT_REFIT_EVERY,
    DEFAULT_RISK_FREE_RATE,
    DEFAULT_TRAIN_WINDOW,
    DEFAULT_WASSERSTEIN_WINDOW,
    DEFAULT_N_REGIMES,
    result_to_payload,
    run_backtest,
)
from services.markov_engine import detect_current_regime
from services.backtester import _fetch_ticker_close  # type: ignore

logger = logging.getLogger("quant.sandbox.routes")

router = APIRouter(prefix="/sandbox", tags=["sandbox"])


class BacktestRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=12)
    start_date: str = Field(..., description="YYYY-MM-DD")
    end_date: str = Field(..., description="YYYY-MM-DD")
    initial_capital: float = Field(1000.0, gt=0)
    base_gamma: float = Field(DEFAULT_GAMMA, gt=0, le=20)
    bid_ask_bps: float = Field(DEFAULT_BID_ASK_BPS, ge=0, le=200)
    commission_per_trade_eur: float = Field(DEFAULT_COMMISSION_PER_TRADE_EUR, ge=0, le=100)
    rebalance_threshold: float = Field(DEFAULT_REBALANCE_THRESHOLD, ge=0, le=1)
    n_regimes: int = Field(DEFAULT_N_REGIMES, ge=1, le=3)
    train_window: int = Field(DEFAULT_TRAIN_WINDOW, ge=120, le=1260)
    refit_every: int = Field(DEFAULT_REFIT_EVERY, ge=1, le=120)
    wasserstein_window: int = Field(DEFAULT_WASSERSTEIN_WINDOW, ge=20, le=252)
    risk_free_rate: float = Field(DEFAULT_RISK_FREE_RATE, ge=0, le=0.2)


class RegimeProbeRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=12)
    lookback_days: int = Field(504, ge=120, le=1260)
    n_states: int = Field(2, ge=1, le=3)


@router.post("/backtest")
async def endpoint_backtest(req: BacktestRequest):
    """
    Run the full 3-strategy backtest sandbox and return equity curves +
    institutional metrics + the regime path for the chart overlay.
    """
    try:
        result = run_backtest(
            ticker=req.ticker,
            start_date=req.start_date,
            end_date=req.end_date,
            initial_capital=req.initial_capital,
            base_gamma=req.base_gamma,
            bid_ask_bps=req.bid_ask_bps,
            commission_per_trade_eur=req.commission_per_trade_eur,
            rebalance_threshold=req.rebalance_threshold,
            n_regimes=req.n_regimes,
            train_window=req.train_window,
            refit_every=req.refit_every,
            wasserstein_window=req.wasserstein_window,
            risk_free_rate=req.risk_free_rate,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("[sandbox.backtest] failed")
        raise HTTPException(status_code=500, detail=f"Backtest error: {exc}") from exc

    return {"status": "ok", **result_to_payload(result)}


@router.post("/regimes")
async def endpoint_regimes(req: RegimeProbeRequest):
    """
    Quick standalone regime probe (no backtest): fits the HMM on the
    requested lookback and returns the current active state, posteriors,
    and transition matrix.
    """
    try:
        end_date = ""  # let yfinance default to "now"
        # Use lookback_days as a buffer; we reuse _fetch_ticker_close via a
        # period-based fallback by passing start/end strings.
        from datetime import datetime, timedelta, timezone
        end_dt = datetime.now(timezone.utc).date()
        start_dt = end_dt - timedelta(days=int(req.lookback_days * 1.6) + 60)
        close = _fetch_ticker_close(req.ticker, start_dt.isoformat(), end_dt.isoformat())
        close = close.iloc[-int(req.lookback_days):] if len(close) > req.lookback_days else close
        report = detect_current_regime(close, n_states=req.n_states)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("[sandbox.regimes] failed")
        raise HTTPException(status_code=500, detail=f"Regime detection error: {exc}") from exc

    return {"status": "ok", **report.to_dict()}
