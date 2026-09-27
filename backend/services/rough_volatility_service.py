"""
services.rough_volatility_service — OHLCV plumbing for the rough-volatility
analysis.
================================================================================
Fetches a single ticker's daily OHLC (yfinance, auto-adjusted, via
utils.market_fetch.fetch_ohlcv) and hands O/H/L/C to the pure
models.rough_volatility.run_rough_volatility. All math lives in models/; this
layer only does I/O.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import numpy as np

from models.rough_volatility import TOP_KEYS, run_rough_volatility
from utils.market_fetch import fetch_ohlcv

logger = logging.getLogger("quant.rough_volatility")

DEFAULT_LOOKBACK_DAYS = 1260


def _degraded(reason: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {k: None for k in TOP_KEYS}
    out.update({"status": "degraded", "reason": reason,
                "warnings": [reason], "caveats": []})
    return out


def run_rough_volatility_for_ticker(
    ticker: str,
    *,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    as_of_date: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Fetch daily OHLC and run the rough-volatility analysis."""
    sym = (ticker or "").strip().upper()
    try:
        df, _used = fetch_ohlcv(sym, lookback_days=lookback_days,
                                buffer_days=30, as_of_date=as_of_date)
    except Exception as exc:                          # bad ticker / no data
        logger.debug("[rough_vol] fetch failed for %s: %s", sym, exc)
        result = _degraded(f"fetch failed for {sym}: {exc}")
        result["meta"] = {"ticker": sym, "lookback_days": int(lookback_days),
                          "as_of_date": as_of_date}
        return result

    cols = [df[c].to_numpy(dtype=np.float64)
            for c in ("Open", "High", "Low", "Close")]
    result = run_rough_volatility(*cols, params=params)
    result["meta"] = {
        "ticker": sym,
        "lookback_days": int(lookback_days),
        "n_days": int(len(df)),
        "as_of_date": as_of_date,
        "dates": [d.strftime("%Y-%m-%d") for d in df.index],
    }
    return result
