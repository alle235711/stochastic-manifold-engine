"""
crypto/forcedflow/parsers_binance.py — PURE parsers of data.binance.vision zips (no I/O, no network).

The time cut is applied INSIDE the parser: only rows with time in [start_ms, end_ms) are returned, the others are
counted. Every surviving time is then re-checked against the holdout (`crypto.holdout.assert_times_clean`;
HoldoutViolation is never caught here). Timestamps go through `crypto.bulk.normalize_epoch_ms` only.
"""

from __future__ import annotations

import io
import zipfile
from typing import Tuple

import numpy as np
import pandas as pd

from crypto import holdout
from crypto.bulk import normalize_epoch_ms

BAR_MS = 300_000  # 5 minutes
KLINE_COLS = ["open_time_ms", "close_time_ms", "open", "high", "low", "close", "volume"]
METRICS_COLS = ["create_time_ms", "sum_open_interest"]
_KLINE_NAMES = ["open_time", "open", "high", "low", "close", "volume"]


class ParseError(ValueError):
    """A zip is malformed (no csv, missing columns)."""


def _read_zip_csv(data: bytes, what: str) -> pd.DataFrame:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            if not names:
                raise ParseError(f"{what}: empty zip")
            raw = z.read(names[0])
    except zipfile.BadZipFile as exc:
        raise ParseError(f"{what}: bad zip: {exc}") from exc
    if not raw.strip():
        raise ParseError(f"{what}: empty csv")
    header = 0 if raw[:1].isalpha() else None
    try:
        return pd.read_csv(io.BytesIO(raw), header=header)
    except Exception as exc:  # pandas raises several types
        raise ParseError(f"{what}: csv error: {exc}") from exc


def _finish(times: np.ndarray, start_ms: int, end_ms: int, what: str) -> Tuple[np.ndarray, int]:
    keep = (times >= start_ms) & (times < end_ms)
    dropped = int((~keep).sum())
    return keep, dropped


def parse_klines_zip(data: bytes, start_ms: int, end_ms: int, what: str = "klines5m") -> Tuple[pd.DataFrame, int]:
    """5m klines -> (DataFrame KLINE_COLS restricted to open_time in [start_ms, end_ms), rows dropped by the cut)."""
    df = _read_zip_csv(data, what)
    if df.shape[1] < 6:
        raise ParseError(f"{what}: {df.shape[1]} columns")
    if not str(df.columns[0]).startswith("open_time"):
        df = df.iloc[:, :6]
        df.columns = _KLINE_NAMES
    else:
        df = df[_KLINE_NAMES]
    t = normalize_epoch_ms(df["open_time"].to_numpy(), what=what, column="open_time")
    keep, dropped = _finish(t, start_ms, end_ms, what)
    t = t[keep]
    holdout.assert_times_clean(t.tolist(), what=what)
    px = df.loc[keep, ["open", "high", "low", "close", "volume"]].apply(pd.to_numeric, errors="coerce")
    out = pd.DataFrame({
        "open_time_ms": t,
        "close_time_ms": t + BAR_MS,
        "open": px["open"].to_numpy(float),
        "high": px["high"].to_numpy(float),
        "low": px["low"].to_numpy(float),
        "close": px["close"].to_numpy(float),
        "volume": px["volume"].to_numpy(float),
    })
    return out[KLINE_COLS], dropped


def parse_metrics_zip(data: bytes, start_ms: int, end_ms: int, what: str = "metrics") -> Tuple[pd.DataFrame, int]:
    """Daily metrics -> (DataFrame METRICS_COLS restricted to create_time in [start_ms, end_ms), rows dropped)."""
    df = _read_zip_csv(data, what)
    if "create_time" not in df.columns or "sum_open_interest" not in df.columns:
        if df.shape[1] >= 3 and not str(df.columns[0]).isalpha():
            df = df.iloc[:, :3]
            df.columns = ["create_time", "symbol", "sum_open_interest"]
        else:
            raise ParseError(f"{what}: columns {list(df.columns)[:6]}")
    ct = df["create_time"]
    if ct.dtype.kind in "iuf":
        t = normalize_epoch_ms(ct.to_numpy(), what=what, column="create_time")
    else:
        dt = pd.to_datetime(ct, utc=True, errors="coerce")
        if dt.isna().any():
            raise ParseError(f"{what}: unparsable create_time")
        t = ((dt - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(milliseconds=1)).to_numpy(np.int64)
    keep, dropped = _finish(t, start_ms, end_ms, what)
    t = t[keep]
    holdout.assert_times_clean(t.tolist(), what=what)
    oi = pd.to_numeric(df.loc[keep, "sum_open_interest"], errors="coerce").to_numpy(float)
    return pd.DataFrame({"create_time_ms": t, "sum_open_interest": oi})[METRICS_COLS], dropped
