"""Daily cross-sectional Spearman IC and its HAC test (design A.4), over ``agent.measure_v4``.

Input is a long frame ``session, score, ret`` (one row per stock-auction). For each session the
cross-section is ranked with average ranks (the scores are ternary means: many ties) and the
session is skipped when fewer than ``min_n`` names share a non-constant score and return
(``measure_v4.spearman_ic``). The mean IC is tested with ``measure_v4.mean_test`` using the lag
``max(floor(4 (T/100)^(2/9)), h - 1)`` (overlapping holding returns), studentized circular block
bootstrap CI (B = 2000, seed from measure_v4), T and MDE. T < 60 is reported as descriptive
(``regime``), never as a discovery."""

from __future__ import annotations

from typing import Any, Dict

import pandas as pd

from agent import measure_v4 as m4


def daily_ic(df: pd.DataFrame, *, min_n: int = m4.MIN_CROSS_SECTION) -> pd.Series:
    """Series session -> IC (skipped sessions are absent)."""
    out = {}
    for session, g in df.groupby("session", sort=True):
        v = m4.spearman_ic(g["score"].reset_index(drop=True), g["ret"].reset_index(drop=True), min_n=min_n)
        if v is not None:
            out[session] = v
    return pd.Series(out, dtype=float).sort_index()


def ic_summary(df: pd.DataFrame, h: int, *, min_n: int = m4.MIN_CROSS_SECTION) -> Dict[str, Any]:
    df = df.replace([float("inf"), float("-inf")], float("nan")).dropna(subset=["score", "ret"])
    sessions = int(df["session"].nunique()) if len(df) else 0
    series = daily_ic(df, min_n=min_n) if len(df) else pd.Series(dtype=float)
    n = len(series)
    lag = max(m4.hac_lag(n), h - 1) if n else None
    out = m4.mean_test(series.to_numpy(), lag=lag)
    out.update(horizon=h, n_obs=int(len(df)), n_days_with_obs=sessions, n_days=n,
               n_days_skipped=sessions - n, min_cross_section=min_n,
               mean_cross_section=float(df.groupby("session").size().mean()) if len(df) else None)
    return out
