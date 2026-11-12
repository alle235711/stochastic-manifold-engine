# flake8: noqa: E501  (long prose lines in docstrings / generated markdown)
"""
crypto/f1/data.py — I/O of F1: bulk archive -> per-symbol grids, survivorship info, the on-disk store of the portfolio stage.

Only ALLOWED (pre-holdout) months are ever requested (`crypto.holdout`, enforced again by the shared bulk loaders).
Cache: the zips already downloaded by `python -m crypto.events funding` (data/crypto/bulk_cache) are reused; only the
SPOT 1 h klines (delta-neutral variant) are new downloads.

Spot of the same asset: `<SYM>` if the spot archive has it, else (for a `1000XUSDT` perp) `XUSDT`. A spot series is used
only if the hourly log returns of perp and spot over their overlap have correlation >= `spot_corr_min` (a rename / a
different asset under the same ticker fails this) — otherwise the symbol is `spot_mismatch`, never silently paired.
"""

from __future__ import annotations

import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .. import holdout
from ..bulk import BulkError, BulkTimestampError, load_funding_month, load_klines_month, months_from_keys
from ..events import _next_month
from .build import HourlyGrid, KlineGridError, build_symbol_events, event_columns, perp_spot_correlation
from .carry import HOUR_MS, FundingSeries
from .portfolio import MarketSeries

SPOT_CORR_MIN = 0.9
SPOT_MIN_OVERLAP = 200
# Spot bars older than the first perp bar (minus this lead, which covers the 24 bars of the spread proxy) are never read
# by F1 (events start >= min_history funding settlements after the perp listing) and are not loaded into the grid. The
# archive has genuine off-grid spot bars there (BTC/ETH/BNB 2018-02: grid shifted by 28 min 15.787 s after a maintenance).
SPOT_LEAD_H = 24

# Data problems of ONE symbol: recorded in its status (and counted in the summary), never stop the other symbols.
# HoldoutViolation (a RuntimeError) is deliberately not here: it must stop the run.
DATA_ERRORS = (BulkError, KlineGridError, zipfile.BadZipFile, pd.errors.ParserError, pd.errors.EmptyDataError)


def error_code(exc: BaseException) -> str:
    """Short stable reason class of a per-symbol data error (the text of the error goes in `reason`)."""
    if isinstance(exc, BulkTimestampError):
        return "bad_timestamp"
    if isinstance(exc, KlineGridError):
        return "off_hour_bars"
    if isinstance(exc, (zipfile.BadZipFile, pd.errors.ParserError, pd.errors.EmptyDataError)):
        return "malformed_file"
    msg = str(exc)
    if "CHECKSUM" in msg:
        return "checksum_mismatch"
    if "giving up" in msg or "HTTP " in msg:
        return "download_failed"
    return "bulk_error"


def error_result(exc: BaseException, stage: str) -> Dict[str, Any]:
    return {"status": f"error:{error_code(exc)}", "stage": stage, "reason": f"{type(exc).__name__}: {exc}"[:400]}


def allowed_funding_months(client, sym: str, today: Optional[date]) -> List[str]:
    return [
        m
        for m in months_from_keys(client.list_keys(f"data/futures/um/monthly/fundingRate/{sym}/"))
        if holdout.is_allowed_month(m, today)
    ]


def load_perp(
    client, sym: str, *, today: Optional[date], min_history: int
) -> Tuple[str, Optional[pd.DataFrame], Optional[HourlyGrid]]:
    fm = allowed_funding_months(client, sym, today)
    if not fm:
        return "no_allowed_funding_months", None, None
    frs = [f for f in (load_funding_month(client, sym, m, today=today) for m in fm) if f is not None]
    fr = pd.concat(frs, ignore_index=True) if frs else None
    if fr is None or len(fr) < min_history + 10:
        return "too_little_funding_history", None, None
    nxt = _next_month(fm[-1])
    pm = sorted(set(fm) | ({nxt} if holdout.is_allowed_month(nxt, today) else set()))
    kl = [k for k in (load_klines_month(client, "usdm", sym, "1h", m, today=today) for m in pm) if k is not None]
    if not kl:
        return "no_perp_klines", None, None
    return "ok", fr, HourlyGrid.from_klines(pd.concat(kl, ignore_index=True))


def spot_candidates(sym: str) -> List[str]:
    out = [sym]
    if sym.startswith("1000") and len(sym) > 4:
        out.append(sym[4:])
    return out


