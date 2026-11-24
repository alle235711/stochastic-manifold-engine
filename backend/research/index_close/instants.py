"""
research/index_close/instants.py — per-session prices at the registered instants (pure).
================================================================================
Input: 1-minute bid bars with New York OPEN minute ``t_ny`` (int64 minutes since the
epoch, sorted, unique) and OHLC. For each session the registered windows (rules.INSTANTS)
are looked up with ``searchsorted``: a "last close" in [a, b) uses only bars that END by
b (bar m covers [m, m+1), so m <= b-1); a "first open" in [a, b) uses only the first
quote at or after a. Nothing after the decision minute enters a decision field.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import List

import numpy as np

from research.index_close import calendar as cal

EPOCH = date(1970, 1, 1).toordinal()
O, H, L, C = 0, 1, 2, 3


@dataclass
class Sessions:
    day: np.ndarray            # datetime64[D] of each session (full sessions only)
    c_prev: np.ndarray         # close of the previous session (last bar in [close-5, close))
    p1000: np.ndarray
    p1530: np.ndarray
    p_close: np.ndarray        # last bar in [15:55, 16:00)
    entry_px: np.ndarray       # (S, 2): latency 1, 5
    entry_idx: np.ndarray      # (S, 2) bar index of the entry bar, -1 if missing
    exit_px: np.ndarray
    exit_idx: np.ndarray       # bar index of the exit bar, -1 if missing


LATENCIES = (1, 5)


def _last_close(t: np.ndarray, px: np.ndarray, base: int, a: int, b: int) -> float:
    lo = np.searchsorted(t, base + a, "left")
    hi = np.searchsorted(t, base + b, "left")
    return float(px[hi - 1, C]) if hi > lo else np.nan


def _first_open(t: np.ndarray, base: int, a: int, b: int) -> int:
    lo = np.searchsorted(t, base + a, "left")
    hi = np.searchsorted(t, base + b, "left")
    return int(lo) if hi > lo else -1


def build(t_ny: np.ndarray, px: np.ndarray, start: date, end: date) -> Sessions:
    days: List[date] = [d for d in cal.sessions(start, end) if not cal.is_early_close(d)]
    S = len(days)
    out = {k: np.full(S, np.nan) for k in ("c_prev", "p1000", "p1530", "p_close", "exit_px")}
    entry_px = np.full((S, len(LATENCIES)), np.nan)
    entry_idx = np.full((S, len(LATENCIES)), -1, np.int64)
    exit_idx = np.full(S, -1, np.int64)
    for i, d in enumerate(days):
        base = (d.toordinal() - EPOCH) * 1440
        pv = cal.previous_session(d)
        pc = cal.close_minute(pv)
        out["c_prev"][i] = _last_close(t_ny, px, (pv.toordinal() - EPOCH) * 1440, pc - 5, pc)
        out["p1000"][i] = _last_close(t_ny, px, base, 595, 600)
        out["p1530"][i] = _last_close(t_ny, px, base, 925, 930)
        out["p_close"][i] = _last_close(t_ny, px, base, 955, 960)
        for j, lat in enumerate(LATENCIES):
            k = _first_open(t_ny, base, 930 + lat, 935 + lat)
            entry_idx[i, j] = k
            if k >= 0:
                entry_px[i, j] = px[k, O]
        k = _first_open(t_ny, base, 959, 975)
        exit_idx[i] = k
        if k >= 0:
            out["exit_px"][i] = px[k, O]
    return Sessions(np.array([np.datetime64(d, "D") for d in days]), out["c_prev"], out["p1000"], out["p1530"],
                    out["p_close"], entry_px, entry_idx, out["exit_px"], exit_idx)


def count_complete(t_ny: np.ndarray, start: date, end: date, latency: int) -> int:
    """Row-PRESENCE metadata only (no price touched): full sessions in [start, end] with every instant a trade
    of the given latency needs (C_prev, P_1530, P_close for sigma, entry, exit)."""
    n = 0
    for d in cal.sessions(start, end):
        if cal.is_early_close(d):
            continue
        base = (d.toordinal() - EPOCH) * 1440
        pv = cal.previous_session(d)
        pc = cal.close_minute(pv)
        pb = (pv.toordinal() - EPOCH) * 1440

        def has(b0: int, a: int, b: int) -> bool:
            return np.searchsorted(t_ny, b0 + b, "left") > np.searchsorted(t_ny, b0 + a, "left")

        if (has(pb, pc - 5, pc) and has(base, 925, 930) and has(base, 930 + latency, 935 + latency)
                and has(base, 959, 975) and has(base, 955, 960)):   # P_close added after the audit (F3)
            n += 1
    return n
