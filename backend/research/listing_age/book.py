"""
research/listing_age/book.py — the daily book of a BookRule on a panel (pure; numpy only).

Panel: dict of (n_days x n_sym) float arrays from panel.daily_arrays (stacked by column = symbol), plus
  age        (n_days x n_sym) age in days at T[d] = (T[d] - listing time) / 1 day
  pre        (n_sym,) bool, listed before the dataset start (never "new", always established)
  btc        column index of BTCUSDT (for hedge == "btc")

Day d (decision at T[d], executed at vwap[d]):
  short set  tradable & not pre & age_lo <= age < age_hi
  hedge set  tradable & (pre | age >= established_min_age), by rule.hedge
  targets    S = min(1, n_short / n_full); short_i = -S / n_short; hedge_j = +S / n_hedge; flat if a set is empty
             (except hedge == "none": short only)
  costs      sum |w_target - w_pre| * (fee + h_i), w_pre = drifted weights; h_i = clip(AR / 2, floor, cap) or fixed
  P&L        r_gross = sum w_i R_i - sum w_i fund_unit_i,  R_i = exit_px / vwap - 1
             r_net   = r_gross - cost_open(d) - cost_close(d)   (cost_close: positions force-closed at exit_px)
  drift      w_pre(d+1)_i = w_i (1 + R_i) / (1 + r_gross); 0 for force-closed positions
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

import numpy as np

from .rules import BookRule

LEGS = ("short_price", "short_funding", "hedge_price", "hedge_funding", "cost_open", "cost_close")


@dataclass
class BookResult:
    r_net: np.ndarray  # (n_days,)
    r_gross: np.ndarray
    legs: Dict[str, np.ndarray]  # each (n_days,), sums to r_net with signs (costs are negative numbers)
    n_short: np.ndarray
    n_hedge: np.ndarray
    turnover: np.ndarray  # sum |w_target - w_pre| at T[d]
    stress: np.ndarray  # worst intraday book return (shorts at their day high, longs at their day low), gross of costs
    weights: np.ndarray  # (n_days x n_sym) target weights
    bench_hedge: np.ndarray  # equal-weight long of the hedge set (notional 1), gross
    bench_short_assets: np.ndarray  # equal-weight long of the short set (notional 1), gross
    bench_btc: np.ndarray  # long BTCUSDT (notional 1), gross
    contrib: np.ndarray  # (n_days x n_sym) per-symbol net contribution before costs: w R - w fund


def half_spreads(rule: BookRule, ar_spread: np.ndarray) -> np.ndarray:
    if rule.half_spread == "fixed":
        return np.full_like(ar_spread, rule.half_spread_fixed, dtype=float)
    h = ar_spread / 2.0
    h = np.clip(h, rule.half_spread_floor, rule.half_spread_cap)
    return np.where(np.isfinite(ar_spread), h, rule.half_spread_missing)


def _eq_long(mask: np.ndarray, R: np.ndarray) -> float:
    k = int(mask.sum())
    return float(np.mean(R[mask])) if k else 0.0


def run_book(panel: Dict[str, np.ndarray], rule: BookRule, btc: Optional[int] = None) -> BookResult:
    vwap = panel["vwap"]
    n, m = vwap.shape
    exit_px = panel["exit_px"]
    closed = panel["closed"] > 0.5
    age = panel["age"]
    pre = np.asarray(panel["pre"], bool)
    qv = panel["qv_trail"]
    fund = panel["fund_unit"]
    hs = half_spreads(rule, panel["ar_spread"])
    unit_cost = rule.fee_per_side + hs

    with np.errstate(invalid="ignore", divide="ignore"):
        R = np.where(np.isfinite(vwap) & np.isfinite(exit_px), exit_px / vwap - 1.0, 0.0)
    fund = np.where(np.isfinite(fund), fund, 0.0)
    hi = np.where(np.isfinite(panel["hi_ratio"]), panel["hi_ratio"] - 1.0, 0.0)
    lo = np.where(np.isfinite(panel["lo_ratio"]), panel["lo_ratio"] - 1.0, 0.0)

    r_net = np.zeros(n)
    r_gross = np.zeros(n)
    legs = {k: np.zeros(n) for k in LEGS}
    n_short = np.zeros(n, dtype=np.int64)
    n_hedge = np.zeros(n, dtype=np.int64)
    turnover = np.zeros(n)
    stress = np.zeros(n)
    W = np.zeros((n, m))
    contrib = np.zeros((n, m))
    b_hedge = np.zeros(n)
    b_short = np.zeros(n)
    b_btc = np.zeros(n)
    w_pre = np.zeros(m)

    for d in range(n):
        trad = np.isfinite(vwap[d])
        a = age[d]
        short = trad & ~pre & (a >= rule.age_lo_days) & (a < rule.age_hi_days)
        est = trad & ~short & (pre | (a >= rule.established_min_age_days))
        if rule.hedge == "top_volume":
            cand = np.nonzero(est & np.isfinite(qv[d]) & (qv[d] > 0))[0]
            order = cand[np.lexsort((cand, -qv[d][cand]))]  # volume desc, ties by column
            hedge = np.zeros(m, bool)
            hedge[order[: rule.hedge_top_n]] = True
        elif rule.hedge == "all_established":
            hedge = est
        elif rule.hedge == "btc":
            hedge = np.zeros(m, bool)
            if btc is not None and trad[btc] and not short[btc]:
                hedge[btc] = True
        elif rule.hedge == "none":
            hedge = np.zeros(m, bool)
        else:
            raise ValueError(f"unknown hedge {rule.hedge!r}")
        ns, nh = int(short.sum()), int(hedge.sum())
        w = np.zeros(m)
        if ns and (nh or rule.hedge == "none"):
            S = min(1.0, ns / rule.n_full)
            w[short] = -S / ns
            if nh:
                w[hedge] = S / nh
        n_short[d], n_hedge[d] = ns, nh
        W[d] = w

        dw = np.abs(w - w_pre)
        uc = np.where(np.isfinite(unit_cost[d]), unit_cost[d], rule.fee_per_side + rule.half_spread_missing)
        c_open = float(np.sum(dw * uc))
        turnover[d] = float(dw.sum())

        pr = w * R[d]
        fu = -w * fund[d]
        contrib[d] = pr + fu
        sm, hm = w < 0, w > 0
        legs["short_price"][d] = float(pr[sm].sum())
        legs["short_funding"][d] = float(fu[sm].sum())
        legs["hedge_price"][d] = float(pr[hm].sum())
        legs["hedge_funding"][d] = float(fu[hm].sum())
        g = float(pr.sum() + fu.sum())
        # positions force-closed at exit_px (no tradable bar at T[d+1]): closing trade charged on day d
        held = w != 0
        fc = held & closed[d]
        c_close = float(np.sum(np.abs(w[fc] * (1.0 + R[d][fc])) * uc[fc]))
        r_gross[d] = g
        legs["cost_open"][d] = -c_open
        legs["cost_close"][d] = -c_close
        r_net[d] = g - c_open - c_close
        stress[d] = float(np.sum(np.where(w < 0, w * hi[d], w * lo[d])))

        b_hedge[d] = _eq_long(hedge, R[d])
        b_short[d] = _eq_long(short, R[d])
        b_btc[d] = float(R[d][btc]) if (btc is not None and trad[btc]) else 0.0

        w_next = w * (1.0 + R[d]) / (1.0 + g)
        w_next[fc] = 0.0
        w_pre = w_next

    return BookResult(
        r_net=r_net,
        r_gross=r_gross,
        legs=legs,
        n_short=n_short,
        n_hedge=n_hedge,
        turnover=turnover,
        stress=stress,
        weights=W,
        bench_hedge=b_hedge,
        bench_short_assets=b_short,
        bench_btc=b_btc,
        contrib=contrib,
    )
