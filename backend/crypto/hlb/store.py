"""
crypto/hlb/store.py — columnar panels (parquet) + MANIFEST.json built from the raw cache.

Output directory data/crypto/track_b_hl/v1/. Numeric API strings are converted here. Rows >= CUTOFF_MS are dropped
again (defence in depth) and counted. Sorted by (coin, t); duplicates on (coin, t) keep the last and are counted.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import pandas as pd

from . import cutoff
from .fetch import RAW, ROOT, META_FILE, _read_gz, _safe, load_meta

V1 = ROOT / "v1"
CANDLE_KINDS = ("candles_4h", "candles_1d", "candles_1h")
KINDS = CANDLE_KINDS + ("funding", "meta")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for blk in iter(lambda: fh.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def _dedup(df: pd.DataFrame, key: str) -> tuple[pd.DataFrame, int]:
    df = df.sort_values(["coin", key], kind="stable")
    n = len(df)
    df = df.drop_duplicates(["coin", key], keep="last").reset_index(drop=True)
    return df, n - len(df)


def _candles_frame(kind: str, raw_root: Path) -> tuple[pd.DataFrame, int, list]:
    d = raw_root / kind
    recs, cut, errs = [], 0, []
    for p in sorted(d.glob("*.json.gz")) if d.exists() else []:
        try:
            obj = _read_gz(p)
        except (OSError, ValueError) as exc:
            errs.append(f"{kind}:{p.name}:{type(exc).__name__}")
            continue
        cut += int(obj.get("cut_dropped", 0))
        for r in obj["rows"]:
            if int(r["T"]) >= cutoff.CUTOFF_MS:
                cut += 1
                continue
            recs.append((obj["coin"], int(r["t"]), int(r["T"]), float(r["o"]), float(r["h"]), float(r["l"]),
                         float(r["c"]), float(r["v"]), int(r["n"])))
    df = pd.DataFrame(recs, columns=["coin", "t", "T", "o", "h", "l", "c", "v", "n"])
    df = df.astype({"t": "int64", "T": "int64", "n": "int64"})
    return df, cut, errs


def _funding_frame(raw_root: Path) -> tuple[pd.DataFrame, int, list, dict]:
    recs, cut, errs, cov = [], 0, [], {}
    for sub in ("funding", "funding_d", "funding_v"):
        d = raw_root / sub
        for p in sorted(d.glob("*.json.gz")) if d.exists() else []:
            try:
                obj = _read_gz(p)
            except (OSError, ValueError) as exc:
                errs.append(f"{sub}:{p.name}:{type(exc).__name__}")
                continue
            c = cov.setdefault(obj["coin"], {})
            ts = [int(r["time"]) for r in obj["rows"]]
            c[sub] = {"status": obj.get("status"), "rows": len(ts),
                      "first_ts": min(ts) if ts else None, "last_ts": max(ts) if ts else None}
            cut += int(obj.get("cut_dropped", 0))
            for r in obj["rows"]:
                if int(r["time"]) >= cutoff.CUTOFF_MS:
                    cut += 1
                    continue
                recs.append((obj["coin"], int(r["time"]), float(r["fundingRate"]), float(r.get("premium", "nan"))))
    df = pd.DataFrame(recs, columns=["coin", "time", "rate", "premium"]).astype({"time": "int64"})
    return df, cut, errs, cov


def _meta_frame(raw_root: Path) -> pd.DataFrame:
    meta = load_meta(raw_root)
    rows = []
    for i, u in enumerate(meta["universe"]):
        rows.append((u["name"], i, int(u.get("szDecimals", -1)), int(u.get("maxLeverage", 0)),
                     int(u.get("marginTableId", -1)), bool(u.get("isDelisted", False))))
    return pd.DataFrame(rows, columns=["coin", "asset_index", "szDecimals", "maxLeverage", "marginTableId",
                                       "isDelisted"])


def _summ(path: Path, df: pd.DataFrame, tcol: Optional[str]) -> dict:
    out = {"sha256": sha256_file(path), "rows": int(len(df)), "size_bytes": path.stat().st_size,
           "n_coins": int(df["coin"].nunique())}
    if tcol and len(df):
        out["first_ts"] = int(df[tcol].min())
        out["last_ts"] = int(df[tcol].max())
    return out


def build(what: str = "all", raw_root: Optional[Path] = None, out_root: Optional[Path] = None) -> dict:
    """what: 'candles' | 'funding' | 'meta' | 'all'. Existing manifest entries of other kinds are kept."""
    raw_root = Path(raw_root or RAW)
    out = Path(out_root or V1)
    out.mkdir(parents=True, exist_ok=True)
    mpath = out / "MANIFEST.json"
    man = json.loads(mpath.read_text()) if mpath.exists() else {}
    man.setdefault("files", {})
    man.setdefault("rows_cut_at_parse", {})
    man.setdefault("duplicates", {})
    man.setdefault("coins_with_errors", {})
    man["cutoff_ms"] = cutoff.CUTOFF_MS
    man["split_ms"] = cutoff.SPLIT_MS
    todo = []
    if what in ("candles", "all"):
        todo += list(CANDLE_KINDS)
    if what in ("funding", "all"):
        todo.append("funding")
    if what in ("meta", "all") or (raw_root / META_FILE).exists():
        todo.append("meta")
    for kind in todo:
        path = out / f"{kind}.parquet"
        if kind == "meta":
            df = _meta_frame(raw_root)
            df.to_parquet(path, index=False)
            man["files"][kind] = _summ(path, df, None)
            continue
        if kind == "funding":
            df, cut, errs, cov = _funding_frame(raw_root)
            key = "time"
            man["funding_coverage"] = cov
        else:
            df, cut, errs = _candles_frame(kind, raw_root)
            key = "t"
        df, dup = _dedup(df, key)
        cutoff.assert_before_cutoff(df["time" if kind == "funding" else "T"].to_numpy(), kind)
        df.to_parquet(path, index=False)
        tcol = "time" if kind == "funding" else "T"
        man["files"][kind] = _summ(path, df, tcol)
        man["rows_cut_at_parse"][kind] = cut
        man["duplicates"][kind] = dup
        man["coins_with_errors"][kind] = errs
    mpath.write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")
    return man
