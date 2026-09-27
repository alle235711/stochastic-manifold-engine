"""
services.metric_graph_service — OHLCV plumbing for the metric-graph spectrum.
================================================================================
Fetches per-symbol OHLCV (yfinance, auto_adjust — via utils.market_fetch),
aligns the closes on common dates using the CLAUDE.md sparse-coverage rule
(utils.align.align_closes, min_coverage=0.90) BEFORE dropping NaNs, then hands
the aligned log-returns + High/Low/Close to the pure
models.metric_graph.run_metric_graph_spectrum. All math lives in models/; this
layer only does I/O and alignment.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from models.metric_graph import run_metric_graph_spectrum
from utils.align import align_closes
from utils.market_fetch import fetch_ohlcv

logger = logging.getLogger("quant.metric_graph")

_MIN_ASSETS = 5
_MIN_ROWS = 61          # need T >= 60 log-returns → >= 61 aligned closes


def _degraded(reason: str) -> Dict[str, Any]:
    return {"status": "degraded", "reason": reason, "warnings": [reason],
            "graph": None, "potential": None, "spectrum": None, "modes": []}


def run_metric_graph_analysis(
    symbols: List[str],
    *,
    lookback_days: int = 252,
    as_of_date: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Fetch, align (90% coverage) and run the metric-graph spectrum."""
    syms = [s.strip().upper() for s in symbols if s and s.strip()]
    frames: Dict[str, pd.DataFrame] = {}
    for sym in syms:
        try:
            df, _used = fetch_ohlcv(sym, lookback_days=lookback_days,
                                    buffer_days=30, as_of_date=as_of_date)
            frames[sym] = df
        except Exception as exc:                       # bad ticker / no data
            logger.debug("[metric-graph] fetch failed for %s: %s", sym, exc)
    if len(frames) < _MIN_ASSETS:
        return _degraded(f"only {len(frames)} symbols fetched (need >= {_MIN_ASSETS})")

    # Coverage rule FIRST (drop sparse columns), then align on common dates.
    closes = pd.DataFrame({s: frames[s]["Close"] for s in frames}).sort_index()
    closes = align_closes(closes, min_coverage=0.90)
    if closes.shape[1] < _MIN_ASSETS:
        return _degraded(f"only {closes.shape[1]} symbols survived coverage/alignment")
    if closes.shape[0] < _MIN_ROWS:
        return _degraded(f"only {closes.shape[0]} aligned rows (need >= {_MIN_ROWS})")

    kept = list(closes.columns)
    dates = closes.index
    high = pd.DataFrame({s: frames[s]["High"] for s in kept}).reindex(dates)[kept]
    low = pd.DataFrame({s: frames[s]["Low"] for s in kept}).reindex(dates)[kept]

    returns = np.log(closes / closes.shift(1)).dropna(how="any")
    r_dates = returns.index
    ret = returns.to_numpy(dtype=np.float64)
    hi = high.loc[r_dates].to_numpy(dtype=np.float64)
    lo = low.loc[r_dates].to_numpy(dtype=np.float64)
    cl = closes.loc[r_dates].to_numpy(dtype=np.float64)

    result = run_metric_graph_spectrum(ret, hi, lo, cl, labels=kept, params=params)
    result.setdefault("meta", {})
    result["meta"].update({
        "symbols_requested": syms,
        "symbols_used": kept,
        "lookback_days": int(lookback_days),
        "n_rows": int(ret.shape[0]),
        "as_of_date": as_of_date,
    })
    return result
