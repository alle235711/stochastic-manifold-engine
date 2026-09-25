"""
services.screener.basket
=========================
Default ticker basket for the Topological Quant Screener + robust data fetch
with deterministic JSON fallback for sandbox environments where yfinance is
blocked or rate-limited.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import yfinance as yf

logger = logging.getLogger("quant.screener.basket")

# ---------------------------------------------------------------------------
# Default hardcoded basket
# ---------------------------------------------------------------------------
# High-vol / retail-favorite names explicitly requested by the user, alongside
# a small set of large-cap anchors so the cross-sectional point cloud is not
# degenerate.
DEFAULT_BASKET: List[str] = [
    # Explicit user requirements (high-beta / retail-oriented)
    "PLTR", "SOFI", "MARA", "RIOT", "SOXL", "TQQQ", "SPY",
    # Large-cap anchors for cross-sectional context
    "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA",
    "QQQ", "IWM",
]

# JSON fallback file (deterministic synthetic close series)
_FALLBACK_PATH = Path(__file__).parent / "fallback_data.json"

# Minimum rows required after alignment for downstream TDA to be meaningful.
MIN_ROWS_DEFAULT = 120
# Minimum number of tickers that must survive alignment.
MIN_TICKERS_DEFAULT = 5


def _normalize_basket(basket: List[str] | None) -> List[str]:
    if not basket:
        return list(DEFAULT_BASKET)
    seen: set[str] = set()
    out: List[str] = []
    for s in basket:
        if not s:
            continue
        sym = str(s).strip().upper()
        if sym and sym not in seen:
            seen.add(sym)
            out.append(sym)
    return out or list(DEFAULT_BASKET)


def _try_yfinance(
    symbols: List[str], lookback_days: int, as_of_date: Optional[str] = None,
) -> Tuple[pd.DataFrame, List[str]]:
    """
    Attempt a single bulk-history download from Yahoo Finance.
    Returns (close_df, labels_used). Raises on any failure / empty payload.

    as_of_date (optional, "YYYY-MM-DD"): restrict the fetch to data up to and
    including that date (no look-ahead) — for historical backtesting. None
    (default) preserves the exact current "as of now" behavior.

    IMPORTANT: yfinance's period="{N}d" returns exactly N TRADING rows, not N
    calendar days (confirmed empirically, see utils/market_fetch.py). The
    as_of_date branch over-fetches a generous calendar-day window via
    start=/end= (1.6x covers the ~5/7 trading-day ratio, +25 covers holiday
    clusters) then trims to the last period_days rows below — matching the
    period= path's row-count semantics exactly.
    """
    period_days = max(lookback_days + 60, 180)
    if as_of_date is None:
        hist_kwargs = {"period": f"{period_days}d"}
    else:
        end_dt = pd.Timestamp(as_of_date) + pd.Timedelta(days=1)
        start_dt = pd.Timestamp(as_of_date) - pd.Timedelta(days=int(period_days * 1.6) + 25)
        hist_kwargs = {"start": start_dt.strftime("%Y-%m-%d"), "end": end_dt.strftime("%Y-%m-%d")}
    frames: Dict[str, pd.Series] = {}

    for sym in symbols:
        try:
            tk = yf.Ticker(sym)
            df = tk.history(interval="1d", auto_adjust=True, **hist_kwargs)
            if df is None or df.empty:
                continue
            close = df["Close"].dropna()
            close.index = pd.to_datetime(close.index).tz_localize(None)
            if as_of_date is not None:
                close = close[close.index <= pd.Timestamp(as_of_date)]
                if len(close) > period_days:
                    close = close.iloc[-period_days:]
            if len(close) < 30:
                continue
            frames[sym] = close
        except Exception as exc:
            logger.warning("[screener.basket] yfinance failed for %s: %s", sym, exc)
            continue

    if not frames:
        raise RuntimeError("yfinance returned no usable history for any symbol")

    aligned = pd.DataFrame(frames).dropna(how="any")
    if aligned.empty:
        raise RuntimeError("yfinance series did not align on any common date")

    if len(aligned) > lookback_days:
        aligned = aligned.iloc[-lookback_days:]

    return aligned, list(aligned.columns)


def load_fallback_basket(symbols: List[str], lookback_days: int) -> Tuple[pd.DataFrame, List[str]]:
    """
    Load the deterministic JSON fallback basket and trim to the requested
    symbols + lookback_days. Synthesizes any missing symbol from a seeded
    geometric Brownian motion so the math pipeline still has a full point
    cloud even when running fully offline.
    """
    payload: Dict[str, List[Dict[str, float]]] = {}
    if _FALLBACK_PATH.exists():
        try:
            with _FALLBACK_PATH.open("r") as fh:
                payload = json.load(fh)
        except Exception as exc:
            logger.warning("[screener.basket] fallback JSON unreadable: %s", exc)
            payload = {}

    # Build a date index from the longest series in payload, or synthesize one.
    dates: pd.DatetimeIndex
    if payload:
        max_series = max(payload.values(), key=len)
        dates = pd.to_datetime([pt["date"] for pt in max_series])
    else:
        dates = pd.bdate_range(end=pd.Timestamp.today().normalize(), periods=lookback_days + 60)

    frames: Dict[str, pd.Series] = {}
    rng = np.random.default_rng(20260201)

    for sym in symbols:
        series_pts = payload.get(sym)
        if series_pts:
            idx = pd.to_datetime([pt["date"] for pt in series_pts])
            vals = np.array([pt["close"] for pt in series_pts], dtype=np.float64)
            frames[sym] = pd.Series(vals, index=idx)
        else:
            # Synthesize a GBM with symbol-stable seed so output is deterministic.
            seed = abs(hash(sym)) % (2**32)
            local_rng = np.random.default_rng(seed)
            mu = 0.08 / 252.0
            sigma = (0.18 + 0.05 * (seed % 7)) / np.sqrt(252.0)
            shocks = local_rng.normal(mu, sigma, size=len(dates))
            path = 50.0 * np.exp(np.cumsum(shocks))
            frames[sym] = pd.Series(path, index=dates)

    aligned = pd.DataFrame(frames).dropna(how="any")
    if len(aligned) > lookback_days:
        aligned = aligned.iloc[-lookback_days:]
    return aligned, list(aligned.columns)


def fetch_basket_closes(
    basket: List[str] | None = None,
    lookback_days: int = 252,
    *,
    allow_fallback: bool = True,
    as_of_date: Optional[str] = None,
) -> Dict[str, object]:
    """
    Fetch aligned close prices for the screener basket.

    Order of attempts:
      1. yfinance live (bulk per-ticker history)
      2. Deterministic JSON fallback (if allow_fallback)

    Returns a dict with:
        closes:        pd.DataFrame  (T × N, columns = labels)
        labels:        List[str]
        rows:          int
        data_source:   "live" | "synthetic_fallback"
        requested:     List[str]    (normalized request basket)
        dropped:       List[str]    (requested but missing in aligned frame)

    as_of_date (optional, "YYYY-MM-DD"): restrict the fetch to data up to and
    including that date (no look-ahead) — for historical backtesting. None
    (default) preserves the exact current "as of now" behavior. Note: when
    as_of_date is set and the live fetch fails, the fallback basket is NOT
    date-aware (it's a static synthetic/cached series) — this is acceptable
    since the fallback path is informational only and is flagged via
    data_source="synthetic_fallback" either way.
    """
    requested = _normalize_basket(basket)

    data_source = "live"
    closes: pd.DataFrame
    labels: List[str]
    try:
        closes, labels = _try_yfinance(requested, lookback_days, as_of_date=as_of_date)
    except Exception as exc:
        if not allow_fallback:
            raise
        logger.warning("[screener.basket] live fetch failed (%s) → synthetic fallback", exc)
        closes, labels = load_fallback_basket(requested, lookback_days)
        data_source = "synthetic_fallback"

    dropped = [s for s in requested if s not in labels]

    return {
        "closes": closes,
        "labels": labels,
        "rows": int(len(closes)),
        "data_source": data_source,
        "requested": requested,
        "dropped": dropped,
    }