def load_spot(
    client, sym: str, perp: HourlyGrid, *, today: Optional[date], corr_min: float = SPOT_CORR_MIN
) -> Tuple[Optional[HourlyGrid], Dict[str, Any]]:
    info: Dict[str, Any] = {"spot_state": "no_spot", "spot_symbol": None, "spot_corr": None, "spot_overlap": None}
    for cand in spot_candidates(sym):
        months = [
            m
            for m in months_from_keys(client.list_keys(f"data/spot/monthly/klines/{cand}/1h/"))
            if holdout.is_allowed_month(m, today)
        ]
        if not months:
            continue
        kl = [
            k for k in (load_klines_month(client, "spot", cand, "1h", m, today=today) for m in months) if k is not None
        ]
        if not kl:
            continue
        spot_k = pd.concat(kl, ignore_index=True)
        spot_k = spot_k[spot_k["open_time"] >= perp.t0 - SPOT_LEAD_H * HOUR_MS]
        grid = HourlyGrid.from_klines(spot_k)
        if grid is None:  # the spot history ends before the perp starts: nothing to pair
            continue
        c = perp_spot_correlation(perp, grid)
        info.update(spot_symbol=cand, spot_corr=c["corr"], spot_overlap=c["n"])
        if c["n"] >= SPOT_MIN_OVERLAP and np.isfinite(c["corr"]) and c["corr"] >= corr_min:
            info["spot_state"] = "ok"
            return grid, info
        info["spot_state"] = "spot_mismatch"
    return None, info


def build_all(
    client,
    symbols: Sequence[str],
    *,
    today: Optional[date],
    pcts: Sequence[float],
    min_history: int,
    mode: str,
    entry_delay_bars: int,
    with_spot: bool = True,
    workers: int = 4,
    spot_corr_min: float = SPOT_CORR_MIN,
    progress=lambda m: None,
) -> Dict[str, Any]:
    """Events + per-symbol store + survivorship table for `symbols` (BTCUSDT is always loaded as the regime/benchmark)."""
    ho_ms = holdout.holdout_start_ms(today)
    syms = sorted(set(symbols) | {"BTCUSDT"})
    try:
        btc_status, btc_fr, btc_grid = load_perp(client, "BTCUSDT", today=today, min_history=min_history)
    except DATA_ERRORS as exc:
        raise RuntimeError(f"BTCUSDT is required (market regime and benchmark) but could not be loaded: {exc}") from exc
    if btc_grid is None:
        raise RuntimeError(f"BTCUSDT is required (market regime and benchmark) but could not be loaded: {btc_status}")

    def one(sym: str):
        stage = "perp"
        try:
            st, fr, grid = (
                (btc_status, btc_fr, btc_grid)
                if sym == "BTCUSDT"
                else load_perp(client, sym, today=today, min_history=min_history)
            )
            if st != "ok" or grid is None:
                return sym, {"status": st}
            spot, sinfo = (None, {"spot_state": "not_requested"})
            if with_spot:
                stage = "spot"
                try:
                    spot, sinfo = load_spot(client, sym, grid, today=today, corr_min=spot_corr_min)
                except DATA_ERRORS as exc:  # a broken spot file costs the spot leg of this symbol, not the symbol
                    spot, sinfo = None, {
                        "spot_state": f"error:{error_code(exc)}",
                        "spot_error": f"{type(exc).__name__}: {exc}"[:400],
                    }
            stage = "events"
            ev = build_symbol_events(
                sym,
                fr,
                grid,
                spot=spot,
                btc=btc_grid,
                pcts=pcts,
                min_history=min_history,
                mode=mode,
                entry_delay_bars=entry_delay_bars,
                holdout_start_ms=ho_ms,
            )
            fs = FundingSeries.build(fr["calc_time"], fr["rate"], fr["interval_h"] if "interval_h" in fr else None)
            return sym, {
                "status": "ok",
                "events": ev,
                # slim copies (Open + last Close only): the high/low/close/volume arrays are not needed after the events
                "perp": MarketSeries(grid.t0, grid.open, grid.last_close),
                "spot": None if spot is None else MarketSeries(spot.t0, spot.open, spot.last_close),
                "funding": fs,
                "info": {
                    **sinfo,
                    "first_funding_ms": int(fs.st[0]) if len(fs) else None,
                    "last_funding_ms": int(fs.st[-1]) if len(fs) else None,
                    "last_kline_ms": grid.data_end_ms,
                    "n_settlements": len(fs),
                    "intervals_seen": sorted({float(x) for x in fs.interval_h[np.isfinite(fs.interval_h)]}),
                    "n_events": int(len(ev)),
                },
            }
        except DATA_ERRORS as exc:
            return sym, error_result(exc, stage)

    results: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for n, (sym, r) in enumerate(ex.map(one, syms), 1):
            results[sym] = r
            if n % 20 == 0:
                progress(f"f1 build: {n}/{len(syms)}")
    frames = [
        r["events"] for s, r in results.items() if r.get("status") == "ok" and s in set(symbols) and len(r["events"])
    ]
    ev = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=event_columns())
    return {"events": ev, "results": results, "holdout_start_ms": ho_ms}


