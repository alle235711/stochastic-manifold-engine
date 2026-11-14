"""
Export of the Kraken data actually used by the forced-flow study to a frozen, versioned folder (ffkraken_v1/).

parquet zstd, one file per (kind, symbol); a file that would reach 90 MB is split by calendar month. MANIFEST.json
lists for every file sha256, bytes, rows, first/last timestamp (ISO UTC), source endpoint and fetch date. The
instrument list and the label-check JSON are copied. A destination that already exists is NEVER overwritten (a new
version is a new folder). Holdout: every ts_ms is re-checked before anything is written.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import pyarrow as pa
import pyarrow.parquet as pq

from crypto import holdout

from .kraken import DEFAULT_ROOT, SEC_FILE

MAX_FILE_BYTES = 90 * 1024 * 1024
SPLIT_AT_BYTES = 80 * 1024 * 1024
# tree under the cache -> (kind, source endpoint)
TREES: Dict[str, tuple] = {
    "funding": ("funding", "GET /derivatives/api/v4/historicalfundingrates?symbol=<S>"),
    "daily": ("candles_trade_1d", "GET /api/charts/v1/trade/<S>/1d"),
    "candles/trade": ("candles_trade_1m", "GET /api/charts/v1/trade/<S>/1m"),
    "candles/mark": ("candles_mark_1m", "GET /api/charts/v1/mark/<S>/1m"),
    "executions": ("executions", "GET /api/history/v3/market/<S>/executions"),
    "analytics/open-interest": ("analytics_open_interest_5m", "GET /api/charts/v1/analytics/<S>/open-interest"),
    "analytics/liquidation-volume": ("analytics_liquidation_volume_5m",
                                     "GET /api/charts/v1/analytics/<S>/liquidation-volume"),
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_parquet(t: pa.Table, out: Path) -> None:
    floats = [f.name for f in t.schema if pa.types.is_floating(f.type)]
    others = [f.name for f in t.schema if not pa.types.is_floating(f.type)]
    out.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(t, out, compression="zstd", compression_level=9, use_dictionary=others,
                   use_byte_stream_split=floats)


def _describe(path: Path, rel: str, kind: str, source: str, fetch_date: Optional[str]) -> dict:
    pf = pq.ParquetFile(path)
    d = {"path": rel, "kind": kind, "sha256": _sha256(path), "bytes": path.stat().st_size,
         "rows": pf.metadata.num_rows, "columns": pf.schema_arrow.names, "source_endpoint": source,
         "fetch_date": fetch_date}
    if pf.metadata.num_rows and "ts_ms" in d["columns"]:
        ts = pf.read(columns=["ts_ms"]).column("ts_ms").to_numpy()
        d["first_ts"], d["last_ts"] = _iso(int(ts.min())), _iso(int(ts.max()))
    return d


def _split_by_month(t: pa.Table, dest_dir: Path, stem: str) -> List[Path]:
    import numpy as np

    ts = t.column("ts_ms").to_numpy()
    months = ((ts.astype("datetime64[ms]").astype("datetime64[M]")).astype(str))
    outs = []
    for m in sorted(set(months.tolist())):
        sel = np.nonzero(months == m)[0]
        p = dest_dir / stem / f"{m}.parquet"
        _write_parquet(t.take(pa.array(sel)), p)
        outs.append(p)
    return outs


def export(root_out: Path, src_root: Path = DEFAULT_ROOT) -> dict:
    out, src = Path(root_out), Path(src_root)
    if out.exists():
        raise FileExistsError(f"{out} already exists: a new version is a new folder, nothing is overwritten")
    jobs = []  # (tree, source file)
    for tree in TREES:
        d = src / tree
        if d.is_dir():
            jobs += [(tree, p) for p in sorted(d.glob("*.parquet"))]
    if not jobs:
        raise FileNotFoundError(f"nothing to export under {src}")
    tables = {}
    for tree, p in jobs:  # checks before anything is written
        t = pq.read_table(p)
        if "ts_ms" in t.column_names and t.num_rows:
            holdout.assert_times_clean(t.column("ts_ms").to_pylist(), what=f"export {tree}/{p.name}")
        tables[(tree, p)] = t
    meta = json.loads((src / SEC_FILE).read_text()) if (src / SEC_FILE).exists() else {}
    out.mkdir(parents=True)
    files: List[dict] = []
    for (tree, p), t in tables.items():
        kind, source = TREES[tree]
        fdate = meta.get(str(p.relative_to(src)))
        if fdate is None:
            fdate = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        sym = p.stem
        dest = out / kind / f"{sym}.parquet"
        _write_parquet(t, dest)
        paths = [dest]
        if dest.stat().st_size >= SPLIT_AT_BYTES:
            dest.unlink()
            paths = _split_by_month(t, out / kind, sym)
        for q in paths:
            if q.stat().st_size >= MAX_FILE_BYTES:
                raise ValueError(f"{q.name}: file larger than 90 MB")
            e = _describe(q, str(q.relative_to(out)), kind, source, fdate)
            e["symbol"] = sym
            files.append(e)
    extras = []
    inst = src / "instruments.json"
    if inst.exists():
        shutil.copy2(inst, out / "instruments.json")
        extras.append(("instruments.json", "GET /derivatives/api/v3/instruments"))
    lc = src / "labelcheck.json"
    if lc.exists():
        shutil.copy2(lc, out / "labelcheck.json")
        extras.append(("labelcheck.json", "derived: executions vs analytics liquidation-volume"))
    cov = src / "coverage"
    if cov.is_dir():  # which windows were fetched: "no prints" differs from "not fetched"
        (out / "coverage").mkdir(exist_ok=True)
        for p in sorted(cov.glob("*.json")):
            shutil.copy2(p, out / "coverage" / p.name)
            extras.append((f"coverage/{p.name}", "fetch coverage (ms half-open intervals)"))
    extra_entries = [{"path": rel, "kind": "metadata", "sha256": _sha256(out / rel), "bytes": (out / rel).stat().st_size,
                      "source_endpoint": s} for rel, s in extras]
    manifest = {"dataset": "ffkraken_v1", "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "cutoff_exclusive": "2026-08-01T00:00:00Z",
                "note": "times are int64 ms UTC; candle ts_ms is the OPEN; analytics ts_ms is the bucket OPEN; "
                        "funding ts_ms is the stamp T of the rate (mean premium of [T-1h, T) / 8)",
                "files": sorted(files, key=lambda x: x["path"]), "metadata_files": extra_entries}
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=1))
    return manifest
