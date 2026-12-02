"""
research/datakit/hyperliquid_archive/derive.py — builds outputs A–E, the quality report and the MANIFEST (run from
backend/).

    python -m research.datakit.hyperliquid_archive.derive run   [--set crash|h5-days|all] [--out DIR] [--local-dir DIR]
    python -m research.datakit.hyperliquid_archive.derive check [--out DIR]           # re-verify sha256 of the written
    files

Outputs (Parquet zstd + JSON/CSV; `--out` is the folder published as quantdesk-data/hl_mark_bracket_v1):
    A  grid_1m_crash_2025-10-09_2025-10-13.parquet     synchronous 1-minute grid of the crash window (in the repo);
       grid_1m_h5_days_partNNNN.parquet                the same for the other H5 days (--local-dir only, regenerable)
    B  universe_pit_partNNNN.parquet                   point-in-time universe, real-trade days only
    C  daily_summary.parquet                           per (coin, day) extremes with exact minute, funding sum, premium
    stats
    D  exec_pess_*.parquet                             pessimistic liquidation execution price (bar / synchronous +
    slippage)
    E  mark_bracket_*.parquet                          mark_pess_bar <= mark_pess_sync <= mark_mid <= mark_opt, flags
       premium_hourly_diag.parquet                     hourly integral reading of `premium` against the CEX basis and
       the HL low
       quality_report.md / .json, symbol_map.json, unmapped_hl_native.json, h5_days.csv, MANIFEST.json, MANIFEST.csv,
       README.md

No parquet is read here: B–E come from raw JSON / zip / csv; everything that reads a derived parquet is in
research.datakit.loader.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Union, Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from . import DATASET, SCHEMA, cex, fetch, grid, guard, markmath as mm, symbols, universe
from .io_utils import (
    archive_root,
    read_json_gz,
    sha256_bytes,
    sha256_file,
    write_bytes_atomic,
    write_json_atomic,
)

DAY_MS = 86_400_000
HOUR_MS = 3_600_000
MINUTE_MS = 60_000
PART_ROWS = 400_000
REGEN_CMD = (
    "cd backend && export HL_ARCHIVE_ROOT=$PWD/data/crypto/hyperliquid_archive && "
    # HL: funding (crash), 4h, 1d, funding (h5-days); needs ~70 min of API weight budget
    "python -m research.datakit.hyperliquid_archive.fetch all && "
    "python -m research.datakit.hyperliquid_archive.fetch cex --source binance --set crash && "
    "python -m research.datakit.hyperliquid_archive.fetch cex --source okx --set crash && "
    "python -m research.datakit.hyperliquid_archive.fetch cex --source bybit --set crash && "
    "python -m research.datakit.hyperliquid_archive.fetch cex --source binance --set h5-days && "
    "python -m research.datakit.hyperliquid_archive.fetch map && "
    "python -m research.datakit.hyperliquid_archive.derive run --set all --out ../../quantdesk-data/hl_mark_bracket_v1 "
    "--local-dir data/crypto/hyperliquid_archive/derived_local --trades-dir <quantdesk-data/track_b_hl_01_v1 (branch "
    "research/track-b-hl-01)> ; "
    "h5_days.csv itself: python -m research.datakit.hyperliquid_archive.h5_days --trades-dir <same folder>"
)


# ── raw loading (JSON / zip / csv only) ──────────────────────────────────────────────────────────────────────────
def day_axis(days: Sequence[str]) -> np.ndarray:
    parts = []
    for d in days:
        t0 = fetch.day_to_ms(d)
        parts.append(np.arange(t0, t0 + DAY_MS, MINUTE_MS, dtype=np.int64))
    ts = np.concatenate(parts)
    guard.assert_pre_validation_timestamp(ts, what="minute axis")
    return ts


def align(ts: np.ndarray, open_time: np.ndarray, values: np.ndarray) -> np.ndarray:
    out = np.full(ts.shape, np.nan)
    pos = np.searchsorted(ts, open_time)
    ok = (pos < ts.size) & (ts[np.clip(pos, 0, ts.size - 1)] == open_time)
    out[pos[ok]] = values[ok]
    return out


def binance_arrays(
    root: Path, sym: Union[str, Dict[str, str]], days: Sequence[str], ts: np.ndarray
) -> Optional[Dict[str, np.ndarray]]:
    """index / perp / mark close+low on the minute axis (`sym` = one symbol or one per day: a ticker can change inside a
    run of days); None if the perp files are missing for every day."""
    res = {k: np.full(ts.shape, np.nan) for k in ("index_close", "index_low", "perp_close", "perp_low", "mark_close")}
    found = False
    for d in days:
        for kind, key in (("klines", "perp"), ("indexPriceKlines", "index"), ("markPriceKlines", "mark")):
            sd = sym[d] if isinstance(sym, dict) else sym
            if sd is None:
                continue
            p = cex.binance_zip_path(root, kind, sd, d)
            if not p.exists():
                continue
            df = cex.parse_binance_klines(p.read_bytes(), what=f"{sd} {kind} {d}")
            found = found or key == "perp"
            if key == "perp":
                res["perp_close"] = np.where(
                    np.isfinite(res["perp_close"]),
                    res["perp_close"],
                    align(ts, df["open_time"].to_numpy(), df["close"].to_numpy()),
                )
                res["perp_low"] = np.where(
                    np.isfinite(res["perp_low"]),
                    res["perp_low"],
                    align(ts, df["open_time"].to_numpy(), df["low"].to_numpy()),
                )
            elif key == "index":
                res["index_close"] = np.where(
                    np.isfinite(res["index_close"]),
                    res["index_close"],
                    align(ts, df["open_time"].to_numpy(), df["close"].to_numpy()),
                )
                res["index_low"] = np.where(
                    np.isfinite(res["index_low"]),
                    res["index_low"],
                    align(ts, df["open_time"].to_numpy(), df["low"].to_numpy()),
                )
            else:
                res["mark_close"] = np.where(
                    np.isfinite(res["mark_close"]),
                    res["mark_close"],
                    align(ts, df["open_time"].to_numpy(), df["close"].to_numpy()),
                )
    return res if found else None


def okx_arrays(
    root: Path, inst: str, scale: float, days: Sequence[str], ts: np.ndarray
) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    c, lo = np.full(ts.shape, np.nan), np.full(ts.shape, np.nan)
    found = False
    for d in days:
        p = cex.okx_path(root, inst, d)
        if not p.exists():
            continue
        j = read_json_gz(p)
        a = np.array(j["rows"], dtype=np.float64)
        if a.size == 0:
            continue
        found = True
        guard.assert_pre_validation_timestamp(a[:, 0].astype(np.int64), what=f"okx {inst} {d}")
        c = np.where(np.isfinite(c), c, align(ts, a[:, 0].astype(np.int64), a[:, 4] * scale))
        lo = np.where(np.isfinite(lo), lo, align(ts, a[:, 0].astype(np.int64), a[:, 3] * scale))
    return (c, lo) if found else None


def bybit_arrays(
    root: Path, sym: str, scale: float, month: str, ts: np.ndarray
) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    p = cex.bybit_path(root, sym, month)
    if not p.exists():
        return None
    df = cex.parse_bybit_mt4(
        p.read_bytes(), what=f"bybit {sym} {month}", day_from_ms=int(ts[0]), day_to_ms=int(ts[-1]) + MINUTE_MS
    )
    if df.empty:
        return None
    ot = df["open_time"].to_numpy()
    return align(ts, ot, df["close"].to_numpy() * scale), align(ts, ot, df["low"].to_numpy() * scale)


def load_funding(root: Path, coin: str) -> Dict[int, Tuple[float, float]]:
    out: Dict[int, Tuple[float, float]] = {}
    d = root / "raw" / "hl" / "funding" / fetch.safe(coin)
    if not d.exists():
        return out
    for p in sorted(d.glob("*.json.gz")):
        rows = read_json_gz(p)["rows"]
        if rows:
            guard.assert_pre_validation_timestamp([r["time"] for r in rows], what=f"funding {coin}")
        for r in rows:
            stamp = int(round(int(r["time"]) / HOUR_MS)) * HOUR_MS
            out[stamp] = (float(r["premium"]), float(r["fundingRate"]))
    return out


def load_bars_4h(root: Path, coin: str) -> Optional[Dict[str, np.ndarray]]:
    p = fetch.candles_path(root, "4h", coin)
    if not p.exists():
        return None
    rows = read_json_gz(p)["rows"]
    if not rows:
        return None
    guard.assert_pre_validation_timestamp([r["T"] for r in rows], what=f"4h candles {coin}")
    df = pd.DataFrame(rows)
    return {
        "t": df["t"].to_numpy(np.int64),
        "o": df["o"].astype(float).to_numpy(),
        "h": df["h"].astype(float).to_numpy(),
        "l": df["l"].astype(float).to_numpy(),
        "c": df["c"].astype(float).to_numpy(),
        "v": df["v"].astype(float).to_numpy(),
        "n": df["n"].astype(float).to_numpy(),
    }


def load_daily_candles(root: Path, coins: Iterable[str]) -> Dict[str, List[dict]]:
    out: Dict[str, List[dict]] = {}
    for c in coins:
        p = fetch.candles_path(root, "1d", c)
        if p.exists():
            rows = read_json_gz(p)["rows"]
            if rows:
                guard.assert_pre_validation_timestamp([r["T"] for r in rows], what=f"1d candles {c}")
            out[c] = rows
    return out


# ── segments ─────────────────────────────────────────────────────────────────────────────────────────────────────
def day_runs(days: Sequence[str]) -> List[List[str]]:
    """Consecutive-day runs (the EMA state is carried inside a run, cold-started between runs)."""
    runs: List[List[str]] = []
    for d in sorted(set(days)):
        if runs and fetch.day_to_ms(d) - fetch.day_to_ms(runs[-1][-1]) == DAY_MS:
            runs[-1].append(d)
        else:
            runs.append([d])
    return runs


def build_segments(h5: pd.DataFrame, which: str, days_from: Optional[str] = None) -> List[Tuple[str, str, List[str]]]:
    """(tag, coin, days) segments. crash: every crash coin x the 5 grid days; h5-days: the other coin-days, split into
    runs."""
    segs: List[Tuple[str, str, List[str]]] = []
    cc = fetch.crash_coins(h5)
    if which in ("crash", "all"):
        for c in cc:
            segs.append(("crash", c, list(fetch.CRASH_GRID_DAYS)))
    if which in ("h5-days", "all"):
        crash_cd = {(c, d) for c in cc for d in fetch.CRASH_GRID_DAYS}
        for coin, g in h5.groupby("coin", sort=True):
            days = [d for d in g["day"] if (coin, d) not in crash_cd and (days_from is None or d >= days_from)]
            for run in day_runs(days):
                segs.append(("h5-days", coin, run))
    return segs


def build_inputs(
    root: Path,
    coin: str,
    days: List[str],
    tag: str,
    served: Dict[str, str],
    tiers: Dict[tuple, int],
    smap: Dict[str, dict],
    funding_cache: Dict[str, dict],
) -> grid.CoinInputs:
    ts = day_axis(days)
    n = ts.size
    nanv = np.full(n, np.nan)
    perp_close: Dict[str, np.ndarray] = {}
    perp_low: Dict[str, np.ndarray] = {}
    idx_c, idx_l, mark_c = nanv.copy(), nanv.copy(), nanv.copy()
    sym = next((served[f"{coin}|{d}"] for d in days if f"{coin}|{d}" in served), None)
    if sym is None:  # served.json missing (or not yet written): fall back to the first candidate whose files exist
        sym = next(
            (
                s
                for s in smap[coin]["binance"]
                if any(cex.binance_zip_path(root, "klines", s, d).exists() for d in days)
            ),
            None,
        )
    if sym is not None:
        b = binance_arrays(root, {d: served.get(f"{coin}|{d}", sym) for d in days}, days, ts)
        if b is not None:
            idx_c, idx_l, mark_c = b["index_close"], b["index_low"], b["mark_close"]
            perp_close["binance"], perp_low["binance"] = b["perp_close"], b["perp_low"]
    if tag == "crash":
        inst, scale = smap[coin]["okx"], smap[coin]["okx_scale"]
        o = okx_arrays(root, inst, scale, days, ts)
        if o is not None:
            perp_close["okx"], perp_low["okx"] = o
        bsym, bscale = smap[coin]["bybit"], smap[coin]["bybit_scale"]
        y = bybit_arrays(root, bsym, bscale, "2025-10", ts)
        if y is not None:
            perp_close["bybit"], perp_low["bybit"] = y
    if coin not in funding_cache:
        funding_cache[coin] = load_funding(root, coin)
    slip = np.concatenate(
        [
            np.full(MINUTES_PER_DAY, grid.SLIP_BP_BY_TIER.get(tiers.get((coin, fetch.day_to_ms(d) - DAY_MS), 0), 30.0))
            for d in days
        ]
    )
    return grid.CoinInputs(
        coin=coin,
        ts_ms=ts,
        index_close=idx_c,
        index_low=idx_l,
        perp_close=perp_close,
        perp_low=perp_low,
        binance_mark_close=mark_c,
        bars_4h=load_bars_4h(root, coin),
        funding=funding_cache[coin] or None,
        slip_bp=slip,
    )


MINUTES_PER_DAY = 1440
A_COLS = [
    "ts_ms",
    "coin",
    "segment",
    "oracle_proxy",
    "oracle_proxy_low",
    "binance_perp",
    "binance_perp_low",
    "binance_mark",
    "okx_perp",
    "okx_perp_low",
    "bybit_perp",
    "bybit_perp_low",
    "c3_weighted_median",
    "c3_weighted_median_low",
    "c3_sources_used",
    "c3_total_weight",
    "hl_4h_low",
    "hl_4h_close",
    "hl_4h_volume",
    "hl_4h_trades_n",
    "hl_4h_n0",
    "hl_1h_premium",
    "hl_1h_funding",
    "age_index",
    "age_binance",
    "age_okx",
    "age_bybit",
    "gap_class",
    "valid_g0",
    "valid_g1",
    "valid_g3",
    "has_cex_reference",
]
E_COLS = [
    "ts_ms",
    "coin",
    "mark_pess_bar",
    "mark_pess_sync",
    "mark_mid",
    "mark_opt",
    "has_cex_reference",
    "mid_status",
    "gap_class",
    "valid_g0",
    "valid_g1",
    "valid_g3",
    "hl_4h_n0",
    "cex_low_below_pess",
    "hl_4h_low",
    "hl_1h_premium",
]
D_COLS = [
    "ts_ms",
    "coin",
    "exec_ref_cex",
    "exec_pess_bar",
    "exec_pess_sync",
    "slip_bp",
    "valid_g3",
    "has_cex_reference",
]


def frame(res: Dict[str, np.ndarray], coin: str, cols: List[str], segment: str) -> pd.DataFrame:
    d = {}
    for c in cols:
        if c == "coin":
            d[c] = np.full(res["ts_ms"].size, coin, dtype=object)
        elif c == "segment":
            d[c] = np.full(res["ts_ms"].size, segment, dtype=object)
        else:
            d[c] = res[c]
    df = pd.DataFrame(d)
    df["coin"] = df["coin"].astype("category") if "coin" in df else None
    return df


# ── writers (parts) ──────────────────────────────────────────────────────────────────────────────────────────────
class PartWriter:
    """Accumulates frames of one kind and writes `<stem>_partNNNN.parquet` files of ~PART_ROWS rows; records manifest
    entries."""

    def __init__(self, out_dir: Path, kind: str, stem: str, time_column: str, rows_per_part: int = PART_ROWS):
        self.out_dir, self.kind, self.stem, self.tcol, self.rows = Path(out_dir), kind, stem, time_column, rows_per_part
        self.buf: List[pd.DataFrame] = []
        self.n = 0
        self.k = 0
        self.entries: List[dict] = []

    def add(self, df: pd.DataFrame) -> None:
        self.buf.append(df)
        self.n += len(df)
        if self.n >= self.rows:
            self.flush()

    def flush(self) -> None:
        if not self.buf:
            return
        df = pd.concat(self.buf, ignore_index=True)
        self.buf, self.n = [], 0
        self.k += 1
        name = f"{self.stem}_part{self.k:04d}.parquet" if self.rows < 10**9 else f"{self.stem}.parquet"
        path = self.out_dir / name
        write_parquet(path, df)
        self.entries.append(entry_for(path, self.out_dir, self.kind, self.tcol, df))


def write_parquet(path: Path, df: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    df.to_parquet(tmp, engine="pyarrow", compression="zstd", compression_level=6, index=False)
    import os

    os.replace(tmp, path)


def entry_for(path: Path, root: Path, kind: str, tcol: str, df: pd.DataFrame) -> dict:
    t = df[tcol].to_numpy(np.int64)
    guard.assert_pre_validation_timestamp(
        t, what=f"{path.name}:{tcol}"
    )  # nothing derived may reach the validation window
    return {
        "kind": kind,
        "path": str(path.relative_to(root)),
        "sha256": sha256_file(path),
        "bytes": path.stat().st_size,
        "rows": int(len(df)),
        "time_column": tcol,
        "min_ts": int(t.min()) if t.size else None,
        "max_ts": int(t.max()) if t.size else None,
        "columns": list(df.columns),
    }


# ── quality helpers ─────────────────────────────────────────────────────────────────────────────────────────────
def gap_runs(observed: np.ndarray, ts: np.ndarray) -> List[Tuple[int, int]]:
    """(start_ms, length_minutes) of every run of unobserved minutes."""
    miss = ~observed
    if not miss.any():
        return []
    d = np.diff(np.concatenate([[0], miss.astype(np.int8), [0]]))
    starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
    return [(int(ts[s]), int(e - s)) for s, e in zip(starts, ends)]


def stamp_convention_check(rows: List[dict]) -> dict:
    """Spearman correlation, across the crash coin-hours, of the premium stamped T with the mean CEX basis of [T−1h, T)
    ('end')
    and of [T, T+1h) ('start'); the larger decides what the stamp means (declared: end)."""
    df = pd.DataFrame(rows)
    if df.empty:
        return {"status": "no data"}
    df = df.sort_values(["coin", "hour_start_ms"])
    out = {}
    end = df.dropna(subset=["premium_avg", "cex_basis_mean"])
    out["end_window_corr"] = (
        float(end["premium_avg"].corr(end["cex_basis_mean"], method="spearman")) if len(end) > 10 else float("nan")
    )
    nxt = df.copy()
    nxt["basis_next"] = nxt.groupby("coin")["cex_basis_mean"].shift(-1)
    st = nxt.dropna(subset=["premium_avg", "basis_next"])
    out["start_window_corr"] = (
        float(st["premium_avg"].corr(st["basis_next"], method="spearman")) if len(st) > 10 else float("nan")
    )
    out["n_end"], out["n_start"] = int(len(end)), int(len(st))
    out["decision"] = "end" if (out["end_window_corr"] >= out["start_window_corr"]) else "start"
    return out


def panic_hour_row(coin: str, res: Dict[str, np.ndarray], funding: Dict[int, Tuple[float, float]]) -> List[dict]:
    """The minute of the lowest observed CEX index low of the crash window and the funding stamp with the largest
    |premium|
    within +-1 day of it."""
    low = np.where(res["age_index"] == 0, res["oracle_proxy_low"], np.nan)
    if not np.isfinite(low).any() or not funding:
        return []
    t = int(res["ts_ms"][int(np.nanargmin(low))])
    near = {s: v[0] for s, v in funding.items() if abs(s - t) <= 12 * HOUR_MS}
    if not near:
        return []
    s_max = max(near, key=lambda s: abs(near[s]))
    return [{"coin": coin, "panic_ms": t, "extreme_premium_stamp_ms": int(s_max), "extreme_premium": near[s_max]}]


def panic_hour_test(rows: List[dict]) -> dict:
    """Which stamp holds the most extreme premium of the hours around the CEX panic minute: 'end' if the panic falls in
    [stamp − 1h, stamp),
    'start' if in [stamp, stamp + 1h). Decisive where the two correlations are close."""
    if not rows:
        return {"panic_hour_test": "no data"}
    end = sum(
        1 for r in rows if r["extreme_premium_stamp_ms"] - HOUR_MS <= r["panic_ms"] < r["extreme_premium_stamp_ms"]
    )
    start = sum(
        1 for r in rows if r["extreme_premium_stamp_ms"] <= r["panic_ms"] < r["extreme_premium_stamp_ms"] + HOUR_MS
    )
    return {
        "panic_hour_test": {
            "coins": len(rows),
            "panic_in_end_window": end,
            "panic_in_start_window": start,
            "decision": "end" if end >= start else "start",
        }
    }


def bybit_offset_check(root: Path, ts_day: str = "2025-10-10", coin: str = "BTC") -> dict:
    """Best UTC offset (hours) of the Bybit MT4 file against Binance, on one day; the file is stamped UTC+3."""
    sym = symbols.bybit_symbol(coin)[0]
    p = cex.bybit_path(root, sym, "2025-10")
    bz = cex.binance_zip_path(root, "klines", sym, ts_day)
    if not (p.exists() and bz.exists()):
        return {"status": "inputs absent"}
    raw = pd.read_csv(p, header=None, names=["dt", "o", "h", "l", "c", "v"], compression="gzip")
    t = (
        pd.to_datetime(raw["dt"], format="%Y.%m.%d %H:%M", utc=True) - pd.Timestamp("1970-01-01", tz="UTC")
    ) // pd.Timedelta(milliseconds=1)
    by = pd.Series(raw["c"].to_numpy(float), index=t.to_numpy(np.int64))
    bn = cex.parse_binance_klines(bz.read_bytes(), what="offset check")
    best = None
    for k in range(-6, 7):
        m = by.reindex(bn["open_time"].to_numpy() + k * HOUR_MS)
        e = float(np.nanmean(np.abs(m.to_numpy() - bn["close"].to_numpy()) / bn["close"].to_numpy()))
        best = (k, e) if best is None or e < best[1] else best
    return {
        "day": ts_day,
        "coin": coin,
        "best_file_minus_utc_hours": best[0],
        "mean_abs_rel_diff": best[1],
        "applied_offset_hours": cex.BYBIT_MT4_UTC_OFFSET_MS // HOUR_MS,
    }


def md_table(df: pd.DataFrame) -> str:
    """GitHub markdown table (no `tabulate` dependency)."""
    cols = list(df.columns)

    def cell(v: Any) -> str:
        return f"{v:.6g}" if isinstance(v, (float, np.floating)) else str(v)

    rows = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    rows += ["| " + " | ".join(cell(v) for v in r) + " |" for r in df.itertuples(index=False, name=None)]
    return "\n".join(rows)


def render_report(rep: dict) -> str:
    L = [
        "# Qualità e copertura — hl_mark_bracket_v1",
        "",
        f"Generato da `research.datakit.hyperliquid_archive.derive` (schema {SCHEMA}). Nessun timestamp ≥ "
        f"{datetime.fromtimestamp(guard.LIMIT_MS/1000, tz=timezone.utc):%Y-%m-%dT%H:%M:%SZ} "
        "(inizio convalida, riga 1 del registro) è stato richiesto, letto o scritto.",
        "",
    ]
    for title, key in (
        ("Metadati `meta` e monete ritirate", "meta"),
        ("Convenzione di timbratura del `premium`", "stamp_convention"),
        ("Controllo del fuso orario dei file Bybit (MT4)", "bybit_offset"),
        ("Verifica dei terzili contro i trade H5 registrati", "tier_check"),
        ("Riconciliazione con l'audit indipendente (PR #53), 2025-10-10", "audit_reconciliation"),
        ("Sensibilità: EMA dei documenti vs α(Δt)", "ema_sensitivity"),
    ):
        L += [
            f"## {title}",
            "",
            "```json",
            json.dumps(rep.get(key, {}), indent=1, default=str, sort_keys=True),
            "```",
            "",
        ]
    for title, key in (
        ("Copertura per fonte, finestra del crash 2025-10-09 → 13 (minuti osservati su 7200)", "coverage_crash"),
        ("Fonti di C3 e pesi rinormalizzati per moneta (crash)", "c3_table"),
        ("Copertura Binance dei giorni H5 fuori dal crash, per moneta", "coverage_h5_days"),
    ):
        df = rep.get(key)
        if df is not None and len(df):
            L += [f"## {title}", "", md_table(pd.DataFrame(df)), ""]
    for title, key in (
        ("Monete senza riferimento CEX", "no_cex"),
        ("File mancanti (HTTP 404), per fonte", "missing_files"),
        ("Buchi temporali (crash, ≥ 1 minuto; per fonte)", "gaps_crash"),
        ("Riepilogo dei buchi, giorni H5 fuori dal crash", "gaps_h5_days"),
        ("Profondità delle barre 4h servite dall'API", "hl_4h_buffer"),
        ("Barre giornaliere HL senza scambi (n = 0)", "n0_bars"),
    ):
        L += [
            f"## {title}",
            "",
            "```json",
            json.dumps(rep.get(key, {}), indent=1, default=str, sort_keys=True)[:60000],
            "```",
            "",
        ]
    L += ["## Limiti dichiarati", ""] + [f"- {x}" for x in rep.get("limits", [])] + [""]
    return "\n".join(L)


# ── daily summary (output C) ─────────────────────────────────────────────────────────────────────────────────────
def daily_summary_rows(
    coin: str,
    days: List[str],
    res: Dict[str, np.ndarray],
    bars: Optional[Dict[str, np.ndarray]],
    funding: Dict[int, Tuple[float, float]],
    d1: Optional[pd.DataFrame],
) -> List[dict]:
    ts = res["ts_ms"]
    rows: List[dict] = []
    for d in days:
        t0 = fetch.day_to_ms(d)
        sel = (ts >= t0) & (ts < t0 + DAY_MS)
        row: Dict[str, Any] = {"coin": coin, "day_ms": t0}
        for key, col, age in (
            ("cex_perp", "binance_perp_low", "age_binance"),
            ("index", "oracle_proxy_low", "age_index"),
        ):
            v = np.where(res[age][sel] == 0, res[col][sel], np.nan)
            if np.isfinite(v).any():
                k = int(np.nanargmin(v))
                row[f"{key}_min_low"], row[f"{key}_min_low_ts_ms"] = float(v[k]), int(ts[sel][k])
            else:
                row[f"{key}_min_low"], row[f"{key}_min_low_ts_ms"] = np.nan, -1
        lo1d = np.nan
        if d1 is not None:
            m = d1[(d1["t"] == t0) & (d1["n"] > 0)]
            lo1d = float(m["l"].iloc[0]) if len(m) else np.nan
        row["hl_1d_low"] = lo1d
        if bars is not None:
            bt = bars["t"]
            m = (bt >= t0) & (bt < t0 + DAY_MS) & (bars["n"] > 0)
            if m.any():
                k = int(np.argmin(np.where(m, bars["l"], np.inf)))
                row["hl_4h_min_low"], row["hl_4h_min_low_bar_ms"] = float(bars["l"][k]), int(bt[k])
            else:
                row["hl_4h_min_low"], row["hl_4h_min_low_bar_ms"] = np.nan, -1
        else:
            row["hl_4h_min_low"], row["hl_4h_min_low_bar_ms"] = np.nan, -1
        stamps = [t0 + HOUR_MS * (h + 1) for h in range(24)]  # rows stamped at the end of each hour of the day
        pr = [funding[s][0] for s in stamps if s in funding]
        fr = [funding[s][1] for s in stamps if s in funding]
        row["n_funding_rows"] = len(pr)
        row["funding_sum_day"] = float(np.sum(fr)) if fr else np.nan
        row["premium_min"] = float(np.min(pr)) if pr else np.nan
        row["premium_median"] = float(np.median(pr)) if pr else np.nan
        row["premium_mean"] = float(np.mean(pr)) if pr else np.nan
        row["premium_max"] = float(np.max(pr)) if pr else np.nan
        row["n_hours_abs_premium_gt_0_005"] = int(np.sum(np.abs(pr) > 0.005)) if pr else 0
        rows.append(row)
    return rows


# ── run ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def run(args: argparse.Namespace) -> int:
    t_start = time.time()
    root = archive_root()
    out = Path(args.out)
    local = Path(args.local_dir) if args.local_dir else None
    out.mkdir(parents=True, exist_ok=True)
    h5_src = Path(args.h5_days) if args.h5_days else fetch.HERE / "h5_days.csv"
    h5 = fetch.load_h5_days(h5_src)
    meta = read_json_gz(fetch.meta_path(root))
    delisted = {u["name"]: bool(u.get("isDelisted")) for u in meta["universe"]}
    coins_all = sorted(set(delisted) | set(h5["coin"]) | set(fetch.MAJORS))
    smap = symbols.build_symbol_map(coins_all)
    served_p = root / "raw" / "cex" / "binance_served.json"
    served = json.loads(served_p.read_text()) if served_p.exists() else {}

    # B — point-in-time universe (1d candles of the whole discovery window)
    d1_raw = load_daily_candles(root, coins_all)
    d1 = universe.candles_frame(d1_raw)
    pit = universe.point_in_time_universe(d1, delisted, guard.LAST_ALLOWED_MS)
    tiers = universe.tier_lookup(pit)
    wB = PartWriter(out, "universe_pit", "universe_pit", "day_ms", rows_per_part=250_000)
    wB.add(pit)
    wB.flush()
    n0 = universe.no_trade_bars(d1, guard.LAST_ALLOWED_MS)
    wN = PartWriter(out, "candles_1d_n0", "candles_1d_n0", "day_ms", rows_per_part=10**9)
    wN.add(n0)
    wN.flush()

    segs = build_segments(h5, args.set_name, getattr(args, "days_from", None))
    wA_crash = PartWriter(out, "grid_1m_window", "grid_1m_crash_2025-10-09_2025-10-13", "ts_ms", rows_per_part=10**9)
    wA_h5 = (
        PartWriter(local or out, "grid_1m_h5_days", "grid_1m_h5_days", "ts_ms", rows_per_part=PART_ROWS)
        if (local and args.set_name != "crash")
        else None
    )
    wE = PartWriter(out, "mark_bracket", "mark_bracket", "ts_ms")
    wD = PartWriter(out, "exec_pess", "exec_pess", "ts_ms")
    funding_cache: Dict[str, dict] = {}
    daily_rows: List[dict] = []
    diag_rows: List[dict] = []
    diag_crash: List[dict] = []
    panic_rows: List[dict] = []
    cov_rows: List[dict] = []
    crash_h5 = set(h5[h5["day"].isin(fetch.CRASH_GRID_DAYS)]["coin"])
    gaps_crash: Dict[str, Dict[str, list]] = {}
    gaps_h5: Dict[str, Dict[str, int]] = {
        "minutes_expected": {},
        "minutes_missing_index": {},
        "minutes_missing_binance_perp": {},
    }
    n_exp = n_mi = n_mp = n_h4 = n_mark = 0
    h5_no_ref: Dict[str, List[str]] = {}
    first4h: Dict[str, int] = {}
    h5_cov: Dict[str, Dict[str, int]] = {}
    no_cex: Dict[str, dict] = {}
    c3_rows: List[dict] = []
    ema_check: dict = {}
    for i, (tag, coin, days) in enumerate(segs, 1):
        inp = build_inputs(root, coin, days, tag, served, tiers, smap, funding_cache)
        res = grid.compute_coin(inp)
        if inp.bars_4h is not None:
            first4h[coin] = int(inp.bars_4h["t"][0])
        df_e = frame(res, coin, E_COLS, tag)
        df_d = frame({**res, "tier_h5": res["slip_bp"]}, coin, D_COLS, tag)
        wE.add(df_e)
        wD.add(df_d)
        a = frame(res, coin, A_COLS, tag)
        if tag == "crash":
            wA_crash.add(a)
        elif wA_h5 is not None:
            wA_h5.add(a)
        daily_rows += daily_summary_rows(
            coin,
            days,
            res,
            inp.bars_4h,
            funding_cache[coin],
            d1_raw.get(coin) and universe.candles_frame({coin: d1_raw[coin]}),
        )
        hd = grid.hourly_diagnostic(coin, res["ts_ms"], res, inp.bars_4h, funding_cache[coin])
        diag_rows += hd
        ts = res["ts_ms"]
        if tag == "crash":
            diag_crash += hd
            panic_rows += panic_hour_row(coin, res, funding_cache[coin])
            ref_any = bool(res["has_cex_reference"].any())
            cov = {
                "h5_position_in_window": coin in crash_h5,
                "coin": coin,
                "minutes": int(ts.size),
                "index_obs": int((res["age_index"] == 0).sum()),
                "binance_perp_obs": int((res["age_binance"] == 0).sum()),
                "binance_mark_obs": int(np.isfinite(res["binance_mark"]).sum()),
                "okx_obs": int((res["age_okx"] == 0).sum()),
                "bybit_obs": int((res["age_bybit"] == 0).sum()),
                "valid_g0": int(res["valid_g0"].sum()),
                "valid_g1": int(res["valid_g1"].sum()),
                "valid_g3": int(res["valid_g3"].sum()),
                "hl_4h_real_bars": (
                    int(len(np.unique(res["hl_4h_low"][np.isfinite(res["hl_4h_low"])])))
                    if np.isfinite(res["hl_4h_low"]).any()
                    else 0
                ),
                "hl_4h_n0_minutes": int(res["hl_4h_n0"].sum()),
                "funding_rows": int(np.isfinite(res["hl_1h_premium"]).sum() // 60),
                "has_cex_reference_minutes": int(res["has_cex_reference"].sum()),
            }
            for src in ("index", "binance_perp", "binance_mark", "okx", "bybit"):
                cov[f"{src}_pct"] = round(100.0 * cov[f"{src}_obs"] / cov["minutes"], 3)
            cov["valid_g0_pct"] = round(100.0 * cov["valid_g0"] / cov["minutes"], 3)
            cov_rows.append(cov)
            if not ref_any:
                no_cex[coin] = {
                    "reason": "no Binance/OKX/Bybit candle in the window: only the Hyperliquid columns are populated",
                    "has_hl_bars": bool(np.isfinite(res["hl_4h_low"]).any()),
                }
            srcs = [
                s
                for s, k in (("binance", "age_binance"), ("okx", "age_okx"), ("bybit", "age_bybit"))
                if (res[k] == 0).any()
            ]
            w = symbols.renormalised_weights(srcs)
            c3_rows.append(
                {
                    "coin": coin,
                    "sources": "+".join(srcs) or "-",
                    "raw_weights": "+".join(str(symbols.C3_WEIGHTS[s]) for s in srcs) or "-",
                    "renormalised": ", ".join(f"{s}={w[s]:.3f}" for s in srcs) or "-",
                    "gate_mexc": "absent",
                    "total_raw_weight_median": (
                        float(np.median(res["c3_total_weight"][res["has_cex_reference"]])) if ref_any else 0.0
                    ),
                }
            )
            gaps_crash[coin] = {}
            for name, key in (
                ("index", "age_index"),
                ("binance_perp", "age_binance"),
                ("okx", "age_okx"),
                ("bybit", "age_bybit"),
            ):
                obs = res[key] == 0
                if name != "index" and not obs.any():
                    continue
                gaps_crash[coin][name] = [
                    (datetime.fromtimestamp(s / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), m)
                    for s, m in gap_runs(obs, ts)
                ][:40]
        else:
            n_exp += int(ts.size)
            n_mi += int((res["age_index"] != 0).sum())
            n_mp += int((res["age_binance"] != 0).sum())
            n_h4 += int(np.isfinite(res["hl_4h_low"]).sum())
            n_mark += int(np.isfinite(res["mark_pess_sync"]).sum())
            hc = h5_cov.setdefault(
                coin,
                dict.fromkeys(
                    ("coin_days", "minutes", "index_obs", "binance_perp_obs", "gap_runs", "longest_gap_min"), 0
                ),
            )
            hc["coin_days"] += len(days)
            hc["minutes"] += int(ts.size)
            hc["index_obs"] += int((res["age_index"] == 0).sum())
            hc["binance_perp_obs"] += int((res["age_binance"] == 0).sum())
            runs = gap_runs(res["age_binance"] == 0, ts) if "binance" in inp.perp_close else []
            hc["gap_runs"] += len(runs)
            hc["longest_gap_min"] = max([hc["longest_gap_min"]] + [m for _, m in runs])
            if "binance" not in inp.perp_close:
                h5_no_ref.setdefault(coin, []).extend(days)
        if i % 25 == 0 or i == len(segs):
            print(f"[derive] {i}/{len(segs)} segments ({tag} {coin})", file=sys.stderr, flush=True)
    for w in (wA_crash, wE, wD):
        w.flush()
    if wA_h5 is not None:
        wA_h5.flush()
    gaps_h5 = {
        "coin_day_minutes_expected": n_exp,
        "minutes_index_not_observed": n_mi,
        "minutes_binance_perp_not_observed": n_mp,
        "minutes_with_a_real_hl_4h_bar": n_h4,
        "minutes_with_a_pessimistic_mark": n_mark,
        "coin_days_without_any_binance_file": sum(len(v) for v in h5_no_ref.values()),
        "coins_with_such_days": len(h5_no_ref),
        "by_coin": {c: sorted(v)[:12] + (["..."] if len(v) > 12 else []) for c, v in sorted(h5_no_ref.items())},
    }

    wC = PartWriter(out, "daily_summary", "daily_summary", "day_ms", rows_per_part=10**9)
    wC.add(pd.DataFrame(daily_rows).sort_values(["day_ms", "coin"], kind="stable").reset_index(drop=True))
    wC.flush()
    wH = PartWriter(out, "premium_hourly_diag", "premium_hourly_diag", "hour_start_ms", rows_per_part=10**9)
    wH.add(pd.DataFrame(diag_rows).sort_values(["hour_start_ms", "coin"], kind="stable").reset_index(drop=True))
    wH.flush()

    # side files
    fetch.write_symbol_map(root, out, coins_all, sorted(set(h5["coin"]) | set(fetch.crash_coins(h5))))
    write_bytes_atomic(out / "h5_days.csv", h5_src.read_bytes())
    prov = h5_src.with_name("h5_days.provenance.json")
    write_bytes_atomic(
        out / "h5_days.provenance.json",
        (prov if prov.exists() else fetch.HERE / "h5_days.provenance.json").read_bytes(),
    )

    ema_check = ema_sensitivity()
    missing = {
        "binance": len(list((root / "raw" / "cex" / "binance").rglob("*.missing"))),
        "okx": len(list((root / "raw" / "cex" / "okx").rglob("*.missing"))),
        "bybit": len(list((root / "raw" / "cex" / "bybit").rglob("*.missing"))),
    }
    missing_crash = sorted({p.parts[-2] + "/" + p.name for p in (root / "raw" / "cex" / "okx").rglob("*.missing")})[
        :200
    ]
    rep = {
        "meta": fetch.meta_report(meta),
        "stamp_convention": {**stamp_convention_check(diag_crash), **panic_hour_test(panic_rows)},
        "bybit_offset": bybit_offset_check(root),
        "tier_check": (
            tier_check(pit, Path(args.trades_dir)) if args.trades_dir else {"status": "not run (no --trades-dir)"}
        ),
        "audit_reconciliation": (
            audit_reconciliation(pd.DataFrame(daily_rows), Path(args.trades_dir))
            if args.trades_dir and args.set_name != "h5-days"
            else {"status": "not run (needs --trades-dir and the crash set)"}
        ),
        "ema_sensitivity": ema_check,
        "coverage_crash": cov_rows,
        "c3_table": c3_rows,
        "no_cex": no_cex,
        "missing_files": {"counts": missing, "okx_examples": missing_crash},
        "coverage_h5_days": [
            {
                "coin": c,
                **v,
                "index_pct": round(100.0 * v["index_obs"] / v["minutes"], 3),
                "binance_perp_pct": round(100.0 * v["binance_perp_obs"] / v["minutes"], 3),
            }
            for c, v in sorted(h5_cov.items())
        ],
        "gaps_crash": gaps_crash,
        "gaps_h5_days": gaps_h5,
        "hl_4h_buffer": {
            "coins": len(first4h),
            "earliest_first_bar": (
                datetime.fromtimestamp(min(first4h.values()) / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
                if first4h
                else None
            ),
            "median_first_bar": (
                datetime.fromtimestamp(float(np.median(list(first4h.values()))) / 1000, tz=timezone.utc).strftime(
                    "%Y-%m-%dT%H:%MZ"
                )
                if first4h
                else None
            ),
            "note": (
                "the API keeps the last 5000 bars: the 4h series of an active coin starts at the median first bar; "
                "a delisted coin keeps its whole life"
            ),
        },
        "n0_bars": {
            "synthetic_1d_bars_total": int(len(n0)),
            "of_which_before_first_real_trade": int(n0["pre_first_trade"].sum()),
            "coins_with_n0_bars": int(n0["coin"].nunique()),
            "note": (
                "a candle with n = 0 is a synthetic range (h > l, v = n = 0); listed in candles_1d_n0, never counted as"
                " an active day"
            ),
        },
        "limits": [
            "HL mid, best bid/ask and last trade are not observable at one minute before the validation window: C1 and"
            " C2 are scenarios, not data.",
            "The oracle is proxied by the Binance index; C3 uses the CLOSE of the perpetual 1m candle of "
            "Binance/OKX/Bybit as the mid (Gate and MEXC absent); "
            "OKX prices of k-coins are multiplied by 1000; Bybit files are stamped UTC+3 and converted.",
            "`meta` is today's: a coin removed from it is invisible and maxLeverage / margin tables are not those of "
            "the day.",
            "The 4h buffer holds the last 5000 bars: the earliest 4h bar of the pipeline is the first one the API "
            "still serves; before it only the 1d bars exist.",
            "The funding row of the last hour of 2025-12-31 is stamped 2026-01-01T00:00 and is never requested "
            "(guard).",
            "mark_mid depends on one declared constant (BASIS_EPS 1e-6: a CEX basis below 1e-4 % is no stress) and on "
            "the choice d^ = clip(lambda x_s, HL bar range) with lambda the root of mean(d^) = premium: the premium is "
            "only a LOWER bound of the average dislocation (status 3 'pinned' marks the hours where even the bar "
            "range cannot reach it, with a flat floor at the premium).",
            "mark_pess_sync / exec_pess_sync use the HL 4h low at the CEX panic minute; the CEX low can be below it "
            "(`cex_low_below_pess` gives, minute by minute, the relative shortfall; 0 = never below).",
            "Slippage of the exec_pess columns is the registered H5 tier cost (5/15/30 bp), taken from the tier of the"
            " day before the fill; an unknown tier is 30 bp.",
            "Outside the crash window (h5-days) C3 is the Binance perpetual alone (weight renormalised to 1): OKX and "
            "Bybit are fetched for the crash window only.",
            "The full 1-minute grid (output A) of the h5-days is produced locally (--local-dir) and not published: its "
            "sha256 is in MANIFEST.json (`local_only_not_published`).",
            "No verdict on H5 (leverage, liquidation, returns) is expressed here: the dataset is the input of that "
            "evaluation.",
        ],
    }
    write_json_atomic(out / "quality_report.json", rep)
    write_bytes_atomic(out / "quality_report.md", render_report(rep).encode("utf-8"))

    entries = wA_crash.entries + wE.entries + wD.entries + wB.entries + wN.entries + wC.entries + wH.entries
    for name, kind, tcol in (
        ("symbol_map.json", "symbol_map", None),
        ("unmapped_hl_native.json", "unmapped", None),
        ("quality_report.json", "report", None),
        ("quality_report.md", "report", None),
        ("h5_days.csv", "h5_days", None),
        ("h5_days.provenance.json", "h5_days", None),
    ):
        p = out / name
        entries.append({"kind": kind, "path": name, "sha256": sha256_file(p), "bytes": p.stat().st_size})
    local_entries = [
        {"kind": e["kind"], "path": e["path"], "sha256": e["sha256"], "bytes": e["bytes"], "rows": e["rows"]}
        for e in (wA_h5.entries if wA_h5 else [])
    ]
    write_bytes_atomic(out / "README.md", readme_text(args.set_name).encode("utf-8"))
    entries.append(
        {
            "kind": "readme",
            "path": "README.md",
            "sha256": sha256_file(out / "README.md"),
            "bytes": (out / "README.md").stat().st_size,
        }
    )
    raw_rows = raw_manifest(root)
    write_manifest(out, entries, local_entries, raw_rows, args)
    import resource

    peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0  # Linux: KB; stderr only
    print(
        f"[derive] done in {time.time() - t_start:.0f}s: {sum(e.get('rows', 0) for e in entries):,} derived rows in "
        f"{len(entries)} files; peak RSS {peak_mb:.0f} MB",
        file=sys.stderr,
    )
    return 0


def ema_sensitivity(seed: int = 20261202) -> dict:
    """Specification (alpha = 1 − exp(−dt/150)) against the update written in the docs (numerator / denominator), on a
    converged state:
    200 regular 60 s samples at 0, then a unit step sampled at irregular steps in [20, 120] s. On a regular grid the two
    are identical
    (D_ss (1 − e^{−t/tau}) = t); the figure below is the largest difference on the irregular grid."""
    rng = np.random.default_rng(seed)
    t = np.concatenate([np.arange(0, 12000, 60.0), 12000 + np.cumsum(rng.uniform(20, 120, 200))])
    x = np.concatenate([np.zeros(200), np.ones(200)])
    a, b = mm.ema_irregular(t, x), mm.ema_hl_doc(t, x)
    reg = np.arange(0, 6000, 60.0)
    xr = np.concatenate([np.zeros(50), np.ones(50)])
    return {
        "max_abs_diff_irregular_step_response": float(np.max(np.abs(a - b))),
        "max_abs_diff_regular_60s_after_convergence": float(
            np.max(np.abs(mm.ema_irregular(reg, xr)[60:] - mm.ema_hl_doc(reg, xr)[60:]))
        ),
        "note": (
            "alpha(dt) = 1 - exp(-dt/150) is the specification used; the docs' numerator/denominator update agrees on "
            "regular sampling and differs only on irregular steps"
        ),
    }


def tier_check(pit: pd.DataFrame, trades_dir: Path) -> dict:
    """Tier of the day before the fill (PIT, this package) against `tier` of every registered H5 trade (read via the
    canonical loader)."""
    from research.datakit import loader
    from .h5_days import CELLS

    lut = universe.tier_lookup(pit)
    out = {}
    for cell, spec in CELLS.items():
        df = loader.load_registered_table(
            trades_dir / spec["file"], time_columns=["fill_open_ms"], sha256=spec["sha256"]
        )
        got = np.array([lut.get((c, int(f) - DAY_MS), -9) for c, f in zip(df["coin"], df["fill_open_ms"])])
        want = df["tier"].to_numpy()
        out[cell] = {
            "trades": int(len(df)),
            "tier_equal": int((got == want).sum()),
            "tier_missing_in_pit": int((got == -9).sum()),
            "tier_different": int(((got != want) & (got != -9)).sum()),
        }
    return out


AUDIT_C1_2025_10_10 = {
    "hl_last_trade_low_over_limit": 0.340,
    "binance_perp_low_over_limit": 0.357,
    "binance_index_low_over_limit": 0.376,
    "source": (
        "docs/research/track_b_hl_01/AUDIT.md §3.2 (cell C1, 20 positions of 2025-10-10, mean over positions with a "
        "Binance perpetual)"
    ),
}


def audit_reconciliation(daily: pd.DataFrame, trades_dir: Path) -> dict:
    """Mean over the positions opened on 2025-10-10 of (day minimum / limit price), for HL (1d low), the Binance perp
    and the Binance index,
    against the numbers the independent audit (PR #53) printed for cell C1; the registered trade tables are read through
    the canonical loader.
    """
    from research.datakit import loader
    from .h5_days import CELLS

    day = fetch.day_to_ms("2025-10-10")
    c = daily[daily["day_ms"] == day].set_index("coin")
    out: Dict[str, Any] = {"expected_C1": AUDIT_C1_2025_10_10}
    for cell in ("C1", "C3"):
        spec = CELLS[cell]
        t = loader.load_registered_table(
            trades_dir / spec["file"], time_columns=["fill_open_ms"], sha256=spec["sha256"]
        )
        t = t[t["fill_open_ms"] == day].join(c, on="coin", how="left")
        m = {
            "positions": int(len(t)),
            "with_binance_reference": int(t["cex_perp_min_low"].notna().sum()),
            "hl_last_trade_low_over_limit": float((t["hl_1d_low"] / t["entry"]).mean()),
            "binance_perp_low_over_limit": float((t["cex_perp_min_low"] / t["entry"]).mean()),
            "binance_index_low_over_limit": float((t["index_min_low"] / t["entry"]).mean()),
            "index_min_minutes_utc": pd.to_datetime(t["index_min_low_ts_ms"][t["index_min_low_ts_ms"] > 0], unit="ms")
            .dt.strftime("%H:%M")
            .value_counts()
            .head(5)
            .to_dict(),
        }
        out[cell] = m
    e = AUDIT_C1_2025_10_10
    out["C1_matches_audit_to_3_decimals"] = bool(
        all(
            abs(out["C1"][k] - e[k]) < 5e-4
            for k in ("hl_last_trade_low_over_limit", "binance_perp_low_over_limit", "binance_index_low_over_limit")
        )
    )
    return out


def raw_manifest(root: Path) -> List[dict]:
    rows = []
    for p in sorted((root / "raw").rglob("*")):
        if p.is_file() and p.suffix != ".tmp":
            rows.append(
                {"role": "raw", "path": str(p.relative_to(root)), "bytes": p.stat().st_size, "sha256": sha256_file(p)}
            )
    return rows


def write_manifest(
    out: Path, entries: List[dict], local_entries: List[dict], raw_rows: List[dict], args: argparse.Namespace
) -> None:
    man = {
        "dataset": DATASET,
        "schema": SCHEMA,
        "validation_start_ms": guard.VALIDATION_START_MS,
        "last_allowed_ms": guard.LAST_ALLOWED_MS,
        "guard": (
            "research.datakit.hyperliquid_archive.guard.assert_pre_validation_timestamp (limit read from registry line "
            "1)"
        ),
        "set": args.set_name,
        "files": sorted(entries, key=lambda e: e["path"]),
        "local_only_not_published": local_entries,
        "raw_inputs": {
            "n_files": len(raw_rows),
            "bytes": sum(r["bytes"] for r in raw_rows),
            "sha256_of_listing": sha256_bytes("\n".join(f"{r['path']} {r['sha256']}" for r in raw_rows).encode()),
            "listing": "MANIFEST.csv",
        },
        "regenerate": REGEN_CMD,
    }
    write_json_atomic(out / "MANIFEST.json", man)
    lines = ["role,path,bytes,sha256"]
    lines += [f"raw,{r['path']},{r['bytes']},{r['sha256']}" for r in raw_rows]
    lines += [f"derived,{e['path']},{e['bytes']},{e['sha256']}" for e in sorted(entries, key=lambda e: e["path"])]
    lines += [f"local_derived,{e['path']},{e['bytes']},{e['sha256']}" for e in local_entries]
    write_bytes_atomic(out / "MANIFEST.csv", ("\n".join(lines) + "\n").encode("utf-8"))


def readme_text(set_name: str) -> str:
    return (Path(__file__).with_name("dataset_readme.md")).read_text(encoding="utf-8").replace("{set_name}", set_name)


def check(args: argparse.Namespace) -> int:
    out = Path(args.out)
    man = json.loads((out / "MANIFEST.json").read_text())
    bad = [f["path"] for f in man["files"] if sha256_file(out / f["path"]) != f["sha256"]]
    for f in man["files"]:
        if f.get("time_column") and f.get("max_ts") is not None:
            assert f["max_ts"] < guard.LIMIT_MS, f["path"]
    print("OK" if not bad else f"MISMATCH: {bad}")
    return 0 if not bad else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--set", dest="set_name", choices=["crash", "h5-days", "all"], default="all")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument(
        "--local-dir", type=Path, default=None, help="where the full A of the h5-days is written (not published)"
    )
    r.add_argument("--trades-dir", type=Path, default=None, help="registered H5 trade tables (optional tier check)")
    r.add_argument(
        "--days-from", default=None, help="smoke tests only: restrict the h5-days segments to days >= YYYY-MM-DD"
    )
    r.add_argument(
        "--h5-days", type=Path, default=None, help="job list (default: the registered h5_days.csv of this package)"
    )
    c = sub.add_parser("check")
    c.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    return run(a) if a.cmd == "run" else check(a)


if __name__ == "__main__":
    sys.exit(main())
