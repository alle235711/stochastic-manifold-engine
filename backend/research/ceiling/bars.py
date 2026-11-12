"""
Streaming 1-second bars from the replay events (crypto.mm.events): ONE pass, constant memory, no look-ahead.

A bar j of UTC day d covers [d + j s, d + (j + 1) s). Its fields describe the market AT THE END of the bar (state
variables, forward-filled through silent seconds) or what happened INSIDE it (flows):

    mid_end       mid of the last book update before the end of the bar            (state)
    half_spread   time-weighted mean of (ask − bid) / (ask + bid) inside the bar     (relative half spread)
    imb_tw        time-weighted mean of the top-of-book imbalance (bq − aq)/(bq + aq)
    imb_end       imbalance at the end of the bar
    micro_end     (microprice − mid)/mid at the end, microprice = (bid aq + ask bq)/(bq + aq)
    buy_q, sell_q quote volume of the taker-buy / taker-sell prints inside the bar
    n_trd         number of prints inside the bar
    fr_end        funding-rate estimate of the last Mark event (recorded data), NaN otherwise
    prem_end      (mark − index)/index at the end (recorded data)
    u_end         external-underlying mid at the end, NaN if its last quote is older than `stale_s`
    gap           1 if a recorder gap overlaps the bar (the bar is not used)

Day boundaries: `on_day(day_start_ns, arrays)` is called with 86400-long arrays when the stream crosses midnight or
at `finish`. The state is carried across days (a bar is never invented: before the first book update the state
fields are NaN).
"""

from __future__ import annotations

import math
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from crypto.mm.events import Book, Gap, Mark, Trade, UQuote, UTrade

NS = 1_000_000_000
DAY_NS = 86_400 * NS
BARS_PER_DAY = 86_400
FIELDS: Tuple[str, ...] = (
    "mid_end", "half_spread", "imb_tw", "imb_end", "micro_end", "buy_q", "sell_q", "n_trd", "fr_end", "prem_end",
    "u_end", "gap",
)
_NAN = float("nan")


def _empty_day() -> Dict[str, np.ndarray]:
    arr = {f: np.full(BARS_PER_DAY, np.nan) for f in FIELDS}
    arr["buy_q"][:] = 0.0
    arr["sell_q"][:] = 0.0
    arr["n_trd"][:] = 0.0
    arr["gap"][:] = 0.0
    return arr


