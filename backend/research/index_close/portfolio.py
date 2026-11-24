"""
research/index_close/portfolio.py — 1000 EUR account on an index CFD at 20:1 (pure).
================================================================================
One position at most per session, opened at the entry bar and closed at the exit bar,
the stop, or the ESMA margin close-out, whichever comes first (bars in time order).
Integer units of 1 index point x 1 USD; commission max(1 USD, 0.005% notional) per
order; one full spread (points) per round trip; negative balance protection.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

COMM_RATE = 5e-5
COMM_MIN = 1.0
MARGIN = 0.05
CLOSEOUT = 0.5


@dataclass
class Account:
    nav: np.ndarray          # NAV at the end of each session (after the trade, if any)
    units: np.ndarray        # signed units traded per session (0 = no trade)
    pnl: np.ndarray
    closeouts: int


def run(n_sessions: int, idx: np.ndarray, side: np.ndarray, size_mult: np.ndarray, entry: np.ndarray,
        entry_bar: np.ndarray, exit_bar: np.ndarray, exit_px: np.ndarray, stop_px: np.ndarray,
        bars: np.ndarray, spread_pts: float, slip_pts: float, nav0: float = 1000.0,
        l_cap: float = 20.0) -> Account:
    """Trades given per session index `idx` (sorted). `stop_px` NaN = no stop. `bars` is (n, 4) OHLC bid."""
    nav = np.empty(n_sessions)
    units_out = np.zeros(n_sessions, np.int64)
    pnl_out = np.zeros(n_sessions)
    v = nav0
    closeouts = 0
    k = 0
    for i in range(n_sessions):
        if k < idx.size and idx[k] == i and v > 0:
            f = min(float(size_mult[k]), l_cap)
            u = int(np.floor(f * v / entry[k]))
            if u > 0:
                s = int(side[k])
                a, b = int(entry_bar[k]), int(exit_bar[k])
                out = float(exit_px[k])
                margin_floor = CLOSEOUT * MARGIN * u * entry[k]
                for j in range(a, b):
                    lo, hi, op = bars[j, 2], bars[j, 1], bars[j, 0]
                    adverse = lo if s > 0 else hi
                    stp = stop_px[k]
                    if np.isfinite(stp) and ((s > 0 and lo <= stp) or (s < 0 and hi >= stp)):
                        out = (min(op, stp) - slip_pts) if s > 0 else (max(op, stp) + slip_pts)
                        break
                    eq = v + s * u * (adverse - entry[k])
                    if eq < margin_floor:
                        out = adverse - slip_pts if s > 0 else adverse + slip_pts
                        closeouts += 1
                        break
                cost = (max(COMM_MIN, COMM_RATE * u * entry[k]) + max(COMM_MIN, COMM_RATE * u * out)
                                                   + spread_pts * u)
                p = s * u * (out - entry[k]) - cost
                v = max(0.0, v + p)
                units_out[i] = s * u
                pnl_out[i] = p
            k += 1
        elif k < idx.size and idx[k] == i:
            k += 1
        nav[i] = v
    return Account(nav, units_out, pnl_out, closeouts)


def max_drawdown(nav: np.ndarray, nav0: float) -> float:
    path = np.concatenate([[nav0], nav])
    peak = np.maximum.accumulate(path)
    return float(np.max(1 - path / np.where(peak > 0, peak, 1)))
