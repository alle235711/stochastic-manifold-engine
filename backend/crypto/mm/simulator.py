"""
Event-driven replay under the strict fill rule (C1_THEORY §2, §6.1). One pass over the merged stream feeds many
agents; an agent = one policy at one latency. Memory is O(fills of the current day + events inside one latency
window), independent of the length of the replay.

Timing of an agent with latency L (ns):
  * information: an event with timestamp x is delivered to the policy at x + L + 1 (first instant at which
    x < t − L), then the policy decides; a decision at t places orders that are LIVE from t + L and cancels that
    are EFFECTIVE at t + L (until then the old order can still be filled);
  * fills: a trade at time s fills a resting order iff live < s <= cancel_effective and it prints strictly through
    the order's price (mode "through"); "volume_through" fills min(remaining, print qty) per through print (lower
    bound of Prop. 2.3); "touch" also fills at equality (upper bound, sensitivity only);
  * fill price = the order's limit; fee = maker rate x notional (None if unknown: no net figure);
  * our own fills reach the policy with the same latency (execution report).
Accounting per UTC day (Prop. 1.1 / Cor. 1.2): inventory carried, horizon mids clipped at the day end, pre-trade
true mid at each fill, funding (perpetuals) when settlement data are given.
"""

from __future__ import annotations

import heapq
import math
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Sequence, Tuple

import numpy as np

from models.market_making import fill_model as fm
from models.market_making import pnl
from models.market_making.causal import LookAheadError

from .events import Book, Gap, Mark, Trade, UQuote, UTrade
from .policies import Policy, View
from .sources import NS_PER_DAY

FILL_MODES = ("through", "volume_through", "touch")
# How a UTC day is judged complete (see Simulator.run):
#   tail_1s : legacy — only the LAST day of the stream can be partial (last event > 1 s before midnight)
#   bulk    : the daily archive file was read in full => complete, whatever the time of the last event
#   rec     : recorder data — partial only with a recorded gap or a silence > `partial_silence_ns` at the start/end
DAY_COMPLETENESS = ("tail_1s", "bulk", "rec")
DEFAULT_PARTIAL_SILENCE_NS = 15 * 60 * 1_000_000_000


@dataclass
class SimConfig:
    tick: float
    order_qty: float  # base units per order (= one GLFT inventory unit)
    max_units: int
    capital: float
    maker_fee: Optional[float]  # None = unknown
    fill_mode: str = "through"
    participation_cap: Optional[float] = 0.05
    min_requote_ns: int = 250_000_000
    horizons_ns: Tuple[int, ...] = (1_000_000_000, 10_000_000_000, 60_000_000_000)
    decomp_horizon_ns: int = 60_000_000_000
    day_completeness: str = "tail_1s"
    partial_silence_ns: int = DEFAULT_PARTIAL_SILENCE_NS

    def __post_init__(self):
        if self.fill_mode not in FILL_MODES:
            raise ValueError(f"fill_mode must be one of {FILL_MODES}")
        if self.day_completeness not in DAY_COMPLETENESS:
            raise ValueError(f"day_completeness must be one of {DAY_COMPLETENESS}")
        if self.partial_silence_ns <= 0:
            raise ValueError("partial_silence_ns must be positive")


@dataclass
class Order:
    side: int  # +1 bid, −1 ask
    px: int  # ticks
    qty: float
    live: int
    cancel: float = math.inf  # effective cancel time
    fair: float = float("nan")  # C2: fair value of the decision that placed the order


@dataclass
class DayResult:
    day: str
    n_fills: int
    n_buy: int
    n_sell: int
    volume_quote: float
    decomposition: Dict[str, Optional[float]]
    ret: float
    ret_net: Optional[float]
    bh: float
    excess_vs_bh: float
    excess_vs_bh_net: Optional[float]
    max_abs_units: float
    end_units: float
    n_orders: int
    gap_s: float
    identity_residual: float  # |decomposition − direct cash/inventory accounting|
    covered_s: float = 86400.0  # seconds of the UTC day covered by market data (< 86400 only for a partial day)
    reason: str = ""  # why the day is complete / partial (shown in the Days table of the report)


@dataclass
class _Fill:
    ts: int
    side: int
    qty: float
    px: float
    mid: float
    fee: Optional[float]
    mid_h: float = float("nan")  # clipped decomposition horizon
    markouts: Optional[List[float]] = None
    fair: float = float("nan")  # fair value behind the filled quote (C2 policies), at the decision that placed it


