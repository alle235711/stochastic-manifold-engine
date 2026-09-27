"""
services.wavelet_service — OHLCV plumbing for the Morlet CWT analysis.
================================================================================
Fetches a single ticker's OHLCV (yfinance, Close already adjusted, via
utils.market_fetch.fetch_ohlcv), forms log-returns, and hands them to the pure
models.wavelet_transform.run_wavelet_analysis. All math lives in models/; this
layer only does I/O.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import numpy as np

from models.wavelet_transform import run_wavelet_analysis
from utils.market_fetch import fetch_ohlcv

logger = logging.getLogger("quant.wavelet")

DEFAULT_LOOKBACK_DAYS = 504
_MIN_POINTS = 128


def _degraded(reason: str) -> Dict[str, Any]:
    return {"status": "degraded", "reason": reason, "warnings": [reason],
            "scales": None, "periods": None, "power": None, "ridges": [],
            "diagnostics": None, "caveats": []}


def run_wavelet_for_ticker(
    ticker: str,
    *,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    as_of_date: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Fetch OHLCV, compute log-returns, and run the wavelet analysis."""
    sym = (ticker or "").strip().upper()
    try:
        df, _used = fetch_ohlcv(sym, lookback_days=lookback_days,
                                buffer_days=30, as_of_date=as_of_date)
    except Exception as exc:                          # bad ticker / no data
        logger.debug("[wavelet] fetch failed for %s: %s", sym, exc)
        return _degraded(f"fetch failed for {sym}: {exc}")

    close = df["Close"].to_numpy(dtype=np.float64)
    log_ret = np.diff(np.log(close))                      # log-returns
    if log_ret.size < _MIN_POINTS:
        return _degraded(
            f"only {log_ret.size} returns for {sym} (need >= {_MIN_POINTS})")

    result = run_wavelet_analysis(log_ret, dt=1.0, params=params)
    result.setdefault("meta", {})
    result["meta"].update({
        "ticker": sym,
        "lookback_days": int(lookback_days),
        "n_returns": int(log_ret.size),
        "as_of_date": as_of_date,
    })
    return result
