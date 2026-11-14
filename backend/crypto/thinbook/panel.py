"""
crypto/thinbook/panel.py — per-symbol aligned arrays on the hour grid and on the minute grid (pure; no I/O).

Grids. Hour stamps T_k = start + k·1h, k = 0..n_hours−1; minute m = [start + m·60 s, +60 s), so hour k holds the
minutes 60k..60k+59 and the stamp T_k is the open of minute 60k. A missing observation is NaN, never filled.

Conventions (rules.py): the Kraken rate stamped T_k (`fk[k]`, `ak[k]`) is known at T_k and applies to
[T_k, T_{k+1}); the Hyperliquid row stamped T_k (`fh[k]`, `pih[k]`) is paid at T_k for [T_{k−1}, T_k).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional, Sequence

import numpy as np

HOUR_MS = 3_600_000
MIN_MS = 60_000
# maker order types of an execution against the book; "Assignment" / "Unwind" are liquidation assignments at a
# price set by the engine, not prints through resting orders, and never fill a quote of ours
BOOK_MAKER_TYPES = ("Post", "Limit")


def n_hours(start_ms: int, end_ms: int) -> int:
    return int((end_ms - start_ms) // HOUR_MS)


def on_hour_grid(ts_ms: Sequence[int], values: Sequence[float], start_ms: int, n: int) -> np.ndarray:
    """Values placed on the hour grid; stamps are rounded to the nearest hour (Hyperliquid jitter is < 1 s).

    A stamp further than 5 minutes from an hour, or outside the grid, is ignored; a duplicate keeps the last."""
    out = np.full(n, np.nan)
    t = np.asarray(ts_ms, np.int64)
    v = np.asarray(values, float)
    if t.size == 0:
        return out
    k = np.rint((t - start_ms) / HOUR_MS).astype(np.int64)
    ok = (k >= 0) & (k < n) & (np.abs(t - (start_ms + k * HOUR_MS)) <= 5 * MIN_MS)
    out[k[ok]] = v[ok]
    return out


def on_minute_grid(ts_ms: Sequence[int], values: Sequence[float], start_ms: int, n: int) -> np.ndarray:
    out = np.full(n, np.nan)
    t = np.asarray(ts_ms, np.int64)
    v = np.asarray(values, float)
    if t.size == 0:
        return out
    m = (t - start_ms) // MIN_MS
    ok = (m >= 0) & (m < n) & ((t - start_ms) % MIN_MS == 0)
    out[m[ok]] = v[ok]
    return out


def signal(fk: np.ndarray, fh: np.ndarray, lookback: int = 24, min_valid: int = 20) -> np.ndarray:
    """s_T per DAY: 24 × mean of d = fk − fh over the stamps T−(lookback−1)h..T; NaN with fewer than `min_valid`.

    Causal by construction: s[k] reads d[k−lookback+1..k] only."""
    d = np.asarray(fk, float) - np.asarray(fh, float)
    ok = np.isfinite(d)
    c1 = np.concatenate(([0.0], np.cumsum(np.where(ok, d, 0.0))))
    c0 = np.concatenate(([0], np.cumsum(ok.astype(np.int64))))
    k = np.arange(d.size)
    lo = np.maximum(k - lookback + 1, 0)
    tot = c1[k + 1] - c1[lo]
    cnt = c0[k + 1] - c0[lo]
    s = np.full(d.size, np.nan)
    good = cnt >= min_valid
    s[good] = 24.0 * tot[good] / cnt[good]
    return s


def hourly_from_minutes(close: np.ndarray, high: np.ndarray, low: np.ndarray) -> Dict[str, np.ndarray]:
    """Per hour k: last finite close, max high, min low of its 60 minutes (NaN if the hour is empty)."""
    n = close.size // 60
    c, h, lo = (x[: n * 60].reshape(n, 60) for x in (close, high, low))
    with np.errstate(all="ignore"):
        hh = np.where(np.isfinite(h).any(axis=1), np.nanmax(np.where(np.isfinite(h), h, -np.inf), axis=1), np.nan)
        ll = np.where(np.isfinite(lo).any(axis=1), np.nanmin(np.where(np.isfinite(lo), lo, np.inf), axis=1), np.nan)
    fin = np.isfinite(c)
    last = np.where(fin.any(axis=1), 59 - np.argmax(fin[:, ::-1], axis=1), 0)
    cc = np.where(fin.any(axis=1), c[np.arange(n), last], np.nan)
    return {"close": cc, "high": hh, "low": ll}


def ffill(x: np.ndarray, limit: Optional[int] = None) -> np.ndarray:
    """Forward fill (past values only), at most `limit` steps."""
    x = np.asarray(x, float)
    idx = np.where(np.isfinite(x), np.arange(x.size), -1)
    np.maximum.accumulate(idx, out=idx)
    out = np.where(idx >= 0, x[np.maximum(idx, 0)], np.nan)
    if limit is not None:
        out[(np.arange(x.size) - idx) > limit] = np.nan
    return out


def premium_at_hour_end(pih: np.ndarray) -> np.ndarray:
    """π used for a hedge executed inside hour k: the row stamped T_{k+1}; if missing, the last row within 3 h
    (stamps T_k, T_{k−1}, T_{k−2}); else NaN (the caller uses 0 and counts it)."""
    n = pih.size
    nxt = np.concatenate((pih[1:], [np.nan]))
    out = nxt.copy()
    for back in range(0, 3):
        prev = np.concatenate((np.full(back, np.nan), pih[: n - back])) if back else pih
        out = np.where(np.isfinite(out), out, prev)
    return out


@dataclass
class SymbolPanel:
    symbol: str
    hl_coin: str
    start_ms: int
    tick: float
    initial_margin: float
    maintenance_margin: float
    hl_max_leverage: float
    # hour grid
    fk: np.ndarray  # Kraken relative rate / hour
    ak: np.ndarray  # Kraken absolute rate, USD per coin per hour
    fh: np.ndarray  # Hyperliquid rate / hour
    pih: np.ndarray  # Hyperliquid average premium of the hour ending at the stamp
    s: np.ndarray  # signal per day
    # minute grid
    ic: np.ndarray
    ih: np.ndarray
    il: np.ndarray
    mc: np.ndarray  # mark close
    mh: np.ndarray
    ml: np.ndarray
    # prints (optional; sorted by time)
    p_ts: np.ndarray = field(default_factory=lambda: np.zeros(0, np.int64))
    p_price: np.ndarray = field(default_factory=lambda: np.zeros(0))
    p_qty: np.ndarray = field(default_factory=lambda: np.zeros(0))
    p_side: np.ndarray = field(default_factory=lambda: np.zeros(0, np.int8))
    p_mark: np.ndarray = field(default_factory=lambda: np.zeros(0))
    n_non_book_prints: int = 0

    @property
    def n_hours(self) -> int:
        return int(self.fk.size)

    @property
    def n_minutes(self) -> int:
        return int(self.ic.size)

    def taker_mark_q75(self) -> float:
        """75 % quantile of side × (price / mark − 1) over the symbol's prints, floored at 0 (rules.py: exit)."""
        if self.p_ts.size == 0:
            return float("nan")
        d = self.p_side * (self.p_price / self.p_mark - 1.0)
        d = d[np.isfinite(d)]
        return float(max(np.quantile(d, 0.75), 0.0)) if d.size else float("nan")


