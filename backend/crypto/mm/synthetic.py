"""
A synthetic market with KNOWN truth, written in the real on-disk formats (tests and smoke runs only).

Mid: geometric Brownian, sigma in bp/sqrt(s), sampled every `book_dt_s`; book = mid on the tick grid +/- half the
(even) spread in ticks. Sweeps per side: Poisson with rate A(t) e^{−k hs} (hs = half spread in bp) and depth
D = hs + Exp(k) in bp from the pre-trade mid, i.e. lambda(delta, t) = A(t) e^{−k delta} for delta >= hs
(C1_THEORY (I)). A sweep prints at the best and at its deepest price (same timestamp, same aggressor). Optional
adverse selection: after each sweep the mid moves by xi bp in the taker's direction (permanent), so every
fill has markout −xi.
Writers: recorder hourly NDJSON.gz through the real HourlyGzWriter + to_record; bulk daily zips (bookTicker +
trades, with or without header) at the bulk cache key paths.
"""

from __future__ import annotations

import csv
import io
import math
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Iterable, Iterator, List, Optional, Union

import numpy as np

from ..adapters.base import BookTicker
from ..adapters.base import Trade as AdTrade
from ..record.serialize import to_record
from ..record.writer import HourlyGzWriter
from .events import Book, Trade
from .sources import NS_PER_DAY, bulk_day_key, day_start_ns


@dataclass
class SynthSpec:
    start_ns: int
    duration_s: float
    A: Union[float, Callable[[float], float]] = 0.5  # per side, per second (intensity at delta = 0)
    k: float = 0.5  # per bp
    sigma_bps: float = 1.0
    mid0: float = 100.0
    tick: float = 0.0001  # 0.01 bp at mid 100
    spread_ticks: int = 20  # 2 bp
    book_dt_s: float = 0.1
    xi_bps: float = 0.0
    seed: int = 0
    # If set: sweeps reaching the half spread arrive at this constant rate per side and A is ignored. Lets a test use
    # k * half_spread >> 700 (where A e^{-k hs} would underflow) to build degenerate symbols.
    beyond_hs_rate: Optional[float] = None

    def A_at(self, t: float) -> float:
        return float(self.A(t)) if callable(self.A) else float(self.A)


def generate(spec: SynthSpec, A_max: Optional[float] = None) -> Iterator:
    rng = np.random.default_rng(spec.seed)
    tick, half = spec.tick, spec.spread_ticks // 2
    x = spec.mid0
    hs_bps = half * tick / spec.mid0 * 1e4
    a_max = A_max if A_max is not None else spec.A_at(0.0)
    lam_max = spec.beyond_hs_rate if spec.beyond_hs_rate else a_max * math.exp(-spec.k * hs_bps)  # thinning bound
    t = 0.0
    T = spec.duration_s
    ns = spec.start_ns
    next_book = 0.0
    nxt = {s: rng.exponential(1.0 / lam_max) for s in (-1, 1)}
    last_bt = None

    def book(ts_s: float) -> Optional[Book]:
        nonlocal last_bt
        c = int(round(x / tick))
        bt = c - half
        if bt == last_bt:
            return None
        last_bt = bt
        return Book(
            ns + int(ts_s * 1e9),
            bt * tick,
            (bt + 2 * half) * tick,
            float(rng.integers(1, 50)),
            float(rng.integers(1, 50)),
        )

    while t < T:
        ts_next = min(next_book, nxt[-1], nxt[1])
        if ts_next >= T:
            break
        dt = ts_next - t
        if dt > 0:
            x *= math.exp(spec.sigma_bps * 1e-4 * math.sqrt(dt) * rng.standard_normal())
        t = ts_next
        if t == next_book:
            b = book(t)
            if b is not None:
                yield b
            next_book += spec.book_dt_s
            continue
        aggr = -1 if t == nxt[-1] else 1
        nxt[aggr] = t + rng.exponential(1.0 / lam_max)
        if not spec.beyond_hs_rate and rng.uniform() > spec.A_at(t) / a_max:
            continue  # thinning
        if last_bt is None:
            continue
        best_t = last_bt if aggr == -1 else last_bt + 2 * half
        mid = (last_bt + half) * tick
        D = hs_bps + rng.exponential(1.0 / spec.k)
        if aggr == -1:
            deep_t = min(best_t, int(math.floor(mid * (1 - D * 1e-4) / tick)))
        else:
            deep_t = max(best_t, int(math.ceil(mid * (1 + D * 1e-4) / tick)))
        ts = ns + int(t * 1e9)
        q1, q2 = float(rng.exponential(2.0)) + 0.01, float(rng.exponential(2.0)) + 0.01
        yield Trade(ts, best_t * tick, q1, aggr, None)
        if deep_t != best_t:
            yield Trade(ts, deep_t * tick, q2, aggr, None)
        if spec.xi_bps:
            x *= 1.0 + aggr * spec.xi_bps * 1e-4
            b = book(t)
            if b is not None:
                yield b


