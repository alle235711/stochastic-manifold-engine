"""
research/listing_age/data.py — explore_v1 -> daily panel (I/O through research.datakit.loader ONLY).

Discovery is read freely; validation only with the entry_hash of a FROZEN line of this study's registry, and every
validation access is annotated in that same registry by the loader before any row is returned. The holdout
(2026-08-01) is enforced by the loader (HoldoutViolation is never caught here either).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from research.datakit import loader

from .panel import FIELDS, Bars, daily_arrays
from .rules import DAY_MS, PRE_EXISTING_FIRST_TS_MS

CHUNK = 80  # symbols per loader call (memory)


@dataclass
class Panel:
    grid: np.ndarray  # n+1 decision instants (ms)
    symbols: List[str]
    arrays: Dict[str, np.ndarray]  # FIELDS + "age" (n x m), "pre" (m,)
    listing_ms: np.ndarray  # (m,)
    btc: Optional[int]
    rows_read: Dict[str, int]


def universe_table(root: Optional[Path] = None) -> pd.DataFrame:
    u = loader.load("universe", root=root)
    u = u.copy()
    for src, dst in (("first_ts", "first_ms"), ("last_ts", "last_ms")):
        # unit-proof (pandas >= 3 parses strings to datetime64[us]): milliseconds since the epoch, exactly
        ts = pd.to_datetime(u[src], utc=True)
        u[dst] = ((ts - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(milliseconds=1)).astype(np.int64)
    return u


def day_grid(first_day_ms: int, last_day_ms: int) -> np.ndarray:
    """Decision instants T[0..n]: P&L days first..last (inclusive) need one more instant for the exit."""
    return np.arange(first_day_ms, last_day_ms + 2 * DAY_MS, DAY_MS, dtype=np.int64)


def _bars_of(df: pd.DataFrame) -> Bars:
    df = df.sort_values("open_time").drop_duplicates("open_time", keep="last")
    return Bars(
        open_time=df["open_time"].to_numpy(np.int64),
        high=df["high"].to_numpy(float),
        low=df["low"].to_numpy(float),
        close=df["close"].to_numpy(float),
        volume=df["volume"].to_numpy(float),
        quote_volume=df["quote_volume"].to_numpy(float),
    )


def build_panel(
    first_day_ms: int,
    last_day_ms: int,
    *,
    period: str,
    warmup_days: int = 0,
    trial_id: Optional[str] = None,
    registry_path: Optional[Path] = None,
    root: Optional[Path] = None,
    symbols: Optional[Sequence[str]] = None,
) -> Panel:
    """Daily panel for P&L days first..last. period='validation' adds discovery warm-up rows (>= start - warmup)."""
    grid = day_grid(first_day_ms, last_day_ms)
    u = universe_table(root)
    lo_need = grid[0] - (warmup_days + 31) * DAY_MS
    sel = u[(u["first_ms"] < grid[-1]) & (u["last_ms"] >= lo_need)]
    if symbols is not None:
        sel = sel[sel["symbol"].isin(list(symbols))]
    syms = sorted(sel["symbol"].tolist())
    first_ms = dict(zip(u["symbol"], u["first_ms"]))
    n, m = grid.size - 1, len(syms)
    arrays = {f: np.full((n, m), np.nan) for f in FIELDS}
    rows = {"klines_perp": 0, "funding": 0}
    for c0 in range(0, m, CHUNK):
        chunk = syms[c0:c0 + CHUNK]
        kl = loader.load("klines_perp", chunk, period, trial_id=trial_id, registry_path=registry_path, root=root)
        fu = loader.load("funding", chunk, period, trial_id=trial_id, registry_path=registry_path, root=root)
        if period == "validation" and warmup_days > 0:
            kd = loader.load("klines_perp", chunk, "discovery", root=root)
            fd = loader.load("funding", chunk, "discovery", root=root)
            kd = kd[kd["open_time"] >= grid[0] - warmup_days * DAY_MS]
            fd = fd[fd["calc_time"] >= grid[0] - warmup_days * DAY_MS]
            kl = pd.concat([kd, kl], ignore_index=True)
            fu = pd.concat([fd, fu], ignore_index=True)
        rows["klines_perp"] += len(kl)
        rows["funding"] += len(fu)
        kg = dict(tuple(kl.groupby("symbol", sort=False)))
        fg = dict(tuple(fu.groupby("symbol", sort=False)))
        for j, s in enumerate(chunk):
            col = c0 + j
            if s not in kg:
                continue
            f = fg.get(s)
            ft = f["calc_time"].to_numpy(np.int64) if f is not None else np.zeros(0, np.int64)
            fr = f["last_funding_rate"].to_numpy(float) if f is not None else np.zeros(0)
            out = daily_arrays(_bars_of(kg[s]), ft, fr, grid)
            for k in FIELDS:
                arrays[k][:, col] = out[k]
        del kl, fu, kg, fg
    listing = np.array([first_ms[s] for s in syms], dtype=np.int64)
    arrays["age"] = (grid[:-1, None] - listing[None, :]) / DAY_MS
    arrays["pre"] = listing <= PRE_EXISTING_FIRST_TS_MS
    btc = syms.index("BTCUSDT") if "BTCUSDT" in syms else None
    return Panel(grid=grid, symbols=syms, arrays=arrays, listing_ms=listing, btc=btc, rows_read=rows)