class Agent:
    def __init__(self, name: str, policy: Policy, latency_ns: int, cfg: SimConfig):
        self.name, self.policy, self.L, self.cfg = name, policy, int(latency_ns), cfg
        self.queue: Deque = deque()  # (ts, kind, payload) awaiting visibility
        self.orders: Dict[int, List[Order]] = {1: [], -1: []}
        self.vis_bid = self.vis_ask = float("nan")
        self.vis_units = 0
        self.vis_market_notional = 0.0
        self.last_requote = {1: -(10**30), -1: -(10**30)}
        self.inv = 0.0  # true inventory, base units
        self.cash = 0.0
        self.day_filled_notional = 0.0
        self.fills: List[_Fill] = []
        self.all_markouts: List[Tuple[int, int, List[float]]] = []  # (ts, side, markouts) for the curve
        self.fair_edges: List[float] = []  # C2: side·(F − p)/p at each fill (the planned edge vs fair value)
        self.days: List[DayResult] = []
        self.n_orders_day = 0
        self.max_abs_units_day = 0.0
        self.decisions: List[Tuple[int, Optional[int], Optional[int]]] = []  # decision log (anti look-ahead tests)
        self.keep_decisions = False
        self._last_delivered = -(10**30)
        self._dirty = True  # something the quotes depend on changed since the last decision
        self._never = bool(getattr(policy, "never_quotes", False))
        self._blocked = False  # last decision was blocked by the participation cap
        self.funding_day = 0.0
        self.gap_ns_day = 0

    # ── information ──
    def push(self, kind: str, ts: int, payload) -> None:
        self.queue.append((ts, kind, payload))

    def next_delivery(self) -> Optional[int]:
        return self.queue[0][0] + self.L + 1 if self.queue else None

    def deliver_until(self, now: int) -> None:
        """Deliver every queued event visible strictly before `now`, deciding after each delivery instant."""
        while self.queue and self.queue[0][0] + self.L + 1 <= now:
            t_dec = self.queue[0][0] + self.L + 1
            while self.queue and self.queue[0][0] + self.L + 1 == t_dec:
                ts, kind, payload = self.queue.popleft()
                if ts >= t_dec - self.L:
                    raise LookAheadError(f"{self.name}: event at {ts} delivered at {t_dec} with latency {self.L}")
                self._observe(kind, payload)
            if self._never:
                continue
            if self._dirty or self._blocked or self.policy.wants_decision(t_dec):
                self._decide(t_dec)

    def _observe(self, kind: str, e) -> None:
        if kind == "book":
            if e.bid > 0 and e.ask > e.bid and (e.bid != self.vis_bid or e.ask != self.vis_ask):
                self.vis_bid, self.vis_ask = e.bid, e.ask
                self._dirty = True
            self.policy.observe_book(e)
        elif kind == "trade":
            self.vis_market_notional += e.price * e.qty
            self.policy.observe_trade(e)
        elif kind == "fill":
            self.vis_units += e
            self._dirty = True
        elif kind == "gap":
            self.policy.observe_gap(e)
            self._dirty = True
        elif kind == "under":
            self.policy.observe_underlying(e)
            if self.policy.uses_underlying:
                self._dirty = True
        elif kind == "mark":
            self.policy.observe_mark(e)

    def _participation_ok(self) -> bool:
        cap = self.cfg.participation_cap
        if cap is None:
            return True
        nxt = self.order_notional_estimate()
        return self.day_filled_notional + nxt <= cap * self.vis_market_notional

    def order_notional_estimate(self) -> float:
        m = 0.5 * (self.vis_bid + self.vis_ask)
        return self.cfg.order_qty * m if math.isfinite(m) else 0.0

    def _decide(self, t: int) -> None:
        if not (math.isfinite(self.vis_bid) and math.isfinite(self.vis_ask)):
            return
        units = int(round(self.vis_units / self.cfg.order_qty))
        ok = self._participation_ok()
        v = View(t, self.L, self.vis_bid, self.vis_ask, self.cfg.tick, units, ok)
        want_b, want_a = self.policy.decide(v, self.cfg.max_units)
        self._blocked = not ok
        self._dirty = False
        if self.keep_decisions:
            self.decisions.append((t, want_b, want_a))
        for side, want in ((1, want_b), (-1, want_a)):
            self._requote(side, want, t)

    def _working(self, side: int) -> Optional[Order]:
        for o in self.orders[side]:
            if o.cancel == math.inf:
                return o
        return None

    def _requote(self, side: int, want: Optional[int], t: int) -> None:
        self.orders[side] = [o for o in self.orders[side] if o.cancel >= t]  # drop orders already gone
        cur = self._working(side)
        if (cur is None and want is None) or (cur is not None and want is not None and cur.px == want):
            return
        if t - self.last_requote[side] < self.cfg.min_requote_ns:
            self._dirty = True  # throttled: retry at the next delivery
            return
        self.last_requote[side] = t
        if cur is not None:
            cur.cancel = t + self.L  # still fillable until the cancel reaches the book
        if want is not None:
            self.orders[side].append(Order(side, want, self.cfg.order_qty, t + self.L, fair=self.policy.last_fair))
            self.n_orders_day += 1

    def cancel_all_now(self, t: int) -> None:
        for side in (1, -1):
            for o in self.orders[side]:
                o.cancel = min(o.cancel, t)

    # ── market ──
    def on_trade(self, tr: Trade, true_mid: float, tick: float) -> List[_Fill]:
        out: List[_Fill] = []
        side = 1 if tr.aggr == fm.TAKER_SELL else -1
        book = self.orders[side]
        if not book:
            return out
        pt = fm.to_ticks(tr.price, tick)
        mode = "touch" if self.cfg.fill_mode == "touch" else "through"
        keep = []
        for o in book:
            if o.cancel < tr.ts:
                continue  # garbage: cancelled before this trade
            if o.live < tr.ts <= o.cancel and fm.fills(side, o.px, o.live, tr.aggr, pt, tr.ts, mode):
                q = o.qty if self.cfg.fill_mode != "volume_through" else min(o.qty, tr.qty)
                f = self._fill(tr.ts, side, q, o.px * tick, true_mid, o.fair)
                out.append(f)
                o.qty -= q
                if o.qty > 1e-15:
                    keep.append(o)
            else:
                keep.append(o)
        self.orders[side] = keep
        return out

    def _fill(self, ts: int, side: int, q: float, px: float, mid: float, fair: float = float("nan")) -> _Fill:
        fee = None if self.cfg.maker_fee is None else self.cfg.maker_fee * q * px
        self.inv += side * q
        self.cash -= side * q * px + (fee or 0.0)
        self.day_filled_notional += q * px
        self.max_abs_units_day = max(self.max_abs_units_day, abs(self.inv) / self.cfg.order_qty)
        f = _Fill(ts, side, q, px, mid, fee, markouts=[float("nan")] * len(self.cfg.horizons_ns))
        if fair == fair:
            f.fair = fair
            self.fair_edges.append(side * (fair - px) / px)
        self.fills.append(f)
        self.push("fill", ts, side * q)
        return f

    # ── day accounting ──
    def close_day(
        self, day: str, mid_start: float, mid_end: float, q0: float, covered_s: float = 86400.0, reason: str = ""
    ) -> DayResult:
        fs = self.fills
        side = np.array([f.side for f in fs], dtype=float)
        qty = np.array([f.qty for f in fs])
        px = np.array([f.px for f in fs])
        mfill = np.array([f.mid for f in fs])
        mh = np.array([f.mid_h for f in fs])
        fees = None if self.cfg.maker_fee is None else np.array([f.fee for f in fs])
        d = pnl.decompose(
            side, qty, px, mfill, mh, mid_end, fees, q0=q0, mid_start=mid_start, funding_paid=self.funding_day
        )
        direct = pnl.direct_pnl(side, qty, px, mid_end, fees, q0=q0, mid_start=mid_start, funding_paid=self.funding_day)
        tot = d.net if d.net is not None else d.gross
        dm = pnl.daily_metrics(d.gross, d.net, self.cfg.capital, mid_start, mid_end)
        res = DayResult(
            day=day,
            n_fills=len(fs),
            n_buy=int(np.sum(side > 0)),
            n_sell=int(np.sum(side < 0)),
            volume_quote=float(np.sum(qty * px)),
            decomposition=d.as_dict(),
            ret=dm.ret,
            ret_net=dm.ret_net,
            bh=dm.bh,
            excess_vs_bh=dm.excess_vs_bh,
            excess_vs_bh_net=dm.excess_vs_bh_net,
            max_abs_units=self.max_abs_units_day,
            end_units=self.inv / self.cfg.order_qty,
            n_orders=self.n_orders_day,
            gap_s=self.gap_ns_day / 1e9,
            identity_residual=abs(tot - direct),
            covered_s=covered_s,
            reason=reason,
        )
        self.days.append(res)
        for f in fs:
            self.all_markouts.append((f.ts, f.side, f.markouts))
        self.fills = []
        self.n_orders_day = 0
        self.max_abs_units_day = abs(self.inv) / self.cfg.order_qty
        self.day_filled_notional = 0.0
        self.funding_day = 0.0
        self.gap_ns_day = 0
        return res


