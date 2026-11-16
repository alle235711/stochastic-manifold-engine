"""Pure capture rule R_ann: 1-second bars, entry at the HIGH, exit at the LOW (pessimistic), no look-ahead."""
from __future__ import annotations

import numpy as np

from crypto.annreact.rules import SLOT_S


def bars_from_trades(ts_ms, price):
    """Trades -> 1-second bars labelled by their open (ms): (open_time, high, low, close). Seconds without a print are absent."""
    ts = np.asarray(ts_ms, dtype=np.int64)
    p = np.asarray(price, dtype=float)
    if ts.size == 0:
        z = np.zeros(0)
        return np.zeros(0, dtype=np.int64), z, z.copy(), z.copy()
    order = np.argsort(ts, kind="stable")
    ts, p = ts[order], p[order]
    sec = ts // 1000 * 1000
    uniq, start = np.unique(sec, return_index=True)
    hi = np.maximum.reduceat(p, start)
    lo = np.minimum.reduceat(p, start)
    close = p[np.r_[start[1:], p.size] - 1]
    return uniq, hi, lo, close


def first_bar(t: np.ndarray, s0: int, d: int, slot: int = SLOT_S) -> int:
    """Index of the first bar opening in [s0 + d, s0 + d + slot) seconds, -1 if none."""
    i = int(np.searchsorted(t, s0 + d * 1000, side="left"))
    return i if i < t.size and t[i] < s0 + (d + slot) * 1000 else -1


def capture(t, hi, lo, t0: int, d: int, x: int, side: int = 1):
    """(G, status). Long: ln(exit LOW / entry HIGH). Short: ln(entry LOW / exit HIGH). status ok | no_entry | no_exit."""
    s0 = int(t0) // 1000 * 1000
    ib = first_bar(t, s0, d)
    if ib < 0:
        return float("nan"), "no_entry"
    ix = first_bar(t, s0, x)
    if ix < 0:
        return float("nan"), "no_exit"
    g = np.log(lo[ix] / hi[ib]) if side > 0 else np.log(lo[ib] / hi[ix])
    return float(g), "ok"


def price_before(t, close, s0: int, d: int) -> float:
    """Close of the last bar opening before s0 + d seconds (descriptive profile only, never an execution price)."""
    i = int(np.searchsorted(t, s0 + d * 1000, side="left")) - 1
    return float(close[i]) if i >= 0 else float("nan")