def write_rec(events: Iterable, root: Path, symbol: str, *, market: str = "usdm", exchange: str = "binance") -> int:
    """Through the recorder's own serializer and writer: the files are byte-format identical to live ones."""
    wt = HourlyGzWriter(root, exchange, market, "trades")
    wb = HourlyGzWriter(root, exchange, market, "book")
    n = 0
    tid = 0
    for e in events:
        if isinstance(e, Trade):
            tid += 1
            ev = AdTrade(
                exchange,
                market,
                symbol,
                tid,
                e.price,
                e.qty,
                "buy" if e.aggr == 1 else "sell",
                e.ts // 1_000_000 - 3,
                e.ts // 1_000_000 - 2,
                e.ts,
                "aggTrade" if market == "usdm" else "trade",
            )
            wt.write(to_record(ev))
        else:
            ev = BookTicker(exchange, market, symbol, n, e.bid, e.bq, e.ask, e.aq, None, None, e.ts)
            wb.write(to_record(ev))
        n += 1
    wt.close()
    wb.close()
    return n


def _zip(name: str, rows: List[List], header: Optional[List[str]]) -> bytes:
    s = io.StringIO()
    w = csv.writer(s)
    if header:
        w.writerow(header)
    w.writerows(rows)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(name, s.getvalue())
    return buf.getvalue()


def write_bulk_days(
    events: Iterable,
    cache_dir: Path,
    symbol: str,
    *,
    header: bool = True,
    trades_dataset: str = "trades",
    time_unit: str = "ms",
) -> List[date]:
    """One bookTicker and one trades zip per UTC day, at the bulk cache paths used by sources.iter_bulk_day.
    `time_unit` ms | us | ns: the unit of the time columns (the archive's spot files are in µs from 2025-01-01)."""
    from datetime import datetime, timezone

    unit = {"ms": 1, "us": 1_000, "ns": 1_000_000}[time_unit]

    by_day = {}
    for e in events:
        d = datetime.fromtimestamp(e.ts / 1e9, timezone.utc).date()
        by_day.setdefault(d, ([], []))
        ms_ = e.ts // 1_000_000 * unit
        if isinstance(e, Trade):
            by_day[d][0].append(e)
        else:
            by_day[d][1].append([len(by_day[d][1]), e.bid, e.bq, e.ask, e.aq, ms_, ms_ + 1])
    for d, (trades, books) in by_day.items():
        assert day_start_ns(d) <= trades[0].ts < day_start_ns(d) + NS_PER_DAY if trades else True
        if trades_dataset == "trades":
            rows = [
                [i, t.price, t.qty, t.price * t.qty, t.ts // 1_000_000 * unit, "true" if t.aggr == -1 else "false"]
                for i, t in enumerate(trades)
            ]
            th = ["id", "price", "qty", "quote_qty", "time", "is_buyer_maker"]
        else:
            rows = [
                [i, t.price, t.qty, i, i, t.ts // 1_000_000 * unit, "true" if t.aggr == -1 else "false"]
                for i, t in enumerate(trades)
            ]
            th = [
                "agg_trade_id",
                "price",
                "quantity",
                "first_trade_id",
                "last_trade_id",
                "transact_time",
                "is_buyer_maker",
            ]
        bh = [
            "update_id",
            "best_bid_price",
            "best_bid_qty",
            "best_ask_price",
            "best_ask_qty",
            "transaction_time",
            "event_time",
        ]
        for ds, rws, hd in (("bookTicker", books, bh), (trades_dataset, rows, th)):
            p = Path(cache_dir) / bulk_day_key(ds, symbol, d)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(_zip(f"{symbol}-{ds}-{d}.csv", rws, hd if header else None))
    return sorted(by_day)
