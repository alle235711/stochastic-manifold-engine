# flake8: noqa: E501  (long prose lines in docstrings / generated markdown)
"""
crypto/f1/build.py — enriched funding-extreme events for ONE symbol (pure: DataFrames in, DataFrame out; no I/O).

Event definition = the one of `crypto.events` (reused, not re-implemented): rate strictly beyond the p / (1-p) quantile of
the symbol's OWN past settlements (expanding window, >= min_history of them), declustered 24 h per (symbol, pct, tail),
entry = Open of the 1 h bar `entry_delay_bars` after the settlement hour. Per event and per horizon H in {8, 24, 72} h:

  ret_<H>h          Open(entry+H)/Open(entry) - 1 of the perp (NaN + a status when a bar is missing; never filled)
  retlast_<H>h      only when the window runs past the END OF THE SERIES (delisting): Close(last bar)/Open(entry) - 1
  carry_long_<H>h   funding paid by a long over (entry, entry+H] (crypto.f1.carry: real settlements, mixed intervals)
  nset_<H>h, cgap_<H>h   number of settlements in the window / the series has a hole there (carry unreliable)
  spot_ret_<H>h     the same window on the SPOT of the same asset (only if it exists and tracks the perp)
  context at entry: interval_h of the event settlement, qv24 (quote volume of the 24 closed bars before the entry),
  Corwin–Schultz / Abdi–Ranaldo spread proxies of the 24 bars before the entry (perp and spot), BTC 7-day return.

Nothing here looks at data after the entry for any decision variable (thresholds, spreads, volume, BTC regime).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from ..events import (
    STATUS_COMPLETE,
    STATUS_SERIES_END,
    decluster,
    extreme_flags,
    forward_returns_with_reason,
)
from . import spread as sp
from .carry import HOUR_MS, FundingSeries, normalize_settlement_ms

HORIZONS_H = (8, 24, 72)
DECLUSTER_H = 24
BTC_LOOKBACK_H = 24 * 7
STATUS_NO_SPOT = "no_spot"


def hname(h: int) -> str:
    return f"{h}h"


class KlineGridError(ValueError):
    """Hourly klines that do not sit on the UTC hour grid (a ValueError, so older callers keep working)."""


@dataclass
class HourlyGrid:
    """Regular hourly grid of one market (NaN where a bar is missing). Index g <-> open time t0 + g * 1 h."""

    t0: int
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    qv: np.ndarray

    @classmethod
    def from_klines(cls, k: pd.DataFrame) -> Optional["HourlyGrid"]:
        if k is None or k.empty:
            return None
        ot = k["open_time"].to_numpy(np.int64)
        off = ot % HOUR_MS != 0
        if off.any():
            first = int(ot[off][0])
            raise KlineGridError(
                f"1 h klines must open on the hour: {int(off.sum())} of {ot.size} bars are off-grid, "
                f"first open_time {first} ({pd.Timestamp(first, unit='ms', tz='UTC').isoformat()})"
            )
        t0 = int(ot.min())
        n = int((ot.max() - t0) // HOUR_MS) + 1
        idx = ((ot - t0) // HOUR_MS).astype(np.int64)
        cols = {}
        for name in ("open", "high", "low", "close", "quote_volume"):
            a = np.full(n, np.nan)
            a[idx] = k[name].to_numpy(float)
            cols[name] = a
        return cls(t0, cols["open"], cols["high"], cols["low"], cols["close"], cols["quote_volume"])

    @property
    def n(self) -> int:
        return int(self.open.size)

    @property
    def end_ms(self) -> int:
        """Exclusive end of the last bar."""
        return self.t0 + self.n * HOUR_MS

    @property
    def data_end_ms(self) -> int:
        """Open time of the last bar that has a price."""
        fin = np.flatnonzero(np.isfinite(self.open))
        return self.t0 + int(fin[-1]) * HOUR_MS if fin.size else self.t0

    @property
    def last_close(self) -> float:
        fin = np.flatnonzero(np.isfinite(self.close))
        return float(self.close[fin[-1]]) if fin.size else float("nan")

    def index(self, ms) -> np.ndarray:
        return (np.asarray(ms, dtype=np.int64) - self.t0) // HOUR_MS

    def open_at(self, ms) -> np.ndarray:
        g = self.index(ms)
        ok = (g >= 0) & (g < self.n)
        return np.where(ok, self.open[np.clip(g, 0, self.n - 1)], np.nan)

    def px_dict(self) -> Dict[int, float]:
        g = np.flatnonzero(np.isfinite(self.open))
        return dict(zip((self.t0 + g * HOUR_MS).tolist(), self.open[g].tolist()))


def perp_spot_correlation(perp: HourlyGrid, spot: HourlyGrid) -> Dict[str, float]:
    """Correlation of the hourly log returns of the two grids over their overlap (a guard against a renamed asset)."""
    lo, hi = max(perp.t0, spot.t0), min(perp.end_ms, spot.end_ms)
    if hi - lo < 3 * HOUR_MS:
        return {"n": 0.0, "corr": float("nan")}
    a = perp.open[perp.index(lo) : perp.index(hi)]
    b = spot.open[spot.index(lo) : spot.index(hi)]
    with np.errstate(invalid="ignore", divide="ignore"):
        ra, rb = np.diff(np.log(a)), np.diff(np.log(b))
    ok = np.isfinite(ra) & np.isfinite(rb)
    if ok.sum() < 10:
        return {"n": float(ok.sum()), "corr": float("nan")}
    return {"n": float(ok.sum()), "corr": float(np.corrcoef(ra[ok], rb[ok])[0, 1])}


def _utc_day(ms: np.ndarray) -> np.ndarray:
    return pd.to_datetime(ms, unit="ms", utc=True).strftime("%Y-%m-%d").to_numpy(str)


def _horizon_block(
    entry: np.ndarray,
    h: int,
    perp_px: Mapping[int, float],
    perp_end: int,
    perp_last_close: float,
    fs: FundingSeries,
    holdout_start_ms: Optional[int],
    spot_px: Optional[Mapping[int, float]],
    spot_end: Optional[int],
) -> Dict[str, Any]:
    n = hname(h)
    ret, why = forward_returns_with_reason(perp_px, entry, h, data_end_ms=perp_end, holdout_start_ms=holdout_start_ms)
    exit_ms = entry + h * HOUR_MS
    out: Dict[str, Any] = {
        f"ret_{n}": ret,
        f"status_{n}": np.array(why, dtype=object),
        f"carry_long_{n}": fs.carry_long(entry, exit_ms),
        f"nset_{n}": fs.count(entry, exit_ms).astype(float),
        f"cgap_{n}": fs.has_gap(entry, exit_ms).astype(float),
    }
    entry_px = np.array([perp_px.get(int(t), np.nan) for t in entry], float)
    series_end = np.array([w == STATUS_SERIES_END for w in why])
    out[f"retlast_{n}"] = np.where(series_end & np.isfinite(entry_px), perp_last_close / entry_px - 1.0, np.nan)
    if spot_px is None:
        out[f"spot_ret_{n}"] = np.full(entry.size, np.nan)
        out[f"spot_status_{n}"] = np.full(entry.size, STATUS_NO_SPOT, dtype=object)
    else:
        sret, swhy = forward_returns_with_reason(
            spot_px, entry, h, data_end_ms=spot_end, holdout_start_ms=holdout_start_ms
        )
        out[f"spot_ret_{n}"] = np.where(np.isfinite(ret), sret, np.nan)  # same events as the perp leg
        out[f"spot_status_{n}"] = np.array(swhy, dtype=object)
    return out


def build_symbol_events(
    symbol: str,
    funding: pd.DataFrame,
    perp: HourlyGrid,
    *,
    spot: Optional[HourlyGrid] = None,
    btc: Optional[HourlyGrid] = None,
    pcts: Sequence[float] = (1.0, 5.0),
    min_history: int = 270,
    mode: str = "expanding",
    entry_delay_bars: int = 1,
    horizons: Sequence[int] = HORIZONS_H,
    holdout_start_ms: Optional[int] = None,
) -> pd.DataFrame:
    """Enriched events of one symbol (see the module docstring). `funding` has calc_time, rate and, if known, interval_h."""
    ct = normalize_settlement_ms(funding["calc_time"].to_numpy(np.int64))
    rt = funding["rate"].to_numpy(float)
    iv = funding["interval_h"].to_numpy(float) if "interval_h" in funding.columns else np.full(rt.size, np.nan)
    fs = FundingSeries.build(ct, rt, iv)
    # FundingSeries may drop a duplicate second: the event loop runs on ITS arrays so indices stay consistent
    ct, rt, iv = fs.st, fs.rate, fs.interval_h
    entry_all = (ct // HOUR_MS) * HOUR_MS + entry_delay_bars * HOUR_MS
    perp_px, perp_end = perp.px_dict(), perp.data_end_ms
    spot_px = spot.px_dict() if spot is not None else None
    spot_end = spot.data_end_ms if spot is not None else None
    rows = []
    for p in pcts:
        hi, lo = extreme_flags(rt, p / 100.0, min_history=min_history, mode=mode)
        for tail, flag in (("hi", hi), ("lo", lo)):
            idx = np.flatnonzero(flag)
            keep = np.asarray([idx[j] for j in decluster(ct[idx].tolist(), DECLUSTER_H * HOUR_MS)], dtype=np.int64)
            if keep.size:
                rows.append((p, tail, keep))
    cols = [
        "symbol",
        "pct",
        "tail",
        "calc_time",
        "rate",
        "interval_h",
        "rate_ann",
        "entry_ms",
        "day",
        "qv24",
        "cs_perp",
        "ar_perp",
        "spread_perp",
        "cs_spot",
        "ar_spot",
        "spread_spot",
        "btc_ret7d",
    ]
    if not rows:
        return pd.DataFrame(columns=cols)
    frames = []
    for p, tail, keep in rows:
        entry = entry_all[keep]
        g = perp.index(entry)
        cs_p, ar_p = sp.trailing_spreads(perp.close, perp.high, perp.low, g)
        d: Dict[str, Any] = {
            "symbol": symbol,
            "pct": float(p),
            "tail": tail,
            "calc_time": ct[keep],
            "rate": rt[keep],
            "interval_h": iv[keep],
            "rate_ann": np.where(np.isfinite(iv[keep]) & (iv[keep] > 0), rt[keep] / iv[keep] * 24.0 * 365.0, np.nan),
            "entry_ms": entry,
            "day": _utc_day(ct[keep]),
            "qv24": sp.trailing_quote_volume(perp.qv, g),
            "cs_perp": cs_p,
            "ar_perp": ar_p,
            "spread_perp": sp.combine(cs_p, ar_p),
        }
        if spot is not None:
            gs = spot.index(entry)
            cs_s, ar_s = sp.trailing_spreads(spot.close, spot.high, spot.low, gs)
        else:
            cs_s = ar_s = np.full(entry.size, np.nan)
        d.update(cs_spot=cs_s, ar_spot=ar_s, spread_spot=sp.combine(cs_s, ar_s))
        if btc is not None:
            b1, b0 = btc.open_at(entry), btc.open_at(entry - BTC_LOOKBACK_H * HOUR_MS)
            with np.errstate(invalid="ignore", divide="ignore"):
                d["btc_ret7d"] = b1 / b0 - 1.0
        else:
            d["btc_ret7d"] = np.full(entry.size, np.nan)
        for h in horizons:
            d.update(
                _horizon_block(entry, h, perp_px, perp_end, perp.last_close, fs, holdout_start_ms, spot_px, spot_end)
            )
        frames.append(pd.DataFrame(d))
    out = pd.concat(frames, ignore_index=True)
    return out.sort_values(["pct", "tail", "calc_time"], kind="stable").reset_index(drop=True)


def event_columns(horizons: Sequence[int] = HORIZONS_H) -> list:
    base = [
        "symbol",
        "pct",
        "tail",
        "calc_time",
        "rate",
        "interval_h",
        "rate_ann",
        "entry_ms",
        "day",
        "qv24",
        "cs_perp",
        "ar_perp",
        "spread_perp",
        "cs_spot",
        "ar_spot",
        "spread_spot",
        "btc_ret7d",
    ]
    for h in horizons:
        n = hname(h)
        base += [
            f"ret_{n}",
            f"status_{n}",
            f"carry_long_{n}",
            f"nset_{n}",
            f"cgap_{n}",
            f"retlast_{n}",
            f"spot_ret_{n}",
            f"spot_status_{n}",
        ]
    return base


__all__ = [
    "KlineGridError",
    "HORIZONS_H",
    "HourlyGrid",
    "STATUS_COMPLETE",
    "build_symbol_events",
    "event_columns",
    "perp_spot_correlation",
]
