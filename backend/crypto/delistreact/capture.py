"""Pure capture rules of the short (no I/O, nothing after the decision instant is read for the entry).

Binance (1-second bars, labelled by their open): sell at the LOW of the entry bar, buy back at the HIGH of the exit bar
(crypto.annreact.capture.capture with side = -1). Kraken (prints): sell at the lowest taker-SELL print of the entry
window, buy back at the highest taker-BUY print of the exit window.
"""
from __future__ import annotations

import math

import numpy as np

from crypto.annreact import capture as ac
from crypto.delistreact import rules


def short_bar(t, hi, lo, t0: int, d: int, x: int):
    """(G, status) of the primary-type cell: ln(entry LOW / exit HIGH). Delegates to annreact (side = -1)."""
    return ac.capture(t, hi, lo, int(t0), d, x, side=-1)


def short_worst_window(t, hi, lo, t0: int, entry=rules.WORST_WINDOW["entry"], exit_=rules.WORST_WINDOW["exit"]):
    """Secondary W: sell at the lowest LOW over bars opening in [s0+a, s0+b), buy at the highest HIGH in [s0+c, s0+d)."""
    t = np.asarray(t, dtype=np.int64)
    s0 = int(t0) // 1000 * 1000
    me = (t >= s0 + entry[0] * 1000) & (t < s0 + entry[1] * 1000)
    if not me.any():
        return float("nan"), "no_entry"
    mx = (t >= s0 + exit_[0] * 1000) & (t < s0 + exit_[1] * 1000)
    if not mx.any():
        return float("nan"), "no_exit"
    return float(np.log(np.min(np.asarray(lo)[me]) / np.max(np.asarray(hi)[mx]))), "ok"


def short_no_exit_worst(t, hi, lo, t0: int, d: int, x: int):
    """Sensitivity (amendment 1, audit N2): as `short_bar`, but an event with an entry and no exit bar in its slot is
    bought back at the highest HIGH of every bar opening at or after s0 + x (to the end of the stored window)."""
    g, st = short_bar(t, hi, lo, t0, d, x)
    if st != "no_exit":
        return g, st
    t = np.asarray(t, dtype=np.int64)
    s0 = int(t0) // 1000 * 1000
    ib = ac.first_bar(t, s0, d)
    m = t >= s0 + x * 1000
    if not m.any():
        return float("nan"), "no_exit"
    return float(np.log(np.asarray(lo)[ib] / np.max(np.asarray(hi)[m]))), "ok_worst"


def max_high_between(t, hi, a_ms: int, b_ms: int) -> float:
    """Highest HIGH of the bars opening in [a_ms, b_ms] (worst price for a short during the hold)."""
    t = np.asarray(t, dtype=np.int64)
    m = (t >= a_ms) & (t <= b_ms)
    return float(np.max(np.asarray(hi)[m])) if m.any() else float("nan")


# ── Kraken prints ────────────────────────────────────────────────────────────────────────────────────────────────────
def eligible(maker_type) -> np.ndarray:
    mt = np.asarray(maker_type, dtype=object)
    return ~np.isin(mt, list(rules.G1_EXCLUDED_MAKER_TYPES))


def kraken_short(ts_ms, price, taker_side, maker_type, t0: int):
    """Sell / buy-back prices and times from Kraken prints. Returns a dict with status ok | no_entry | no_exit.

    Entry: lowest taker-SELL print (side -1) in [t0 + 30 s, t0 + 90 s]. Exit: highest taker-BUY print (side +1) in
    [t0 + 300 s, t0 + 360 s]; else highest taker-buy in (t0 + 360 s, t0 + 3600 s]; else highest print of any side in
    [t0 + 300 s, t0 + 3600 s]. Maker types Assignment / Unwind are not book prints and are ignored."""
    ts = np.asarray(ts_ms, dtype=np.int64)
    px = np.asarray(price, dtype=float)
    sd = np.asarray(taker_side)
    ok = eligible(maker_type) & np.isfinite(px) & (px > 0)
    t0 = int(t0)
    a, b = t0 + rules.G1_ENTRY_S[0] * 1000, t0 + rules.G1_ENTRY_S[1] * 1000
    me = ok & (sd == -1) & (ts >= a) & (ts <= b)
    out = {"status": "no_entry", "sell": float("nan"), "buy": float("nan"), "t_sell": None, "t_buy": None,
           "exit_rule": None, "n_entry_prints": int(me.sum())}
    if not me.any():
        return out
    i = np.flatnonzero(me)[np.argmin(px[me])]
    out.update(sell=float(px[i]), t_sell=int(ts[i]))
    c, d = t0 + rules.G1_EXIT_S[0] * 1000, t0 + rules.G1_EXIT_S[1] * 1000
    e = t0 + rules.G1_EXIT_FALLBACK_END_S * 1000
    for rule, m in (("buy_window", ok & (sd == 1) & (ts >= c) & (ts <= d)),
                    ("buy_fallback", ok & (sd == 1) & (ts > d) & (ts <= e)),
                    ("any_fallback", ok & (ts >= c) & (ts <= e))):
        if m.any():
            j = np.flatnonzero(m)[np.argmax(px[m])]
            out.update(status="ok", buy=float(px[j]), t_buy=int(ts[j]), exit_rule=rule)
            return out
    out["status"] = "no_exit"
    return out


def kraken_short_candles(t_min, hi, lo, vol, t0: int):
    """Fallback on 1m trade candles (labelled by their open; volume-0 placeholders dropped): sell at the lowest LOW of
    the minutes overlapping [t0 + 30 s, t0 + 90 s], buy back at the highest HIGH of those overlapping
    [t0 + 300 s, t0 + 360 s]."""
    t = np.asarray(t_min, dtype=np.int64)
    v = np.asarray(vol, dtype=float)
    keep = v > 0
    t, h, lw = t[keep], np.asarray(hi, dtype=float)[keep], np.asarray(lo, dtype=float)[keep]
    t0 = int(t0)

    def overl(a_s, b_s):
        a, b = t0 + a_s * 1000, t0 + b_s * 1000
        return (t + 60_000 > a) & (t <= b)
    me, mx = overl(*rules.G1_ENTRY_S), overl(*rules.G1_EXIT_S)
    if not me.any():
        return {"status": "no_entry", "sell": float("nan"), "buy": float("nan")}
    if not mx.any():
        return {"status": "no_exit", "sell": float(lw[me].min()), "buy": float("nan")}
    return {"status": "ok", "sell": float(lw[me].min()), "buy": float(h[mx].max())}


def net_log(sell: float, buy: float, hold_s: float, fee: float = rules.KRAKEN_FEE_TAKER,
            funding_per_h: float = rules.FUNDING_PESSIMISTIC_PER_H) -> float:
    """ln(sell (1 - fee) / (buy (1 + fee))) - funding paid by the short over the holding time."""
    if not (sell > 0 and buy > 0):
        return float("nan")
    return math.log(sell * (1 - fee) / (buy * (1 + fee))) - funding_per_h * max(hold_s, 0.0) / 3600.0
