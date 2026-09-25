"""
market_fetch.py — Yahoo Finance download helpers shared across quant models.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

import numpy as np
import pandas as pd
import yfinance as yf

from utils.peer_resolver import resolve_yahoo


def _history_kwargs(period_days: int, as_of_date: Optional[str]) -> dict:
    """
    Shared yfinance .history() kwarg builder.

    as_of_date=None (default): EXACTLY the original "period=" call — byte-
    identical to pre-existing behavior, always anchored to "now".

    as_of_date="YYYY-MM-DD": switches to start=/end= so the fetch never sees
    data after that date — used for historical point-in-time backtesting
    (see compute_convergence's as_of_date param and the geometry models that
    feed it). end= is exclusive in yfinance, hence the +1 day.

    IMPORTANT: yfinance's period="{N}d" returns exactly N TRADING rows
    (confirmed empirically against the live SPY feed), NOT N calendar days,
    despite the "d" suffix. start= therefore over-fetches a generous
    calendar-day window (1.6x covers the ~5/7 trading-day ratio, +25 covers
    holiday clusters) — callers are expected to trim the result to the
    target row count themselves (fetch_ohlcv/fetch_aligned_closes already do
    this via their final .iloc[-lookback_days:] trim).
    """
    if as_of_date is None:
        return {"period": f"{period_days}d"}
    end_dt = pd.Timestamp(as_of_date) + pd.Timedelta(days=1)
    start_dt = pd.Timestamp(as_of_date) - pd.Timedelta(days=int(period_days * 1.6) + 25)
    return {"start": start_dt.strftime("%Y-%m-%d"), "end": end_dt.strftime("%Y-%m-%d")}


def fetch_aligned_closes(
    symbols: List[str],
    lookback_days: int,
    buffer_days: int = 60,
    min_rows: int = 60,
    as_of_date: Optional[str] = None,
) -> Tuple[pd.DataFrame, List[str], int]:
    """
    Download adjusted daily Close prices for *symbols*, align on common dates.

    Returns (aligned_close_df, labels_used, days_used).
    Raises ValueError on insufficient history.

    Callers must verify the primary anchor survived alignment via
    ``anchor_in_labels(anchor, labels)`` before running geometry models.

    as_of_date (optional, "YYYY-MM-DD"): restrict the fetch to data up to and
    including that date (no look-ahead) — for historical backtesting. None
    (default) preserves the exact current "as of now" behavior.
    """
    period_days = max(lookback_days + buffer_days, 90)
    hist_kwargs = _history_kwargs(period_days, as_of_date)
    frames: dict = {}
    labels: List[str] = []

    for sym in symbols:
        label = sym.strip().upper()
        yahoo = resolve_yahoo(label)
        try:
            df = yf.Ticker(yahoo).history(interval="1d", auto_adjust=True, **hist_kwargs)
            if df is None or df.empty:
                continue
            close = df["Close"].dropna()
            close.index = pd.to_datetime(close.index).tz_localize(None)
            if as_of_date is not None:
                close = close[close.index <= pd.Timestamp(as_of_date)]
            if len(close) < max(min_rows // 2, 10):
                continue
            frames[label] = close
            labels.append(label)
        except Exception:
            continue

    if len(frames) < 3:
        raise ValueError(
            f"Could not fetch at least 3 symbols with valid history (got {len(frames)})."
        )

    aligned = pd.DataFrame(frames).dropna(how="any")
    if len(aligned) < min_rows:
        raise ValueError(
            f"Insufficient aligned history: {len(aligned)} rows after dropna, need ≥ {min_rows}."
        )

    if len(aligned) > lookback_days:
        aligned = aligned.iloc[-lookback_days:]

    return aligned, labels, len(aligned)


def fetch_ohlcv(
    ticker: str,
    lookback_days: int,
    buffer_days: int = 30,
    as_of_date: Optional[str] = None,
) -> Tuple[pd.DataFrame, int]:
    """Single-ticker OHLCV; returns (df, days_used).

    as_of_date (optional, "YYYY-MM-DD"): restrict the fetch to data up to and
    including that date (no look-ahead) — for historical backtesting. None
    (default) preserves the exact current "as of now" behavior.
    """
    period_days = max(lookback_days + buffer_days, 90)
    hist_kwargs = _history_kwargs(period_days, as_of_date)
    yahoo = resolve_yahoo(ticker)
    df = yf.Ticker(yahoo).history(interval="1d", auto_adjust=True, **hist_kwargs)
    if df is None or df.empty:
        raise ValueError(f"No OHLCV data for {ticker.upper()}.")
    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
    df.index = pd.to_datetime(df.index).tz_localize(None)
    if as_of_date is not None:
        df = df[df.index <= pd.Timestamp(as_of_date)]
    if len(df) < 30:
        raise ValueError(f"Insufficient OHLCV history for {ticker.upper()}: {len(df)} rows.")
    if len(df) > lookback_days:
        df = df.iloc[-lookback_days:]
    return df, len(df)


def log_returns(close: pd.DataFrame) -> pd.DataFrame:
    return np.log(close / close.shift(1)).dropna(how="any")
