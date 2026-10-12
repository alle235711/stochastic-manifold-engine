"""
agent/providers.py — market data for the cycle (injectable).
================================================================================
FrameProvider serves daily OHLCV frames and the EURUSD close series truncated
at as_of and raises LookAheadError if a bar after as_of would be returned.
YahooProvider fetches the live data (yfinance, auto-adjusted OHLCV) and
serves it the same way. HistoricalProvider (replay) is a FrameProvider over
a frozen snapshot on disk: bars.csv (long format) + eurusd.csv + meta.json
in a directory named by the snapshot id, the SHA-256 of the two CSV files
(verified at load). Floats are written with 17 significant digits, so a
snapshot round-trips exactly.
Frames: DatetimeIndex (naive, normalised), columns Open, High, Low, Close,
Volume.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pandas as pd

from models.allocation.costs import fx_rate_on

COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


class LookAheadError(AssertionError):
    """Anti look-ahead guard: a bar after the requested time, or a request
    past a replay horizon. An explicit raise, not an `assert`, so it holds
    under python -O; an AssertionError subclass for existing handlers."""


def _ts(x) -> pd.Timestamp:
    return pd.Timestamp(x).normalize()


class FrameProvider:
    """In-memory frames served up to as_of (no look-ahead, guarded)."""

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
            if not (f.empty or f.index.max() <= cut):
                raise LookAheadError("look-ahead bar")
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


SNAPSHOT_FILES = ("bars.csv", "eurusd.csv")


def _snapshot_bytes(frames: Dict[str, pd.DataFrame], eurusd: pd.Series
                    ) -> Tuple[bytes, bytes]:
    long = pd.concat(
        [f.sort_index()[COLUMNS].assign(ticker=s) for s, f in
         sorted(frames.items())])
    long.index = pd.DatetimeIndex(long.index).strftime("%Y-%m-%d")
    long.index.name = "date"
    bars = long[["ticker"] + COLUMNS].to_csv(float_format="%.17g")
    fx = eurusd.sort_index().dropna().rename("close")
    fx.index = pd.DatetimeIndex(fx.index).strftime("%Y-%m-%d")
    fx.index.name = "date"
    return bars.encode(), fx.to_csv(float_format="%.17g").encode()


def snapshot_id(bars: bytes, fx: bytes) -> str:
    h = hashlib.sha256()
    h.update(bars)
    h.update(fx)
    return h.hexdigest()[:16]


def save_snapshot(frames: Dict[str, pd.DataFrame], eurusd: pd.Series,
                  root: Path, meta: Optional[Dict[str, Any]] = None) -> str:
    """Write a content-addressed snapshot under root/<id>/; returns the id."""
    bars, fx = _snapshot_bytes(frames, eurusd)
    sid = snapshot_id(bars, fx)
    out = Path(root) / sid
    out.mkdir(parents=True, exist_ok=True)
    (out / "bars.csv").write_bytes(bars)
    (out / "eurusd.csv").write_bytes(fx)
    first = {s: str(f.index.min().date()) for s, f in sorted(frames.items())}
    last = {s: str(f.index.max().date()) for s, f in sorted(frames.items())}
    info = {"snapshot_id": sid, "symbols": sorted(frames),
            "first_bar": first, "last_bar": last,
            "created_utc": datetime.now(timezone.utc).isoformat(),
            **(meta or {})}
    (out / "meta.json").write_text(json.dumps(info, indent=2) + "\n")
    return sid


class HistoricalProvider(FrameProvider):
    """Replay provider: a frozen snapshot served up to as_of."""

    def __init__(self, frames: Dict[str, pd.DataFrame],
                 eurusd: Optional[pd.Series] = None,
                 snapshot: Optional[str] = None):
        super().__init__(frames, eurusd)
        self.snapshot = snapshot

    @classmethod
    def load(cls, directory: Path) -> "HistoricalProvider":
        d = Path(directory)
        bars_b = (d / "bars.csv").read_bytes()
        fx_b = (d / "eurusd.csv").read_bytes()
        sid = snapshot_id(bars_b, fx_b)
        if sid != d.name:
            raise ValueError(f"snapshot {d.name}: content hash is {sid}")
        long = pd.read_csv(d / "bars.csv", index_col="date",
                           parse_dates=["date"], float_precision="round_trip")
        frames = {t: g.drop(columns="ticker")
                  for t, g in long.groupby("ticker", sort=True)}
        fx = pd.read_csv(d / "eurusd.csv", index_col="date",
                         parse_dates=["date"],
                         float_precision="round_trip")["close"]
        return cls(frames, fx, snapshot=sid)


def fetch_history(symbols: Sequence[str], fx_symbol: str, start: str,
                  end: Optional[str] = None
                  ) -> Tuple[Dict[str, pd.DataFrame], pd.Series]:
    """yfinance daily bars in [start, end] (auto-adjusted; network)."""
    import yfinance as yf
    from utils.market_fetch import resolve_yahoo
    kw: Dict[str, Any] = {"start": start, "interval": "1d",
                          "auto_adjust": True}
    if end is not None:
        kw["end"] = str((pd.Timestamp(end) + pd.Timedelta(days=1)).date())
    frames = {}
    for s in list(symbols) + [fx_symbol]:
        df = yf.Ticker(resolve_yahoo(s)).history(**kw)
        if df is None or df.empty:
            raise ValueError(f"no data for {s}")
        df = df[COLUMNS].dropna()
        df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
        frames[s] = df.loc[~df.index.duplicated(keep="last")]
    fx = frames.pop(fx_symbol)["Close"]
    return frames, fx
