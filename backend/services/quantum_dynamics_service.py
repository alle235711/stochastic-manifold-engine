"""
services.quantum_dynamics_service — OHLCV plumbing for the quantum dynamics.
================================================================================
Reuses the metric-graph fetch/alignment (load_metric_graph_inputs: yfinance
OHLCV, 90% coverage rule before dropping NaNs, aligned log-returns +
High/Low/Close) and hands the arrays to the pure
models.quantum_dynamics.run_quantum_dynamics. The default lookback of 756
trading days covers the 252-day calibration plus 504 days of dynamics. All
math lives in models/; this layer only does I/O.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from models.quantum_dynamics import degraded_payload, run_quantum_dynamics
from services.metric_graph_service import load_metric_graph_inputs

DEFAULT_LOOKBACK_DAYS = 756          # 252 calibration + 504 dynamics


def run_quantum_dynamics_analysis(
    symbols: List[str],
    *,
    lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    as_of_date: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Fetch, align (90% coverage) and run the quantum dynamics."""
    inp = load_metric_graph_inputs(symbols, lookback_days, as_of_date)
    if inp.get("status") == "degraded":
        return degraded_payload(inp["reason"])

    result = run_quantum_dynamics(
        inp["returns"], inp["high"], inp["low"], inp["close"],
        labels=inp["labels"], params=params)
    result["meta"] = dict(result.get("meta") or {})
    result["meta"].update({
        "symbols_requested": inp["symbols_requested"],
        "symbols_used": inp["symbols_used"],
        "lookback_days": inp["lookback_days"],
        "n_rows": inp["n_rows"],
        "as_of_date": inp["as_of_date"],
    })
    return result
