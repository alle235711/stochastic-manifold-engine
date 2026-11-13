"""
research/datakit/export.py — builds the frozen exploratory dataset `explore_v1` from the PUBLIC archive
data.binance.vision (no key, no order API, GET only) and writes parquet (zstd, float64) + universe.csv + MANIFEST.json.

Regeneration (from backend/, needs `pip install -r requirements-datakit.txt`):

    ../venv/bin/python -m research.datakit.export --phase all              # A then B, resumable
    ../venv/bin/python -m research.datakit.export --phase A --workers 6
    ../venv/bin/python -m research.datakit.export --phase B --top-n 60 --workers 8

Output goes to backend/data/datakit/out/explore_v1 (git-ignored); resume sidecars to .../explore_v1.state; the zip cache
to backend/data/datakit/cache. Mechanical work only: no return, no statistic, no strategy is computed anywhere here.

Phase A (mandatory)  every USDⓈ-M perpetual with quote USDT and >= 6 months of data in the period (delisted
                     included): 1h perp klines (all 12 columns), 1h spot klines of the twin when one exists, fundingRate
                     with `funding_interval_hours`.
Phase B (only if A is closed)  `metrics` (open interest, long/short ratios, taker ratio) aggregated to 1 h for the 60
                     symbols with the highest MEDIAN DAILY QUOTE VOLUME on the DISCOVERY period (chosen through the
                     loader, i.e. from discovery rows only; criterion written in the manifest).

Period 2020-01-01 <= t < 2026-08-01. Nothing dated 2026-08 or later is downloaded: monthly files are limited to
<= 2026-07 and daily files to < 2026-08-01 BEFORE any request (crypto.holdout); every parsed timestamp is re-checked.
`HoldoutViolation` is never caught. Timestamps (ms / µs / ns by magnitude) go through crypto.bulk.normalize_epoch_ms.

What is declared, never silently fixed: duplicate rows dropped (and how many conflict), off-grid bars kept, hourly gaps
(start, number of missing bars) per symbol and kind, listed-but-missing zips, symbols/kinds discarded with a reason.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from crypto import bulk, holdout, tradfi_map

from . import layout as L

SCRIPT = Path(__file__).resolve()
FLOAT_KLINE = ("open", "high", "low", "close", "volume", "quote_volume", "taker_buy_base", "taker_buy_quote", "ignore")
KLINE_OUT_COLS = list(bulk.KLINE_COLS)  # all 12 archive columns, in archive order
METRIC_COLS = [
    "create_time",
    "symbol",
    "sum_open_interest",
    "sum_open_interest_value",
    "count_toptrader_long_short_ratio",
    "sum_toptrader_long_short_ratio",
    "count_long_short_ratio",
    "sum_taker_long_short_vol_ratio",
]
METRIC_VALUE_COLS = METRIC_COLS[2:]
_DAY_RE = re.compile(r"-metrics-(\d{4})-(\d{2})-(\d{2})\.zip$")


class ExportError(RuntimeError):
    """Deterministic problem of the data (the file is what it is): the symbol / kind is discarded with a reason."""


class TransientError(RuntimeError):
    """Download problem (retries exhausted, checksum mismatch): the symbol is NOT recorded, a rerun retries it."""


class Discard(Exception):
    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}")
        self.reason, self.detail = reason, detail


def log(msg: str) -> None:
    print(f"[datakit {datetime.now(timezone.utc):%H:%M:%S}] {msg}", file=sys.stderr, flush=True)


# ── provenance ──────────────────────────────────────────────────────────────────────────────────────
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def script_hashes() -> Dict[str, Any]:
    root = L.BACKEND
    deps = {
        p: sha256_file(root / p)
        for p in (
            "crypto/bulk.py",
            "crypto/holdout.py",
            "crypto/holdout_freeze.json",
            "crypto/tradfi_map.json",
            "research/datakit/layout.py",
            "research/datakit/loader.py",
        )
    }
    return {"export_py_sha256": sha256_file(SCRIPT), "dependencies_sha256": deps}


def git_commit() -> Optional[str]:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=L.BACKEND, capture_output=True, text=True, timeout=10, check=True
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _versions() -> Dict[str, str]:
    import pyarrow

    return {"pyarrow": pyarrow.__version__, "pandas": pd.__version__, "numpy": np.__version__}


# ── guards ──────────────────────────────────────────────────────────────────────────────────────────
def check_clean(times_ms: np.ndarray, what: str, today: Optional[date]) -> None:
    """Every parsed timestamp must precede the holdout. HoldoutViolation is never caught in this module."""
    if times_ms.size and int(times_ms.max()) >= holdout.holdout_start_ms(today):
        raise holdout.HoldoutViolation(f"{what}: timestamp {int(times_ms.max())} ms is inside the holdout")


def period_months(today: Optional[date]) -> List[str]:
    """'YYYY-MM' of every monthly file that may be downloaded: 2020-01 .. 2026-07 (the guard decides the end)."""
    months = holdout.allowed_months(L.PERIOD_START, today)
    if not months or months[-1] != L.LAST_MONTH:
        raise ExportError(
            f"the holdout guard allows months up to {months[-1] if months else None}, the export is defined up to "
            f"{L.LAST_MONTH}: refusing (crypto/holdout_freeze.json or the clock changed)"
        )
    return months


# ── parsing (all columns; the stock parsers of crypto.bulk drop the taker volumes and the NaN rows) ──
def _ms_utc(series: pd.Series) -> np.ndarray:
    dt = pd.to_datetime(series, utc=True)
    return ((dt - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(milliseconds=1)).to_numpy(dtype=np.int64)


def parse_klines_full(data: bytes, *, what: str) -> pd.DataFrame:
    df = bulk._read_csv_bytes(data, bulk.KLINE_COLS)
    missing = set(bulk.KLINE_COLS) - set(df.columns)
    if missing:
        raise ExportError(f"{what}: kline columns missing: {sorted(missing)}")
    out = pd.DataFrame(index=df.index)
    out["open_time"] = bulk.normalize_epoch_ms(df["open_time"].to_numpy(), what=what, column="open_time")
    out["close_time"] = bulk.normalize_epoch_ms(df["close_time"].to_numpy(), what=what, column="close_time")
    for c in FLOAT_KLINE:
        out[c] = pd.to_numeric(df[c], errors="raise").astype("float64")
    out["count"] = pd.to_numeric(df["count"], errors="raise").astype("int64")
    return out[KLINE_OUT_COLS]


def parse_funding_full(data: bytes, *, what: str) -> pd.DataFrame:
    df = bulk._read_csv_bytes(data, bulk.FUNDING_COLS)
    if "calc_time" not in df.columns or "last_funding_rate" not in df.columns:
        raise ExportError(f"{what}: funding columns missing (found {list(df.columns)})")
    out = pd.DataFrame(index=df.index)
    out["calc_time"] = bulk.normalize_epoch_ms(df["calc_time"].to_numpy(), what=what, column="calc_time")
    interval = df["funding_interval_hours"] if "funding_interval_hours" in df.columns else np.nan
    out["funding_interval_hours"] = pd.to_numeric(interval, errors="coerce").astype("float64")
    out["last_funding_rate"] = pd.to_numeric(df["last_funding_rate"], errors="coerce").astype("float64")
    return out


def parse_metrics_day(data: bytes, *, what: str) -> Tuple[pd.DataFrame, Dict[str, int]]:
    """One daily metrics zip (5-minute snapshots, textual `create_time`) -> hourly rows (last snapshot of the hour)."""
    df = bulk._read_csv_bytes(data, METRIC_COLS)
    missing = set(METRIC_COLS) - set(df.columns)
    if missing:
        raise ExportError(f"{what}: metrics columns missing: {sorted(missing)}")
    ts = bulk.normalize_epoch_ms(_ms_utc(df["create_time"]), what=what, column="create_time")
    work = pd.DataFrame({"ts": ts})
    for c in METRIC_VALUE_COLS:
        work[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")
    work = work.sort_values("ts", kind="stable")
    dup_t = int(work.duplicated("ts").sum())
    dup_full = int(work.duplicated().sum())
    work = work.drop_duplicates("ts", keep="first")
    work["open_time"] = work["ts"] // L.HOUR_MS * L.HOUR_MS
    n_obs = work.groupby("open_time").size()
    last = work.drop_duplicates("open_time", keep="last").copy()
    last["n_obs"] = last["open_time"].map(n_obs).astype("int64")
    out = last[["open_time", "n_obs"] + METRIC_VALUE_COLS].reset_index(drop=True)
    return out, {"duplicates_dropped": dup_t, "duplicates_conflicting": dup_t - dup_full, "raw_rows": int(len(df))}


# ── series helpers ──────────────────────────────────────────────────────────────────────────────────
def dedupe(df: pd.DataFrame, tcol: str) -> Tuple[pd.DataFrame, Dict[str, int]]:
    df = df.sort_values(tcol, kind="stable")
    dup_t = int(df.duplicated(tcol).sum())
    dup_full = int(df.duplicated().sum())
    return df.drop_duplicates(tcol, keep="first").reset_index(drop=True), {
        "duplicates_dropped": dup_t,
        "duplicates_conflicting": dup_t - dup_full,
    }


def hourly_gaps(t: np.ndarray) -> Tuple[List[List[int]], int]:
    """([[first_missing_open_ms, n_missing_bars], ...] between consecutive bars, number of off-grid bars)."""
    t = np.asarray(t, dtype=np.int64)
    off = int((t % L.HOUR_MS != 0).sum())
    d = np.diff(t)
    idx = np.nonzero(d > L.HOUR_MS)[0]
    return [[int(t[i] + L.HOUR_MS), int(-(-int(d[i]) // L.HOUR_MS) - 1)] for i in idx], off


def _write_parquet(path: Path, df: pd.DataFrame) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    table = pa.Table.from_pandas(df, preserve_index=False).replace_schema_metadata(None)  # bytes independent of pandas
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    # lossless and ~25% smaller than plain zstd: delta for the int64 columns, byte-stream-split for the float64 ones
    enc = {f.name: "DELTA_BINARY_PACKED" if str(f.type) == "int64" else "BYTE_STREAM_SPLIT" for f in table.schema}
    pq.write_table(table, tmp, compression="zstd", compression_level=19, use_dictionary=False, column_encoding=enc)
    n = pq.read_metadata(tmp).num_rows
    if n != len(df):
        tmp.unlink(missing_ok=True)
        raise ExportError(f"{path}: wrote {n} rows, expected {len(df)}")
    size = tmp.stat().st_size
    if size > L.MAX_FILE_BYTES:
        tmp.unlink(missing_ok=True)
        raise ExportError(f"{path}: {size} bytes > {L.MAX_FILE_BYTES} (split further)")
    tmp.replace(path)


def write_years(
    out_dir: Path, kind: str, symbol: str, df: pd.DataFrame, source_of_year: Callable[[int], Dict[str, Any]]
) -> List[Dict[str, Any]]:
    tcol = L.TIME_COLUMN[kind]
    years = pd.to_datetime(df[tcol], unit="ms", utc=True).dt.year.to_numpy()
    files = []
    for y in sorted(set(int(v) for v in years)):
        part = df[years == y].reset_index(drop=True)
        rel = L.rel_path(kind, symbol, y)
        _write_parquet(out_dir / rel, part)
        files.append(
            {
                "path": rel,
                "year": y,
                "rows": int(len(part)),
                "first_ts": int(part[tcol].iloc[0]),
                "last_ts": int(part[tcol].iloc[-1]),
                "source": source_of_year(y),
            }
        )
    return files


def _fetch(client: bulk.BulkClient, key: str) -> Optional[bytes]:
    try:
        return client.fetch(key)  # sha256 checked against the sibling .CHECKSUM; zip cached
    except bulk.BulkError as exc:
        raise TransientError(f"{key}: {exc}") from exc


def error_code(exc: BaseException) -> str:
    if isinstance(exc, bulk.BulkTimestampError):
        return "bad_timestamp"
    return "malformed_file"


PARSE_ERRORS = (
    bulk.BulkTimestampError,
    ExportError,
    bulk.BulkError,  # crypto.bulk parsers: zip without exactly one CSV (network errors are wrapped earlier)
    zipfile.BadZipFile,
    pd.errors.ParserError,
    pd.errors.EmptyDataError,
    ValueError,
    KeyError,
)


# ── one monthly kind of one symbol ───────────────────────────────────────────────────────────────────
def export_monthly_kind(
    client: bulk.BulkClient,
    out_dir: Path,
    kind: str,
    symbol: str,
    month_keys: Dict[str, str],
    *,
    today: Optional[date],
    min_rows: int = 0,
) -> Dict[str, Any]:
    """Download + parse + year-split + write the monthly files of one (kind, symbol). Returns its record."""
    tcol = L.TIME_COLUMN[kind]
    parse = parse_funding_full if kind == L.FUNDING else parse_klines_full
    frames, used, missing_zips = [], {}, []
    for month in sorted(month_keys):
        if not holdout.is_allowed_month(month, today):
            raise holdout.HoldoutViolation(f"{kind} {symbol} {month}: month is in the holdout")
        key = month_keys[month]
        data = _fetch(client, key)
        if data is None:
            missing_zips.append(key)
            continue
        try:
            df = parse(data, what=f"{kind}:{symbol}:{month} [{key}]")
        except PARSE_ERRORS as exc:
            raise Discard(error_code(exc), f"{type(exc).__name__}: {exc}"[:300]) from exc
        check_clean(df[tcol].to_numpy(), f"{kind}:{symbol}:{month}", today)
        frames.append(df)
        used[month] = key
    if not frames:
        raise Discard("no_files", f"{kind}: none of {len(month_keys)} listed zips could be fetched")
    df, dup = dedupe(pd.concat(frames, ignore_index=True), tcol)
    if int(df[tcol].iloc[0]) < L.PERIODS["discovery"][0]:
        raise ExportError(f"{kind}:{symbol}: row before {L.PERIOD_START}")
    if kind == L.KLINE_PERP and len(df) < min_rows:
        raise Discard("lt_6_months", f"{len(df)} hourly klines in the period (< {min_rows})")
    rec: Dict[str, Any] = {"rows": int(len(df)), "missing_zips": missing_zips, **dup}
    if kind != L.FUNDING:
        gaps, off = hourly_gaps(df[tcol].to_numpy())
        rec.update(gaps=gaps, missing_bars=int(sum(g[1] for g in gaps)), off_grid_rows=off)
    else:
        rec["interval_hours_seen"] = sorted(float(x) for x in df["funding_interval_hours"].dropna().unique())
        rec["nan_interval_rows"] = int(df["funding_interval_hours"].isna().sum())
        rec["nan_rate_rows"] = int(df["last_funding_rate"].isna().sum())

    def src(year: int) -> Dict[str, Any]:
        return {"keys": [k for m, k in sorted(used.items()) if m.startswith(f"{year:04d}-")]}

    rec["files"] = write_years(out_dir, kind, symbol, df, src)
    rec["first_ts"], rec["last_ts"] = rec["files"][0]["first_ts"], rec["files"][-1]["last_ts"]
    return rec


def month_keys_of(client: bulk.BulkClient, prefix: str, key_of: Callable[[str], str], months: Sequence[str]):
    listed = set(bulk.months_from_keys(client.list_keys(prefix)))
    return {m: key_of(m) for m in months if m in listed}


def spot_candidates(sym: str) -> List[str]:
    out = [sym]
    if sym.startswith("1000") and len(sym) > 4:
        out.append(sym[4:])  # 1000SHIBUSDT -> SHIBUSDT: recorded, NOT validated (see crypto/f1/data.py::load_spot)
    return out


# ── discovery of the universe ─────────────────────────────────────────────────────────────────────────
def classify(name: str) -> Optional[Tuple[str, str]]:
    """(reason, detail) when a directory of the UM archive is not a USDT-quoted perpetual, else None."""
    if "_" in name:
        return "delivery_contract", "dated futures (name contains '_')"
    if not name.endswith("USDT"):
        return "non_usdt_quote", "quote asset is not USDT (or a settled/renamed contract)"
    return None


def discover(
    client: bulk.BulkClient, months: Sequence[str], workers: int, only: Optional[Sequence[str]] = None
) -> Dict[str, Any]:
    names = sorted(p.rstrip("/").split("/")[-1] for p in client.list_prefixes("data/futures/um/monthly/klines/"))
    if only:
        names = [n for n in names if n in set(only)]
    discards, candidates = [], {}
    todo = []
    for n in names:
        c = classify(n)
        if c:
            discards.append({"symbol": n, "scope": "symbol", "reason": c[0], "detail": c[1]})
        else:
            todo.append(n)

    def one(sym: str):
        return sym, month_keys_of(
            client,
            f"data/futures/um/monthly/klines/{sym}/1h/",
            lambda m: bulk.kline_key("usdm", sym, "1h", m),
            months,
        )

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for sym, mk in ex.map(one, todo):
            if not mk:
                discards.append(
                    {"symbol": sym, "scope": "symbol", "reason": "no_klines_in_period", "detail": "no 1h monthly file"}
                )
            elif len(mk) < 6:
                discards.append(
                    {"symbol": sym, "scope": "symbol", "reason": "lt_6_months", "detail": f"{len(mk)} monthly files"}
                )
            else:
                candidates[sym] = sorted(mk)
    return {
        "listed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "n_listed_directories": len(names),
        "candidates": candidates,
        "discards": sorted(discards, key=lambda d: d["symbol"]),
    }


# ── per symbol (phase A) ───────────────────────────────────────────────────────────────────────────────
def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, sort_keys=True, indent=1), encoding="utf-8")
    tmp.replace(path)


def process_symbol(
    client: bulk.BulkClient, out_dir: Path, state_dir: Path, sym: str, months: Sequence[str], today: Optional[date]
) -> Dict[str, Any]:
    """Phase A for one symbol; writes its sidecar (status kept | discarded) and returns it."""
    base: Dict[str, Any] = {"symbol": sym, "script_sha256": sha256_file(SCRIPT), "kinds": {}, "kind_discards": []}
    perp_keys = month_keys_of(
        client, f"data/futures/um/monthly/klines/{sym}/1h/", lambda m: bulk.kline_key("usdm", sym, "1h", m), months
    )
    try:
        perp = export_monthly_kind(
            client, out_dir, L.KLINE_PERP, sym, perp_keys, today=today, min_rows=L.MIN_HOURLY_ROWS
        )
    except Discard as d:
        rec = {**base, "status": "discarded", "reason": d.reason, "detail": d.detail}
        _write_json(state_dir / "symbols" / f"{sym}.json", rec)
        return rec
    base["kinds"][L.KLINE_PERP] = perp

    spot_done = False
    for cand in spot_candidates(sym):
        keys = month_keys_of(
            client,
            f"data/spot/monthly/klines/{cand}/1h/",
            lambda m, c=cand: bulk.kline_key("spot", c, "1h", m),
            months,
        )
        if not keys:
            continue
        try:
            base["kinds"][L.KLINE_SPOT] = {
                **export_monthly_kind(client, out_dir, L.KLINE_SPOT, sym, keys, today=today),
                "spot_symbol": cand,
            }
            spot_done = True
        except Discard as d:
            base["kind_discards"].append(
                {"symbol": sym, "scope": L.KLINE_SPOT, "reason": d.reason, "detail": d.detail, "spot_symbol": cand}
            )
        break
    if not spot_done and not base["kind_discards"]:
        base["kinds"][L.KLINE_SPOT] = None  # no spot twin in the archive for the period

    fkeys = month_keys_of(
        client, f"data/futures/um/monthly/fundingRate/{sym}/", lambda m: bulk.funding_key(sym, m), months
    )
    if fkeys:
        try:
            base["kinds"][L.FUNDING] = export_monthly_kind(client, out_dir, L.FUNDING, sym, fkeys, today=today)
        except Discard as d:
            base["kind_discards"].append({"symbol": sym, "scope": L.FUNDING, "reason": d.reason, "detail": d.detail})
    else:
        base["kinds"][L.FUNDING] = None
    rec = {**base, "status": "kept"}
    _write_json(state_dir / "symbols" / f"{sym}.json", rec)
    return rec


def _sidecar_ok(path: Path) -> Optional[Dict[str, Any]]:
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if rec.get("script_sha256") != sha256_file(SCRIPT) or rec.get("failures"):
        return None
    return rec


def run_phase_a(
    client: bulk.BulkClient,
    out_dir: Path,
    state_dir: Path,
    *,
    today: Optional[date],
    workers: int,
    only: Optional[Sequence[str]] = None,
    rediscover: bool = False,
) -> List[Dict[str, Any]]:
    """Returns the list of transient failures (empty = phase A complete)."""
    months = period_months(today)
    holdout.assert_window(L.PERIODS["discovery"][0], L.PERIODS["validation"][1], what="datakit export", today=today)
    dpath = state_dir / "discovery.json"
    if dpath.exists() and not rediscover and not only:
        disc = json.loads(dpath.read_text(encoding="utf-8"))
    else:
        disc = discover(client, months, workers, only)
        _write_json(dpath, disc)
    cands = disc["candidates"]
    log(f"phase A: {len(cands)} candidates, {len(disc['discards'])} discarded at listing, {len(months)} months")
    todo = [s for s in sorted(cands) if _sidecar_ok(state_dir / "symbols" / f"{s}.json") is None]
    log(f"phase A: {len(cands) - len(todo)} symbols already done, {len(todo)} to go")
    failures: List[Dict[str, Any]] = []
    lock, n_done = threading.Lock(), [0]

    def one(sym: str):
        try:
            rec = process_symbol(client, out_dir, state_dir, sym, months, today)
        except (TransientError, ExportError) as exc:  # isolated; HoldoutViolation is deliberately not caught
            return {"symbol": sym, "scope": "symbol", "error": f"{type(exc).__name__}: {exc}"[:400]}
        with lock:
            n_done[0] += 1
            if n_done[0] % 25 == 0:
                log(f"phase A: {n_done[0]}/{len(todo)} ({sym}: {rec['status']})")
        return None

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for f in ex.map(one, todo):
            if f:
                failures.append(f)
    _write_json(state_dir / "phase_a_failures.json", failures)
    return failures


# ── phase B ────────────────────────────────────────────────────────────────────────────────────────────
def select_top_symbols(out_dir: Path, symbols: Sequence[str], n: int, min_days: int) -> Dict[str, Any]:
    """Top-n by median daily quote volume over the DISCOVERY period, read through the loader (discovery rows only)."""
    from . import loader

    rows = {}
    for s in sorted(symbols):
        df = loader.load(L.KLINE_PERP, symbols=[s], period="discovery", root=out_dir)
        if df.empty:
            continue
        day = df["open_time"] // (24 * L.HOUR_MS)
        g = df.groupby(day).agg(q=("quote_volume", "sum"), n=("open_time", "size"))
        full = g[g["n"] == 24]["q"]
        if len(full) >= min_days:
            rows[s] = {"median_daily_quote_volume": float(full.median()), "full_days": int(len(full))}
    ranked = sorted(rows, key=lambda s: (-rows[s]["median_daily_quote_volume"], s))
    top = ranked[:n]
    return {
        "criterion": (
            f"top {n} perpetuals by MEDIAN over UTC days of the daily sum of 1h quote_volume, computed on the "
            f"discovery period [{L.PERIOD_START}, {L.DISCOVERY_END}) only (via loader.load(period='discovery')); only "
            f"days with all 24 bars count; symbols need >= {min_days} such days; ties broken by symbol name. No "
            "return-based quantity is used."
        ),
        "n_requested": n,
        "min_full_days": min_days,
        "n_eligible": len(rows),
        "symbols": top,
        "values": {s: rows[s] for s in top},
    }


def export_metrics_symbol(
    client: bulk.BulkClient, out_dir: Path, state_dir: Path, sym: str, *, today: Optional[date], workers: int
) -> Dict[str, Any]:
    prefix = f"data/futures/um/daily/metrics/{sym}/"
    days: Dict[str, str] = {}
    for k in client.list_keys(prefix):
        m = _DAY_RE.search(k)
        if not m or k.endswith(".CHECKSUM"):
            continue
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d < L.PERIOD_START or d >= L.CUTOFF:  # decided BEFORE any request: no day on/after the cut-off is fetched
            continue
        if not holdout.is_allowed_month(f"{d.year:04d}-{d.month:02d}", today):
            raise holdout.HoldoutViolation(f"metrics {sym} {d}: day is in the holdout")
        days[d.isoformat()] = k
    failures: List[Dict[str, str]] = []

    def one(item):
        day, key = item
        try:
            data = _fetch(client, key)
            if data is None:
                return day, None, {"missing": True}
            try:
                return day, parse_metrics_day(data, what=f"metrics:{sym}:{day} [{key}]"), None
            except PARSE_ERRORS as exc:
                return day, None, {"error": f"{error_code(exc)}: {type(exc).__name__}: {exc}"[:300]}
        except TransientError as exc:
            return day, None, {"error": f"download_failed: {exc}"[:300]}

    frames, dup, raw, missing_days = [], 0, 0, []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for day, res, err in ex.map(one, sorted(days.items())):
            if err and err.get("missing"):
                missing_days.append(day)
            elif err:
                failures.append({"day": day, "key": days[day], **err})
            else:
                df, st = res
                check_clean(df["open_time"].to_numpy(), f"metrics:{sym}:{day}", today)
                frames.append(df)
                dup += st["duplicates_dropped"]
                raw += st["raw_rows"]
    rec: Dict[str, Any] = {
        "symbol": sym,
        "script_sha256": sha256_file(SCRIPT),
        "failures": failures,
        "missing_days": missing_days,
        "days_listed": len(days),
        "duplicates_dropped": dup,
        "raw_rows": raw,
        "files": [],
    }
    if frames:
        df, _ = dedupe(pd.concat(frames, ignore_index=True), "open_time")
        key_tpl = f"{prefix}{sym}-metrics-{{date}}.zip"

        def src(year: int) -> Dict[str, Any]:
            ds = sorted(d for d in days if d.startswith(f"{year:04d}-") and d not in missing_days)
            return {
                "key_template": key_tpl,
                "days": len(ds),
                "first_day": ds[0] if ds else None,
                "last_day": ds[-1] if ds else None,
            }

        rec["files"] = write_years(out_dir, L.METRICS, sym, df, src)
        rec["rows"] = int(len(df))
        rec["first_ts"], rec["last_ts"] = rec["files"][0]["first_ts"], rec["files"][-1]["last_ts"]
    _write_json(state_dir / "metrics" / f"{sym}.json", rec)
    return rec


def run_phase_b(
    client: bulk.BulkClient, out_dir: Path, state_dir: Path, *, today: Optional[date], workers: int, top_n: int
) -> List[Dict[str, Any]]:
    man = json.loads((out_dir / "MANIFEST.json").read_text(encoding="utf-8"))
    if not man.get("phases", {}).get("A", {}).get("closed"):
        raise ExportError("phase A is not closed (see MANIFEST.json phases.A): phase B is not started")
    spath = state_dir / "phase_b_selection.json"
    if spath.exists():
        sel = json.loads(spath.read_text(encoding="utf-8"))
    else:
        sel = select_top_symbols(out_dir, sorted(man["symbols"]), top_n, min_days=180)
        _write_json(spath, sel)
    log(f"phase B: {len(sel['symbols'])} symbols selected (eligible {sel['n_eligible']})")
    failures: List[Dict[str, Any]] = []
    for i, sym in enumerate(sel["symbols"], 1):
        if _sidecar_ok(state_dir / "metrics" / f"{sym}.json"):
            continue
        rec = export_metrics_symbol(client, out_dir, state_dir, sym, today=today, workers=workers)
        failures += [{"symbol": sym, **f} for f in rec["failures"]]
        log(f"phase B: {i}/{len(sel['symbols'])} {sym}: {rec.get('rows', 0)} rows, {len(rec['failures'])} failed days")
    return failures


# ── universe.csv + MANIFEST.json ─────────────────────────────────────────────────────────────────────────
def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def assemble(out_dir: Path, state_dir: Path, *, today: Optional[date], argv: Sequence[str]) -> Dict[str, Any]:
    """Writes universe.csv, README.md and MANIFEST.json from the sidecars; returns the manifest."""
    out_dir.mkdir(parents=True, exist_ok=True)
    disc = json.loads((state_dir / "discovery.json").read_text(encoding="utf-8"))
    sidecars = {}
    for p in sorted((state_dir / "symbols").glob("*.json")):
        rec = _sidecar_ok(p)
        if rec and rec["symbol"] in disc["candidates"]:
            sidecars[rec["symbol"]] = rec
    kept = {s: r for s, r in sidecars.items() if r["status"] == "kept"}
    discards = list(disc["discards"])
    for s, r in sorted(sidecars.items()):
        if r["status"] == "discarded":
            discards.append({"symbol": s, "scope": "symbol", "reason": r["reason"], "detail": r["detail"]})
        discards += r.get("kind_discards", [])
    missing_symbols = sorted(set(disc["candidates"]) - set(sidecars))

    tmap = tradfi_map.load()
    delisted_before = L.day_ms(L.DELISTED_BEFORE)
    with open(out_dir / "universe.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["symbol", "first_ts", "last_ts", "delisted", "tradfi", "tradfi_underlying", "tradfi_confirmed"])
        for s in sorted(kept):
            perp = kept[s]["kinds"][L.KLINE_PERP]
            u = tmap.get(s)
            w.writerow(
                [
                    s,
                    _iso(perp["first_ts"]),
                    _iso(perp["last_ts"]),
                    str(perp["last_ts"] < delisted_before).lower(),
                    str(u is not None).lower(),
                    u.symbol if u else "",
                    str(bool(u and u.confirmed)).lower(),
                ]
            )
    n_delisted = sum(r["kinds"][L.KLINE_PERP]["last_ts"] < delisted_before for r in kept.values())

    files: List[Dict[str, Any]] = []
    symbols_meta: Dict[str, Any] = {}

    def add_file(kind: str, sym: str, f: Dict[str, Any]) -> None:
        p = out_dir / f["path"]
        files.append({"kind": kind, "symbol": sym, **f, "bytes": p.stat().st_size, "sha256": sha256_file(p)})

    for s, r in sorted(kept.items()):
        meta: Dict[str, Any] = {}
        for kind, rec in r["kinds"].items():
            if rec is None:
                meta[kind] = None
                continue
            for f in rec["files"]:
                add_file(kind, s, f)
            meta[kind] = {k: v for k, v in rec.items() if k != "files"}
        symbols_meta[s] = meta

    phase_b: Dict[str, Any] = {"closed": False}
    spath = state_dir / "phase_b_selection.json"
    metrics_failures: List[Dict[str, Any]] = []
    if spath.exists():
        sel = json.loads(spath.read_text(encoding="utf-8"))
        done = []
        for s in sel["symbols"]:
            r = _sidecar_ok(state_dir / "metrics" / f"{s}.json") or _read_failed_metrics(state_dir, s)
            if not r:
                continue
            done.append(s)
            for f in r["files"]:
                add_file(L.METRICS, s, f)
            symbols_meta[s][L.METRICS] = {k: v for k, v in r.items() if k not in ("files", "script_sha256")}
            metrics_failures += [{"symbol": s, **f} for f in r["failures"]]
        phase_b = {
            "closed": len(done) == len(sel["symbols"]),
            "selection": sel,
            "n_done": len(done),
            "failed_days": metrics_failures,
            "aggregation": (
                "daily 5-minute snapshots -> one row per UTC hour: open_time = floor(create_time, 1h) in ms; every "
                "value column is the LAST snapshot of the hour (rows sorted by create_time, exact duplicates of "
                "create_time dropped, first kept); n_obs = snapshots in the hour. Whether a snapshot stamped t "
                "describes t or the window ending at t is NOT verified: a strictly causal consumer shifts by one bar."
            ),
        }
    files.sort(key=lambda f: f["path"])
    by_reason: Dict[str, int] = {}
    for d in discards:
        by_reason[f"{d['scope']}:{d['reason']}"] = by_reason.get(f"{d['scope']}:{d['reason']}", 0) + 1
    a_closed = not missing_symbols
    manifest = {
        "schema": L.SCHEMA,
        "dataset": L.DATASET,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "regeneration_command": "cd backend && ../venv/bin/python -m research.datakit.export " + " ".join(argv),
        "script": script_hashes(),
        "versions": _versions(),
        "source": {
            "base_url": L.BASE_URL,
            "note": "source keys are relative to base_url; every zip was verified against its .CHECKSUM (sha256)",
        },
        "cutoff": {
            "period_start": L.PERIOD_START.isoformat(),
            "cutoff_exclusive": L.CUTOFF.isoformat(),
            "last_monthly_file": L.LAST_MONTH,
            "holdout_start_effective": holdout.holdout_start(today).isoformat(),
            "windows_ms": {k: list(v) for k, v in L.PERIODS.items()},
        },
        "universe": {
            "rule": (
                "USDⓈ-M perpetuals (data/futures/um) whose name ends in USDT without '_', with >= "
                f"{L.MIN_HOURLY_ROWS} hourly 1h klines (6 x 30 days) in [{L.PERIOD_START}, {L.CUTOFF}); delisted "
                "symbols included; no return-based criterion"
            ),
            "delisted_definition": (
                f"last 1h perp bar opens before {L.DELISTED_BEFORE} (computed on period data only; a symbol delisted "
                "on/after the cut-off is NOT flagged, the archive after the cut-off is not consulted)"
            ),
            "n_listed_directories": disc["n_listed_directories"],
            "n_symbols": len(kept),
            "n_active": len(kept) - n_delisted,
            "n_delisted": n_delisted,
            "n_with_spot": sum(1 for r in kept.values() if r["kinds"].get(L.KLINE_SPOT)),
            "n_with_funding": sum(1 for r in kept.values() if r["kinds"].get(L.FUNDING)),
            "n_tradfi": sum(1 for s in kept if s in tmap),
            "listed_at": disc["listed_at"],
        },
        "discarded": discards,
        "discard_counts": dict(sorted(by_reason.items())),
        "phases": {
            "A": {"closed": a_closed, "symbols_not_done": missing_symbols},
            "B": phase_b,
        },
        "totals": {
            "files": len(files),
            "bytes": int(sum(f["bytes"] for f in files)),
            "rows": int(sum(f["rows"] for f in files)),
            "max_file_bytes": int(max((f["bytes"] for f in files), default=0)),
        },
        "symbols": symbols_meta,
        "files": files,
    }
    over = [f["path"] for f in files if f["bytes"] > L.MAX_FILE_BYTES]
    if over:
        raise ExportError(f"files above {L.MAX_FILE_BYTES} bytes: {over[:5]}")
    (out_dir / "README.md").write_text(README, encoding="utf-8")
    _write_json(out_dir / "MANIFEST.json", manifest)
    return manifest


def _read_failed_metrics(state_dir: Path, sym: str) -> Optional[Dict[str, Any]]:
    """A metrics sidecar with recorded failed days (kept, declared) — only if written by the current script."""
    try:
        rec = json.loads((state_dir / "metrics" / f"{sym}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return rec if rec.get("script_sha256") == sha256_file(SCRIPT) else None


README = """# explore_v1 — frozen exploratory dataset (public data.binance.vision, USDⓈ-M perpetuals)

