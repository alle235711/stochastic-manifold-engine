"""
crypto/thinbook/fills.py — the fill rule as state-independent candidate events (pure; no I/O).

Our quote of minute m depends only on the index (ask = ceil_tick(I^c_{m−1}(1+δ)), bid = floor_tick(I^c_{m−1}(1−δ))),
never on our position, so "which prints would fill an order resting on this side" can be computed once per symbol
and configuration. The state machine (replay.py) then consumes the events of the side it is quoting.

Rules (rules.ReplayRule):
  * the order of minute m is live on [t_m + L, t_{m+1} + L): a print at time t meets the order of minute
    floor((t − L) / 60 s), i.e. the stale order for L seconds after every re-peg;
  * an ask at p is filled only by a taker-Buy print with price STRICTLY > p, a bid only by a taker-Sell print with
    price STRICTLY < p; available quantity = the print's quantity; never on touch;
  * phantom arbitrageur: I^h_m > p_m (1+φ) (ask) or I^l_m < p_m (1−φ) (bid) fills the whole remainder at p_m in
    minute m (event stamped at the last millisecond of the minute, after that minute's prints);
  * the hedge of a fill in minute m is priced at the worst index of that minute (F* = I^h_m for our sells,
    I^l_m for our buys); without an index candle for the fill minute F* = the print's own price (counted).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

import numpy as np

from .panel import MIN_MS, SymbolPanel, premium_at_hour_end

PRINT, PHANTOM = 0, 1


def tick_ceil(x: np.ndarray, tick: float) -> np.ndarray:
    return np.ceil(np.asarray(x, float) / tick - 1e-9) * tick


def tick_floor(x: np.ndarray, tick: float) -> np.ndarray:
    return np.floor(np.asarray(x, float) / tick + 1e-9) * tick


def quotes(ic: np.ndarray, delta: float, tick: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(F0, ask, bid) per minute: F0[m] = I^c_{m−1} (NaN for m = 0 or a missing candle → no order in minute m)."""
    f0 = np.concatenate(([np.nan], np.asarray(ic, float)[:-1]))
    return f0, tick_ceil(f0 * (1.0 + delta), tick), tick_floor(f0 * (1.0 - delta), tick)


@dataclass
class SideEvents:
    """Candidate fills of an order resting on one side, sorted by time."""

    t: np.ndarray  # ms (absolute)
    m: np.ndarray  # fill minute (grid index)
    p: np.ndarray  # our price
    f0: np.ndarray  # index the quote was pegged to
    fstar: np.ndarray  # worst index of the fill minute for the hedge
    pi: np.ndarray  # Hyperliquid premium used for the hedge (0 where unknown)
    qty: np.ndarray  # available coin quantity (inf for a phantom fill)
    kind: np.ndarray  # PRINT / PHANTOM
    through: np.ndarray = None  # diagnostic: our price lies beyond the last opposite-side print of the last 10 min
    n_fstar_fallback: int = 0
    n_pi_missing: int = 0

    def __len__(self) -> int:
        return int(self.t.size)


def _side(pan: SymbolPanel, *, sell: bool, f0, quote, latency_ms: int, phantom: float, pi_end) -> SideEvents:
    nm = pan.n_minutes
    worst = pan.ih if sell else pan.il
    # real prints
    rel = pan.p_ts - pan.start_ms
    mf = rel // MIN_MS
    mo = (rel - latency_ms) // MIN_MS
    want = 1 if sell else -1
    sel = (mo >= 0) & (mf < nm) & (pan.p_side == want)
    idx = np.flatnonzero(sel)
    q = quote[mo[idx]]
    px = pan.p_price[idx]
    hit = np.isfinite(q) & ((px > q) if sell else (px < q)) & (pan.p_qty[idx] > 0)
    idx = idx[hit]
    t1, m1, p1, f1 = pan.p_ts[idx], mf[idx], q[hit], f0[mo[idx]]
    q1, k1 = pan.p_qty[idx].astype(float), np.full(idx.size, PRINT, np.int8)
    # phantom arbitrageur
    with np.errstate(invalid="ignore"):
        ph = np.isfinite(quote) & np.isfinite(worst) & (
            (worst > quote * (1.0 + phantom)) if sell else (worst < quote * (1.0 - phantom))
        )
    m2 = np.flatnonzero(ph)
    t2 = pan.start_ms + (m2 + 1) * MIN_MS - 1
    p2, f2 = quote[m2], f0[m2]
    q2, k2 = np.full(m2.size, np.inf), np.full(m2.size, PHANTOM, np.int8)
    px_all = np.concatenate((px[hit], p2))  # the print's own price (the quote for a phantom event)
    t = np.concatenate((t1, t2)).astype(np.int64)
    m = np.concatenate((m1, m2)).astype(np.int64)
    p = np.concatenate((p1, p2))
    f = np.concatenate((f1, f2))
    qty = np.concatenate((q1, q2))
    kind = np.concatenate((k1, k2))
    order = np.lexsort((kind, t))
    t, m, p, f, qty, kind = t[order], m[order], p[order], f[order], qty[order], kind[order]
    fstar = worst[m]
    bad = ~np.isfinite(fstar)
    fstar = np.where(bad, px_all[order], fstar)  # no index candle: the print went through p, so F* is at least there
    pi = pi_end[m // 60]
    miss = ~np.isfinite(pi)
    # diagnostic only (no effect on fills or P&L): was our quote probably THROUGH the Kraken book? An ask below the
    # last taker-Sell print (a price at which the book was bidding) of the last 10 minutes, or a bid above the last
    # taker-Buy print, would have executed at once as a taker in reality.
    opp = pan.p_side == -want
    ot, op = pan.p_ts[opp], pan.p_price[opp]
    j = np.searchsorted(ot, t, side="left") - 1
    recent = (j >= 0) & ((t - ot[np.maximum(j, 0)]) <= 10 * MIN_MS) if ot.size else np.zeros(t.size, bool)
    ref = op[np.maximum(j, 0)] if ot.size else np.zeros(t.size)
    through = recent & ((p < ref) if sell else (p > ref))
    return SideEvents(
        t=t, m=m, p=p, f0=f, fstar=fstar, pi=np.where(miss, 0.0, pi), qty=qty, kind=kind, through=through,
        n_fstar_fallback=int(bad.sum()), n_pi_missing=int(miss.sum()),
    )


def build_events(pan: SymbolPanel, *, delta: float, latency_s: float, phantom: float) -> Tuple[SideEvents, SideEvents]:
    """(ask events, bid events): fills of a resting SELL order and of a resting BUY order."""
    f0, ask, bid = quotes(pan.ic, delta, pan.tick)
    pi_end = premium_at_hour_end(pan.pih)
    lat = int(round(latency_s * 1000))
    return (
        _side(pan, sell=True, f0=f0, quote=ask, latency_ms=lat, phantom=phantom, pi_end=pi_end),
        _side(pan, sell=False, f0=f0, quote=bid, latency_ms=lat, phantom=phantom, pi_end=pi_end),
    )
