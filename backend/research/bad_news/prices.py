"""
research/bad_news/prices.py — daily bars (I/O): the QC-D1 stock panel and SPY + sector SPDRs from Yahoo.

Every row is cut at read (`cutoff.keep`, and the request window of rules.EXPLORATION). Wide frames are returned with a
DatetimeIndex of sessions (union of the dates present) and one column per ticker.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import numpy as np
import pandas as pd

from . import cutoff, rules

ETF_TICKERS = ["SPY"] + list(rules.ETF_EVENTS["universe"])


@dataclass
class Panel:
    adj_open: pd.DataFrame
    adj_close: pd.DataFrame
    raw_close: pd.DataFrame
    volume: pd.DataFrame
    dropped: Dict[str, int]

    @property
    def sessions(self) -> pd.DatetimeIndex:
        return self.adj_close.index


def _window():
    lo, hi = rules.EXPLORATION["price_request"]
    return pd.Timestamp(lo), pd.Timestamp(hi)


def long_to_panel(df: pd.DataFrame, counter: Optional[Counter] = None) -> Panel:
    """Long frame (date, ticker, Open, High, Low, Close, Adj Close, Volume) -> adjusted wide frames (pure)."""
    counter = counter if counter is not None else Counter()
    lo, hi = _window()
    dates = pd.to_datetime(df["date"])
    keep = np.array([cutoff.keep(d, counter, "bar") for d in dates.dt.date], dtype=bool)
    in_win = (dates >= lo) & (dates < hi)
    counter["bar:outside_request_window"] += int((keep & ~in_win.to_numpy()).sum())
    df = df.loc[keep & in_win.to_numpy()].copy()
    df["date"] = pd.to_datetime(df["date"])
    cutoff.assert_clean(df["date"].dt.date.unique(), "price bars")
    ratio = df["Adj Close"] / df["Close"]
    df["adj_open"] = df["Open"] * ratio
    df["adj_close"] = df["Adj Close"]
    bad = ~(np.isfinite(df["adj_close"]) & (df["adj_close"] > 0))
    df.loc[bad, ["adj_close"]] = np.nan
    bad_o = ~(np.isfinite(df["adj_open"]) & (df["adj_open"] > 0))
    df.loc[bad_o, ["adj_open"]] = np.nan

    def wide(col: str) -> pd.DataFrame:
        return df.pivot_table(index="date", columns="ticker", values=col, aggfunc="last").sort_index()

    return Panel(wide("adj_open"), wide("adj_close"), wide("Close"), wide("Volume"), dict(counter))


def load_stock_panel(path: Path) -> Panel:
    df = pd.read_csv(path, compression="gzip" if str(path).endswith(".gz") else None)
    return long_to_panel(df)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def fetch_etfs(out_dir: Path) -> Dict[str, str]:  # pragma: no cover - network
    """Download SPY and the sector SPDRs from Yahoo for the request window only; write etf_panel.csv.gz + manifest."""
    import yfinance as yf

    lo, hi = rules.EXPLORATION["price_request"]
    out_dir.mkdir(parents=True, exist_ok=True)
    frames: List[pd.DataFrame] = []
    for t in ETF_TICKERS:
        d = yf.download(t, start=lo, end=hi, auto_adjust=False, progress=False, actions=False)
        if d is None or d.empty:
            continue
        if isinstance(d.columns, pd.MultiIndex):
            d.columns = d.columns.get_level_values(0)
        d = d.reset_index().rename(columns={"Date": "date"})
        d["ticker"] = t
        frames.append(d[["date", "ticker", "Open", "High", "Low", "Close", "Adj Close", "Volume"]])
    df = pd.concat(frames, ignore_index=True)
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    df = df[(df["date"] >= lo) & (df["date"] < hi)]
    path = out_dir / "etf_panel.csv.gz"
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        df.to_csv(fh, index=False)
    man = {"file": path.name, "sha256": sha256_file(path), "rows": int(len(df)), "tickers": sorted(df.ticker.unique()),
           "first_date": df["date"].min(), "last_date": df["date"].max(), "request": [lo, hi],
           "source": "Yahoo Finance via yfinance, auto_adjust=False"}
    (out_dir / "etf_manifest.json").write_text(json.dumps(man, indent=1), encoding="utf-8")
    return man


def load_etf_panel(path: Path) -> Panel:
    return load_stock_panel(path)


def align(panels: Iterable[Panel]) -> Panel:
    """Union the sessions of several panels and stack their columns (pure)."""
    panels = list(panels)
    idx = panels[0].sessions
    for p in panels[1:]:
        idx = idx.union(p.sessions)
    cat = lambda name: pd.concat([getattr(p, name).reindex(idx) for p in panels], axis=1)  # noqa: E731
    dropped: Dict[str, int] = Counter()
    for p in panels:
        dropped.update(p.dropped)
    return Panel(cat("adj_open"), cat("adj_close"), cat("raw_close"), cat("volume"), dict(dropped))