def error_summary(results: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    """Counts BY REASON of the per-symbol data errors (symbol lost: `status error:<code>`; spot leg lost: `spot_state
    error:<code>`), with the symbols of each reason, so that nothing that went wrong is only visible in a log line."""
    lost: Dict[str, List[str]] = {}
    spot: Dict[str, List[str]] = {}
    for sym, r in sorted(results.items()):
        st = str(r.get("status") or "")
        if st.startswith("error:"):
            lost.setdefault(st[len("error:") :], []).append(sym)
        ss = str((r.get("info") or {}).get("spot_state") or "")
        if ss.startswith("error:"):
            spot.setdefault(ss[len("error:") :], []).append(sym)
    return {
        "symbol_error_counts": {k: len(v) for k, v in sorted(lost.items())},
        "spot_error_counts": {k: len(v) for k, v in sorted(spot.items())},
        "symbol_error_symbols": {k: v[:20] for k, v in sorted(lost.items())},
        "spot_error_symbols": {k: v[:20] for k, v in sorted(spot.items())},
    }


def survivorship(results: Mapping[str, Mapping[str, Any]], holdout_start_ms: int) -> Dict[str, Any]:
    """Which symbols are in the sample, how many END before the development window does (delisted or otherwise), per-year counts."""
    rows = []
    for sym, r in sorted(results.items()):
        row: Dict[str, Any] = {"symbol": sym, "status": r.get("status")}
        if r.get("reason"):  # a symbol that failed on a data problem: where and why (also in f1_symbols.csv)
            row.update(error_stage=r.get("stage"), error_reason=r.get("reason"))
        row.update(r.get("info") or {})
        rows.append(row)
    df = pd.DataFrame(rows)
    ok = df[df["status"] == "ok"].copy()
    out: Dict[str, Any] = {"n_symbols": int(len(df)), "n_ok": int(len(ok)), **error_summary(results)}
    if ok.empty:
        return {**out, "table": df}
    ended = ok["last_kline_ms"] < holdout_start_ms - HOUR_MS
    out["n_ended_before_window_end"] = int(ended.sum())
    out["n_active_to_window_end"] = int((~ended).sum())
    out["ended_symbols_sample"] = ok.loc[ended, "symbol"].head(15).tolist()
    yrs: Dict[str, int] = {}
    for y in range(2019, pd.Timestamp(holdout_start_ms, unit="ms", tz="UTC").year + 1):
        a = int(pd.Timestamp(f"{y}-01-01", tz="UTC").timestamp() * 1000)
        b = int(pd.Timestamp(f"{y + 1}-01-01", tz="UTC").timestamp() * 1000)
        yrs[str(y)] = int(((ok["first_funding_ms"] < b) & (ok["last_kline_ms"] >= a)).sum())
    out["symbols_with_data_by_year"] = yrs
    ivs = [list(x) for x in ok["intervals_seen"]] if "intervals_seen" in ok else []
    out["n_symbols_mixed_intervals"] = int(
        sum(len(x) > 1 for x in ivs)
    )  # the funding interval changed during the history
    counts: Dict[str, int] = {}
    for x in ivs:
        for v in x:
            counts[f"{v:g}h"] = counts.get(f"{v:g}h", 0) + 1
    out["symbols_by_interval_ever_seen"] = dict(sorted(counts.items()))
    out["spot_state_counts"] = (
        {str(k): int(v) for k, v in ok["spot_state"].value_counts().items()} if "spot_state" in ok else {}
    )
    out["table"] = df
    return out


# ── store (stage 1 -> stage 3) ────────────────────────────────────────────────────────────────────
def save_store(path: Path, results: Mapping[str, Mapping[str, Any]]) -> None:
    arrays: Dict[str, np.ndarray] = {}
    meta: Dict[str, Any] = {}
    for sym, r in results.items():
        if r.get("status") != "ok":
            continue
        g: MarketSeries = r["perp"]
        fs: FundingSeries = r["funding"]
        arrays[f"p_open::{sym}"] = g.open
        arrays[f"f_st::{sym}"] = fs.st
        arrays[f"f_rate::{sym}"] = fs.rate
        arrays[f"f_iv::{sym}"] = fs.interval_h
        m = {"p_t0": g.t0, "p_last_close": g.last_close, "spot": False}
        if r.get("spot") is not None:
            s: MarketSeries = r["spot"]
            arrays[f"s_open::{sym}"] = s.open
            m.update(spot=True, s_t0=s.t0, s_last_close=s.last_close)
        meta[sym] = m
    np.savez_compressed(path, **arrays, __meta__=np.array(json.dumps(meta)))


def load_store(path: Path) -> Dict[str, Any]:
    z = np.load(path, allow_pickle=False)
    meta = json.loads(str(z["__meta__"]))
    perp: Dict[str, MarketSeries] = {}
    spot: Dict[str, MarketSeries] = {}
    funding: Dict[str, FundingSeries] = {}
    for sym, m in meta.items():
        perp[sym] = MarketSeries(int(m["p_t0"]), z[f"p_open::{sym}"], float(m["p_last_close"]))
        funding[sym] = FundingSeries.build(z[f"f_st::{sym}"], z[f"f_rate::{sym}"], z[f"f_iv::{sym}"])
        if m.get("spot"):
            spot[sym] = MarketSeries(int(m["s_t0"]), z[f"s_open::{sym}"], float(m["s_last_close"]))
    return {"perp": perp, "spot": spot, "funding": funding}
