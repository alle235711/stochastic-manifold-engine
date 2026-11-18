"""
research/listing_age/panel.py — hourly bars + funding of ONE symbol -> its daily arrays on the decision grid (pure).

Grid: decision instants T[0..n] (00:00 UTC, step 1 day); day d runs from T[d] to T[d+1] (n days, n+1 instants).
Everything at index d uses only bars that OPEN before T[d] (trailing volume, spread) or the bar opening AT T[d]
(execution, the decision is taken at T[d] and executed during that hour), except the day-d outcomes (exit price,
funding, intraday extremes), which are P&L of the day and use bars opening in [T[d], T[d+1]] by construction.

Outputs (length n, float, NaN = not available):
  vwap      VWAP (quote_volume / volume) of the bar opening at T[d]; NaN if that bar is missing or has volume 0
  exit_px   price at which a position entered at T[d] is valued/closed at T[d+1]: vwap of the bar opening at T[d+1]
            when tradable; else VWAP of the last bar with volume > 0 opening in [T[d], T[d+1]); else vwap[d]
  closed    1.0 when exit_px did NOT come from a tradable bar at T[d+1] (the position is force-closed that day)
  qv_trail  sum of quote_volume of the bars opening in [T[d] - vol_days, T[d])
  ar_spread Abdi–Ranaldo full quoted-spread estimate from the 24 bars before T[d] (crypto.f1.spread)
  fund_unit sum over settlements tau in (T[d], T[d+1]] of rate * P(tau) / vwap[d]; P(tau) = close of the bar that
            ends at tau (ratio 1 if missing). Funding P&L of a signed weight w is -w * fund_unit.
  hi_ratio  max high / vwap[d] over bars opening in [T[d], T[d+1])   (stress, short side)
  lo_ratio  min low / vwap[d] over the same bars                      (stress, long side)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

import numpy as np

from crypto.f1.spread import trailing_spreads

from .rules import DAY_MS, HOUR_MS

FIELDS = ("vwap", "exit_px", "closed", "qv_trail", "ar_spread", "fund_unit", "hi_ratio", "lo_ratio")


@dataclass(frozen=True)
class Bars:
    open_time: np.ndarray  # int64 ms, strictly increasing, multiples of 1 h
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    quote_volume: np.ndarray


def _empty(n: int) -> Dict[str, np.ndarray]:
    out = {f: np.full(n, np.nan) for f in FIELDS}
    out["closed"] = np.zeros(n)
    out["fund_unit"] = np.zeros(n)
    return out


def daily_arrays(
    bars: Bars,
    fund_time: np.ndarray,
    fund_rate: np.ndarray,
    grid: np.ndarray,
    *,
    vol_days: int = 30,
) -> Dict[str, np.ndarray]:
    """Daily arrays of one symbol on the decision grid `grid` (n+1 instants => n days)."""
    grid = np.asarray(grid, dtype=np.int64)
    n = grid.size - 1
    out = _empty(n)
    t = np.asarray(bars.open_time, dtype=np.int64)
    if n <= 0 or t.size == 0:
        return out
    if np.any(np.diff(t) <= 0):
        raise ValueError("bars.open_time must be strictly increasing")
    if np.any(t % HOUR_MS):
        raise ValueError("bars.open_time must be on the hourly grid")
    if np.any(np.diff(grid) != DAY_MS):
        raise ValueError("grid must have a 1-day step")
    v = np.asarray(bars.volume, float)
    qv = np.asarray(bars.quote_volume, float)
    with np.errstate(invalid="ignore", divide="ignore"):
        bar_vwap = np.where(v > 0, qv / v, np.nan)

    # bar index opening exactly at each grid instant (or -1)
    pos = np.searchsorted(t, grid)
    at = np.where((pos < t.size) & (t[np.minimum(pos, t.size - 1)] == grid), pos, -1)
    px_at = np.where(at >= 0, bar_vwap[np.maximum(at, 0)], np.nan)  # length n+1
    out["vwap"] = px_at[:-1].copy()

    # exit price: tradable bar at T[d+1], else last bar with volume > 0 opening in [T[d], T[d+1]), else vwap[d]
    nxt = px_at[1:]
    lo_i = np.searchsorted(t, grid[:-1], side="left")
    hi_i = np.searchsorted(t, grid[1:], side="left")  # bars [lo_i, hi_i) open in [T[d], T[d+1])
    tradable = np.isfinite(bar_vwap)
    last_tr = np.where(tradable, np.arange(t.size), -1)
    last_tr = np.maximum.accumulate(last_tr)  # index of the last tradable bar at or before each index
    exit_px = nxt.copy()
    closed = np.zeros(n)
    miss = ~np.isfinite(nxt)
    for d in np.nonzero(miss)[0]:
        j = last_tr[hi_i[d] - 1] if hi_i[d] - 1 >= 0 else -1
        if j >= lo_i[d] and j >= 0:
            exit_px[d] = bar_vwap[j]
        else:
            exit_px[d] = out["vwap"][d]
        closed[d] = 1.0
    out["exit_px"] = exit_px
    out["closed"] = closed

    # trailing quote volume over [T[d] - vol_days, T[d])
    cqv = np.concatenate([[0.0], np.cumsum(np.where(np.isfinite(qv), qv, 0.0))])
    a = np.searchsorted(t, grid[:-1] - vol_days * DAY_MS, side="left")
    b = lo_i  # bars opening before T[d]
    out["qv_trail"] = cqv[b] - cqv[a]

    # Abdi–Ranaldo spread from the 24 bars before T[d], on a regular hourly grid
    first = int(t[0])
    m = int((t[-1] - first) // HOUR_MS) + 1
    reg_h = np.full(m, np.nan)
    reg_l = np.full(m, np.nan)
    reg_c = np.full(m, np.nan)
    gi = ((t - first) // HOUR_MS).astype(np.int64)
    reg_h[gi], reg_l[gi], reg_c[gi] = bars.high, bars.low, bars.close
    eidx = (grid[:-1] - first) // HOUR_MS
    ok = (eidx >= 0) & (eidx <= m)
    ar = np.full(n, np.nan)
    if ok.any():
        _, ar_ok = trailing_spreads(reg_c, reg_h, reg_l, np.minimum(eidx[ok], m).astype(np.int64))
        ar[ok] = ar_ok
    out["ar_spread"] = ar

    # intraday extremes over bars opening in [T[d], T[d+1])
    hi_r = np.full(n, np.nan)
    lo_r = np.full(n, np.nan)
    h = np.asarray(bars.high, float)
    lw = np.asarray(bars.low, float)
    for d in range(n):
        if hi_i[d] > lo_i[d] and np.isfinite(out["vwap"][d]):
            hi_r[d] = np.nanmax(h[lo_i[d]:hi_i[d]]) / out["vwap"][d]
            lo_r[d] = np.nanmin(lw[lo_i[d]:hi_i[d]]) / out["vwap"][d]
    out["hi_ratio"], out["lo_ratio"] = hi_r, lo_r

    # funding: settlements tau in (T[d], T[d+1]] accrue to day d
    ft = (np.round(np.asarray(fund_time, dtype=np.float64) / 1000.0) * 1000.0).astype(np.int64)
    fr = np.asarray(fund_rate, float)
    keep = np.isfinite(fr)
    ft, fr = ft[keep], fr[keep]
    fund = np.zeros(n)
    if ft.size:
        dd = np.searchsorted(grid, ft, side="left") - 1  # T[dd] < tau <= T[dd+1]
        inside = (dd >= 0) & (dd < n)
        # close of the bar that ends at tau: the last bar opening at or before tau - 1 ms, if it opens at tau - 1 h
        bi = np.searchsorted(t, ft - 1, side="right") - 1
        valid_bar = (bi >= 0) & (t[np.maximum(bi, 0)] == ft - HOUR_MS)
        p_tau = np.where(valid_bar, np.asarray(bars.close, float)[np.maximum(bi, 0)], np.nan)
        for k in np.nonzero(inside)[0]:
            d = dd[k]
            base = out["vwap"][d]
            if not np.isfinite(base):
                continue
            ratio = p_tau[k] / base if np.isfinite(p_tau[k]) else 1.0
            fund[d] += fr[k] * ratio
    out["fund_unit"] = fund
    return out
