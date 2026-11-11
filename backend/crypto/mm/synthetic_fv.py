"""
Synthetic lead-lag market with KNOWN truth (C2 tests and smoke runs; C2_THEORY §6).

Grid dt. X = log fair value of the underlying: random walk, sigma (bp/sqrt(s)). B = basis: exact OU (kappa, eta,
mu). The perpetual's efficient log mid is Y*_t = X_{t−theta} + B_t (it follows the underlying with lag theta);
its book is Y* on the tick grid +/- a fixed half spread. The underlying is observed (UQuote) at Poisson times
with rate under_rate: mid = X_t + N(0, under_noise^2), half spread under_hs (bp).
Takers on the perpetual:
  * noise takers, Poisson per side: sweep depth D = half spread + Exp(k) bp from the perpetual mid, printing at the
    touch and at the deepest price (uninformed: independent of everything else);
  * arbitrageurs (optional): they know the TRUE fair value G_t = X_t + B_t of the perpetual (what Y* converges to)
    and sweep the side whose touch is more than arb_bps inside it, printing at the touch and at G·(1 ∓ arb_bps)
    (at most arb_rate checks per second per side). They are the adverse selection of touch quoters (C1 finding).
Negative control: theta = 0 => Y* = G, the arbitrageurs never trade and nothing is predictable from the
underlying beyond the perpetual's own mid.
Timestamps inside a step: book at t_k, underlying at t_k + dt/4, trades at t_k + dt/2, mark at t_k + 3dt/4.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Optional

import numpy as np

from ..adapters.base import BookTicker, MarkPrice
from ..adapters.base import Trade as AdTrade
from ..record.serialize import to_record
from ..record.writer import HourlyGzWriter
from ..record_equity.alpaca import quote_record, trade_record
from .events import Book, Mark, Trade, UQuote, UTrade


@dataclass
class FVSynthSpec:
    start_ns: int
    duration_s: float
    dt_s: float = 0.05
    theta_s: float = 2.0
    sigma_bps: float = 2.5  # X, per sqrt(s)
    kappa: float = 1.0 / 600.0  # basis, 1/s
    eta_bps: float = 0.2  # basis, per sqrt(s)
    mu_bps: float = 10.0  # basis mean
    mid0: float = 100.0
    tick: float = 0.01  # 1 bp at 100
    half_spread_ticks: int = 3
    under_rate: float = 5.0  # underlying quote observations per second
    under_noise_bps: float = 0.5
    under_hs_bps: float = 1.0
    noise_rate: float = 0.5  # noise sweeps per side per second
    noise_k: float = 0.3  # per bp
    arb_bps: Optional[float] = 1.0
    arb_rate: float = 2.0
    funding: float = 0.0001
    mark_every_s: float = 1.0
    seed: int = 0

    @property
    def n_steps(self) -> int:
        return int(round(self.duration_s / self.dt_s))


def paths(spec: FVSynthSpec):
    """(X on the step grid incl. the theta pre-history, B) — X[k + lag] is X at step k."""
    rng = np.random.default_rng(spec.seed)
    n = spec.n_steps
    lag = int(round(spec.theta_s / spec.dt_s))
    sx = spec.sigma_bps * 1e-4 * math.sqrt(spec.dt_s)
    X = math.log(spec.mid0) + np.concatenate([[0.0], np.cumsum(rng.normal(0.0, sx, n + lag - 1))])
    phi = math.exp(-spec.kappa * spec.dt_s)
    q = (spec.eta_bps * 1e-4) ** 2 * (-math.expm1(-2 * spec.kappa * spec.dt_s)) / (2 * spec.kappa)
    mu = spec.mu_bps * 1e-4
    w = rng.normal(0.0, math.sqrt(q), n)
    B = np.empty(n)
    b = mu + rng.normal(0.0, math.sqrt((spec.eta_bps * 1e-4) ** 2 / (2 * spec.kappa)))
    for k in range(n):
        b = mu + phi * (b - mu) + w[k]
        B[k] = b
    return X, B, lag, rng


def generate(spec: FVSynthSpec, *, with_marks: bool = True) -> Iterator:
    X, B, lag, rng = paths(spec)
    n, dt, tick, h = spec.n_steps, spec.dt_s, spec.tick, spec.half_spread_ticks
    t0 = spec.start_ns
    dtn = int(dt * 1e9)
    hs_bps = h * tick / spec.mid0 * 1e4
    u_hs = spec.under_hs_bps * 1e-4
    last_bid = None
    next_arb = {1: 0.0, -1: 0.0}
    next_mark = 0.0
    p_under = 1.0 - math.exp(-spec.under_rate * dt)
    p_noise = 1.0 - math.exp(-spec.noise_rate * dt)
    for k in range(n):
        ts = t0 + k * dtn
        ystar = X[k] + B[k]
        c = int(round(math.exp(ystar) / tick))
        bid_t, ask_t = c - h, c + h
        if bid_t != last_bid:
            last_bid = bid_t
            yield Book(ts, bid_t * tick, ask_t * tick, float(rng.integers(1, 50)), float(rng.integers(1, 50)))
        if rng.random() < p_under:
            z = X[k + lag] + rng.normal(0.0, spec.under_noise_bps * 1e-4)
            m = math.exp(z)
            yield UQuote(ts + dtn // 4, m * (1 - u_hs), m * (1 + u_hs), 100.0, 100.0)
        tts = ts + dtn // 2
        mid = c * tick
        for aggr in (-1, 1):
            if rng.random() < p_noise:
                D = hs_bps + rng.exponential(1.0 / spec.noise_k)
                best = bid_t if aggr == -1 else ask_t
                deep = (min(best, int(math.floor(mid * (1 - D * 1e-4) / tick))) if aggr == -1
                        else max(best, int(math.ceil(mid * (1 + D * 1e-4) / tick))))
                yield Trade(tts, best * tick, float(rng.exponential(2.0)) + 0.01, aggr, None)
                if deep != best:
                    yield Trade(tts, deep * tick, float(rng.exponential(2.0)) + 0.01, aggr, None)
        if spec.arb_bps is not None:
            g = math.exp(X[k + lag] + B[k])
            t_s = k * dt
            for aggr in (1, -1):
                if t_s < next_arb[aggr]:
                    continue
                if aggr == 1 and ask_t * tick < g * (1 - spec.arb_bps * 1e-4):
                    deep = int(math.floor(g * (1 - spec.arb_bps * 1e-4) / tick))
                elif aggr == -1 and bid_t * tick > g * (1 + spec.arb_bps * 1e-4):
                    deep = int(math.ceil(g * (1 + spec.arb_bps * 1e-4) / tick))
                else:
                    continue
                next_arb[aggr] = t_s + 1.0 / spec.arb_rate
                best = ask_t if aggr == 1 else bid_t
                yield Trade(tts, best * tick, 1.0, aggr, None)
                if deep != best:
                    yield Trade(tts, deep * tick, 1.0, aggr, None)
        if with_marks and k * dt >= next_mark:
            next_mark += spec.mark_every_s
            yield Mark(ts + 3 * dtn // 4, mid, math.exp(X[k + lag]), spec.funding)


def write_rec(events: Iterable, root: Path, eq_root: Path, perp: str, underlying: str, *, feed: str = "iex") -> int:
    """Perpetual through the Binance recorder serializer, underlying in the equity recorder schema."""
    w = {k: HourlyGzWriter(root, "binance", "usdm", k) for k in ("trades", "book", "mark")}
    wq = HourlyGzWriter(eq_root, "alpaca", feed, "quotes")
    wt = HourlyGzWriter(eq_root, "alpaca", feed, "trades")
    n = tid = 0
    for e in events:
        n += 1
        if isinstance(e, Trade):
            tid += 1
            ev = AdTrade("binance", "usdm", perp, tid, e.price, e.qty, "buy" if e.aggr == 1 else "sell",
                         e.ts // 1_000_000 - 3, e.ts // 1_000_000 - 2, e.ts, "aggTrade")
            w["trades"].write(to_record(ev))
        elif isinstance(e, Book):
            w["book"].write(to_record(BookTicker("binance", "usdm", perp, n, e.bid, e.bq, e.ask, e.aq, None, None,
                                                 e.ts)))
        elif isinstance(e, Mark):
            w["mark"].write(to_record(MarkPrice("binance", "usdm", perp, e.mark, e.index, None, e.fr, None,
                                                e.ts // 1_000_000, e.ts)))
        elif isinstance(e, UQuote):
            wq.write(quote_record(e.ts, e.ts - 5_000_000, underlying, e.bid, e.bq, e.ask, e.aq))
        elif isinstance(e, UTrade):
            tid += 1
            wt.write(trade_record(e.ts, e.ts - 5_000_000, underlying, e.price, e.qty, tid))
    for x in list(w.values()) + [wq, wt]:
        x.close()
    return n