@dataclass
class RunStats:
    events: int = 0
    trades: int = 0
    books: int = 0
    gaps: int = 0
    under: int = 0
    marks: int = 0
    rx_minus_ex_ms: List[float] = field(default_factory=list)


class Simulator:
    def __init__(self, agents: Sequence[Agent], cfg: SimConfig, funding: Optional[Sequence[Tuple[int, float]]] = None):
        self._gaps: List[Tuple[int, int]] = []
        self._day_first: Optional[int] = None
        self._day_last: Optional[int] = None
        self.agents, self.cfg = list(agents), cfg
        self.mid = float("nan")
        self.funding = sorted(funding or [])
        self.stats = RunStats()
        self._targets: List[Tuple[int, int, int, int]] = []  # heap (target_ts, seq, agent_idx, slot)
        self._target_refs: Dict[int, Tuple[_Fill, int]] = {}
        self._seq = 0

    def _schedule(self, agent_idx: int, f: _Fill, day_end: int) -> None:
        tgt_dec = min(f.ts + self.cfg.decomp_horizon_ns, day_end)
        for slot, ts in [(-1, tgt_dec)] + [(i, f.ts + h) for i, h in enumerate(self.cfg.horizons_ns)]:
            self._seq += 1
            self._target_refs[self._seq] = (f, slot)
            heapq.heappush(self._targets, (ts, self._seq, agent_idx, slot))

    def _resolve_targets(self, before: int, inclusive: bool = False) -> None:
        """Assign the current mid (= last mid at or before target) to every target < before (<= if inclusive)."""
        h = self._targets
        while h and (h[0][0] < before or (inclusive and h[0][0] <= before)):
            _, seq, _, slot = heapq.heappop(h)
            f, slot = self._target_refs.pop(seq)
            if slot == -1:
                f.mid_h = self.mid
            else:
                f.markouts[slot] = f.side * (self.mid - f.mid) / f.mid

    def run(self, events) -> None:
        cfg = self.cfg
        day_end: Optional[int] = None
        day_start_mid = float("nan")
        q0 = [0.0] * len(self.agents)
        fund_i = 0
        it = iter(events)
        pending = next(it, None)
        last_ts: Optional[int] = None
        self._gaps = []  # recorded gap intervals [start, end] (rec completeness rule)
        self._day_first = self._day_last = None  # first / last NON-gap event of the current UTC day
        while pending is not None:
            e = pending
            ts = e.ts
            last_ts = ts
            if isinstance(e, Gap):  # registered before the day roll: a gap can straddle midnight
                self._gaps.append((e.start, e.ts))
            # interleave delivery instants (x + L + 1) that fall before this market event
            for a in self.agents:
                a.deliver_until(ts)
            if day_end is None:
                day_end = ts - ts % NS_PER_DAY + NS_PER_DAY
            while ts >= day_end:  # close the UTC day at the boundary
                self._resolve_targets(day_end, inclusive=True)
                self._close_day(day_end, day_start_mid, q0)
                day_start_mid = self.mid
                day_end += NS_PER_DAY
            if not isinstance(e, Gap):
                if self._day_first is None:
                    self._day_first = ts
                self._day_last = ts
            while fund_i < len(self.funding) and self.funding[fund_i][0] <= ts:
                fts, rate = self.funding[fund_i]
                if math.isfinite(self.mid):
                    for a in self.agents:
                        a.funding_day += a.inv * self.mid * rate
                fund_i += 1
            self.stats.events += 1
            if isinstance(e, Trade):
                self.stats.trades += 1
                if e.ex_ms is not None and len(self.stats.rx_minus_ex_ms) < 200_000:
                    self.stats.rx_minus_ex_ms.append(e.ts / 1e6 - e.ex_ms)
                if math.isfinite(self.mid):
                    for i, a in enumerate(self.agents):
                        for f in a.on_trade(e, self.mid, cfg.tick):
                            self._schedule(i, f, day_end)
                for a in self.agents:
                    a.push("trade", ts, e)
            elif isinstance(e, Book):
                self.stats.books += 1
                self._resolve_targets(ts)
                if e.bid > 0 and e.ask > e.bid:
                    self.mid = 0.5 * (e.bid + e.ask)
                    if not math.isfinite(day_start_mid):
                        day_start_mid = self.mid
                for a in self.agents:
                    a.push("book", ts, e)
            elif isinstance(e, (UQuote, UTrade)):
                self.stats.under += 1
                for a in self.agents:
                    a.push("under", ts, e)
            elif isinstance(e, Mark):
                self.stats.marks += 1
                for a in self.agents:
                    a.push("mark", ts, e)
            elif isinstance(e, Gap):
                self.stats.gaps += 1
                for a in self.agents:
                    a.cancel_all_now(e.start)
                    a.gap_ns_day += max(0, e.ts - e.start)
                    a.push("gap", ts, e)
            pending = next(it, None)
        # end of data: the last day ends at the last event (T = last_ts); markout horizons beyond it stay NaN
        # (incomplete window, never filled); decomposition horizons are min(t + tau, T) and get the mid at T.
        if last_ts is not None and math.isfinite(day_start_mid):
            self._resolve_targets(last_ts, inclusive=True)
            self._close_day(day_end, day_start_mid, q0, last=True, last_ts=last_ts)

    @staticmethod
    def _hms(ns: float) -> str:
        sec = int(ns // 1_000_000_000)
        return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"

    def day_completeness(self, day_end: int, *, last: bool, last_ts: Optional[int]) -> Tuple[bool, float, str]:
        """(partial, covered seconds, reason) of the UTC day ending at `day_end` (see DAY_COMPLETENESS)."""
        start = day_end - NS_PER_DAY
        rule = self.cfg.day_completeness
        first_ev, last_ev = self._day_first, self._day_last
        if rule == "tail_1s":
            if last and last_ts is not None and last_ts < day_end - 1_000_000_000:
                cs = (last_ts - start) / 1e9
                return (
                    True,
                    cs,
                    f"partial day: market data cover {cs:.0f} s of 86400 s (last event at {self._hms(cs * 1e9)} UTC); "
                    "legacy rule: the last day is partial when its last event is more than 1 s before midnight",
                )
            return False, NS_PER_DAY / 1e9, "complete (legacy rule: last event within 1 s of midnight)"
        if rule == "bulk":
            tail = "" if last_ev is None else f"; last event at {self._hms(last_ev - start)} UTC"
            return False, NS_PER_DAY / 1e9, "complete: daily archive files read in full" + tail
        # rec: recorder coverage at the two ends of the day
        N = self.cfg.partial_silence_ns
        n_min = N / 60e9
        why: List[str] = []
        if first_ev is None or last_ev is None:
            return True, 0.0, "partial day: no market event"
        if first_ev - start > N:
            why.append(
                f"silence at the start of the day: first event at {self._hms(first_ev - start)} UTC (> {n_min:g} min)"
            )
        if day_end - last_ev > N:
            why.append(
                f"silence at the end of the day: last event at {self._hms(last_ev - start)} UTC (> {n_min:g} min)"
            )
        if any(a < start + N and b > start for a, b in self._gaps):
            why.append(f"recorded gap in the first {n_min:g} min")
        if any(a < day_end and b > day_end - N for a, b in self._gaps):
            why.append(f"recorded gap in the last {n_min:g} min")
        self._gaps = [g for g in self._gaps if g[1] > day_end]  # only a gap running past midnight touches the next day
        if why:
            return True, (last_ev - first_ev) / 1e9, "partial day: " + "; ".join(why)
        return False, NS_PER_DAY / 1e9, (
            f"complete: recorder coverage within {n_min:g} min of both day boundaries, no recorded gap there"
        )

    def _close_day(
        self, day_end: int, mid_start: float, q0: List[float], last: bool = False, last_ts: Optional[int] = None
    ) -> None:
        from datetime import datetime, timezone

        partial, covered_s, reason = self.day_completeness(day_end, last=last, last_ts=last_ts)
        self._day_first = self._day_last = None
        if not math.isfinite(mid_start):
            return
        day = datetime.fromtimestamp((day_end - NS_PER_DAY) / 1e9, timezone.utc).strftime("%Y-%m-%d")
        for i, a in enumerate(self.agents):
            for f in a.fills:  # decomposition horizons are clipped to the day end, so all are resolved
                if not math.isfinite(f.mid_h):
                    f.mid_h = self.mid
            a.close_day(day + (" (partial)" if partial else ""), mid_start, self.mid, q0[i], covered_s, reason)
            q0[i] = a.inv
            a.vis_market_notional = 0.0  # the participation cap is per UTC day