class BarBuilder:
    def __init__(self, on_day: Callable[[int, Dict[str, np.ndarray]], None], *, stale_s: float = 60.0):
        self.on_day = on_day
        self.stale_ns = int(stale_s * NS)
        self._day_start: Optional[int] = None
        self._arr: Dict[str, np.ndarray] = {}
        self._bar_start = 0
        self._bar_end = 0
        self._idx = 0
        # market state
        self._mid = _NAN
        self._hs = _NAN
        self._imb = _NAN
        self._micro = _NAN
        self._fr = _NAN
        self._prem = _NAN
        self._u = _NAN
        self._u_ts: Optional[int] = None
        # accumulators of the current bar
        self._t_last = 0
        self._hs_acc = 0.0
        self._imb_acc = 0.0
        self._acc_t = 0
        self._buy = 0.0
        self._sell = 0.0
        self._n = 0
        self._gaps: List[Tuple[int, int]] = []
        self.events = 0
        self.last_ts: Optional[int] = None

    # ── bar bookkeeping ──────────────────────────────────────────────────────────────────────────────
    def _open_day(self, ts: int) -> None:
        self._day_start = ts - ts % DAY_NS
        self._arr = _empty_day()
        self._idx = int((ts - self._day_start) // NS)
        self._bar_start = self._day_start + self._idx * NS
        self._bar_end = self._bar_start + NS
        self._t_last = max(ts, self._bar_start)
        self._reset_acc()

    def _reset_acc(self) -> None:
        self._hs_acc = self._imb_acc = 0.0
        self._acc_t = 0
        self._buy = self._sell = 0.0
        self._n = 0

    def _close_bar(self) -> None:
        a, i = self._arr, self._idx
        end = self._bar_end
        if not math.isnan(self._hs) and end > self._t_last:
            dt = end - self._t_last
            self._hs_acc += self._hs * dt
            self._imb_acc += self._imb * dt
            self._acc_t += dt
        a["mid_end"][i] = self._mid
        if self._acc_t > 0:
            a["half_spread"][i] = self._hs_acc / self._acc_t
            a["imb_tw"][i] = self._imb_acc / self._acc_t
        a["imb_end"][i] = self._imb
        a["micro_end"][i] = self._micro
        a["buy_q"][i], a["sell_q"][i], a["n_trd"][i] = self._buy, self._sell, self._n
        a["fr_end"][i], a["prem_end"][i] = self._fr, self._prem
        if self._u_ts is not None and end - self._u_ts <= self.stale_ns:
            a["u_end"][i] = self._u
        self._t_last = end
        self._reset_acc()
        self._idx += 1
        self._bar_start = end
        self._bar_end = end + NS
        if self._idx == BARS_PER_DAY:
            self._emit()
            self._day_start += DAY_NS
            self._arr = _empty_day()
            self._idx = 0

    def _emit(self) -> None:
        arr, d0 = self._arr, self._day_start
        keep: List[Tuple[int, int]] = []
        for s, e in self._gaps:
            lo, hi = max(s, d0), min(e, d0 + DAY_NS)
            if hi > lo:
                arr["gap"][int((lo - d0) // NS): int((hi - 1 - d0) // NS) + 1] = 1.0
            if e > d0 + DAY_NS:
                keep.append((s, e))
        self._gaps = keep
        self.on_day(d0, arr)

    def _advance(self, ts: int) -> None:
        if self._day_start is None:
            self._open_day(ts)
        while ts >= self._bar_end:
            self._close_bar()

    # ── the stream ───────────────────────────────────────────────────────────────────────────────────
    def feed(self, e) -> None:
        ts = e.ts
        if self._day_start is None or ts >= self._bar_end:
            self._advance(ts)
        self.events += 1
        self.last_ts = ts
        t = type(e)
        if t is Book:
            if not math.isnan(self._hs) and ts > self._t_last:
                dt = ts - self._t_last
                self._hs_acc += self._hs * dt
                self._imb_acc += self._imb * dt
                self._acc_t += dt
            self._t_last = ts
            bid, ask, bq, aq = e.bid, e.ask, e.bq, e.aq
            if bid > 0 and ask >= bid:
                mid = 0.5 * (bid + ask)
                self._mid = mid
                self._hs = (ask - bid) / (ask + bid)
                tot = bq + aq
                if tot > 0:
                    self._imb = (bq - aq) / tot
                    self._micro = ((bid * aq + ask * bq) / tot - mid) / mid
                else:
                    self._imb = self._micro = _NAN
        elif t is Trade:
            q = e.price * e.qty
            if e.aggr > 0:
                self._buy += q
            else:
                self._sell += q
            self._n += 1
        elif t is Mark:
            self._fr = e.fr if math.isfinite(e.fr) else _NAN
            self._prem = (e.mark - e.index) / e.index if math.isfinite(e.index) and e.index > 0 else _NAN
        elif t is UQuote:
            if e.bid > 0 and e.ask >= e.bid:
                self._u = 0.5 * (e.bid + e.ask)
                self._u_ts = ts
        elif t is Gap:
            self._gaps.append((e.start, e.ts))
        elif t is UTrade:
            pass

    def add_gap(self, start_ns: int, end_ns: int) -> None:
        """Declare [start, end) unusable (a missing day, a recorder outage): the bars it overlaps get gap = 1."""
        if end_ns > start_ns:
            self._gaps.append((int(start_ns), int(end_ns)))

    def finish(self, until_ns: Optional[int] = None, *, tail_gap_s: Optional[float] = None) -> None:
        """
        Close every bar up to `until_ns` (exclusive; default: the end of the current day) and emit the day.
        `tail_gap_s`: bars later than that many seconds after the LAST event are flagged as a gap (a partial day must
        not be completed with the forward-filled state of its last quote).
        """
        if self._day_start is None:
            return
        stop = self._day_start + DAY_NS if until_ns is None else int(until_ns)
        if tail_gap_s is not None and self.last_ts is not None:
            self.add_gap(self.last_ts + int(tail_gap_s * NS), stop)
        while self._bar_end <= stop and self._idx < BARS_PER_DAY:
            self._close_bar()
            if self._day_start is None:
                return
        if self._idx > 0 and self._idx < BARS_PER_DAY and self._bar_start >= stop:
            self._emit()
            self._arr = _empty_day()
            self._idx = 0
            self._bar_start = self._day_start
            self._bar_end = self._bar_start + NS


def attach_funding(arrays: Dict[str, np.ndarray], day_start_ns: int, settle_ts_ns: np.ndarray,
                   rate: np.ndarray) -> None:
    """Fill `fr_end` of a day from a step function of settlements (bulk source): last settled rate at each bar end."""
    if settle_ts_ns.size == 0:
        return
    ends = day_start_ns + (np.arange(BARS_PER_DAY, dtype=np.int64) + 1) * NS
    pos = np.searchsorted(settle_ts_ns, ends, side="right") - 1
    ok = pos >= 0
    out = np.full(BARS_PER_DAY, np.nan)
    out[ok] = rate[pos[ok]]
    arrays["fr_end"] = out