Period 2020-01-01 <= t < 2026-08-01 (UTC). Nothing dated 2026-08 or later was downloaded.
Layout: `<kind>/<SYMBOL>/<YEAR>.parquet` for kind in `klines_perp`, `klines_spot`, `funding`, `metrics`;
`universe.csv`; `MANIFEST.json` (sha256, rows, first/last timestamp in ms, source keys, discards, hourly gaps).
Times are int64 ms (UTC); floats are float64; no file is above 90 MB. This folder is never overwritten:
a new version is a new folder.

Read it ONLY through `research.datakit.loader.load(kind, symbols, period)` of the stochastic-manifold-engine repo:
`period="discovery"` = 2020-01-01 <= t < 2025-01-01; `period="validation"` = 2025-01-01 <= t < 2026-08-01 and needs the
`trial_id` of a frozen trial of research/registry.py (every access is logged there).
"""


# ── CLI ──────────────────────────────────────────────────────────────────────────────────────────────────
def main(argv: Optional[Sequence[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(prog="python -m research.datakit.export", description=__doc__.split("\n\n")[0])
    ap.add_argument("--phase", choices=["A", "B", "all"], default="all")
    ap.add_argument("--out", type=Path, default=L.DEFAULT_OUT)
    ap.add_argument("--cache", type=Path, default=L.DEFAULT_CACHE)
    ap.add_argument("--workers", type=int, default=6, help="parallel symbols (A); days in B (<= 8)")
    ap.add_argument("--top-n", type=int, default=60)
    ap.add_argument("--symbols", nargs="*", help="development subset of the universe (use another --out)")
    ap.add_argument("--rediscover", action="store_true", help="list the archive again (default: reuse discovery.json)")
    ap.add_argument("--today", type=date.fromisoformat, default=None, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.phase in ("B", "all") and args.workers > 8:
        ap.error("--workers must be <= 8 (moderate parallelism towards the archive)")
    out_dir = args.out.resolve()
    state_dir = out_dir.parent / f"{out_dir.name}.state"
    out_dir.mkdir(parents=True, exist_ok=True)
    client = bulk.BulkClient(cache_dir=args.cache, retries=3)
    rc = 0
    try:
        if args.phase in ("A", "all"):
            failures = run_phase_a(
                client, out_dir, state_dir, today=args.today, workers=args.workers, only=args.symbols,
                rediscover=args.rediscover,
            )
            man = assemble(out_dir, state_dir, today=args.today, argv=argv)
            log(f"phase A: manifest written, closed={man['phases']['A']['closed']}, failures={len(failures)}")
            for f in failures[:20]:
                log(f"  FAILED {f['symbol']}: {f['error']}")
            if failures or not man["phases"]["A"]["closed"]:
                log("phase A is NOT closed: rerun the same command (resumable) — phase B not started")
                return 1
        if args.phase in ("B", "all"):
            bclient = bulk.BulkClient(retries=2)  # "retry once": 2 attempts per request, no cache for ~100k tiny zips
            try:
                failures = run_phase_b(
                    bclient, out_dir, state_dir, today=args.today, workers=min(8, args.workers), top_n=args.top_n
                )
            finally:
                bclient.close()
            man = assemble(out_dir, state_dir, today=args.today, argv=argv)
            log(f"phase B: closed={man['phases']['B']['closed']}, failed days={len(failures)} (declared in manifest)")
        mpath = out_dir / "MANIFEST.json"
        log(f"MANIFEST sha256 {sha256_file(mpath)}")
    finally:
        client.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
