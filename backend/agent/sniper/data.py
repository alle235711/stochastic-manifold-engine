"""
agent/sniper/data.py — intraday bars of the sniper (download, store, serve).
================================================================================
Download: one yf.download batch (target + peers) per interval through the
injectable fetcher of agent.data.market_cache (fetch_with_retry: three
attempts, backoff 1/2/4 s, only the missing symbols retried). Normalisation:
index to UTC, duplicates dropped, only bars starting inside the regular
session (09:30 to the session close, early closes from agent.nyse),
bar_end = min(start + interval, session close).

Closed-bar rule: a bar is stored only when bar_end <= now - grace (the bar
in progress, which yfinance also returns, is dropped). Stored bars are kept,
so the local history grows past Yahoo's 60-session window (design S2).

yfinance depth (verified 2026-10-01, design §13): period="60d" returns the
last 60 SESSIONS at 15m and 5m; start/end requests must lie within the last
60 CALENDAR days, so the backfill always uses period=.

Providers serve closed bars as of `now` with the anti look-ahead assertion
of CacheProvider.intraday: StoreBarProvider (live, reads the store after a
refresh) and FrozenBarProvider (replay, the whole frozen history in memory
plus a horizon).
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from agent.data.market_cache import (
    day_close, fetch_with_retry, yahoo_symbol, yf_fetcher,
)
from agent.nyse import NY, is_session, session_close
from agent.sniper.clock import fmt, utc
from agent.sniper.store import COLUMNS, SniperStore, bars_frame

Fetcher = Callable[..., pd.DataFrame]


def to_bars(df: pd.DataFrame, minutes: int) -> pd.DataFrame:
    """yfinance frame -> UTC-indexed regular-session bars + bar_end."""
    if df is None or df.empty:
        return pd.DataFrame(columns=COLUMNS + ["bar_end"])
    idx = pd.to_datetime(df.index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    out = df[[c for c in COLUMNS if c in df.columns]].copy()
    out.index = idx
    out = out.loc[~out.index.duplicated(keep="last")].sort_index()
    out = out.dropna(subset=["Close"])
    keep, ends = [], []
    for s in out.index:
        ny = s.tz_convert(NY)
        d = ny.date()
        if not is_session(d):
            keep.append(False)
            ends.append(pd.NaT)
            continue
        op = utc(datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY))
        cl = utc(session_close(d))
        ok = op <= s < cl and ((s - op).total_seconds() % (60 * minutes)
                               == 0)
        keep.append(ok)
        ends.append(min(s + pd.Timedelta(minutes=minutes), cl) if ok
                    else pd.NaT)
    out["bar_end"] = ends
    return out.loc[keep]


def closed(df: pd.DataFrame, now, grace: timedelta) -> pd.DataFrame:
    """Rows whose bar_end <= now - grace."""
    if df.empty:
        return df
    return df.loc[df["bar_end"] <= utc(now) - pd.Timedelta(grace)]


def download(tickers: Sequence[str], interval: str, period: str,
             fetcher: Fetcher = yf_fetcher,
             sleep: Callable[[float], None] = time.sleep
             ) -> Tuple[Dict[str, pd.DataFrame], List[str]]:
    """{ticker: raw frame} of one batch, and the tickers never served."""
    ymap = {yahoo_symbol(t): t for t in tickers}
    got, lost = fetch_with_retry(fetcher, list(ymap), sleep=sleep,
                                 period=period, interval=interval)
    return {ymap[y]: df for y, df in got.items()}, [ymap[y] for y in lost]


def refresh_bars(store: SniperStore, tickers: Sequence[str], interval: str,
                 minutes: int, now, period: str, grace: timedelta,
                 fetcher: Fetcher = yf_fetcher,
                 sleep: Callable[[float], None] = time.sleep
                 ) -> Dict[str, Any]:
    """Download, normalise and store the closed bars of `tickers`."""
    t0 = time.monotonic()
    raw, missing = download(tickers, interval, period, fetcher, sleep)
    rows, newest = 0, None
    for t, df in raw.items():
        b = closed(to_bars(df, minutes), now, grace)
        rows += store.put_bars(t, interval, b)
        if not b.empty:
            e = b["bar_end"].max()
            newest = e if newest is None else max(newest, e)
    return {"interval": interval, "tickers": len(tickers),
            "missing": missing, "rows": rows,
            "newest_bar_end": None if newest is None else fmt(newest),
            "seconds": round(time.monotonic() - t0, 3)}


def refresh_fx(store: SniperStore, fx_symbol: str, now, grace: timedelta,
               period: str = "6mo", fetcher: Fetcher = yf_fetcher,
               sleep: Callable[[float], None] = time.sleep
               ) -> Dict[str, Any]:
    """Daily EURUSD closes of closed days (day close + grace <= now)."""
    got, lost = fetch_with_retry(fetcher, [fx_symbol], sleep=sleep,
                                 period=period, interval="1d")
    rates: Dict[str, float] = {}
    df = got.get(fx_symbol)
    if df is not None:
        idx = pd.to_datetime(df.index)
        if idx.tz is not None:
            idx = idx.tz_convert(NY).tz_localize(None)
        for d, c in zip(idx.normalize(), df["Close"].to_numpy(dtype=float)):
            if not np.isfinite(c) or c <= 0:
                continue
            if pd.Timestamp(day_close(d)) + pd.Timedelta(grace) <= \
                    pd.Timestamp(now):
                rates[str(d.date())] = float(c)
    store.put_fx(rates)
    return {"fx": fx_symbol, "rows": len(rates), "missing": lost}


# ── providers ────────────────────────────────────────────────────────────
class StoreBarProvider:
    """Closed bars (bar_end <= now - grace) from the store."""

    def __init__(self, store: SniperStore, grace: timedelta):
        self.store = store
        self.grace = pd.Timedelta(grace)

    def bars(self, ticker: str, interval: str, now,
             since_utc: Optional[str] = None) -> pd.DataFrame:
        until = utc(now) - self.grace
        df = self.store.bars(ticker, interval, since_utc, fmt(until))
        assert df.empty or df["bar_end"].max() <= until, \
            "look-ahead intraday bar"
        return df


class FrozenBarProvider(StoreBarProvider):
    """Replay provider over a frozen history: nothing after `horizon`, no
    bar with bar_end > now - grace (AssertionError otherwise)."""

    def __init__(self, store: SniperStore, grace: timedelta,
                 keys: Sequence[Tuple[str, str]], horizon):
        super().__init__(store, grace)
        self.horizon = utc(horizon)
        self.frames = {k: store.bars(*k) for k in keys}

    def bars(self, ticker, interval, now, since_utc=None):
        now = utc(now)
        assert now <= self.horizon, "request past the replay horizon"
        df = self.frames.get((ticker, interval))
        if df is None or df.empty:
            return bars_frame([])
        until = now - self.grace
        ends = df["bar_end"]
        hi = int(ends.searchsorted(until, side="right"))
        lo = 0 if since_utc is None else int(
            ends.searchsorted(pd.Timestamp(since_utc).tz_localize("UTC"),
                              side="right"))
        out = df.iloc[lo:hi]
        assert out.empty or out["bar_end"].max() <= until, \
            "look-ahead intraday bar"
        return out
