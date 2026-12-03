"""
research/datakit/hyperliquid_archive/universe.py — point-in-time universe (output B) from the Hyperliquid daily candles
(pure pandas/numpy).

For every UTC day of the discovery window and every coin with REAL trades that day (n > 0): notional volume (base volume
x
close: a proxy, the candle carries no turnover), first / last day with trades, `isDelisted` of today's `meta`, and the
H5
liquidity tier exactly as the registered engine builds it:
    adv      = rolling median over 30 bars of v * c (0 where the coin has no candle), min_periods = 30
    sigma_ok = at least 30 valid log returns of the closes so far
    eligible = age >= 30 bars & close finite & sigma_ok & adv >= 200 000 USD
    tier     = terciles of adv among the eligible coins of the bar (0 small, 1 mid, 2 large), stable ordering
A candle with n == 0 is a synthetic range (h > l, v = n = 0): it is kept in the panel exactly as the registered engine
keeps it
(the registered cells do not mask it) but is NOT an active day. `meta` is today's: a coin removed from it is invisible,
and
`maxLeverage` is today's, not the historical one (declared in the quality report).
"""

from __future__ import annotations

from typing import Dict, List

import numpy as np
import pandas as pd

DAY_MS = 86_400_000
MIN_AGE, MIN_ADV, ADV_DAYS, SIGMA_SEED = 30, 200_000.0, 30, 30


def candles_frame(raw_by_coin: Dict[str, List[dict]]) -> pd.DataFrame:
    """Rows of the 1d candle files -> DataFrame(coin, t, T, o, h, l, c, v, n) with float prices."""
    parts = []
    for coin, rows in raw_by_coin.items():
        if not rows:
            continue
        df = pd.DataFrame(rows)
        df = pd.DataFrame(
            {
                "coin": coin,
                "t": df["t"].astype("int64"),
                "T": df["T"].astype("int64"),
                "o": df["o"].astype(float),
                "h": df["h"].astype(float),
                "l": df["l"].astype(float),
                "c": df["c"].astype(float),
                "v": df["v"].astype(float),
                "n": df["n"].astype("int64"),
            }
        )
        parts.append(df)
    return (
        pd.concat(parts, ignore_index=True)
        if parts
        else pd.DataFrame(columns=["coin", "t", "T", "o", "h", "l", "c", "v", "n"])
    )


def tier_panel(df: pd.DataFrame):
    """(coins, day_open_ms, adv, eligible, tier) with the registered definitions; matrices are coins x days."""
    coins = sorted(df["coin"].unique())
    t0, t1 = int(df["t"].min()), int(df["t"].max())
    days = np.arange(t0, t1 + 1, DAY_MS, dtype=np.int64)
    ci = {c: i for i, c in enumerate(coins)}
    r = df["coin"].map(ci).to_numpy()
    j = ((df["t"].to_numpy(np.int64) - t0) // DAY_MS).astype(np.int64)
    c = np.full((len(coins), len(days)), np.nan)
    v = np.zeros_like(c)
    c[r, j] = df["c"].to_numpy(float)
    v[r, j] = df["v"].to_numpy(float)
    ret_ok = np.zeros(c.shape, dtype=np.int64)
    for i in range(len(coins)):
        last = np.nan
        cnt = 0
        for b in range(c.shape[1]):
            if np.isfinite(c[i, b]):
                if np.isfinite(last):
                    cnt += 1
                last = c[i, b]
            ret_ok[i, b] = cnt
    sigma_ok = ret_ok >= SIGMA_SEED
    notional = np.where(np.isfinite(c), v * c, 0.0)
    adv = pd.DataFrame(notional.T).rolling(ADV_DAYS, min_periods=ADV_DAYS).median().to_numpy().T
    first = np.array(
        [np.argmax(np.isfinite(c[i])) if np.isfinite(c[i]).any() else c.shape[1] for i in range(len(coins))]
    )
    age = np.arange(c.shape[1])[None, :] - first[:, None]
    elig = (age >= MIN_AGE) & np.isfinite(c) & sigma_ok & (np.nan_to_num(adv) >= MIN_ADV)
    tier = np.full(c.shape, -1, dtype=np.int64)
    advz = np.nan_to_num(adv)
    for b in range(c.shape[1]):
        e = np.flatnonzero(elig[:, b])
        if e.size:
            o = e[np.argsort(advz[e, b], kind="stable")]
            tier[o, b] = np.minimum((3 * np.arange(o.size)) // o.size, 2)
    return coins, days, adv, elig, tier


def point_in_time_universe(df: pd.DataFrame, delisted: Dict[str, bool], last_allowed_ms: int) -> pd.DataFrame:
    """Output B: one row per (day, coin) with real trades."""
    df = df[df["T"] <= last_allowed_ms]
    coins, days, adv, elig, tier = tier_panel(df)
    real = df[df["n"] > 0].copy()
    first = real.groupby("coin")["t"].min()
    last = real.groupby("coin")["t"].max()
    ci = {c: i for i, c in enumerate(coins)}
    t0 = int(days[0])
    real["notional_usd"] = real["v"] * real["c"]
    ii = real["coin"].map(ci).to_numpy()
    jj = ((real["t"].to_numpy(np.int64) - t0) // DAY_MS).astype(np.int64)
    out = pd.DataFrame(
        {
            "day_ms": real["t"].to_numpy(np.int64),
            "coin": real["coin"].to_numpy(),
            "n_trades": real["n"].to_numpy(np.int64),
            "volume_base": real["v"].to_numpy(float),
            "notional_usd_proxy": real["notional_usd"].to_numpy(float),
            "first_trade_day_ms": real["coin"].map(first).to_numpy(np.int64),
            "last_trade_day_ms": real["coin"].map(last).to_numpy(np.int64),
            "is_delisted_meta": real["coin"].map(lambda c: bool(delisted.get(c, False))).to_numpy(),
            "in_meta_today": real["coin"].map(lambda c: c in delisted).to_numpy(),
            "adv30_usd": adv[ii, jj],
            "eligible_h5": elig[ii, jj],
            "tier_h5": tier[ii, jj].astype(np.int8),
        }
    )
    return out.sort_values(["day_ms", "coin"], kind="stable").reset_index(drop=True)


def tier_lookup(pit: pd.DataFrame) -> Dict[tuple, int]:
    """(coin, day_ms) -> tier of that day's information; a position filled on day d uses the tier of day d−1."""
    return {(c, int(d)): int(t) for c, d, t in zip(pit["coin"], pit["day_ms"], pit["tier_h5"])}


def no_trade_bars(df: pd.DataFrame, last_allowed_ms: int) -> pd.DataFrame:
    """Daily bars with n == 0 (synthetic range: h > l, v = n = 0), marked explicitly; `pre_first_trade` = before the
    coin's
    first real trade."""
    df = df[df["T"] <= last_allowed_ms]
    first = df[df["n"] > 0].groupby("coin")["t"].min()
    z = df[df["n"] == 0].copy()
    ft = z["coin"].map(first)
    out = pd.DataFrame(
        {
            "day_ms": z["t"].to_numpy(np.int64),
            "coin": z["coin"].to_numpy(),
            "o": z["o"].to_numpy(float),
            "h": z["h"].to_numpy(float),
            "l": z["l"].to_numpy(float),
            "c": z["c"].to_numpy(float),
            "n": z["n"].to_numpy(np.int64),
            "pre_first_trade": (z["t"] < ft.fillna(np.inf)).to_numpy(),
        }
    )
    return out.sort_values(["day_ms", "coin"], kind="stable").reset_index(drop=True)
