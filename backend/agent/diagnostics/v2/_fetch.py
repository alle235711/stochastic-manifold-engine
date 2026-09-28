"""
agent/diagnostics/v2/_fetch.py — batched yfinance download for the Phase-0
diagnostics (network). Batches of 50 tickers per yf.download() call, three
attempts with exponential backoff (1 s, 2 s, 4 s), the Dislocation Hunter
pattern. Daily bars are auto-adjusted; a ticker that returns no rows is
reported as missing, never silently dropped.

Frames are cached under backend/data/v2_phase0/ (git-ignored) as one CSV
per interval, so the profiling scripts re-use one download.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import pandas as pd

from agent.config import BACKEND_DIR

CACHE_DIR = BACKEND_DIR / "data" / "v2_phase0"
BATCH = 50
ATTEMPTS = 3
COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


def yahoo_symbol(ticker: str) -> str:
    """Class shares use a dash on Yahoo (BRK.B -> BRK-B)."""
    return ticker.replace(".", "-")


def _download(symbols: Sequence[str], **kw) -> pd.DataFrame:
    import yfinance as yf
    last = None
    for attempt in range(ATTEMPTS):
        try:
            raw = yf.download(list(symbols), progress=False, threads=True,
                              group_by="ticker", auto_adjust=True, **kw)
            if raw is not None and not raw.empty:
                return raw
        except Exception as exc:                      # network / parsing
            last = exc
        time.sleep(2 ** attempt)
    if last is not None:
        raise last
    return pd.DataFrame()


def split_frames(raw: pd.DataFrame, symbols: Sequence[str]
                 ) -> Dict[str, pd.DataFrame]:
    out: Dict[str, pd.DataFrame] = {}
    for s in symbols:
        if isinstance(raw.columns, pd.MultiIndex):
            if s not in raw.columns.get_level_values(0):
                continue
            df = raw[s]
        else:
            df = raw
        df = df[[c for c in COLUMNS if c in df.columns]].dropna(
            subset=["Close"])
        if df.empty:
            continue
        idx = pd.to_datetime(df.index)
        if idx.tz is not None:
            idx = idx.tz_localize(None)
        df.index = idx
        out[s] = df.loc[~df.index.duplicated(keep="last")].sort_index()
    return out


def fetch_batched(tickers: Sequence[str], batch: int = BATCH, **kw
                  ) -> Tuple[Dict[str, pd.DataFrame], List[str], float]:
    """{ticker: frame}, missing tickers, elapsed seconds."""
    t0 = time.monotonic()
    frames: Dict[str, pd.DataFrame] = {}
    ymap = {yahoo_symbol(t): t for t in tickers}
    ys = list(ymap)
    for i in range(0, len(ys), batch):
        chunk = ys[i:i + batch]
        raw = _download(chunk, **kw)
        for y, df in split_frames(raw, chunk).items():
            frames[ymap[y]] = df
    missing = [t for t in tickers if t not in frames]
    return frames, missing, time.monotonic() - t0


def save_long(frames: Dict[str, pd.DataFrame], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    long = pd.concat([f.assign(ticker=t) for t, f in sorted(frames.items())])
    long.index.name = "ts"
    long.to_csv(path, float_format="%.17g")


def load_long(path: Path) -> Dict[str, pd.DataFrame]:
    long = pd.read_csv(path, index_col="ts", parse_dates=["ts"],
                       float_precision="round_trip")
    return {t: g.drop(columns="ticker") for t, g in
            long.groupby("ticker", sort=True)}
