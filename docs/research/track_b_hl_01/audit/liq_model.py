"""
audit/liq_model.py — point 3: synchronous equity / maintenance-margin model of the H5 book on a minute grid, bracket of the mark.
Definitions registered in registry_audit.jsonl line 1 (B0) BEFORE any number of this module was computed.

For a window of days and a cell, the positions are those of the cell (trade list of audit/h5_engine.py, which reproduces the study's
lists exactly) that are open in the window. For leverage L (gross notional / capital for a full book of K = 20 slots of w = 1/20):

    size_i      = L w / E_i                       (units; E_i = the limit price of the fill)
    PnL_i(t)    = size_i (M_i(t) - E_i)           (long only: H5 is a long cell)
    equity(t)   = 1 + L A(t),  A(t) = sum_{i open} w (M_i/E_i - 1)
    MM(t)       = L B(t),      B(t) = sum_{i open} w (M_i/E_i) mmr_i,   mmr_i = 1/(2 maxLeverage_i)  (today's meta)
    cross       : liquidation event iff equity < k MM, k = 1; backstop iff equity < (2/3) MM
                  => for each k the largest safe leverage of the window is  L*(k) = 1 / max_t (k B(t) - A(t))   (inf if <= 0)
    isolated    : each position with margin w at leverage setting L is liquidated iff M_i/E_i < (L - 1)/(L (1 - mmr_i))

Extremes of the mark M_i(t):
    ref   : min( Binance index price low, Binance perp last low ) of the minute  (coins without a Binance perp: the pessimistic-i-d path)
    i_d   : the HL DAILY low of the day, all open positions simultaneously (the registered rule at the resolution of the H5 panel)
    i_4h  : the HL 4h-bar low of the bar, all open positions simultaneously  (needs the 4h panel: 2024-08-17 onwards)
    ii    : ref, except at the minute of the Binance perp low of each HL 4h bar, where the mark is ref * HL_low_bar / CEXperp_low_bar
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MIN_MS = 60_000
DAY_MS = 86_400_000
H4_MS = 4 * 3_600_000


def mmr_of(maxlev: float) -> float:
    return 1.0 / (2.0 * maxlev)


class Window:
    """Minute grid [day_lo, day_hi) (epoch days), CEX series per coin, HL 4h and daily panels."""

    def __init__(self, day_lo: int, day_hi: int, cex: pd.DataFrame, h4: pd.DataFrame, daily: pd.DataFrame):
        self.t0 = day_lo * DAY_MS
        self.nmin = (day_hi - day_lo) * 1440
        self.t_min = self.t0 + np.arange(self.nmin, dtype=np.int64) * MIN_MS
        self.cex = {}
        c = cex[(cex.open_time >= self.t0) & (cex.open_time < self.t0 + self.nmin * MIN_MS)]
        for (coin, kind), g in c.groupby(["coin", "kind"]):
            a = np.full(self.nmin, np.nan)
            idx = ((g.open_time.to_numpy() - self.t0) // MIN_MS).astype(int)
            a[idx] = g["low"].to_numpy()
            self.cex[(coin, kind)] = a
        self.h4 = {c: g.set_index("t") for c, g in h4[(h4.t >= self.t0) & (h4.t < self.t0 + self.nmin * MIN_MS)].groupby("coin")}
        self.daily = {c: g.set_index("t") for c, g in daily[(daily.t >= self.t0) & (daily.t < self.t0 + self.nmin * MIN_MS)].groupby("coin")}

    def cex_series(self, coin: str, kind: str):
        a = self.cex.get((coin, kind))
        if a is None:
            return None
        s = pd.Series(a).ffill().bfill().to_numpy()
        return s

    def hl_daily_low(self, coin: str) -> np.ndarray:
        """per-minute HL daily low of the day (NaN where the day has no candle)."""
        out = np.full(self.nmin, np.nan)
        d = self.daily.get(coin)
        if d is None:
            return out
        for t, r in d.iterrows():
            i = int((t - self.t0) // MIN_MS)
            out[i:i + 1440] = r["l"]
        return out

    def hl_4h_low(self, coin: str) -> np.ndarray:
        out = np.full(self.nmin, np.nan)
        d = self.h4.get(coin)
        if d is None:
            return out
        for t, r in d.iterrows():
            i = int((t - self.t0) // MIN_MS)
            out[i:i + 240] = r["l"]
        return out


def fill_minute(w: Window, coin: str, E: float, tick: float, fill_day_ms: int):
    """tau_i (minute index) and a flag: see the module docstring / registry B0 'fill_instant'."""
    if fill_day_ms < w.t0:  # the position was opened before the window: it exists from the first minute
        return 0, "before_window", None
    i0 = int((fill_day_ms - w.t0) // MIN_MS)
    ref = w.cex_series(coin, "index")
    last = w.cex_series(coin, "last")
    d4 = w.h4.get(coin)
    bar = None
    if d4 is not None:
        day = d4[(d4.index >= fill_day_ms) & (d4.index < fill_day_ms + DAY_MS)]
        hit = day[(day["l"] <= E - tick) & (day["n"] > 0)]
        if len(hit):
            bar = int(hit.index[0])
    lo, hi = (int((bar - w.t0) // MIN_MS), int((bar - w.t0) // MIN_MS) + 240) if bar is not None else (i0, i0 + 1440)
    if ref is None or last is None:
        return lo, "no_cex_first_minute_of_bar" if bar is not None else "no_cex_first_minute_of_day", bar
    low_ref = np.minimum(ref, last)[lo:hi]
    cross = np.flatnonzero(low_ref <= E)
    if cross.size:
        return lo + int(cross[0]), "cex_cross", bar
    return lo + int(np.argmin(low_ref)), "cex_closest_approach", bar


def build_paths(w: Window, pos: pd.DataFrame, maxlev: dict, tick_of) -> dict:
    """pos columns: coin, entry, fill_open_ms, exit_close_ms. Returns per-position arrays on the minute grid."""
    P = []
    for _, r in pos.iterrows():
        coin, E = r.coin, float(r.entry)
        tick = float(tick_of(coin, E))
        tau, how, bar = fill_minute(w, coin, E, tick, int(r.fill_open_ms))
        i_exit = int((int(r.exit_close_ms) + 1 - w.t0) // MIN_MS)  # exclusive
        i_exit = min(max(i_exit, 0), w.nmin)
        tau = min(max(tau, 0), w.nmin)
        mask = np.zeros(w.nmin, bool)
        mask[tau:i_exit] = True
        # bar-aligned mask for the 4h pessimistic extreme (open from the start of the fill bar)
        mask4 = np.zeros(w.nmin, bool)
        if bar is not None:
            mask4[max(int((bar - w.t0) // MIN_MS), 0):i_exit] = True
        else:
            mask4[max(int((int(r.fill_open_ms) - w.t0) // MIN_MS), 0):i_exit] = True
        # day-level mask: open from the start of the fill day (registered rule)
        maskd = np.zeros(w.nmin, bool)
        maskd[max(int((int(r.fill_open_ms) - w.t0) // MIN_MS), 0):i_exit] = True
        ref_i, ref_l = w.cex_series(coin, "index"), w.cex_series(coin, "last")
        ref_m = w.cex_series(coin, "mark")
        pd_ = w.hl_daily_low(coin)
        p4 = w.hl_4h_low(coin)
        if ref_i is not None and ref_l is not None:
            ref = np.minimum(ref_i, ref_l)
            has_cex = True
        else:
            ref = pd_.copy()
            has_cex = False
        p4f = np.where(np.isnan(p4), pd_, p4)
        # (ii): ref except at the minute of the CEX perp low in each 4h bar of this coin
        pii = ref.copy()
        if has_cex and w.h4.get(coin) is not None:
            for t, b in w.h4[coin].iterrows():
                i = int((t - w.t0) // MIN_MS)
                seg = ref_l[i:i + 240]
                if seg.size == 0 or not np.isfinite(b["l"]) or b["n"] <= 0:
                    continue
                j = int(np.argmin(seg))
                pii[i + j] = ref[i + j] * b["l"] / seg[j]
        if has_cex and ref_m is not None:
            ref_mark = np.minimum(ref_i, ref_m)
        else:
            ref_mark = pd_.copy()
        ref_index = ref_i if (has_cex and ref_i is not None) else pd_.copy()
        P.append(dict(coin=coin, E=E, mmr=mmr_of(maxlev[coin]), mask=mask, mask4=mask4, maskd=maskd, how=how, has_cex=has_cex,
                      ref=ref, i_d=pd_, i_4h=p4f, ii=pii, ref_mark=ref_mark, ref_index=ref_index, cex_last=ref_l if has_cex else pd_.copy()))
    return P


def A_B(P: list, scen: str, w_pos: float = 1.0 / 20, mask_key: str | None = None) -> tuple[np.ndarray, np.ndarray]:
    n = len(P[0]["ref"]) if P else 0
    A, B = np.zeros(n), np.zeros(n)
    for p in P:
        if mask_key is None:
            mk = {"ref": "mask", "ii": "mask", "i_d": "maskd", "i_4h": "mask4", "ref_mark": "mask", "ref_index": "mask", "cex_last": "mask"}[scen]
        else:
            mk = mask_key
        price = p[scen]
        ok = p[mk] & np.isfinite(price)
        x = np.where(ok, price / p["E"], 0.0)
        A += np.where(ok, w_pos * (x - 1.0), 0.0)
        B += np.where(ok, w_pos * x * p["mmr"], 0.0)
    return A, B


def L_star(A: np.ndarray, B: np.ndarray, k: float = 1.0) -> tuple[float, int]:
    g = k * B - A
    j = int(np.argmax(g))
    return (float("inf") if g[j] <= 0 else 1.0 / float(g[j])), j


def isolated_threshold(L: float, mmr: float) -> float:
    """liquidated iff M/E < threshold (0 for L <= 1)."""
    return max(0.0, (L - 1.0) / (L * (1.0 - mmr)))


def liquidation_outcome(P: list, A: np.ndarray, B: np.ndarray, L: float, exit_scen: str = "i_4h", w_pos: float = 1.0 / 20) -> dict:
    """Cross margin at leverage L on the scenario path (A, B): first minute with equity < MM; execution at the pessimistic exit price
    (positions closed at the HL 4h low of the event bar, daily low when no 4h bar); backstop (equity_after < 2/3 MM_after) => equity 0."""
    eq, mm = 1.0 + L * A, L * B
    liq = np.flatnonzero(eq < mm)
    if liq.size == 0:
        return dict(liquidated=False, equity_min=float(eq.min()), buffer_min=float((eq - mm).min()))
    t = int(liq[0])
    a = b = 0.0
    for p in P:
        if not (p["mask"][t] or p["maskd"][t]):
            continue
        px = p[exit_scen][t]
        if not np.isfinite(px):
            px = p["i_d"][t]
        x = px / p["E"]
        a += w_pos * (x - 1.0)
        b += w_pos * x * p["mmr"]
    eq_after, mm_after = 1.0 + L * a, L * b
    backstop = eq_after < (2.0 / 3.0) * mm_after
    equity = 0.0 if backstop else max(eq_after, 0.0)
    return dict(liquidated=True, minute=t, equity_after_exit=float(eq_after), mm_after=float(mm_after), backstop=bool(backstop), equity_final=float(equity),
                loss=float(1.0 - equity))
