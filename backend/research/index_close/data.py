"""
research/index_close/data.py — I/O: HistData zips -> New York 1-minute bars; FRED regime series.
================================================================================
Holdout (rules.DATA["holdout"]): rows whose UTC time is >= 2026-08-01 00:00 are dropped
INSIDE the loaders and counted; what is returned is re-checked by
``crypto.holdout.assert_times_clean`` (HoldoutViolation is never caught here).
Every zip is verified against the sha256 pinned in rules.py before it is parsed.
"""

from __future__ import annotations

import csv
import hashlib
import io
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict, Tuple

import numpy as np

from crypto.holdout import assert_times_clean
from research.index_close import clock, histdata, rules

CUTOFF_UTC_MIN = int((np.datetime64("2026-08-01T00:00") - np.datetime64("1970-01-01T00:00")).astype("timedelta64[m]").astype(np.int64))
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd=1990-01-01&coed=2026-07-31"
FRED_SERIES = ("VIXCLS", "VXVCLS")


class IntegrityError(RuntimeError):
    pass


@dataclass
class Bars:
    t_ny: np.ndarray          # int64 minutes since epoch, New York wall clock, bar OPEN, sorted unique
    px: np.ndarray            # float64 (n, 4) open, high, low, close (bid)
    dropped_after_cutoff: int = 0
    meta: Dict[str, object] = field(default_factory=dict)


def _check_sha(label: str, raw: bytes) -> None:
    want = rules.DATA["files_sha256"].get(label)
    got = hashlib.sha256(raw).hexdigest()
    if want != got:
        raise IntegrityError(f"{label}: sha256 {got} != pinned {want}")


def raw_path(root: Path, label: str) -> Path:
    return Path(root) / "raw" / f"HISTDATA_ASCII_{histdata.PAIR}_M1_{label}.zip"


def cut_utc(utc_min: np.ndarray) -> Tuple[np.ndarray, int]:
    """Boolean keep-mask (UTC < cut-off) and the number of rows dropped."""
    keep = np.asarray(utc_min, np.int64) < CUTOFF_UTC_MIN
    return keep, int((~keep).sum())


def bars_from_zip(raw: bytes) -> Tuple[np.ndarray, np.ndarray, int]:
    """One HistData zip -> (UTC minutes, OHLC, rows dropped at the cut-off); the cut happens here, before return."""
    t, px = histdata.parse_zip(raw)
    utc = clock.file_to_utc_registered(t)
    keep, n = cut_utc(utc)
    utc, px = utc[keep], px[keep]
    if utc.size:
        assert_times_clean([int(utc.max()) * 60_000], what="histdata zip")
    return utc, px, n


def labels_for(start: date, end: date) -> list:
    """Files whose calendar span overlaps [start, end] (yearly 2010..2025, monthly 2026-01..07)."""
    out = []
    for lab in rules.DATA["files"]:
        if len(lab) == 4:
            lo, hi = date(int(lab), 1, 1), date(int(lab), 12, 31)
        else:
            y, m = int(lab[:4]), int(lab[5:7])
            lo = date(y, m, 1)
            hi = date(y + (m == 12), m % 12 + 1, 1)
            hi = date.fromordinal(hi.toordinal() - 1)
        if lo <= end and hi >= start:
            out.append(lab)
    return out


def load_times(root: Path, labels) -> np.ndarray:
    """New York minutes of the rows of the given files: STAMPS ONLY, no price is parsed (row-presence metadata)."""
    ts = []
    for label in labels:
        raw = raw_path(root, label).read_bytes()
        _check_sha(label, raw)
        utc = clock.file_to_utc_registered(histdata.parse_zip_times(raw))
        keep, _ = cut_utc(utc)
        ts.append(utc[keep])
    utc = np.unique(np.concatenate(ts)) if ts else np.zeros(0, np.int64)
    return clock.utc_to_ny_fast(utc)


def load_bars(root: Path, labels=None) -> Bars:
    """Parse prices of the given files only (default: all — used by nothing in the study after the audit, F1)."""
    ts, ps, dropped = [], [], 0
    for label in (rules.DATA["files"] if labels is None else labels):
        raw = raw_path(root, label).read_bytes()
        _check_sha(label, raw)
        utc, px, n = bars_from_zip(raw)
        dropped += n
        ts.append(utc)
        ps.append(px)
    utc = np.concatenate(ts)
    px = np.concatenate(ps)
    order = np.argsort(utc, kind="stable")
    utc, px = utc[order], px[order]
    uniq = np.ones(utc.size, bool)
    uniq[1:] = utc[1:] != utc[:-1]
    utc, px = utc[uniq], px[uniq]
    if utc.size:
        assert_times_clean([int(utc.max()) * 60_000], what="histdata SPXUSD")
    if not np.all(np.isfinite(px)) or np.any(px <= 0):
        raise IntegrityError("non-positive or non-finite price in HistData rows")
    return Bars(clock.utc_to_ny_fast(utc), px, dropped, {"rows": int(utc.size)})


def fetch_fred(out_dir: Path, pause: float = 1.0) -> Dict[str, str]:
    out_dir = Path(out_dir) / "fred"
    out_dir.mkdir(parents=True, exist_ok=True)
    shas = {}
    for sid in FRED_SERIES:
        p = out_dir / f"{sid}.csv"
        if not p.exists():
            req = urllib.request.Request(FRED.format(sid=sid), headers={"User-Agent": histdata.UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                p.write_bytes(r.read())
            time.sleep(pause)
        shas[sid] = hashlib.sha256(p.read_bytes()).hexdigest()
    return shas


def parse_fred(raw: bytes) -> Tuple[np.ndarray, np.ndarray, int]:
    """(dates datetime64[D], values float with NaN for missing, rows dropped at/after the cut-off)."""
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8"))))
    if not rows or rows[0][0] != "observation_date":
        raise IntegrityError("unexpected FRED header")
    ds, vs, dropped = [], [], 0
    for r in rows[1:]:
        if not r:
            continue
        d = np.datetime64(r[0], "D")
        if d >= np.datetime64("2026-08-01", "D"):
            dropped += 1
            continue
        ds.append(d)
        vs.append(float(r[1]) if r[1] not in ("", ".") else np.nan)
    d = np.array(ds, dtype="datetime64[D]")
    if d.size:
        ms = (d.max() - np.datetime64("1970-01-01", "D")).astype(np.int64) * 86_400_000
        assert_times_clean([int(ms)], what="FRED")
    return d, np.array(vs, float), dropped


def load_fred(root: Path) -> Dict[str, Tuple[np.ndarray, np.ndarray]]:
    out = {}
    for sid in FRED_SERIES:
        d, v, _ = parse_fred((Path(root) / "fred" / f"{sid}.csv").read_bytes())
        out[sid] = (d, v)
    return out


def manifest(root: Path) -> Dict[str, object]:
    root = Path(root)
    files = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.name != "MANIFEST.json":
            b = p.read_bytes()
            files.append({"path": str(p.relative_to(root)), "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()})
    return {"files": files}


def session_days(t_ny: np.ndarray) -> np.ndarray:
    return np.unique(np.asarray(t_ny, np.int64) // 1440)


def ordinal_of(d: date) -> int:
    return d.toordinal() - date(1970, 1, 1).toordinal()
