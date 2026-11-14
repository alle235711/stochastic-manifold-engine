"""
crypto/forcedflow/portfolio.py — the G3 portfolio on 1000 USDT on Kraken (pure; numpy/pandas only, no I/O).

Accounting (USD, perpetuals: no cash is exchanged for the notional):
  collateral C starts at capital x (1 - conversion); entry of a leg with notional N at p_buy: C -= fee N;
  exit at p_sell: C += q (p_sell - p_buy) - fee q p_sell - funding N   (q = N / p_buy);
  equity at prices P: E = C + sum q (P - p_buy).
Minute loop over the minutes in which a leg can be open; in each minute, in this order:
  1. decisions of the minute (sizing on NAV marked at the close of the last complete candle; cap 5 x NAV; initial
     margin max(tier, 10 %)); legs enter at their G2 buy price;
  2. liquidation check at the WORST price of the minute (min of trade low and mark low) of every open leg at once:
     E_worst < sum mm q P_worst -> every leg closed at P_worst and the maintenance margin is lost on top;
  3. stop (sensitivity only): trade low <= p_buy (1 + stop) -> the leg exits at that low, taker fee;
  4. exits of the minute at their G2 sell price;
  5. if the minute is 23:59, the NAV at the next midnight is marked at the minute's trade close.
Funding of a leg closed early (liquidation, stop) is booked pro rata to the time held.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from .rules import ExecutionRule, PortfolioRule

MIN_MS = 60_000
DAY_MS = 86_400_000


@dataclass
class MinuteBook:
    """1-minute candles of one Kraken perpetual on its fetched windows (ts = OPEN)."""
    open_ms: np.ndarray
    trade_low: np.ndarray
    trade_close: np.ndarray
    mark_low: np.ndarray  # aligned on open_ms; NaN where no mark candle

    def at(self, m: int):
        j = np.searchsorted(self.open_ms, m)
        if j < len(self.open_ms) and self.open_ms[j] == m:
            return float(self.trade_low[j]), float(self.mark_low[j]), float(self.trade_close[j])
        return float("nan"), float("nan"), float("nan")

    def last_close_before(self, t_ms: int) -> float:
        """Close of the last complete candle at t (open <= t - 1 min), finite only."""
        j = np.searchsorted(self.open_ms, t_ms - MIN_MS, side="right") - 1
        while j >= 0:
            v = self.trade_close[j]
            if np.isfinite(v) and v > 0:
                return float(v)
            j -= 1
        return float("nan")


@dataclass
class Leg:
    cascade: int
    ksym: str
    r15: float
    t_dec: int
    executed: bool
    p_buy: float
    p_sell: float
    t_entry: float
    t_exit: float
    funding: float  # fraction of the entry notional paid by the long over the full hold
    im_rate: float
    # set by the simulation
    notional: float = 0.0
    q: float = 0.0
    open_: bool = False
    closed_by: str = ""
    pnl: float = 0.0


@dataclass
class Result:
    nav: pd.Series  # NAV at UTC midnights (before the final reconversion)
    daily_ret: pd.Series
    nav_end_reconverted: float
    growth_per_day: float
    liquidations: int
    stops: int
    cascades: int
    cascades_skipped: int
    legs_chosen: int
    legs_executed: int
    legs_unexecutable: int
    max_gross_x_nav: float
    log: List[Dict[str, object]] = field(default_factory=list)


def im_rate_for(retail_levels: Optional[list], cap_leverage: float = PortfolioRule().leverage_cap_eea) -> float:
    first = float(retail_levels[0]["initialMargin"]) if retail_levels else 0.0
    return max(first, 1.0 / cap_leverage)


def choose_legs(cascade_legs: List[Leg], k: int) -> List[Leg]:
    """The k legs with the most negative r15 (ties: symbol name)."""
    return sorted(cascade_legs, key=lambda L: (L.r15, L.ksym))[:k]


def simulate(
    legs: List[Leg],
    books: Dict[str, MinuteBook],
    start_ms: int,
    end_ms: int,
    *,
    f: float,
    fee: float = ExecutionRule().fee_taker,
    stop: Optional[float] = None,
    rule: PortfolioRule = PortfolioRule(),
) -> Result:
    """`legs`: every listed symbol-event (executed or not) with its cascade id; the k most negative per cascade are
    traded. start/end: UTC midnights bounding the window (NAV marked at every midnight in [start, end])."""
    cap = rule.capital_usdt
    C = cap * (1 - rule.usdt_usd_conversion_cost)
    by_c: Dict[int, List[Leg]] = {}
    for L in legs:
        by_c.setdefault(L.cascade, []).append(L)
    chosen: List[Leg] = []
    for cid in sorted(by_c):
        chosen += choose_legs(by_c[cid], rule.max_coins_per_cascade)
    dec_by_min: Dict[int, List[int]] = {}
    for cid in sorted(by_c):
        t = by_c[cid][0].t_dec
        dec_by_min.setdefault((t // MIN_MS) * MIN_MS, []).append(cid)
    chosen_by_c: Dict[int, List[Leg]] = {}
    for L in chosen:
        chosen_by_c.setdefault(L.cascade, []).append(L)
    # minutes in which something can happen
    minutes = set(dec_by_min)
    for L in chosen:
        if L.executed:
            a = (L.t_dec // MIN_MS) * MIN_MS
            b = (int(L.t_exit) // MIN_MS) * MIN_MS
            minutes.update(range(a, b + MIN_MS, MIN_MS))
    minutes = sorted(minutes)

    open_legs: List[Leg] = []
    hist_t, hist_c = [start_ms - 1], [C]
    nav_marks: Dict[int, float] = {}
    liq = stops = skipped = 0
    max_gross = 0.0
    log: List[Dict[str, object]] = []

    def worst(L: Leg, m: int):
        b = books.get(L.ksym)
        if b is None:
            return float("nan"), float("nan"), float("nan")
        return b.at(m)

    def close_leg(L: Leg, price: float, t: float, how: str, extra_fee: float):
        nonlocal C
        held = (t - L.t_entry) / max(L.t_exit - L.t_entry, 1.0)
        fund = L.funding * L.notional * (min(max(held, 0.0), 1.0) if how != "exit" else 1.0)
        pnl = L.q * (price - L.p_buy) - extra_fee - fund
        C += pnl
        L.pnl += pnl
        L.open_ = False
        L.closed_by = how

    for m in minutes:
        # 1. decisions
        for cid in dec_by_min.get(m, []):
            sel = chosen_by_c.get(cid, [])
            if not sel:
                continue
            t_dec = sel[0].t_dec
            marks = {L.ksym: books[L.ksym].last_close_before(t_dec) if L.ksym in books else float("nan") for L in open_legs}
            unreal = sum(L.q * ((marks[L.ksym] if np.isfinite(marks[L.ksym]) else L.p_buy) - L.p_buy) for L in open_legs)
            nav = C + unreal
            gross_open = sum(L.q * (marks[L.ksym] if np.isfinite(marks[L.ksym]) else L.p_buy) for L in open_legs)
            if nav <= 0:
                skipped += 1
                continue
            n_total = min(f * nav, max(rule.max_gross_exposure_x_nav * nav - gross_open, 0.0))
            if n_total <= 0:
                skipped += 1
                log.append({"cascade": cid, "t_dec": t_dec, "skipped": "exposure_cap"})
                continue
            per = n_total / len(sel)
            im_used = sum(L.im_rate * L.notional for L in open_legs)
            im_new = sum(L.im_rate * per for L in sel if L.executed)
            free = nav - im_used
            scale = 1.0 if im_new <= free else max(free, 0.0) / im_new
            if scale <= 0:
                skipped += 1
                log.append({"cascade": cid, "t_dec": t_dec, "skipped": "initial_margin"})
                continue
            for L in sel:
                if not L.executed:
                    continue
                L.notional = per * scale
                L.q = L.notional / L.p_buy
                L.open_ = True
                C -= fee * L.notional
                L.pnl -= fee * L.notional
                open_legs.append(L)
            g = gross_open + sum(L.notional for L in sel if L.executed)
            max_gross = max(max_gross, g / nav)
        # 2. liquidation at the worst prices of the minute
        live = [L for L in open_legs if L.open_ and (L.t_entry // MIN_MS) * MIN_MS <= m]
        if live:
            w_prices = []
            for L in live:
                tl, ml, tc = worst(L, m)
                cands = [x for x in (tl, ml) if np.isfinite(x) and x > 0]
                if not cands:
                    b = books.get(L.ksym)
                    lc = b.last_close_before(m + MIN_MS) if b is not None else float("nan")
                    cands = [lc] if np.isfinite(lc) else [L.p_buy]
                w_prices.append(min(cands))
            e_worst = C + sum(L.q * (p - L.p_buy) for L, p in zip(live, w_prices))
            mm_req = sum(0.5 * L.im_rate * L.q * p for L, p in zip(live, w_prices))
            if e_worst < mm_req:
                liq += 1
                for L, p in zip(live, w_prices):
                    close_leg(L, p, m + MIN_MS - 1, "liquidation", 0.5 * L.im_rate * L.q * p)
                log.append({"liquidation_minute": m, "equity_worst": e_worst, "mm_required": mm_req})
                open_legs = [L for L in open_legs if L.open_]
        # 3. stop (sensitivity)
        if stop is not None:
            for L in [L for L in open_legs if L.open_ and (L.t_entry // MIN_MS) * MIN_MS <= m]:
                tl, _, _ = worst(L, m)
                if np.isfinite(tl) and tl <= L.p_buy * (1 + stop):
                    stops += 1
                    close_leg(L, tl, m + MIN_MS - 1, "stop", fee * L.q * tl)
            open_legs = [L for L in open_legs if L.open_]
        # 4. exits of the minute
        for L in [L for L in open_legs if L.open_ and (int(L.t_exit) // MIN_MS) * MIN_MS == m]:
            close_leg(L, L.p_sell, L.t_exit, "exit", fee * L.q * L.p_sell)
        open_legs = [L for L in open_legs if L.open_]
        # 5. midnight mark
        if (m + MIN_MS) % DAY_MS == 0 and open_legs:
            unreal = 0.0
            for L in open_legs:
                _, _, tc = worst(L, m)
                if not np.isfinite(tc):
                    b = books.get(L.ksym)
                    tc = b.last_close_before(m + MIN_MS) if b is not None else L.p_buy
                    tc = tc if np.isfinite(tc) else L.p_buy
                unreal += L.q * (tc - L.p_buy)
            nav_marks[m + MIN_MS] = C + unreal
        hist_t.append(m)  # collateral after everything processed in minute m (minutes are increasing)
        hist_c.append(C)

    if open_legs:  # cannot happen with eligible events (exits before the window end); fail loudly
        raise RuntimeError(f"{len(open_legs)} legs still open at the end of the window")
    mids = list(range(start_ms, end_ms + 1, DAY_MS))
    ht = np.array(hist_t)
    hc = np.array(hist_c)
    navs = []
    for D in mids:
        if D in nav_marks:
            navs.append(nav_marks[D])
        else:
            j = np.searchsorted(ht, D, side="left") - 1  # last minute m < D
            navs.append(float(hc[j]))
    nav = pd.Series(navs, index=pd.to_datetime(mids, unit="ms", utc=True))
    ret = nav.pct_change().iloc[1:]
    nav_end = float(nav.iloc[-1]) * (1 - rule.usdt_usd_conversion_cost)
    days = len(mids) - 1
    growth = (nav_end / cap) ** (1.0 / days) - 1 if nav_end > 0 else -1.0
    return Result(nav, ret, nav_end, growth, liq, stops, len(by_c), skipped, len(chosen),
                  sum(1 for L in chosen if L.executed and L.notional > 0), sum(1 for L in chosen if not L.executed),
                  max_gross, log)
