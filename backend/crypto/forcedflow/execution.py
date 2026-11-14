"""
crypto/forcedflow/execution.py — Kraken transfer (G1) and the pessimistic print replay (G2) (pure; no I/O).

Inputs are plain arrays already cut to the study window by the I/O layer:
  candles: ts_ms = OPEN of the 1-minute candle (Kraken convention, THINBOOK §3), close/low;
  prints:  ts_ms, price, maker_order_type (every public execution; Assignment/Unwind are filtered here);
  funding: ts_ms (hour stamp H), relative_rate (per hour, applied to [H, H+1h), THINBOOK timing A).

Rules (rules.ExecutionRule): buy at the HIGHEST eligible print in [T_dec+L, T_dec+L+60s], sell at the LOWEST eligible
print in [T_x+L, T_x+L+60s] (fallback: the 60 s after the first eligible print within 30 min; else the exit is not
executable and is valued at the lowest trade-candle low available in [T_dec, T_x+30min]). A candle close, mark or
index is never an executed price; candles appear only in that last pessimistic valuation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

import numpy as np

MIN_MS = 60_000
NOT_BOOK_PRINTS = frozenset({"Assignment", "Unwind"})


# ── G1: Kraken trade-candle price at an instant ──────────────────────────────────────────────────────────────────
def price_at(candle_open_ms: np.ndarray, candle_close: np.ndarray, t_ms: int, max_stale_min: int = 5) -> float:
    """Last traded price known at t: the close of the candle opening at t-1m; if that minute has no candle, the last
    close among the candles opening in [t-1m-max_stale_min*1m, t-1m); else NaN. Never reads a candle opening >= t."""
    target = t_ms - MIN_MS
    j = np.searchsorted(candle_open_ms, target, side="right") - 1  # last candle with open <= t-1m
    if j < 0:
        return float("nan")
    if candle_open_ms[j] < target - max_stale_min * MIN_MS:
        return float("nan")
    v = float(candle_close[j])
    return v if np.isfinite(v) and v > 0 else float("nan")


def transfer_return(candle_open_ms, candle_close, T_ms: int, d: int, h: int) -> float:
    a = price_at(candle_open_ms, candle_close, T_ms + d * 300_000)
    b = price_at(candle_open_ms, candle_close, T_ms + (d + h) * 300_000)
    return b / a - 1 if np.isfinite(a) and np.isfinite(b) else float("nan")


# ── G2: worst prints ─────────────────────────────────────────────────────────────────────────────────────────────
def eligible_mask(maker_order_type: Sequence[str]) -> np.ndarray:
    return np.array([m not in NOT_BOOK_PRINTS for m in maker_order_type], dtype=bool)


def worst_in(ts_ms: np.ndarray, price: np.ndarray, lo_ms: float, hi_ms: float, side: str) -> Tuple[float, int]:
    """Worst price for `side` ('buy' -> max, 'sell' -> min) among prints with lo <= ts <= hi; (nan, 0) if none."""
    a = np.searchsorted(ts_ms, lo_ms, side="left")
    b = np.searchsorted(ts_ms, hi_ms, side="right")
    if b <= a:
        return float("nan"), 0
    seg = price[a:b]
    return (float(np.max(seg)) if side == "buy" else float(np.min(seg))), int(b - a)


def funding_fraction(fund_ts_ms: np.ndarray, rel_rate: np.ndarray, t_in_ms: float, t_out_ms: float) -> Tuple[float, int]:
    """Sum over hour stamps H of rate_H x overlap([H, H+1h), [t_in, t_out]) / 1h (fraction of the entry notional a
    long PAYS; negative = received). Returns (fraction, number of hours overlapped without a published rate)."""
    if t_out_ms <= t_in_ms:
        return 0.0, 0
    hour = 3_600_000
    h0 = int(t_in_ms // hour) * hour
    tot, missing = 0.0, 0
    H = h0
    while H < t_out_ms:
        ov = min(H + hour, t_out_ms) - max(H, t_in_ms)
        if ov > 0:
            j = np.searchsorted(fund_ts_ms, H)
            if j < len(fund_ts_ms) and fund_ts_ms[j] == H and np.isfinite(rel_rate[j]):
                tot += float(rel_rate[j]) * ov / hour
            else:
                missing += 1
        H += hour
    return tot, missing


@dataclass(frozen=True)
class Fill:
    executed: bool
    p_buy: float = float("nan")
    p_sell: float = float("nan")
    n_entry_prints: int = 0
    n_exit_prints: int = 0
    exit_mode: str = ""  # window | fallback | not_executable
    funding: float = 0.0
    funding_missing_hours: int = 0
    gross: float = float("nan")
    net: float = float("nan")
    t_entry_ms: float = float("nan")
    t_exit_ms: float = float("nan")


def replay_event(
    pr_ts: np.ndarray,
    pr_price: np.ndarray,
    T_ms: int,
    d: int,
    h: int,
    *,
    latency_s: float,
    fee: float,
    window_s: float = 60.0,
    fallback_s: float = 1800.0,
    covered_until_ms: Optional[float] = None,
    candle_open_ms: Optional[np.ndarray] = None,
    candle_low: Optional[np.ndarray] = None,
    fund_ts: Optional[np.ndarray] = None,
    fund_rate: Optional[np.ndarray] = None,
) -> Fill:
    """One long round trip on ELIGIBLE prints (already filtered and sorted by time)."""
    L, W = latency_s * 1000.0, window_s * 1000.0
    t_dec = T_ms + d * 300_000
    t_x = t_dec + h * 300_000
    p_buy, n_in = worst_in(pr_ts, pr_price, t_dec + L, t_dec + L + W, "buy")
    if n_in == 0:
        return Fill(executed=False)
    p_sell, n_out = worst_in(pr_ts, pr_price, t_x + L, t_x + L + W, "sell")
    mode, t_out = "window", t_x + L
    if n_out == 0:
        lim = t_x + L + fallback_s * 1000.0
        if covered_until_ms is not None:
            lim = min(lim, covered_until_ms)
        k = np.searchsorted(pr_ts, t_x + L + W, side="right")
        if k < len(pr_ts) and pr_ts[k] <= lim:
            t1 = float(pr_ts[k])
            p_sell, n_out = worst_in(pr_ts, pr_price, t1, t1 + W, "sell")
            mode, t_out = "fallback", t1
        else:
            mode = "not_executable"
            p_sell = float("nan")
            if candle_open_ms is not None and candle_low is not None and len(candle_open_ms):
                a = np.searchsorted(candle_open_ms, t_dec - MIN_MS, side="right")  # candles opening >= t_dec
                b = np.searchsorted(candle_open_ms, t_x + fallback_s * 1000.0, side="left")
                seg = candle_low[a:b]
                seg = seg[np.isfinite(seg)]
                if seg.size:
                    p_sell = float(np.min(seg))
            if not np.isfinite(p_sell):  # no candle either: the lowest eligible print seen after the decision
                p_sell = float(np.min(pr_price[(pr_ts >= t_dec)])) if np.any(pr_ts >= t_dec) else p_buy
            t_out = t_x + fallback_s * 1000.0
    fund, miss = (0.0, 0)
    if fund_ts is not None and fund_rate is not None:
        fund, miss = funding_fraction(fund_ts, fund_rate, t_dec + L, t_out)
    ratio = p_sell / p_buy
    gross = ratio - 1
    net = gross - fee * (1 + ratio) - fund
    return Fill(True, p_buy, p_sell, n_in, n_out, mode, fund, miss, gross, net, t_dec + L, t_out)
