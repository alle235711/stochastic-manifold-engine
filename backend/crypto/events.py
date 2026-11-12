"""
crypto/events.py — Path D historical event study on Binance public bulk history (EXPLORATORY).

    python -m crypto.events probe
    python -m crypto.events listings [--quote USDT --listings-from 2018-01-01 --workers 4 --no-benchmark --symbols A B]
    python -m crypto.events funding  [--quote USDT --pcts 1 5 --min-history 270 --threshold expanding|full
                                      --entry-delay-bars 1 --symbols A B]

Studies
  listings : first trading minute of each spot symbol = first available 1m kline. Entry = Open of the first FULL
             minute after it (t0 + 1 min: the first print is intra-minute, you could not have bought it). Returns
             to +1h / +24h / +7d (exit = close of the last kline inside the window), max run-up / max drawdown
             measured as EXCURSIONS FROM THE ENTRY PRICE (max High / entry - 1, min Low / entry - 1), and the
             return in excess of BTCUSDT over the same window.
  funding  : perpetual funding rate beyond the top/bottom p % of its OWN history (default p = 1 and 5).
             Default threshold is EXPANDING (only past observations: tradable, no look-ahead); `full` uses the
             whole sample and is look-ahead — label it so. Strict inequality (rate > q99 / < q01) so the
             constant baseline rate (ties) is not mistaken for an extreme. Entry = Open of the 1h bar that
             starts `entry-delay-bars` bars after the settlement (default 1: the rate is only final at the
             settlement). Forward returns to +8h / +24h of the perp (long), funding carry paid by a LONG over the
             window, baseline = the symbol's unconditional mean over all settlements, declustering (events within
             24 h of a kept one on the same symbol/tail are dropped).

Inference: means/medians with a CLUSTER bootstrap (clusters = UTC date of the event, B = 2000, fixed seed):
events on one day are not independent. Costs are shown SEPARATELY: round-trip taker = 2 x taker fee from
crypto/fees.json (null -> "unknown", no net figure). Liquidations: no bulk history is assumed (see crypto.bulk).

HOLDOUT: months inside the last 3 calendar months (crypto.holdout) are never requested; windows that would
need them are reported as incomplete (NaN), not filled. Every run appends to the trial registry.
"""

from __future__ import annotations

import argparse
import bisect
import json
import sys
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from research import registry

from . import holdout, paths
from .bulk import BulkClient, BulkError, load_funding_month, load_klines_month, months_from_keys, probe
from .f1.carry import normalize_settlement_ms
from .fees import FeeBook
from .stats import cluster_bootstrap_ci

MIN_MS = 60_000
HOUR_MS = 3_600_000
LISTING_HORIZONS_MIN = {"1h": 60, "24h": 1440, "7d": 10080}
FUNDING_HORIZONS_H = {"8h": 8, "24h": 24}
STUDY_LISTINGS = "crypto.events.listings"
STUDY_FUNDING = "crypto.events.funding_extremes"


def _month_end_ms(month: str) -> int:
    y, m = int(month[:4]), int(month[5:7])
    y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp() * 1000)


