"""
crypto/hlb/book.py — portfolio accounting of a trade list on a Panel (pure).

Unit-exposure book. Capital 1. Each accepted trade gets notional weight w = 1/K. Admission is causal:
  * a coin with an open position (either side) at the fill bar gets no new trade (the order would not have been
    posted at the decision close, when that position was known to be open);
  * the gross notional sum(w) of open positions may not exceed `gross_cap`; when more fills land in one bar than
    the room left, they are admitted in a seeded random order and the rest dropped (fills inside a bar arrive in
    an unknown order; the venue would reject the ones without margin);
  * fixed notional (no intraday rebalancing); daily returns are sums of the bar increments of the UTC day of the
    bar close, so compounding happens across days only (the Kelly stage).

Per trade (unit notional, side s, entry E, decision close C_e, exit price X = C_e (1 - s slip)):
  increments  s (P_t - P_{t-1}) / E for t = fill .. exit with P_{fill-1} = E, P_t = last valid close, P_exit = X
  fees        - maker (or taker) fee at entry, - taker fee * X / E at exit
  funding     - s * rate for every hourly payment while held: the payments strictly inside the fill bar of a
              maker trade (fill instant unknown) are charged only when they are a cost (pessimistic), the later ones
              always; a taker entering at the close of bar b is present at the payment stamped at the next bar open
  identity    net = s (X - E)/E - fee_in - fee_out X/E - sum funding   (tests: hand-built round trip to the cent)

Daily outputs also carry the pessimistic intraday worst mark (every open position at its bar extreme against it,
simultaneously) for the liquidation model of the Kelly stage, the max gross exposure, and the maintenance-margin
weight sum(w / (2 maxLeverage)).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

import numpy as np
import pandas as pd

from crypto.hlb.grid import HOUR_MS, Panel
from crypto.hlb.trades import Trades

DAY_MS = 86_400_000


@dataclass
class Costs:
    maker: float = 0.00015
    taker: float = 0.00045
    slip: Dict[int, float] = None  # by tier: 0 small, 1 mid, 2 large (fraction of price)

    def slip_of(self, tier: np.ndarray) -> np.ndarray:
        s = self.slip or {0: 0.0030, 1: 0.0015, 2: 0.0005}
        return np.array([s.get(int(t), s[0]) for t in tier], dtype=np.float64)


@dataclass
class BookResult:
    trades: pd.DataFrame
    daily: pd.DataFrame
    bars: pd.DataFrame
    info: dict


def _ffill_row(x: np.ndarray) -> np.ndarray:
    idx = np.where(np.isfinite(x), np.arange(x.size), -1)
    np.maximum.accumulate(idx, out=idx)
    out = np.where(idx >= 0, x[np.maximum(idx, 0)], np.nan)
    return out


def run_book(p: Panel, t: Trades, *, costs: Costs, funding: Optional[np.ndarray] = None, funding_h0: int = 0,
             K: int = 20, gross_cap: float = 1.0, seed: int = 20261128, day_lo: Optional[int] = None,
             day_hi: Optional[int] = None) -> BookResult:
    n_c, n_b = p.shape
    dt = p.dt
    dt_h = dt // HOUR_MS
    rng = np.random.default_rng(seed)
    w0 = 1.0 / K
    closes = np.vstack([_ffill_row(p.c[i]) for i in range(n_c)])
    maxlev = p.meta.get("maxLeverage", np.full(n_c, 3.0))
    maxlev = np.where(np.isfinite(maxlev) & (maxlev > 0), maxlev, 3.0)

    order = np.lexsort((np.arange(len(t)), t.fill))
    accepted = np.zeros(len(t), dtype=bool)
    weight = np.zeros(len(t))
    active_w = np.zeros(n_b + 1)
    busy_until = np.full(n_c, -1, dtype=np.int64)
    i = 0
    dropped_cap = dropped_busy = 0
    while i < order.size:
        f = t.fill[order[i]]
        j = i
        while j < order.size and t.fill[order[j]] == f:
            j += 1
        grp = order[i:j]
        grp = grp[rng.permutation(grp.size)]
        room = gross_cap - active_w[f]
        for q in grp:
            c = t.coin[q]
            if busy_until[c] >= f:
                dropped_busy += 1
                continue
            if room + 1e-12 < w0:
                dropped_cap += 1
                continue
            accepted[q] = True
            weight[q] = w0
            room -= w0
            busy_until[c] = t.exit[q]
            active_w[f:t.exit[q] + 1] += w0
        i = j

    idx = np.flatnonzero(accepted)
    slip = costs.slip_of(t.tier[idx])
    bar_close = np.zeros(n_b)
    bar_gross = np.zeros(n_b)
    bar_fee = np.zeros(n_b)
    bar_slip = np.zeros(n_b)
    bar_fund = np.zeros(n_b)
    bar_worst = np.zeros(n_b)  # pessimistic extreme increment relative to the previous close marks
    bar_mm = np.zeros(n_b)
    rows = []
    n_fund_missing = 0
    for k, q in enumerate(idx):
        c, f, e, s, E, w = t.coin[q], t.fill[q], t.exit[q], t.side[q], t.entry[q], weight[q]
        path = closes[c, f:e + 1]
        if not np.isfinite(path[-1]):
            path = np.nan_to_num(path, nan=E)
        Ce = path[-1]
        X = Ce * (1.0 - s * slip[k])
        prev = np.concatenate([[E], path[:-1]])
        incr = s * (path - prev) / E
        gross_tot = float(incr.sum())  # = s (C_e - E)/E
        slip_cost = s * (Ce - X) / E    # >= 0
        # extremes against the position, bar by bar
        lo = p.l[c, f:e + 1]
        hi = p.h[c, f:e + 1]
        ext = np.where(s > 0, lo, hi)
        ext = np.where(np.isfinite(ext), ext, path)
        worst = s * (ext - prev) / E
        if t.maker_entry[q]:
            worst[0] = min(worst[0], -t.fill_bar_mae[q] * 1.0)  # ln(L/low) ~ (L-low)/L, log is the larger loss
        fee_in = costs.maker if t.maker_entry[q] else costs.taker
        fee_out = costs.taker * X / E
        # funding
        fund = 0.0
        fund_by_bar = np.zeros(e - f + 1)
        if funding is not None:
            Hf = (p.t_open[f] - funding_h0) // HOUR_MS
            He_end = (p.t_open[e] - funding_h0) // HOUR_MS + dt_h - 1
            if t.maker_entry[q]:
                inside = np.arange(Hf + 1, Hf + dt_h)
                full = np.arange(Hf + dt_h, He_end + 1)
            else:
                inside = np.zeros(0, dtype=np.int64)
                full = np.arange(Hf, He_end + 1)
            for hrs, pess in ((inside, True), (full, False)):
                hrs = hrs[(hrs >= 0) & (hrs < funding.shape[1])]
                if hrs.size == 0:
                    continue
                r = funding[c, hrs]
                n_fund_missing += int(np.sum(~np.isfinite(r)))
                r = np.nan_to_num(r)
                pay = -s * r  # received (+) or paid (-) per unit notional
                if pess:
                    pay = np.minimum(pay, 0.0)
                b_of = ((funding_h0 + hrs * HOUR_MS) - p.t_open[f]) // dt
                np.add.at(fund_by_bar, np.clip(b_of, 0, e - f), pay)
            fund = float(fund_by_bar.sum())
        net = gross_tot - slip_cost - fee_in - fee_out + fund
        sl = slice(f, e + 1)
        bar_gross[sl] += w * incr
        bar_slip[e] -= w * slip_cost
        bar_fee[f] -= w * fee_in
        bar_fee[e] -= w * fee_out
        bar_fund[sl] += w * fund_by_bar
        bar_close[sl] += w * incr
        bar_close[e] -= w * (slip_cost + fee_out)
        bar_close[f] -= w * fee_in
        bar_close[sl] += w * fund_by_bar
        bar_worst[sl] += w * (worst - incr)  # extra loss beyond the close mark in that bar
        bar_mm[sl] += w / (2.0 * maxlev[c])
        mk = [s * np.log(closes[c, min(f + j, n_b - 1)] / E) for j in (0, 1, 3, 6)]
        rows.append((int(c), p.coins[c], int(t.dec[q]), int(f), int(e), int(s), float(E), float(Ce), float(X),
                     float(w), bool(t.maker_entry[q]), int(t.tier[q]), float(t.sigma[q]), gross_tot,
                     float(s * np.log(path[0] / E)), slip_cost, fee_in, fee_out, fund, net,
                     float(-worst.min()), *mk))
    cols = ["coin_idx", "coin", "dec", "fill", "exit", "side", "entry", "close_exit", "exit_px", "w", "maker",
            "tier", "sigma", "gross", "to_fillbar_close", "slip_cost", "fee_in", "fee_out", "funding", "net",
            "max_adverse", "mk0", "mk1", "mk3", "mk6"]
    tr = pd.DataFrame(rows, columns=cols)

    day = (p.t_close // DAY_MS).astype(np.int64)
    bars = pd.DataFrame(dict(day=day, close=bar_close, gross=bar_gross, fee=bar_fee, slip=bar_slip,
                             funding=bar_fund, worst_extra=bar_worst, exposure=active_w[:n_b], mm=bar_mm))
    g = bars.groupby("day", sort=True)
    daily = pd.DataFrame(dict(net=g["close"].sum(), gross=g["gross"].sum(), fee=g["fee"].sum(),
                              slip=g["slip"].sum(), funding=g["funding"].sum(),
                              exposure_max=g["exposure"].max(), mm_max=g["mm"].max()))
    # pessimistic intraday worst cumulative mark: running close-to-close sum before the bar + extreme in the bar
    run = g["close"].cumsum() - bars["close"]
    bars["intraday_worst"] = run + bars["close"] + bars["worst_extra"]
    daily["worst_intraday"] = np.minimum(bars.groupby("day")["intraday_worst"].min(), 0.0)
    if day_lo is not None or day_hi is not None:
        lo = -np.inf if day_lo is None else day_lo
        hi = np.inf if day_hi is None else day_hi
        daily = daily[(daily.index >= lo) & (daily.index < hi)]
    info = dict(n_candidates=int(len(t)), n_accepted=int(accepted.sum()), dropped_cap=int(dropped_cap),
                dropped_busy=int(dropped_busy), K=K, gross_cap=gross_cap, funding_missing_hours=n_fund_missing)
    return BookResult(tr, daily, bars, info)
