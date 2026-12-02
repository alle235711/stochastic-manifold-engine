"""
research/datakit/hyperliquid_archive/ingest.py — validate, de-duplicate and hash the data ALREADY on the user's machine;
`verify` it against a fresh public download.

    python -m research.datakit.hyperliquid_archive.ingest ingest [--hl-dir D] [--bulk-dir D]
    python -m research.datakit.hyperliquid_archive.ingest verify [--hl-dir D] [--sample 12] [--seed 20261202]

Default folders (relative to backend/):
    data/crypto/hyperliquid/oct2025_stress/        candles_4h/<COIN>.json, funding_1h/<COIN>.json, manifest.json
    data/crypto/bulk_cache/data/futures/um/monthly/   klines/<SYM>/<interval>/<SYM>-<interval>-YYYY-MM.zip,
    fundingRate/<SYM>/<SYM>-fundingRate-YYYY-MM.zip

* A folder that does not exist (the cloud sandbox) is reported as `absent`; the exit code stays 0 and nothing else is
  touched.
* Date guard: a monthly file whose month starts on/after 2026-01-01 is never opened (decided from the file NAME); every
  timestamp
  of every opened file is checked and `PreValidationViolation` stops the run (it is never caught here).
* Duplicates: identical rows are collapsed, two rows with the same key and different content raise
  `ConflictingDuplicates`.
* Output (git-ignored, under HL_ARCHIVE_ROOT/raw/local_ingest): normalised JSON.gz for the HL files, byte copies of the
  monthly zips,
  and `MANIFEST.csv` with the sha256 of every input and output.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from crypto.bulk import normalize_epoch_ms

from . import cex, guard, hl_client
from .io_utils import (
    BACKEND,
    archive_root,
    read_json,
    sha256_bytes,
    sha256_file,
    write_bytes_atomic,
    write_json_gz_atomic,
)

DEFAULT_HL_DIR = BACKEND / "data" / "crypto" / "hyperliquid" / "oct2025_stress"
DEFAULT_BULK_DIR = BACKEND / "data" / "crypto" / "bulk_cache" / "data" / "futures" / "um" / "monthly"
CANDLE_KEYS = ("t", "T", "o", "h", "l", "c", "v", "n")
FUNDING_KEYS = ("coin", "fundingRate", "premium", "time")
FUNDING_COLS = ("calc_time", "funding_interval_hours", "last_funding_rate")


class IngestError(RuntimeError):
    pass


class SchemaError(IngestError):
    pass


class ConflictingDuplicates(IngestError):
    pass


def dedupe_rows(rows: List[dict], key: Tuple[str, ...], what: str) -> Tuple[List[dict], int]:
    """Collapse identical duplicates; two rows with the same key and different content are an error."""
    seen: Dict[tuple, dict] = {}
    dropped = 0
    for r in rows:
        k = tuple(r[c] for c in key)
        if k in seen:
            if seen[k] != r:
                raise ConflictingDuplicates(f"{what}: key {k} appears twice with different content")
            dropped += 1
        else:
            seen[k] = r
    return sorted(seen.values(), key=lambda r: tuple(r[c] for c in key)), dropped


def unwrap_rows(obj: Any) -> Any:
    """The API list as is, or the same list inside an envelope (keys "rows", "candles", "funding" or "data")."""
    if isinstance(obj, dict):
        for k in ("rows", "candles", "funding", "data"):
            if isinstance(obj.get(k), list):
                return obj[k]
    return obj


def check_rows(rows: Any, keys: Sequence[str], time_keys: Sequence[str], what: str) -> List[dict]:
    if not isinstance(rows, list):
        raise SchemaError(f"{what}: not a JSON list")
    for r in rows:
        missing = [k for k in keys if not isinstance(r, dict) or k not in r]
        if missing:
            raise SchemaError(f"{what}: row without {missing}")
    if rows:
        for tk in time_keys:
            guard.assert_pre_validation_timestamp([r[tk] for r in rows], what=f"{what}:{tk}")  # raises, never caught
    return rows


def month_of_name(name: str) -> Optional[str]:
    import re

    m = re.search(r"(\d{4}-\d{2})\.zip$", name)
    return m.group(1) if m else None


def month_allowed(month: str) -> bool:
    """A monthly file is opened only if its LAST day ends before the validation start (decided from the file NAME; a
    predicate,
    not a handler: the violation exception is never caught in this package)."""
    _first, last = cex.bybit_month_bounds(month)
    last_ms = int(pd.Timestamp(last, tz="UTC").timestamp() * 1000) + 86_399_999
    return last_ms < guard.LIMIT_MS


def ingest_hl(hl_dir: Path, out_root: Path, report: dict, manifest: List[dict]) -> None:
    rep = {
        "candles_4h": {"files": 0, "rows": 0, "duplicates_dropped": 0},
        "funding_1h": {"files": 0, "rows": 0, "duplicates_dropped": 0},
    }
    for sub, keys, tkeys, dkey, label in (
        ("candles_4h", CANDLE_KEYS, ("t", "T"), ("t",), "candles_4h"),
        ("funding_1h", FUNDING_KEYS, ("time",), ("time",), "funding_1h"),
    ):
        for p in sorted((hl_dir / sub).glob("*.json")) if (hl_dir / sub).exists() else []:
            rows = check_rows(unwrap_rows(read_json(p)), keys, tkeys, f"{sub}/{p.name}")
            rows, dup = dedupe_rows(rows, dkey, f"{sub}/{p.name}")
            coin = p.stem
            dst = out_root / "local_ingest" / "hl" / sub / f"{coin}.json.gz"
            write_json_gz_atomic(dst, {"coin": coin, "source": f"local:{sub}", "rows": rows})
            manifest += [
                {"role": "local_input", "path": str(p), "bytes": p.stat().st_size, "sha256": sha256_file(p)},
                {
                    "role": "local_ingest",
                    "path": str(dst.relative_to(out_root)),
                    "bytes": dst.stat().st_size,
                    "sha256": sha256_file(dst),
                },
            ]
            rep[label]["files"] += 1
            rep[label]["rows"] += len(rows)
            rep[label]["duplicates_dropped"] += dup
    if (hl_dir / "manifest.json").exists():
        rep["manifest_json_sha256"] = sha256_file(hl_dir / "manifest.json")
    report["hl"] = rep


def ingest_bulk(bulk_dir: Path, out_root: Path, report: dict, manifest: List[dict]) -> None:
    rep: Dict[str, Any] = {"files_opened": 0, "files_skipped_by_guard": [], "rows": 0, "duplicates_dropped": 0}
    for kind in ("klines", "fundingRate"):
        base = bulk_dir / kind
        if not base.exists():
            continue
        for p in sorted(base.rglob("*.zip")):
            month = month_of_name(p.name)
            if month is None:
                raise SchemaError(f"{p}: file name has no YYYY-MM")
            if not month_allowed(month):
                rep["files_skipped_by_guard"].append(str(p.relative_to(bulk_dir)))
                continue  # never opened
            raw = p.read_bytes()
            try:
                zipfile.ZipFile(__import__("io").BytesIO(raw)).testzip()
            except zipfile.BadZipFile as exc:
                raise SchemaError(f"{p.name}: not a valid zip") from exc
            if kind == "klines":
                df = cex.parse_binance_klines(raw, what=p.name)  # guards the whole file
                rows = len(df)
                dup = 0
            else:
                with zipfile.ZipFile(__import__("io").BytesIO(raw)) as z:
                    csv = pd.read_csv(__import__("io").BytesIO(z.read(z.namelist()[0])))
                if list(csv.columns[:3]) != list(FUNDING_COLS):
                    raise SchemaError(f"{p.name}: funding columns {list(csv.columns)}")
                ct = normalize_epoch_ms(pd.to_numeric(csv["calc_time"]).to_numpy(), what=p.name, column="calc_time")
                guard.assert_pre_validation_timestamp(ct, what=p.name)
                dup = int(len(ct) - len(np.unique(ct)))
                rows = int(len(np.unique(ct)))
            dst = out_root / "local_ingest" / "binance" / p.relative_to(bulk_dir)
            write_bytes_atomic(dst, raw)
            manifest += [
                {"role": "local_input", "path": str(p), "bytes": len(raw), "sha256": sha256_bytes(raw)},
                {
                    "role": "local_ingest",
                    "path": str(dst.relative_to(out_root)),
                    "bytes": len(raw),
                    "sha256": sha256_bytes(raw),
                },
            ]
            rep["files_opened"] += 1
            rep["rows"] += rows
            rep["duplicates_dropped"] += dup
    report["bulk"] = rep


def cmd_ingest(a: argparse.Namespace) -> int:
    out_root = archive_root() / "raw"
    report: Dict[str, Any] = {"hl_dir": str(a.hl_dir), "bulk_dir": str(a.bulk_dir)}
    manifest: List[dict] = []
    if not a.hl_dir.exists():
        report["hl"] = {"status": "absent"}
    else:
        ingest_hl(a.hl_dir, out_root, report, manifest)
    if not a.bulk_dir.exists():
        report["bulk"] = {"status": "absent"}
    else:
        ingest_bulk(a.bulk_dir, out_root, report, manifest)
    present = [k for k in ("hl", "bulk") if report[k].get("status") != "absent"]
    report["status"] = "ok" if present else "absent"
    if manifest:
        lines = ["role,path,bytes,sha256"] + [f"{m['role']},{m['path']},{m['bytes']},{m['sha256']}" for m in manifest]
        write_bytes_atomic(out_root / "local_ingest" / "MANIFEST.csv", ("\n".join(lines) + "\n").encode())
    print(json.dumps(report, indent=1, sort_keys=True))
    return 0


# ── verify ───────────────────────────────────────────────────────────────────────────────────────────────────
def stratified_sample(coins: Sequence[str], n: int, seed: int) -> List[str]:
    """The majors present first, then a seeded draw of the rest (reproducible)."""
    majors = [c for c in ("BTC", "ETH", "SOL") if c in coins]
    rest = sorted(set(coins) - set(majors))
    rng = random.Random(seed)
    rng.shuffle(rest)
    return (majors + rest)[:n]


def compare_candles(local: List[dict], fresh: List[dict]) -> dict:
    a = {r["t"]: r for r in local}
    b = {r["t"]: r for r in fresh}
    common = sorted(set(a) & set(b))
    diff = [t for t in common if any(str(a[t][k]) != str(b[t][k]) for k in ("o", "h", "l", "c", "v", "n"))]
    return {
        "local_rows": len(a),
        "fresh_rows": len(b),
        "common": len(common),
        "only_local": len(set(a) - set(b)),
        "only_fresh": len(set(b) - set(a)),
        "different": len(diff),
        "first_different_t": diff[:3],
    }


def fetch_funding_range(client: Any, coin: str, start_ms: int, end_ms: int) -> List[dict]:
    """fundingHistory pages of at most 500 rows from `start_ms` to `end_ms` (inclusive), both already before the
    validation
    start."""
    out: List[dict] = []
    cur = start_ms
    while cur <= end_ms:
        rows = client.funding(coin, cur, end_ms)
        out += rows
        if len(rows) < hl_client.FUNDING_PAGE_ROWS:
            break
        cur = int(rows[-1]["time"]) + 1
    return out


def compare_funding(local: List[dict], fresh: List[dict]) -> dict:
    a = {r["time"]: r for r in local}
    b = {r["time"]: r for r in fresh}
    common = sorted(set(a) & set(b))
    diff = [t for t in common if any(str(a[t][k]) != str(b[t][k]) for k in ("fundingRate", "premium"))]
    return {
        "local_rows": len(a),
        "fresh_rows": len(b),
        "common": len(common),
        "only_local": len(set(a) - set(b)),
        "only_fresh": len(set(b) - set(a)),
        "different": len(diff),
        "first_different_time": diff[:3],
    }


def cmd_verify(a: argparse.Namespace) -> int:
    rep: Dict[str, Any] = {"status": "ok", "hl": {}}
    cdir = a.hl_dir / "candles_4h"
    if not cdir.exists():
        print(json.dumps({"status": "absent", "hl_dir": str(a.hl_dir)}, indent=1))
        return 0
    coins = sorted(p.stem for p in cdir.glob("*.json"))
    client = hl_client.HLClient()
    for coin in stratified_sample(coins, a.sample, a.seed):
        rows = check_rows(unwrap_rows(read_json(cdir / f"{coin}.json")), CANDLE_KEYS, ("t", "T"), f"candles_4h/{coin}")
        if not rows:
            continue
        t0, t1 = min(r["t"] for r in rows), max(r["T"] for r in rows)
        try:
            fresh = client.candles(coin, "4h", t0, t1)
            rep["hl"][coin] = compare_candles(rows, fresh)
        except Exception as exc:  # network down / rate limited: reported, never fatal for the public pipeline
            rep["hl"][coin] = {"status": "unreachable", "error": type(exc).__name__}
            rep["status"] = "partial"
    fdir = a.hl_dir / "funding_1h"
    rep["funding"] = {}
    if fdir.exists():
        fcoins = sorted(p.stem for p in fdir.glob("*.json"))
        for coin in stratified_sample(fcoins, a.sample, a.seed):
            rows = check_rows(
                unwrap_rows(read_json(fdir / f"{coin}.json")), FUNDING_KEYS, ("time",), f"funding_1h/{coin}"
            )
            if not rows:
                continue
            try:
                fresh = fetch_funding_range(client, coin, min(r["time"] for r in rows), max(r["time"] for r in rows))
                rep["funding"][coin] = compare_funding(rows, fresh)
            except Exception as exc:
                rep["funding"][coin] = {"status": "unreachable", "error": type(exc).__name__}
                rep["status"] = "partial"
    rep["discrepancies"] = sum(
        v.get("different", 0) + v.get("only_local", 0) for v in list(rep["hl"].values()) + list(rep["funding"].values())
    )
    print(json.dumps(rep, indent=1, sort_keys=True))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("ingest", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--hl-dir", type=Path, default=DEFAULT_HL_DIR)
        p.add_argument("--bulk-dir", type=Path, default=DEFAULT_BULK_DIR)
        if name == "verify":
            p.add_argument("--sample", type=int, default=12)
            p.add_argument("--seed", type=int, default=20261202)
    a = ap.parse_args(argv)
    return cmd_ingest(a) if a.cmd == "ingest" else cmd_verify(a)


if __name__ == "__main__":
    sys.exit(main())