def build_panel(
    *,
    symbol: str,
    hl_coin: str,
    start_ms: int,
    end_ms: int,
    tick: float,
    initial_margin: float,
    maintenance_margin: float,
    hl_max_leverage: float,
    k_funding: Dict[str, np.ndarray],
    h_funding: Dict[str, np.ndarray],
    spot_1m: Optional[Dict[str, np.ndarray]] = None,
    mark_1m: Optional[Dict[str, np.ndarray]] = None,
    prints: Optional[Dict[str, np.ndarray]] = None,
    lookback: int = 24,
    min_valid: int = 20,
) -> SymbolPanel:
    nh = n_hours(start_ms, end_ms)
    nm = nh * 60
    fk = on_hour_grid(k_funding["ts_ms"], k_funding["relative_funding_rate"], start_ms, nh)
    ak = on_hour_grid(k_funding["ts_ms"], k_funding["funding_rate_abs"], start_ms, nh)
    fh = on_hour_grid(h_funding["ts_ms"], h_funding["funding_rate"], start_ms, nh)
    pih = on_hour_grid(h_funding["ts_ms"], h_funding["premium"], start_ms, nh)
    nan = np.full(nm, np.nan)

    def grid(src, col):
        return on_minute_grid(src["ts_ms"], src[col], start_ms, nm) if src is not None else nan.copy()

    pan = SymbolPanel(
        symbol=symbol,
        hl_coin=hl_coin,
        start_ms=start_ms,
        tick=tick,
        initial_margin=initial_margin,
        maintenance_margin=maintenance_margin,
        hl_max_leverage=hl_max_leverage,
        fk=fk,
        ak=ak,
        fh=fh,
        pih=pih,
        s=signal(fk, fh, lookback, min_valid),
        ic=grid(spot_1m, "close"),
        ih=grid(spot_1m, "high"),
        il=grid(spot_1m, "low"),
        mc=grid(mark_1m, "close"),
        mh=grid(mark_1m, "high"),
        ml=grid(mark_1m, "low"),
    )
    if prints is not None and len(prints["ts_ms"]):
        t = np.asarray(prints["ts_ms"], np.int64)
        keep = (t >= start_ms) & (t < end_ms)
        if "maker_order_type" in prints:  # only executions against a RESTING order are book prints
            mk = np.asarray([str(x) for x in prints["maker_order_type"]])
            book = np.isin(mk, BOOK_MAKER_TYPES)
            pan.n_non_book_prints = int(np.sum(keep & ~book))
            keep &= book
        keep &= np.asarray(prints["taker_side"], np.int8) != 0
        order = np.argsort(t[keep], kind="stable")
        pan.p_ts = t[keep][order]
        pan.p_price = np.asarray(prints["price"], float)[keep][order]
        pan.p_qty = np.asarray(prints["quantity"], float)[keep][order]
        pan.p_side = np.asarray(prints["taker_side"], np.int8)[keep][order]
        pan.p_mark = np.asarray(prints["mark_price"], float)[keep][order]
    return pan
