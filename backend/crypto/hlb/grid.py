"""
crypto/hlb/grid.py — dense coin x bar arrays from the long candle / funding panels (pure, no I/O).

A Panel holds, for one bar interval, arrays of shape (n_coins, n_bars) on the common UTC grid t0 + j*dt:
o, h, l, c (NaN where the venue printed no trade in the bar: Hyperliquid omits empty candles), v (base volume,
0 where missing), n (trades). `t_open[j]` is the bar open in ms, `t_close[j] = t_open[j] + dt - 1` (the
Hyperliquid `T` field). Funding is put on an hourly grid (n_coins, n_hours) of rates, NaN where absent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from crypto.hlb import cutoff

INTERVAL_MS = {"1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}
HOUR_MS = 3_600_000


@dataclass
class Panel:
    interval: str
    coins: List[str]
    t_open: np.ndarray  # int64 (n_bars,)
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray  # noqa: E741
    c: np.ndarray
    v: np.ndarray
    n: np.ndarray
    meta: Dict[str, np.ndarray] = field(default_factory=dict)  # per-coin arrays: szDecimals, maxLeverage

    @property
    def dt(self) -> int:
        return INTERVAL_MS[self.interval]

    @property
    def t_close(self) -> np.ndarray:
        return self.t_open + self.dt - 1

    @property
    def shape(self):
        return self.c.shape

    def coin_index(self, coin: str) -> int:
        return self.coins.index(coin)


def build_panel(df: pd.DataFrame, interval: str, meta: Optional[pd.DataFrame] = None,
                t_start: Optional[int] = None, t_end: Optional[int] = None,
                coins: Optional[Sequence[str]] = None) -> Panel:
    """Long frame (coin, t, o, h, l, c, v, n) -> Panel on the full grid [t_start, t_end] (bar opens, inclusive)."""
    dt = INTERVAL_MS[interval]
    if df.empty:
        raise ValueError("empty candle frame")
    cutoff.assert_before_cutoff(df["t"].to_numpy() + dt - 1, f"candles_{interval} close times")
    t = df["t"].to_numpy(np.int64)
    if np.any(t % dt):
        raise ValueError(f"{interval} bar opens not aligned to the grid")
    t_start = int(t.min()) if t_start is None else int(t_start)
    t_end = int(t.max()) if t_end is None else int(t_end)
    grid = np.arange(t_start, t_end + 1, dt, dtype=np.int64)
    coins = sorted(df["coin"].unique()) if coins is None else list(coins)
    ci = {c: i for i, c in enumerate(coins)}
    sel = df["coin"].isin(ci) & (df["t"] >= t_start) & (df["t"] <= t_end)
    d = df.loc[sel]
    rows = d["coin"].map(ci).to_numpy()
    cols = ((d["t"].to_numpy(np.int64) - t_start) // dt).astype(np.int64)
    shape = (len(coins), len(grid))

    def put(name, fill):
        a = np.full(shape, fill, dtype=np.float64)
        a[rows, cols] = d[name].to_numpy(np.float64)
        return a

    p = Panel(interval, coins, grid, put("o", np.nan), put("h", np.nan), put("l", np.nan), put("c", np.nan),
              put("v", 0.0), put("n", 0.0))
    if meta is not None:
        m = meta.set_index("coin")
        p.meta = {
            "szDecimals": np.array([float(m.at[c, "szDecimals"]) if c in m.index else np.nan for c in coins]),
            "maxLeverage": np.array([float(m.at[c, "maxLeverage"]) if c in m.index else np.nan for c in coins]),
        }
    return p


def funding_grid(df: pd.DataFrame, coins: Sequence[str], h_start: int, h_end: int) -> np.ndarray:
    """Hourly funding rates (n_coins, n_hours) for hours h_start..h_end (ms, multiples of 1h), NaN where absent.

    A Hyperliquid funding row is stamped a few ms after the hour; it is assigned to floor(time / 1h)."""
    cutoff.assert_before_cutoff(df["time"].to_numpy(), "funding")
    nh = (h_end - h_start) // HOUR_MS + 1
    out = np.full((len(coins), nh), np.nan)
    ci = {c: i for i, c in enumerate(coins)}
    d = df[df["coin"].isin(ci)]
    hr = (d["time"].to_numpy(np.int64) // HOUR_MS) * HOUR_MS
    ok = (hr >= h_start) & (hr <= h_end)
    out[d["coin"].map(ci).to_numpy()[ok], ((hr[ok] - h_start) // HOUR_MS)] = d["rate"].to_numpy(np.float64)[ok]
    return out


def price_tick(px: np.ndarray, sz_decimals: np.ndarray) -> np.ndarray:
    """Hyperliquid perp price increment at price px: 5 significant figures and at most 6 - szDecimals decimals
    (integer prices always allowed). Returned as the size of one step."""
    px = np.asarray(px, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        sig = 10.0 ** (np.floor(np.log10(np.abs(px))) - 4.0)
    dec = 10.0 ** (-(6.0 - np.asarray(sz_decimals, dtype=np.float64)))
    tick = np.maximum(sig, dec)
    return np.where(px >= 1e4, 1.0, tick)  # integer prices are always allowed


def round_limit(px: np.ndarray, tick: np.ndarray, side: int) -> np.ndarray:
    """Buy limits rounded down (side +1), sell limits rounded up (side -1), to the tick."""
    q = px / tick
    return (np.floor(q + 1e-9) if side > 0 else np.ceil(q - 1e-9)) * tick
