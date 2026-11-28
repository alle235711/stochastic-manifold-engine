"""
crypto/hlb/trades.py — trade lists of the pre-registered hypotheses (pure; inputs are a Panel and Features).

Timing convention (all hypotheses). Decision at the close T_b of bar b, with information of bars <= b only.
An order posted at T_b is live during bar b+1. A position is marked at bar closes and exited at the close of its
exit bar e (taker, decision price C_e moved against us by `slip`).

H1 — deep resting maker (DRM). At T_b, for an eligible coin, a post-only buy at L = C_b exp(-k sigma_b) (rounded
down to the tick) and / or a post-only sell at U = C_b exp(+k sigma_b) (rounded up). Live during bar b+1 only.
  * ALO rejected (no fill) if the bar's first trade O_{b+1} is already at or through the limit.
  * A bar with no trade (n = 0) never fills: Hyperliquid returns such candles with a synthetic range (h > l with
    v = n = 0, measured on the 4h and 1d panels), which is not a print.
  * Fill rule (registry line 1, strict trade-through, never on touch): buy filled iff l_{b+1} <= L - tick
    ("through"), or, in the conservative variant, iff l_{b+1} <= L exp(-delta sigma_b) - tick ("deep-through",
    delta > 0: the print must go beyond the limit by delta sigma, a proxy for enough notional beyond the level to
    fill a retail size). Sell symmetric with h_{b+1}.
  * Fill price = the limit, maker fee. Exit at the close of bar e = b+1+h.
  * Adverse excursion inside the fill bar: the bar low is reached after the first print through L, so the
    log adverse excursion of the fill bar is ln(L / l_{b+1}) (long), exact on last-trade prices.
H1-T — taker control. At T_b, if logret_b <= -k sigma_{b-1} (long) / >= +k sigma_{b-1} (short), enter at C_b
moved by slip (taker), exit at the close of bar b+h' with the same holding in bars as H1 (h' = h+1).
H2 — reference lead, lagging small coins (lead-lag). At T_b, z = r_ref,b / sigma_ref,b-1. If z >= z0, long the
eligible coins of the chosen tier whose residual r_i,b - beta_i,b-1 r_ref,b < 0 (not yet caught up); if z <= -z0,
short those with residual > 0. Taker entry at C_b, exit at the close of b+h'.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional, Sequence

import numpy as np

from crypto.hlb.features import Features, rolling_beta, shift_bars
from crypto.hlb.grid import Panel, price_tick, round_limit


@dataclass
class Trades:
    """One row per filled trade. Indices are bar indices of the Panel."""
    coin: np.ndarray      # int
    dec: np.ndarray       # decision bar b
    fill: np.ndarray      # first bar in which the position exists (b+1 for H1, b+1 for takers too: entry at C_b)
    exit: np.ndarray      # exit bar e (exit at its close)
    side: np.ndarray      # +1 long, -1 short
    entry: np.ndarray     # entry price
    maker_entry: np.ndarray  # bool
    tier: np.ndarray
    sigma: np.ndarray
    fill_bar_mae: np.ndarray  # adverse log excursion inside the entry bar for maker fills (0 for takers)
    info: Dict = field(default_factory=dict)

    def __len__(self):
        return int(self.coin.size)

    @staticmethod
    def concat(parts: Sequence["Trades"]) -> "Trades":
        parts = [p for p in parts if len(p)]
        if not parts:
            return empty_trades()
        cat = lambda a: np.concatenate([getattr(p, a) for p in parts])  # noqa: E731
        return Trades(cat("coin"), cat("dec"), cat("fill"), cat("exit"), cat("side"), cat("entry"),
                      cat("maker_entry"), cat("tier"), cat("sigma"), cat("fill_bar_mae"), dict(parts[0].info))


def empty_trades() -> Trades:
    z = np.zeros(0)
    zi = np.zeros(0, dtype=np.int64)
    return Trades(zi, zi, zi, zi, zi, z, np.zeros(0, dtype=bool), zi, z, z)


def _tier_mask(f: Features, tiers: Optional[Sequence[int]]) -> np.ndarray:
    if tiers is None:
        return f.eligible.copy()
    return f.eligible & np.isin(f.tier, list(tiers))


def drm_trades(p: Panel, f: Features, *, k: float, h: int, side: int, tiers: Optional[Sequence[int]] = None,
               delta: float = 0.0, signal_delay: int = 0, window: Optional[tuple] = None,
               sigma_override: Optional[np.ndarray] = None) -> Trades:
    """H1. side = +1 (buy limits), -1 (sell limits). `signal_delay` > 0 builds the limit from the close and sigma
    of bar b - delay (look-ahead test: the reversal must vanish or change). `window` = (b_lo, b_hi) restricts
    decision bars to b_lo <= b < b_hi."""
    n_c, n_b = p.shape
    sig = f.sigma if sigma_override is None else sigma_override
    base_c, base_sig = p.c, sig
    if signal_delay:
        base_c, base_sig = shift_bars(p.c, signal_delay), shift_bars(sig, signal_delay)
    mask = _tier_mask(f, tiers) & np.isfinite(base_c) & np.isfinite(base_sig)
    mask[:, n_b - 1] = False
    if window is not None:
        cols = np.zeros(n_b, dtype=bool)
        cols[max(window[0], 0):min(window[1], n_b - 1)] = True
        mask &= cols[None, :]
    ci, b = np.nonzero(mask)
    fb = b + 1
    szd = p.meta.get("szDecimals", np.full(n_c, 2.0))[ci]
    raw = base_c[ci, b] * np.exp(-side * k * base_sig[ci, b])
    tick = price_tick(raw, szd)
    lim = round_limit(raw, tick, side)
    o1, h1, l1 = p.o[ci, fb], p.h[ci, fb], p.l[ci, fb]
    present = np.isfinite(o1) & (p.n[ci, fb] > 0)  # a bar without trades prints nothing (its OHLC is synthetic)
    if side > 0:
        accepted = present & (o1 > lim)
        thr = lim * np.exp(-delta * base_sig[ci, b]) - tick
        filled = accepted & (l1 <= thr)
        mae = np.log(lim / l1)
    else:
        accepted = present & (o1 < lim)
        thr = lim * np.exp(delta * base_sig[ci, b]) + tick
        filled = accepted & (h1 >= thr)
        mae = np.log(h1 / lim)
    sel = np.flatnonzero(filled)
    ex = np.minimum(fb[sel] + h, n_b - 1)
    t = Trades(ci[sel].astype(np.int64), b[sel].astype(np.int64), fb[sel].astype(np.int64), ex.astype(np.int64),
               np.full(sel.size, side, dtype=np.int64), lim[sel], np.ones(sel.size, dtype=bool),
               f.tier[ci[sel], b[sel]], base_sig[ci[sel], b[sel]], np.maximum(mae[sel], 0.0))
    t.info = dict(hyp="H1", k=k, h=h, side=side, tiers=None if tiers is None else list(tiers), delta=delta,
                  signal_delay=signal_delay, orders_posted=int(ci.size), orders_accepted=int(accepted.sum()),
                  fills=int(sel.size))
    return t


def taker_reversal_trades(p: Panel, f: Features, *, k: float, h: int, side: int,
                          tiers: Optional[Sequence[int]] = None, window: Optional[tuple] = None) -> Trades:
    """H1-T: after a shock bar b (logret_b beyond k sigma_{b-1} against `side`), enter at C_b, exit at the close of
    b+1+h (same number of bars held after the shock bar as H1)."""
    n_c, n_b = p.shape
    sig_prev = shift_bars(f.sigma, 1)
    mask = _tier_mask(f, tiers) & np.isfinite(sig_prev) & np.isfinite(f.logret)
    mask[:, n_b - 1] = False
    if window is not None:
        cols = np.zeros(n_b, dtype=bool)
        cols[max(window[0], 0):min(window[1], n_b - 1)] = True
        mask &= cols[None, :]
    shock = (f.logret <= -k * sig_prev) if side > 0 else (f.logret >= k * sig_prev)
    ci, b = np.nonzero(mask & shock)
    ex = np.minimum(b + 1 + h, n_b - 1)
    t = Trades(ci.astype(np.int64), b.astype(np.int64), (b + 1).astype(np.int64), ex.astype(np.int64),
               np.full(ci.size, side, dtype=np.int64), p.c[ci, b], np.zeros(ci.size, dtype=bool),
               f.tier[ci, b], f.sigma[ci, b], np.zeros(ci.size))
    t.info = dict(hyp="H1-T", k=k, h=h, side=side, tiers=None if tiers is None else list(tiers), fills=int(ci.size))
    return t


def leadlag_trades(p: Panel, f: Features, *, ref: str = "BTC", z0: float, h: int, tiers: Sequence[int],
                   beta_bars: int = 180, window: Optional[tuple] = None, signal_delay: int = 0) -> Trades:
    """H2: entry at C_b (taker) in the direction of a large reference move for coins that have not followed it."""
    n_c, n_b = p.shape
    ir = p.coin_index(ref)
    rr = f.logret[ir]
    sref_prev = shift_bars(f.sigma[ir][None, :], 1)[0]
    z = rr / sref_prev
    beta_prev = shift_bars(rolling_beta(f.logret, rr, beta_bars), 1)
    resid = f.logret - beta_prev * rr[None, :]
    if signal_delay:
        z = shift_bars(z[None, :], signal_delay)[0]
        resid = shift_bars(resid, signal_delay)
    mask = _tier_mask(f, tiers) & np.isfinite(resid)
    mask[ir, :] = False
    mask[:, n_b - 1] = False
    if window is not None:
        cols = np.zeros(n_b, dtype=bool)
        cols[max(window[0], 0):min(window[1], n_b - 1)] = True
        mask &= cols[None, :]
    up = (z >= z0)[None, :] & (resid < 0)
    dn = (z <= -z0)[None, :] & (resid > 0)
    parts = []
    for side, m in ((1, mask & up), (-1, mask & dn)):
        ci, b = np.nonzero(m)
        ex = np.minimum(b + 1 + h, n_b - 1)
        parts.append(Trades(ci.astype(np.int64), b.astype(np.int64), (b + 1).astype(np.int64),
                            ex.astype(np.int64), np.full(ci.size, side, dtype=np.int64), p.c[ci, b],
                            np.zeros(ci.size, dtype=bool), f.tier[ci, b], f.sigma[ci, b], np.zeros(ci.size)))
    t = Trades.concat(parts)
    t.info = dict(hyp="H2", ref=ref, z0=z0, h=h, tiers=list(tiers), beta_bars=beta_bars, fills=len(t),
                  signal_delay=signal_delay)
    return t
