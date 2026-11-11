"""
Normalised events of the replay. Timestamps are integer NANOSECONDS on ONE clock per source
(recorder: receive time `rx`; bulk: exchange time), see C1_THEORY §6.1(v).

Ordering at equal timestamps: Gap, then Trade, then Book — a trade at t is matched against the book strictly
before t (a book update at the same instant may be the trade's own consequence), C1_THEORY Def. 2.1.
C2 (C2_THEORY §1): the external underlying (UQuote, UTrade from the equity recorder) and the perpetual's mark /
funding stream (Mark) come after them; they never fill an order, they only inform the policies.
"""

from __future__ import annotations

import heapq
from typing import Dict, Iterable, Iterator, NamedTuple, Optional


class Book(NamedTuple):
    ts: int
    bid: float
    ask: float
    bq: float
    aq: float


class Trade(NamedTuple):
    ts: int
    price: float
    qty: float
    aggr: int  # +1 taker buy, −1 taker sell
    ex_ms: Optional[int] = None  # exchange time when the clock is rx (diagnostics only)


class Gap(NamedTuple):
    ts: int  # end of the gap (first data after it)
    start: int


class UQuote(NamedTuple):
    """Top of book of the external underlying (e.g. IEX via Alpaca); prices in the underlying's currency."""

    ts: int
    bid: float
    ask: float
    bq: float
    aq: float


class UTrade(NamedTuple):
    ts: int
    price: float
    qty: float


class Mark(NamedTuple):
    """Perpetual mark-price stream: mark, index, current funding-rate estimate (fraction per funding period)."""

    ts: int
    mark: float
    index: float
    fr: float


_ORDER = {Gap: 0, Trade: 1, Book: 2, UQuote: 3, UTrade: 3, Mark: 4}


def sort_key(e) -> tuple:
    return (e.ts, _ORDER[type(e)])


class Monotone:
    """
    Wraps one source stream and makes it non-decreasing in ts (a wall-clock step back of the recorder host, or
    a row slightly out of order in a bulk file, would otherwise break the merge and every causal guard).
    Regressions are clamped to the previous timestamp and counted in `stats[name]`.
    """

    def __init__(self, it: Iterable, name: str, stats: Dict[str, int]):
        self._it, self.name, self.stats = iter(it), name, stats
        self._last: Optional[int] = None
        stats.setdefault(name, 0)

    def __iter__(self) -> Iterator:
        for e in self._it:
            if self._last is not None and e.ts < self._last:
                self.stats[self.name] += 1
                e = e._replace(ts=self._last)
            self._last = e.ts
            yield e


def merge(*streams: Iterable) -> Iterator:
    """Time-ordered merge (each input must already be non-decreasing; wrap with Monotone)."""
    return heapq.merge(*streams, key=sort_key)
