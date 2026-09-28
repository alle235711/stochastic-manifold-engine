"""
_data.py — shared data access for the Phase-0 diagnostics.
================================================================================
Full daily history per symbol from yfinance (auto-adjusted OHLCV, the same
source as utils.market_fetch), cached as pickles under .cache/ (git-ignored)
and truncated at AS_OF so every diagnostic sees the same snapshot.
"""

from __future__ import annotations

import pickle
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import numpy as np
import pandas as pd

from services.screener.basket import DEFAULT_BASKET

AS_OF = "2026-09-25"                       # last complete session used
FX_SYMBOL = "EURUSD=X"
LONG_HISTORY = [s for s in DEFAULT_BASKET if s not in ("PLTR", "SOFI")]
CACHE_DIR = Path(__file__).parent / ".cache"
DOCS_DIR = Path(__file__).resolve().parents[3] / "docs" / "agent" / "phase0"

_COLS = ["Open", "High", "Low", "Close", "Volume"]


def _fetch(symbol: str) -> pd.DataFrame:
    import yfinance as yf
    df = yf.Ticker(symbol).history(period="max", interval="1d",
                                   auto_adjust=True)
    if df is None or df.empty:
        raise ValueError(f"no data for {symbol}")
    df = df[_COLS].dropna(subset=["Open", "High", "Low", "Close"])
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    return df


def load_history(symbols: Iterable[str], as_of: str = AS_OF,
                 refresh: bool = False) -> Dict[str, pd.DataFrame]:
    """{symbol: OHLCV DataFrame up to and including as_of} (cached)."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out: Dict[str, pd.DataFrame] = {}
    for sym in symbols:
        path = CACHE_DIR / f"{sym.replace('=', '_')}.pkl"
        if path.exists() and not refresh:
            df = pickle.loads(path.read_bytes())
        else:
            df = _fetch(sym)
            path.write_bytes(pickle.dumps(df))
        out[sym] = df.loc[df.index <= pd.Timestamp(as_of)].copy()
    return out


def aligned(frames: Dict[str, pd.DataFrame], symbols: List[str],
            start: Optional[str] = None,
            end: Optional[str] = None) -> Dict[str, pd.DataFrame]:
    """Per-field (Open/High/Low/Close/Volume) frames on the common dates."""
    idx = None
    for s in symbols:
        idx = frames[s].index if idx is None else idx.intersection(
            frames[s].index)
    idx = idx.sort_values()
    if start is not None:
        idx = idx[idx >= pd.Timestamp(start)]
    if end is not None:
        idx = idx[idx <= pd.Timestamp(end)]
    return {c: pd.DataFrame({s: frames[s][c].reindex(idx) for s in symbols})
            for c in _COLS}


def log_returns(close: pd.DataFrame) -> pd.DataFrame:
    return np.log(close / close.shift(1)).iloc[1:]


def first_common_date(frames: Dict[str, pd.DataFrame],
                      symbols: List[str]) -> pd.Timestamp:
    return max(frames[s].index[0] for s in symbols)
