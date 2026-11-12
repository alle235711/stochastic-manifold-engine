# flake8: noqa: E501  (long prose lines in docstrings / generated markdown)
"""Synthetic bulk archive for the F1 tests: several perps (+ spot), hourly random-walk prices, 8 h funding with extremes."""

from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

import crypto_helpers as H
from crypto import bulk

HOUR = H.HOUR


def month_of(t: int) -> str:
    return pd.Timestamp(t, unit="ms", tz="UTC").strftime("%Y-%m")


def walk(n: int, *, seed: int, vol: float = 0.004, drift: float = 0.0, p0: float = 100.0):
    rng = np.random.default_rng(seed)
    lr = rng.normal(drift, vol, n)
    close = p0 * np.exp(np.cumsum(lr))
    open_ = np.concatenate([[p0], close[:-1]])
    rng2 = np.random.default_rng(seed + 1)
    hi = np.maximum(open_, close) * (1 + np.abs(rng2.normal(0, vol / 2, n)))
    lo = np.minimum(open_, close) * (1 - np.abs(rng2.normal(0, vol / 2, n)))
    return open_, hi, lo, close


def put_klines(files: Dict[str, bytes], market: str, sym: str, t0: int, o, h, lw, c, qv=None):
    rows = []
    for i in range(len(o)):
        rows.append((t0 + i * HOUR, o[i], h[i], lw[i], c[i], 1.0, 1e6 if qv is None else qv[i], 5))
    by: Dict[str, List] = {}
    for r in rows:
        by.setdefault(month_of(r[0]), []).append(r)
    for m, rr in by.items():
        files[bulk.kline_key(market, sym, "1h", m)] = H.kline_zip(rr)


def put_funding(
    files: Dict[str, bytes],
    sym: str,
    times: Sequence[int],
    rates: Sequence[float],
    intervals: Optional[Sequence[int]] = None,
):
    by: Dict[str, List] = {}
    for i, (t, r) in enumerate(zip(times, rates)):
        by.setdefault(month_of(t), []).append((t, 8 if intervals is None else intervals[i], r))
    for m, rr in by.items():
        files[bulk.funding_key(sym, m)] = H.funding_zip(rr)


def make_world(
    symbols: Sequence[str] = ("AAAUSDT", "BBBUSDT"),
    *,
    start=(2024, 1, 1),
    days: int = 160,
    seed: int = 7,
    spot: Sequence[str] = ("AAAUSDT",),
    extreme_every: int = 40,
    qv: float = 1e6,
):
    """Returns (files, info). Funding 8 h: base +1e-4 with noise; every `extreme_every` settlements a -3e-3 (a LOW extreme)."""
    t0 = H.ms(*start)
    n = days * 24
    files: Dict[str, bytes] = {}
    info = {"t0": t0, "n_hours": n}
    for k, sym in enumerate(list(symbols) + ["BTCUSDT"]):
        o, h, lw, c = walk(n, seed=seed + 10 * k, drift=0.00001 * (k + 1))
        put_klines(files, "usdm", sym, t0, o, h, lw, c, qv=np.full(n, qv))
        times = [t0 + i * 8 * HOUR for i in range(days * 3)]
        rng = np.random.default_rng(seed + 100 + k)
        rates = list(1e-4 + rng.normal(0, 2e-5, len(times)))
        if sym != "BTCUSDT":
            for j in range(extreme_every + k * 5, len(times), extreme_every):
                rates[j] = -3e-3
        put_funding(files, sym, times, rates)
        if sym in spot:
            so, sh, sl, sc = o * 1.0005, h * 1.0005, lw * 1.0005, c * 1.0005  # spot tracks perp (basis 5 bp)
            put_klines(files, "spot", sym, t0, so, sh, sl, sc, qv=np.full(n, qv))
    return files, info
