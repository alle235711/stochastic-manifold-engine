"""
align.py — sparse-column-aware alignment of a (date × ticker) close matrix.
================================================================================
Extracted verbatim from services/dislocation_hunter.py (was the private
_align_closes) so the CLAUDE.md coverage rule can be reused by
services/metric_graph_service.py. dislocation_hunter.py re-exports it, so its
behaviour — and its tests — are unchanged.
"""

from __future__ import annotations

import pandas as pd


def align_closes(df: pd.DataFrame, min_coverage: float = 0.90) -> pd.DataFrame:
    """Drop sparse columns, then align remaining tickers on common dates.

    Strategy: find the column with the most non-null rows (the reference
    length — usually a liquid US equity with a full trading history). Drop
    every column whose non-null count is below `min_coverage` × that
    reference length. Only then apply dropna(how='any') to align the
    survivors on common trading days.

    Without this two-step, a single recent-IPO or illiquid foreign stock
    with a 30-day history would collapse the entire intersection to 30 rows
    (or zero, if its trading days don't overlap with anyone else's).
    """
    if df.empty:
        return df
    counts = df.count()  # non-null entries per column
    max_count = int(counts.max())
    if max_count == 0:
        return pd.DataFrame()
    threshold = max(int(min_coverage * max_count), 30)
    df = df.loc[:, counts >= threshold]
    if df.empty:
        return pd.DataFrame()
    return df.dropna(how="any")
