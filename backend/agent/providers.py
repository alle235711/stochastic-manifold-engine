"""
agent/providers.py — market data for the cycle (injectable).
================================================================================
FrameProvider serves daily OHLCV frames and the EURUSD close series truncated
at as_of and ASSERTS that no bar after as_of is ever returned (the replay's
HistoricalProvider is a FrameProvider over the cached history). YahooProvider
fetches the live data (yfinance, auto-adjusted OHLCV) and serves it the same
way. Frames: DatetimeIndex (naive, normalised), columns Open, High, Low,
Close, Volume.
"""

from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional, Sequence

import pandas as pd

from models.allocation.costs import fx_rate_on

COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


def _ts(x) -> pd.Timestamp:
    return pd.Timestamp(x).normalize()


class FrameProvider:
    """In-memory frames served up to as_of (no look-ahead, asserted)."""

    def __init__(self, frames: Dict[str, pd.DataFrame],
                 eurusd: Optional[pd.Series] = None):
        self.frames = {s: f.sort_index()[COLUMNS] for s, f in frames.items()}
        self.eurusd_series = None if eurusd is None else \
            eurusd.sort_index().dropna()

    def bars(self, symbols: Sequence[str], as_of) -> Dict[str,
                                                          pd.DataFrame]:
        cut = _ts(as_of)
        out = {}
        for s in symbols:
            f = self.frames.get(s)
            if f is None:
                continue
            f = f.loc[f.index <= cut]
            assert f.empty or f.index.max() <= cut, "look-ahead bar"
            out[s] = f
        return out

    def eurusd(self, as_of) -> Optional[float]:
        if self.eurusd_series is None or self.eurusd_series.empty:
            return None
        s = self.eurusd_series
        return fx_rate_on(_ts(as_of).date(),
                          [d.date() for d in s.index], list(s.values))

    def sessions(self, symbols: Sequence[str]) -> List[date]:
        """Dates on which every symbol has a bar (replay calendar)."""
        idx = None
        for s in symbols:
            i = self.frames[s].index
            idx = i if idx is None else idx.intersection(i)
        return [d.date() for d in (idx.sort_values() if idx is not None
                                   else [])]


class YahooProvider(FrameProvider):
    """Live provider: fetches once per cycle, then behaves as FrameProvider."""

    def __init__(self, lookback_days: int = 1700):
        super().__init__({})
        self.lookback_days = int(lookback_days)

    def refresh(self, symbols: Sequence[str], fx_symbol: str = "EURUSD=X"
                ) -> None:
        from utils.market_fetch import fetch_ohlcv
        frames = {}
        for s in symbols:
            df, _n = fetch_ohlcv(s, lookback_days=self.lookback_days,
                                 buffer_days=30)
            df.index = pd.to_datetime(df.index).normalize()
            frames[s] = df
        fx, _n = fetch_ohlcv(fx_symbol, lookback_days=400, buffer_days=30)
        fx.index = pd.to_datetime(fx.index).normalize()
        self.frames = {s: f.sort_index()[COLUMNS] for s, f in frames.items()}
        self.eurusd_series = fx["Close"].sort_index().dropna()