def _next_month(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return f"{y:04d}-{m:02d}"


def _utc_day(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


# ══ listings ═══════════════════════════════════════════════════════════════════════════════
def window_stats(k: pd.DataFrame, t_entry: int, minutes: int, data_end_ms: int) -> Optional[Dict[str, float]]:
    """Path statistics of [t_entry, t_entry + minutes) or None if the loaded data do not cover it."""
    end = t_entry + minutes * MIN_MS
    if end > data_end_ms:
        return None
    w = k[(k["open_time"] >= t_entry) & (k["open_time"] < end)]
    if w.empty:
        return None
    entry = float(w["open"].iloc[0]) if int(w["open_time"].iloc[0]) == t_entry else None
    return {
        "entry": entry,
        "exit": float(w["close"].iloc[-1]),
        "stale_min": (end - int(w["open_time"].iloc[-1]) - MIN_MS) / MIN_MS,
        "high": float(w["high"].max()),
        "low": float(w["low"].min()),
        "quote_volume": float(w["quote_volume"].sum()),
        "n_klines": float(len(w)),
    }


def listing_path_metrics(
    k: pd.DataFrame, data_end_ms: int, horizons_min: Mapping[str, int] = LISTING_HORIZONS_MIN
) -> Optional[Dict[str, Any]]:
    """k: ascending 1m klines starting at (or before) the first print. Returns None if there is no full minute."""
    if k.empty:
        return None
    t0 = int(k["open_time"].iloc[0])
    after = k[k["open_time"] >= t0 + MIN_MS]
    if after.empty:
        return None
    t_e = int(after["open_time"].iloc[0])
    entry = float(after["open"].iloc[0])
    out: Dict[str, Any] = {
        "t0_ms": t0,
        "entry_ms": t_e,
        "entry_px": entry,
        "entry_delay_min": (t_e - t0) / MIN_MS,
        "first_minute_quote_volume": float(k["quote_volume"].iloc[0]),
    }
    for name, mins in horizons_min.items():
        w = window_stats(k, t_e, mins, data_end_ms)
        if w is None or w["entry"] is None:
            out[name] = None
            continue
        out[name] = {
            "ret": w["exit"] / entry - 1.0,
            "max_runup": w["high"] / entry - 1.0,
            "max_drawdown": w["low"] / entry - 1.0,
            "quote_volume": w["quote_volume"],
            "exit_ms": t_e + mins * MIN_MS,
            "exit_stale_min": w["stale_min"],
            "start_ms": t_e,
        }
    return out


class _Lru(OrderedDict):
    def __init__(self, cap: int):
        super().__init__()
        self.cap = cap

    def store(self, key, value):
        self[key] = value
        self.move_to_end(key)
        while len(self) > self.cap:
            self.popitem(last=False)


def load_symbol_first_months(
    client, symbol: str, *, today: Optional[date] = None, months_needed: int = 2
) -> Tuple[Optional[pd.DataFrame], Optional[int], str]:
    """(klines of the first month(s) allowed, data_end_ms, status). Never touches a holdout month."""
    months = months_from_keys(client.list_keys(f"data/spot/monthly/klines/{symbol}/1m/"))
    if not months:
        return None, None, "no_monthly_files"
    first = months[0]
    if not holdout.is_allowed_month(first, today):
        return None, None, "listing_in_holdout"
    frames, data_end = [], None
    m = first
    for _ in range(months_needed):
        if m not in months or not holdout.is_allowed_month(m, today):
            break
        df = load_klines_month(client, "spot", symbol, "1m", m, today=today)
        if df is None:
            break
        frames.append(df)
        data_end = _month_end_ms(m)
        m = _next_month(m)
    if not frames:
        return None, None, "download_missing"
    return pd.concat(frames, ignore_index=True), data_end, "ok"


def run_listings_symbol(client, symbol: str, *, today: Optional[date], listings_from_ms: int) -> Dict[str, Any]:
    k, data_end, status = load_symbol_first_months(client, symbol, today=today)
    if status != "ok" or k is None:
        return {"symbol": symbol, "status": status}
    t0 = int(k["open_time"].iloc[0])
    if t0 < listings_from_ms:
        return {"symbol": symbol, "status": "before_listings_from", "t0_ms": t0}
    m = listing_path_metrics(k, int(data_end))
    if m is None:
        return {"symbol": symbol, "status": "no_full_minute", "t0_ms": t0}
    return {"symbol": symbol, "status": "ok", **m}


def attach_benchmark(rows: List[Dict[str, Any]], client, *, bench_symbol: str, today: Optional[date]) -> None:
    """Adds `<h>_bench_ret` (BTCUSDT over the same window, same entry/exit convention)."""
    cache = _Lru(4)

    def month_df(month: str) -> Optional[pd.DataFrame]:
        if month in cache:
            return cache[month]
        df = (
            load_klines_month(client, "spot", bench_symbol, "1m", month, today=today)
            if holdout.is_allowed_month(month, today)
            else None
        )
        cache.store(month, None if df is None else df[["open_time", "open", "high", "low", "close", "quote_volume"]])
        return cache[month]

    for r in sorted((x for x in rows if x.get("status") == "ok"), key=lambda x: x["entry_ms"]):
        for h, mins in LISTING_HORIZONS_MIN.items():
            cell = r.get(h)
            if not cell:
                continue
            start, end = cell["start_ms"], cell["exit_ms"]
            ms = sorted({_utc_month(start), _utc_month(end - MIN_MS)})
            dfs = [month_df(m) for m in ms]
            if any(d is None for d in dfs):
                cell["bench_ret"] = None
                continue
            b = pd.concat(dfs, ignore_index=True)
            w = b[(b["open_time"] >= start) & (b["open_time"] < end)]
            if w.empty or int(w["open_time"].iloc[0]) != start:
                cell["bench_ret"] = None
                continue
            cell["bench_ret"] = float(w["close"].iloc[-1] / w["open"].iloc[0] - 1.0)


def _utc_month(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m")


def summarize_listings(rows: Sequence[Dict[str, Any]], taker_fee: Optional[float], *, B: int = 2000) -> Dict[str, Any]:
    ok = [r for r in rows if r.get("status") == "ok"]
    out: Dict[str, Any] = {
        "n_symbols_ok": len(ok),
        "status_counts": _counts(r.get("status") for r in rows),
        "round_trip_taker_cost": None if taker_fee is None else 2 * taker_fee,
        "horizons": {},
    }
    for h in LISTING_HORIZONS_MIN:
        cells = [(r, r[h]) for r in ok if r.get(h)]
        clusters = [_utc_day(r["entry_ms"]) for r, _ in cells]
        ret = [c["ret"] for _, c in cells]
        exc = [c["ret"] - c["bench_ret"] if c.get("bench_ret") is not None else np.nan for _, c in cells]
        out["horizons"][h] = {
            "n_complete": len(cells),
            "n_incomplete": len(ok) - len(cells),
            "ret": cluster_bootstrap_ci(ret, clusters, B=B),
            "ret_excess_vs_btc": cluster_bootstrap_ci(exc, clusters, B=B),
            "mean_max_runup": _nm([c["max_runup"] for _, c in cells]),
            "mean_max_drawdown": _nm([c["max_drawdown"] for _, c in cells]),
            "median_quote_volume_in_window": _nmed([c["quote_volume"] for _, c in cells]),
            "n_stale_exit_gt_60min": sum(1 for _, c in cells if c.get("exit_stale_min", 0) > 60),
        }
        rt = out["round_trip_taker_cost"]
        out["horizons"][h]["net_mean_after_taker_rt"] = None if rt is None or not cells else float(np.mean(ret) - rt)
    return out


def _counts(it: Iterable[Any]) -> Dict[str, int]:
    d: Dict[str, int] = {}
    for x in it:
        d[str(x)] = d.get(str(x), 0) + 1
    return d


def _nm(x: Sequence[float]) -> Optional[float]:
    a = np.asarray(x, float)
    a = a[np.isfinite(a)]
    return float(a.mean()) if a.size else None


def _nmed(x: Sequence[float]) -> Optional[float]:
    a = np.asarray(x, float)
    a = a[np.isfinite(a)]
    return float(np.median(a)) if a.size else None


# ══ funding extremes ════════════════════════════════════════════════════════════════════════
def _sorted_quantile(sorted_vals: List[float], q: float) -> float:
    n = len(sorted_vals)
    pos = q * (n - 1)
    lo = int(np.floor(pos))
    hi = min(lo + 1, n - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def extreme_flags(
    rates: Sequence[float], p: float, *, min_history: int = 270, mode: str = "expanding"
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Boolean (hi, lo) per observation: rate strictly above the (1-p) / strictly below the p quantile of the
    symbol's own history. `expanding` uses observations BEFORE k only (and needs >= min_history of them);
    `full` uses the whole sample (look-ahead — descriptive only).
    """
    r = np.asarray(rates, float)
    n = r.size
    hi = np.zeros(n, bool)
    lo = np.zeros(n, bool)
    if mode == "full":
        if n >= min_history:
            hi = r > np.quantile(r, 1 - p)
            lo = r < np.quantile(r, p)
        return hi, lo
    if mode != "expanding":
        raise ValueError("mode must be 'expanding' or 'full'")
    hist: List[float] = []
    for i, x in enumerate(r):
        if len(hist) >= min_history:
            hi[i] = x > _sorted_quantile(hist, 1 - p)
            lo[i] = x < _sorted_quantile(hist, p)
        bisect.insort(hist, float(x))
    return hi, lo


def decluster(times_ms: Sequence[int], window_ms: int) -> List[int]:
    """Indices kept: greedy, an event within `window_ms` after the last kept one is dropped."""
    keep, last = [], None
    for i, t in enumerate(times_ms):
        if last is None or t - last >= window_ms:
            keep.append(i)
            last = t
    return keep


# Why a forward return can be missing (never filled): one label per (event, horizon).
STATUS_COMPLETE = "complete"
STATUS_NO_ENTRY = "no_entry_bar"  # entry bar absent although the price series covers that time
STATUS_GAP = "gap_in_prices"  # exit bar absent inside the covered price range
STATUS_SERIES_END = "series_end"  # window runs past the last price bar (delisting / end of the archive)
STATUS_HOLDOUT = "holdout_cut"  # window runs past the last price bar because the loaded data stop at the holdout
STATUS_UNCLASSIFIED = "unclassified_nan"  # NaN return with no recorded reason (e.g. a CSV from an older version)


def forward_returns_with_reason(
    px_open: Mapping[int, float],
    entry_ms: Sequence[int],
    horizon_h: int,
    *,
    data_end_ms: Optional[int] = None,
    holdout_start_ms: Optional[int] = None,
) -> Tuple[np.ndarray, List[str]]:
    """
    Open(entry + h) / Open(entry) - 1 on exact hourly bars, plus a reason per entry. NaN (never a filled value)
    when either bar is missing; the reason says whether the window runs past the end of the loaded prices
    (`holdout_cut` if those prices stop at the holdout boundary, else `series_end`) or the bar is missing inside it.
    `data_end_ms` = open time of the last loaded bar (default: the max key of `px_open`).
    """
    if data_end_ms is None:
        data_end_ms = max(px_open) if px_open else None
    cut = (
        STATUS_HOLDOUT
        if (data_end_ms is not None and holdout_start_ms is not None and data_end_ms + HOUR_MS >= holdout_start_ms)
        else STATUS_SERIES_END
    )
    out = np.full(len(entry_ms), np.nan)
    why: List[str] = []
    for i, t in enumerate(entry_ms):
        t_exit = t + horizon_h * HOUR_MS
        a, b = px_open.get(t), px_open.get(t_exit)
        if a and b:
            out[i] = b / a - 1.0
            why.append(STATUS_COMPLETE)
        elif data_end_ms is None or t > data_end_ms:
            why.append(cut)
        elif not a:
            why.append(STATUS_NO_ENTRY)
        elif t_exit > data_end_ms:
            why.append(cut)
        else:
            why.append(STATUS_GAP)
    return out, why


def forward_returns(px_open: Mapping[int, float], entry_ms: Sequence[int], horizon_h: int) -> np.ndarray:
    """Open(entry + h) / Open(entry) - 1 on exact hourly bars; NaN when either bar is missing."""
    return forward_returns_with_reason(px_open, entry_ms, horizon_h)[0]


def carry_long(calc_times: np.ndarray, rates: np.ndarray, entry_ms: Sequence[int], horizon_h: int) -> np.ndarray:
    """
    Funding PAID by a long (= sum of rates) at the REAL settlements in (entry, entry + h]: an order sent at T acts after
    the snapshot at T, so the settlement at the entry instant is excluded and the one at the exit instant included.
    Settlement times are normalised to the nearest second first (the archive has a few ms of jitter, which would
    otherwise move the boundary settlement in or out depending on its sign). Mixed funding intervals need nothing
    more: every row is one settlement. Holes in the series are detected by crypto.f1.carry.FundingSeries.has_gap.
    """
    ct = normalize_settlement_ms(calc_times)
    cs = np.concatenate([[0.0], np.cumsum(rates)])
    lo = np.searchsorted(ct, np.asarray(entry_ms), side="right")
    hi = np.searchsorted(ct, np.asarray(entry_ms) + horizon_h * HOUR_MS, side="right")
    return cs[hi] - cs[lo]


FUNDING_EVENT_COLUMNS = ["pct", "tail", "calc_time", "rate", "entry_ms", "day"] + [
    f"{a}_{n}" for n in FUNDING_HORIZONS_H for a in ("ret", "excess", "carry_long", "status")
]
_INT_COLS = ("calc_time", "entry_ms")
_STR_COLS = ("tail", "day") + tuple(f"status_{n}" for n in FUNDING_HORIZONS_H)


def normalize_funding_events(ev: pd.DataFrame) -> pd.DataFrame:
    """
    The ONE place where the event frame gets its dtypes: numeric columns -> float64 (a missing value is NaN,
    never None/object), calc_time/entry_ms -> int64, tail/day/status -> str. Needed because a frame with no rows
    (a symbol without extremes) has object columns and pandas turns a concat with it into object columns, on which
    np.isfinite raises. Non-numeric garbage raises (ValueError) instead of becoming a silent NaN. A frame without
    status columns (older CSV) gets the label `unclassified_nan` on its NaN returns.
    """
    ev = ev.copy()
    for c in FUNDING_EVENT_COLUMNS:
        if c not in ev.columns:
            if not c.startswith("status_"):
                raise KeyError(f"funding events: missing column {c!r}")
            name = c[len("status_") :]
            ev[c] = np.where(pd.to_numeric(ev[f"ret_{name}"]).notna(), STATUS_COMPLETE, STATUS_UNCLASSIFIED)
    for c in FUNDING_EVENT_COLUMNS:
        if c in _INT_COLS:
            ev[c] = ev[c].astype("int64")
        elif c in _STR_COLS:
            ev[c] = ev[c].astype(str)
        else:
            ev[c] = ev[c].astype(float)
    return ev


def empty_funding_events() -> pd.DataFrame:
    ev = normalize_funding_events(pd.DataFrame({c: [] for c in FUNDING_EVENT_COLUMNS}))
    ev.insert(0, "symbol", pd.Series([], dtype=str))
    return ev


def funding_symbol_events(
    rates_df: pd.DataFrame,
    px_open: Mapping[int, float],
    *,
    pcts: Sequence[float],
    min_history: int,
    mode: str,
    entry_delay_bars: int,
    holdout_start_ms: Optional[int] = None,
) -> pd.DataFrame:
    """
    One row per (event, tail, p) with forward returns / carry per horizon, the symbol baseline and, per horizon, a
    `status_<h>` label (`complete` or why the return is NaN). Always typed (see normalize_funding_events), also
    with zero rows.
    """
    ct = normalize_settlement_ms(rates_df["calc_time"].to_numpy(np.int64))  # sub-second jitter removed
    rt = rates_df["rate"].to_numpy(float)
    entry = (ct // HOUR_MS) * HOUR_MS + entry_delay_bars * HOUR_MS
    data_end = max(px_open) if px_open else None
    fwd = {
        h: forward_returns_with_reason(px_open, entry, h, data_end_ms=data_end, holdout_start_ms=holdout_start_ms)
        for h in FUNDING_HORIZONS_H.values()
    }
    base = {h: v[0] for h, v in fwd.items()}
    car = {h: carry_long(ct, rt, entry, h) for h in FUNDING_HORIZONS_H.values()}
    seen = np.arange(len(rt)) >= min_history if mode == "expanding" else np.ones(len(rt), bool)
    base_mean = {h: (float(np.nanmean(v[seen])) if np.isfinite(v[seen]).any() else np.nan) for h, v in base.items()}
    rows: List[Dict[str, Any]] = []
    for p in pcts:
        hi, lo = extreme_flags(rt, p / 100.0, min_history=min_history, mode=mode)
        for tail, flag in (("hi", hi), ("lo", lo)):
            idx = np.flatnonzero(flag)
            keep = [idx[j] for j in decluster(ct[idx].tolist(), 24 * HOUR_MS)]
            for i in keep:
                row: Dict[str, Any] = {
                    "pct": p,
                    "tail": tail,
                    "calc_time": int(ct[i]),
                    "rate": float(rt[i]),
                    "entry_ms": int(entry[i]),
                    "day": _utc_day(int(ct[i])),
                }
                for name, h in FUNDING_HORIZONS_H.items():
                    row[f"ret_{name}"] = float(base[h][i])
                    row[f"excess_{name}"] = float(base[h][i] - base_mean[h]) if np.isfinite(base_mean[h]) else np.nan
                    row[f"carry_long_{name}"] = float(car[h][i])
                    row[f"status_{name}"] = fwd[h][1][i]
                rows.append(row)
    return normalize_funding_events(pd.DataFrame(rows, columns=FUNDING_EVENT_COLUMNS))


def _reason_counts(status: np.ndarray, complete: np.ndarray) -> Dict[str, int]:
    """Counts of the labels of the INCOMPLETE entries; a `complete` label on a NaN return is a mismatch."""
    why = np.where(status[~complete] == STATUS_COMPLETE, STATUS_UNCLASSIFIED, status[~complete])
    return dict(sorted(_counts(why.tolist()).items()))


def summarize_funding(ev: pd.DataFrame, taker_fee: Optional[float], *, B: int = 2000) -> Dict[str, Any]:
    """
    Per (p, tail, horizon). The FADE trade is short after a high-funding extreme and long after a low one
    (position sign: hi -> -1, lo -> +1). Its legs, kept separate:
      price leg      = sign * (perp return)            (raw, and in excess of the symbol's unconditional mean)
      carry received = -sign * (funding paid by a long) (short receives what a long pays)
    Net = price + carry - 2 x taker fee (None if the fee is unknown). Slippage/spread are NOT included.
    Every mean / bootstrap uses ONLY events with a complete forward return; incomplete ones are counted per
    reason (`incomplete_reasons`, and in total in `incomplete_by_reason`), never filled.
    """
    ev = normalize_funding_events(ev)
    rt_cost = None if taker_fee is None else 2 * taker_fee
    out: Dict[str, Any] = {"round_trip_taker_cost": rt_cost, "cells": {}, "incomplete_by_reason": {}}
    total_reasons: Dict[str, int] = {}
    for (pct, tail), g in ev.groupby(["pct", "tail"]):
        sign = 1.0 if tail == "lo" else -1.0
        for name in FUNDING_HORIZONS_H:
            ret = g[f"ret_{name}"].to_numpy(float)
            exc = g[f"excess_{name}"].to_numpy(float)
            carry_recv = -sign * g[f"carry_long_{name}"].to_numpy(float)
            total = sign * ret + carry_recv
            ok = np.isfinite(ret)
            reasons = _reason_counts(g[f"status_{name}"].to_numpy(str), ok)
            for k, v in reasons.items():
                total_reasons[k] = total_reasons.get(k, 0) + v
            out["cells"][f"p{pct:g}_{tail}_{name}"] = {
                "n_events": int(len(g)),
                "n_complete": int(ok.sum()),
                "n_incomplete": int((~ok).sum()),
                "incomplete_reasons": reasons,
                "ret_long": cluster_bootstrap_ci(ret, g["day"], B=B),
                "fade_price_raw": cluster_bootstrap_ci(sign * ret, g["day"], B=B),
                "fade_price_excess_vs_baseline": cluster_bootstrap_ci(sign * exc, g["day"], B=B),
                "fade_carry_received_mean": _nm(carry_recv[ok]),
                "fade_total_gross_mean": _nm(total),
                "fade_total_net_mean": None if rt_cost is None or _nm(total) is None else float(_nm(total) - rt_cost),
            }
    out["incomplete_by_reason"] = dict(sorted(total_reasons.items()))
    return out


# ══ orchestration / CLI ═══════════════════════════════════════════════════════════════════
def list_symbols(client, prefix: str, quote: str) -> List[str]:
    syms = [p[len(prefix) :].strip("/") for p in client.list_prefixes(prefix)]
    return sorted(s for s in syms if s.endswith(quote) and "_" not in s)


def run_listings(
    client,
    symbols: Sequence[str],
    *,
    today: Optional[date],
    listings_from: date,
    workers: int,
    benchmark: Optional[str],
    progress=lambda m: None,
) -> List[Dict[str, Any]]:
    lf = int(
        datetime(listings_from.year, listings_from.month, listings_from.day, tzinfo=timezone.utc).timestamp() * 1000
    )

    def one(sym: str) -> Dict[str, Any]:
        try:
            return run_listings_symbol(client, sym, today=today, listings_from_ms=lf)
        except holdout.HoldoutViolation:
            raise
        except BulkError as exc:
            return {"symbol": sym, "status": f"error:{str(exc)[:80]}"}

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        rows = []
        for n, r in enumerate(ex.map(one, symbols), 1):
            rows.append(r)
            if n % 25 == 0:
                progress(f"listings: {n}/{len(symbols)}")
    if benchmark:
        attach_benchmark(rows, client, bench_symbol=benchmark, today=today)
    return sorted(rows, key=lambda r: r["symbol"])


def funding_one(
    client,
    sym: str,
    *,
    today: Optional[date],
    pcts: Sequence[float],
    min_history: int,
    mode: str,
    entry_delay_bars: int,
) -> Tuple[str, Optional[pd.DataFrame]]:
    """(status, events) for one perp. Only allowed (pre-holdout) months are ever requested."""
    fm = [
        m
        for m in months_from_keys(client.list_keys(f"data/futures/um/monthly/fundingRate/{sym}/"))
        if holdout.is_allowed_month(m, today)
    ]
    if not fm:
        return "no_allowed_funding_months", None
    frs = [f for f in (load_funding_month(client, sym, m, today=today) for m in fm) if f is not None]
    fr = pd.concat(frs, ignore_index=True) if frs else None
    if fr is None or len(fr) < min_history + 10:
        return "too_little_funding_history", None
    nxt = _next_month(fm[-1])
    pm = sorted(set(fm) | ({nxt} if holdout.is_allowed_month(nxt, today) else set()))
    kl = [k for k in (load_klines_month(client, "usdm", sym, "1h", m, today=today) for m in pm) if k is not None]
    if not kl:
        return "no_perp_klines", None
    k = pd.concat(kl, ignore_index=True)
    px = dict(zip(k["open_time"].tolist(), k["open"].tolist()))
    ev = funding_symbol_events(
        fr,
        px,
        pcts=pcts,
        min_history=min_history,
        mode=mode,
        entry_delay_bars=entry_delay_bars,
        holdout_start_ms=holdout.holdout_start_ms(today),
    )
    ev.insert(0, "symbol", sym)
    return "ok", ev


def run_funding(
    client,
    symbols: Sequence[str],
    *,
    today: Optional[date],
    pcts: Sequence[float],
    min_history: int,
    mode: str,
    entry_delay_bars: int,
    workers: int = 1,
    progress=lambda m: None,
) -> Tuple[pd.DataFrame, Dict[str, str]]:
    def one(sym: str) -> Tuple[str, Optional[pd.DataFrame]]:
        try:
            return funding_one(
                client,
                sym,
                today=today,
                pcts=pcts,
                min_history=min_history,
                mode=mode,
                entry_delay_bars=entry_delay_bars,
            )
        except BulkError as exc:
            return f"error:{str(exc)[:80]}", None

    frames, status = [], {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for n, (sym, (st, ev)) in enumerate(zip(symbols, ex.map(one, symbols)), 1):
            status[sym] = st
            if ev is not None and len(ev):
                frames.append(ev)
            if n % 20 == 0:
                progress(f"funding: {n}/{len(symbols)}")
    allev = normalize_funding_events(pd.concat(frames, ignore_index=True)) if frames else empty_funding_events()
    return allev, status


def _pct(x: Optional[float]) -> str:
    return "–" if x is None else f"{100 * x:+.2f}%"


def _ci(c: Mapping[str, Any], key: str = "mean") -> str:
    if c.get(key) is None:
        return "–"
    lo, hi = c.get(f"{key}_lo"), c.get(f"{key}_hi")
    return f"{_pct(c[key])} [{_pct(lo)}, {_pct(hi)}]"


def _fee_line(summary: Mapping[str, Any]) -> str:
    rt = summary["round_trip_taker_cost"]
    return f"{_pct(rt)} per round trip" if rt is not None else "unknown (fees.json empty) — no net figure"


def render_listings_md(summary: Mapping[str, Any], meta: Mapping[str, Any]) -> str:
    L = [
        f"# New-listing event study — Binance spot {meta['quote']}  (EXPLORATORY)\n",
        f"- symbols with a usable listing: **{summary['n_symbols_ok']}**; "
        f"status counts: `{json.dumps(summary['status_counts'])}`",
        f"- holdout: data from {meta['holdout_start']} on is never read; later listings are absent by construction",
        f"- round-trip taker cost (2 x fee): {_fee_line(summary)}",
        "- entry = Open of the first full minute after the first print; no spread/slippage; "
        "CIs are cluster bootstraps by listing day.",
        "- caveats: renames/migrations look like listings; survivorship is limited to what the archive keeps.\n",
        "| horizon | n | mean ret [95% CI] | median ret | mean excess vs BTC [95% CI] | "
        "mean max run-up | mean max drawdown | share >0 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for h, c in summary["horizons"].items():
        L.append(
            f"| {h} | {c['n_complete']} (+{c['n_incomplete']} incomplete) | {_ci(c['ret'])} | "
            f"{_pct(c['ret']['median'])} | {_ci(c['ret_excess_vs_btc'])} | {_pct(c['mean_max_runup'])} | "
            f"{_pct(c['mean_max_drawdown'])} | {_pct(c['ret']['share_positive'])} |"
        )
    return "\n".join(L) + "\n"


REASON_TEXT = {
    STATUS_NO_ENTRY: "entry bar missing inside the price series",
    STATUS_GAP: "exit bar missing inside the price series (gap)",
    STATUS_SERIES_END: "window runs past the end of the price series (delisting / archive end)",
    STATUS_HOLDOUT: "window runs into the holdout (those months are never read)",
    STATUS_UNCLASSIFIED: "NaN return without a recorded reason",
}


def _reasons_str(reasons: Mapping[str, int]) -> str:
    return ", ".join(f"{k}: {v}" for k, v in reasons.items()) if reasons else "–"


def render_funding_md(summary: Mapping[str, Any], meta: Mapping[str, Any]) -> str:
    mode_note = "tradable, past data only" if meta["threshold"] == "expanding" else "LOOK-AHEAD: whole-sample quantiles"
    L = [
        f"# Funding-extreme event study — Binance USDⓈ-M perps {meta['quote']}  (EXPLORATORY)\n",
        f"- threshold mode: **{meta['threshold']}** ({mode_note}); min history {meta['min_history']} settlements; "
        f"entry delay {meta['entry_delay_bars']} h bar(s)",
        f"- holdout: data from {meta['holdout_start']} on is never read; "
        f"symbols: {meta['n_symbols_ok']} ok / {meta['n_symbols']} listed",
        f"- round-trip taker cost: {_fee_line(summary)}; slippage and spread NOT included",
        "- fade = short after high funding / long after low funding; legs shown separately; "
        "CIs are cluster bootstraps by UTC day; events declustered (24 h).",
        "- every mean / CI uses ONLY events whose forward return is complete; incomplete events are counted "
        "by reason below and never filled.\n",
    ]
    if meta.get("symbol_status_counts"):
        L.insert(5, f"- symbol status counts: `{json.dumps(meta['symbol_status_counts'])}`")
    L += [
        "| cell | events | complete | incomplete (by reason) | mean perp ret (long) [CI] | "
        "fade price leg, excess vs baseline [CI] | fade carry received | fade gross | fade net |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, c in summary["cells"].items():
        L.append(
            f"| {name} | {c['n_events']} | {c['n_complete']} | "
            f"{c['n_incomplete']} ({_reasons_str(c['incomplete_reasons'])}) | {_ci(c['ret_long'])} | "
            f"{_ci(c['fade_price_excess_vs_baseline'])} | {_pct(c['fade_carry_received_mean'])} | "
            f"{_pct(c['fade_total_gross_mean'])} | {_pct(c['fade_total_net_mean'])} |"
        )
    tot = summary.get("incomplete_by_reason") or {}
    L += ["", "## Incomplete events (event x horizon pairs, all cells)", ""]
    if tot:
        L += [f"- `{k}`: {v} — {REASON_TEXT.get(k, k)}" for k, v in tot.items()]
    else:
        L.append("- none")
    return "\n".join(L) + "\n"


def _make_client(args) -> BulkClient:
    return BulkClient(cache_dir=paths.bulk_cache_dir() if not args.no_cache else None)


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    client=None,
    fees: Optional[FeeBook] = None,
    registry_path: Optional[Path] = None,
    today: Optional[date] = None,
) -> int:
    ap = argparse.ArgumentParser(prog="python -m crypto.events", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe", help="list the datasets the archive really contains (incl. fundingRate / liquidations)")
    for name in ("listings", "funding"):
        p = sub.add_parser(name)
        p.add_argument("--quote", default="USDT")
        p.add_argument("--symbols", nargs="*", default=None)
        p.add_argument("--max-symbols", type=int, default=None)
        p.add_argument("--no-cache", action="store_true", help="do not keep downloaded zips in data/crypto/bulk_cache")
        p.add_argument("--out", type=Path, default=None)
        p.add_argument("--bootstrap", type=int, default=2000)
        if name == "listings":
            p.add_argument("--listings-from", default="2018-01-01")
            p.add_argument("--workers", type=int, default=4)
            p.add_argument("--no-benchmark", action="store_true")
        else:
            p.add_argument("--pcts", type=float, nargs="+", default=[1.0, 5.0])
            p.add_argument("--min-history", type=int, default=270)
            p.add_argument("--threshold", choices=["expanding", "full"], default="expanding")
            p.add_argument("--entry-delay-bars", type=int, default=1)
            p.add_argument("--workers", type=int, default=6)
    args = ap.parse_args(argv)
    client = client or _make_client(args if args.cmd != "probe" else argparse.Namespace(no_cache=True))
    log = lambda m: print(f"[events] {m}", file=sys.stderr)  # noqa: E731
    if args.cmd == "probe":
        print(json.dumps(probe(client), indent=2))
        return 0

    fees = fees or FeeBook.load()
    ho = holdout.describe(today)
    started = datetime.now(timezone.utc)
    out = args.out or (paths.events_dir() / f"{args.cmd}_{started:%Y%m%dT%H%M%SZ}")
    out.mkdir(parents=True, exist_ok=True)
    log(f"holdout: data from {ho['holdout_start']} on is never read")
    if args.cmd == "listings":
        syms = args.symbols or list_symbols(client, "data/spot/monthly/klines/", args.quote)
        syms = syms[: args.max_symbols] if args.max_symbols else syms
        log(f"{len(syms)} spot symbols ending in {args.quote}")
        rows = run_listings(
            client,
            syms,
            today=today,
            listings_from=date.fromisoformat(args.listings_from),
            workers=args.workers,
            benchmark=None if args.no_benchmark else f"BTC{args.quote}",
            progress=log,
        )
        taker = fees.rate("binance", "spot", f"BTC{args.quote}", "taker")
        summary = summarize_listings(rows, taker, B=args.bootstrap)
        meta = {"quote": args.quote, "holdout_start": ho["holdout_start"]}
        pd.DataFrame(
            [
                {k: v for k, v in r.items() if not isinstance(v, dict)}
                | {
                    f"{h}_{kk}": vv
                    for h in LISTING_HORIZONS_MIN
                    if isinstance(r.get(h), dict)
                    for kk, vv in r[h].items()
                }
                for r in rows
            ]
        ).to_csv(out / "listings_events.csv", index=False)
        (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
        (out / "report.md").write_text(render_listings_md(summary, meta), encoding="utf-8")
        study, cfg = STUDY_LISTINGS, {
            "quote": args.quote,
            "listings_from": args.listings_from,
            "benchmark": not args.no_benchmark,
            "bootstrap": args.bootstrap,
            "symbols": args.symbols,
            "max_symbols": args.max_symbols,
        }
        metrics = {
            "n_symbols_ok": summary["n_symbols_ok"],
            **{f"{h}_mean_ret": c["ret"]["mean"] for h, c in summary["horizons"].items()},
            **{f"{h}_n": c["n_complete"] for h, c in summary["horizons"].items()},
        }
        window = {"holdout_start": ho["holdout_start"], "dataset": "binance spot 1m klines (monthly)"}
    else:
        syms = args.symbols or list_symbols(client, "data/futures/um/monthly/fundingRate/", args.quote)
        syms = syms[: args.max_symbols] if args.max_symbols else syms
        log(f"{len(syms)} USDⓈ-M perps ending in {args.quote}")
        ev, status = run_funding(
            client,
            syms,
            today=today,
            pcts=args.pcts,
            min_history=args.min_history,
            mode=args.threshold,
            entry_delay_bars=args.entry_delay_bars,
            workers=args.workers,
            progress=log,
        )
        ev.to_csv(out / "funding_events.csv", index=False)  # before the summary: a later failure keeps the events
        taker = fees.rate("binance", "usdm", f"BTC{args.quote}", "taker")
        summary = summarize_funding(ev, taker, B=args.bootstrap)
        n_ok = sum(1 for v in status.values() if v == "ok")
        meta = {
            "quote": args.quote,
            "holdout_start": ho["holdout_start"],
            "threshold": args.threshold,
            "min_history": args.min_history,
            "entry_delay_bars": args.entry_delay_bars,
            "n_symbols": len(syms),
            "n_symbols_ok": n_ok,
            "symbol_status_counts": dict(sorted(_counts(v.split(":")[0] for v in status.values()).items())),
        }
        (out / "summary.json").write_text(json.dumps({**summary, "symbol_status": status}, indent=2, default=str))
        (out / "report.md").write_text(render_funding_md(summary, meta), encoding="utf-8")
        study, cfg = STUDY_FUNDING, {
            "quote": args.quote,
            "pcts": args.pcts,
            "min_history": args.min_history,
            "threshold": args.threshold,
            "entry_delay_bars": args.entry_delay_bars,
            "bootstrap": args.bootstrap,
            "symbols": args.symbols,
            "max_symbols": args.max_symbols,
        }
        metrics = {
            "n_symbols_ok": n_ok,
            "n_events": int(len(ev)),
            **{f"{k}_mean_ret_long": c["ret_long"]["mean"] for k, c in summary["cells"].items()},
        }
        window = {"holdout_start": ho["holdout_start"], "dataset": "binance usdm fundingRate + 1h klines (monthly)"}
    registry.append_trial(
        study,
        label="exploratory",
        metrics=metrics,
        config=cfg,
        dataset_window=window,
        path=registry_path,
        note="exploratory event study; holdout untouched"
        + ("; LOOK-AHEAD thresholds" if getattr(args, "threshold", "") == "full" else ""),
    )
    log(f"report -> {out / 'report.md'}")
    print(out / "report.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
