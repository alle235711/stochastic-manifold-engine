"""Frozen dataset writer for thinbook: copies the store tree, verifies the holdout BEFORE copying, writes
MANIFEST.json (sha256 per file) and README.md. A destination folder is never overwritten (new version = new folder)."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

import pyarrow as pa
import pyarrow.parquet as pq

from .window import START_MS, assert_clean, cutoff_ms

MAX_FILE_BYTES = 90 * 1024 * 1024
TREES = ("kraken", "hyperliquid")
SOURCES = [
    "GET https://futures.kraken.com/derivatives/api/v3/instruments",
    "GET https://futures.kraken.com/derivatives/api/v4/historicalfundingrates?symbol=<PF_...>",
    "GET https://futures.kraken.com/api/charts/v1/{trade|mark|spot}/<PF_...>/{1m|1h|1d}",
    "GET https://futures.kraken.com/api/history/v3/market/<PF_...>/executions",
    "POST https://api.hyperliquid.xyz/info {type: meta | fundingHistory | candleSnapshot} (read-only queries)",
]

README = """# thinbook_v1 (frozen, public data)

Funding of thin Kraken Futures perpetuals and the same coins on Hyperliquid. Public endpoints only; no keys, no orders.
Window: {start} <= t < {cutoff} (UTC). Nothing at or after {cutoff} was ever stored: rows are cut at read time.
This folder is NEVER overwritten: a new version is a new folder. `MANIFEST.json` carries the sha256 of every file.

## Units
- All times are int64 milliseconds since the epoch, UTC. Candle `ts_ms` is the OPEN time.
- Kraken `relative_funding_rate` = fraction of notional per hour, positive = longs pay shorts. The rate stamped T is the
  average premium over [T-1h, T) divided by 8. `funding_rate_abs` = USD per contract per hour.
- Hyperliquid `funding_rate` = fraction of notional per hour; `premium` = the premium stored with the funding row.

## Layout
```
kraken/instruments.json                       perpetual (PF_) instrument metadata, with downloaded_at
kraken/funding/<SYMBOL>.parquet               ts_ms, funding_rate_abs, relative_funding_rate
kraken/candles/<spot|mark|trade>_<1m|1h|1d>/<SYMBOL>.parquet   ts_ms, open, high, low, close, volume
kraken/executions/<SYMBOL>/<YYYY-MM>.parquet  public executions (one row per fill)
hyperliquid/meta.json                         universe metadata, with downloaded_at
hyperliquid/funding/<COIN>.parquet            ts_ms, funding_rate, premium
hyperliquid/candles/<1h|4h>/<COIN>.parquet    ts_ms, open, high, low, close, volume
```

## Executions columns
ts_ms, price, quantity, mark_price, usd_value (NaN if missing), taker_side (+1 taker bought, -1 taker sold),
taker_order_ts_ms, taker_limit_price, taker_order_qty, taker_order_type, taker_reduce_only, maker_order_ts_ms,
maker_limit_price, maker_order_qty, maker_order_type, maker_reduce_only, limit_filled. Missing numbers are NaN, missing
timestamps -1; duplicated execution uids inside a monthly slice were removed.
"""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _source_files(src_root: Path):
    for tree in TREES:
        d = src_root / tree
        if d.is_dir():
            for p in sorted(d.rglob("*")):
                if p.is_file() and p.suffix in (".parquet", ".json"):
                    yield p


def _describe(p: Path) -> dict:
    meta: dict = {"sha256": _sha256(p), "bytes": p.stat().st_size}
    if p.suffix == ".parquet":
        pf = pq.ParquetFile(p)
        meta["rows"] = pf.metadata.num_rows
        meta["columns"] = pf.schema_arrow.names
        if "ts_ms" in meta["columns"] and meta["rows"]:
            ts = pf.read(columns=["ts_ms"]).column("ts_ms").to_numpy()
            meta["first_ts"], meta["last_ts"] = _iso(int(ts.min())), _iso(int(ts.max()))
    return meta


def _copy_parquet(p: Path, out: Path) -> None:
    """Lossless re-encode for the frozen copy: byte-stream-split on the float columns (about 30 % smaller on
    1-minute prices), dictionary on the others, zstd 9. Values and schema are unchanged."""
    t = pq.read_table(p)
    floats = [f.name for f in t.schema if pa.types.is_floating(f.type)]
    others = [f.name for f in t.schema if not pa.types.is_floating(f.type)]
    pq.write_table(t, out, compression="zstd", compression_level=9, use_dictionary=others,
                   use_byte_stream_split=floats)
    back = pq.read_table(out)
    if not back.equals(t):
        raise ValueError(f"{p.name}: re-encoded copy differs from the source")
    if out.stat().st_size >= p.stat().st_size:  # index candles repeat values: the dictionary encoding is smaller
        shutil.copy2(p, out)


def export_dataset(src_root, dest_dir, *, dataset: str = "thinbook_v1",
                   extra_files: Optional[Dict[str, Path]] = None) -> dict:
    src, dest = Path(src_root), Path(dest_dir)
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError(f"{dest} exists and is not empty: a new version is a new folder")
    files = list(_source_files(src))
    if not files:
        raise FileNotFoundError(f"nothing to export under {src}")
    for p in files:  # checks first: nothing is copied if anything is wrong
        if p.stat().st_size >= MAX_FILE_BYTES:
            raise ValueError(f"{p.name}: file larger than 90 MB")
        if p.suffix == ".parquet":
            t = pq.read_table(p)
            if "ts_ms" in t.column_names:
                assert_clean(t.column("ts_ms").to_numpy(), f"export {p.relative_to(src)}")
    for name, path in (extra_files or {}).items():
        if Path(path).stat().st_size >= MAX_FILE_BYTES:
            raise ValueError(f"{name}: file larger than 90 MB")
    dest.mkdir(parents=True, exist_ok=True)
    for p in files:
        out = dest / p.relative_to(src)
        out.parent.mkdir(parents=True, exist_ok=True)
        if p.suffix == ".parquet":
            _copy_parquet(p, out)
        else:
            shutil.copy2(p, out)
    for name, path in (extra_files or {}).items():
        out = dest / name
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, out)
    cut = cutoff_ms()
    (dest / "README.md").write_text(README.format(start=_iso(START_MS), cutoff=_iso(cut)), encoding="utf-8")
    entries = {}
    for p in sorted(x for x in dest.rglob("*") if x.is_file()):
        entries[p.relative_to(dest).as_posix()] = _describe(p)
    manifest = {
        "dataset": dataset,
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cutoff_exclusive": "2026-08-01",
        "window_start": _iso(START_MS),
        "sources": SOURCES,
        "files": entries,
    }
    (dest / "MANIFEST.json").write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    return manifest


def verify_dataset(dest_dir) -> int:
    """Recompute every sha256 of MANIFEST.json; raise ValueError on a mismatch, return the number of files."""
    d = Path(dest_dir)
    manifest = json.loads((d / "MANIFEST.json").read_text(encoding="utf-8"))
    for rel, meta in manifest["files"].items():
        p = d / rel
        if not p.is_file() or _sha256(p) != meta["sha256"]:
            raise ValueError(f"{rel}: missing or sha256 mismatch")
    return len(manifest["files"])
