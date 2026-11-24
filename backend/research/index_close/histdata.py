"""
research/index_close/histdata.py — HistData.com SPXUSD 1-minute files: fetch (I/O) and parse.
================================================================================
Source (verified 2026-11-23, see docs/research/INDEX_CLOSE.md §1): the free ASCII
"1-minute bar quotes" of SPXUSD (a CFD on the S&P 500, bid quotes only, volume
always 0), one zip per year for 2010…2025 and one zip per month for the current
year. No key, no login: the download page carries a form token ``tk`` that is
posted back to ``/get.php``.

Holdout. Nothing dated on or after 2026-08-01 is ever requested: the list of files
is built BEFORE any request and stops at 2026-07 (``files_to_fetch``); the parser
drops (and counts) every row whose UTC time is >= the cut-off, and
``crypto.holdout.assert_times_clean`` re-checks what is returned.
``HoldoutViolation`` is never caught here.

Row format (HistData ASCII M1): ``YYYYMMDD HHMMSS;open;high;low;close;volume``,
time stamped on the FILE CLOCK (see ``clock.py``: it is not the clock the FAQ
states). ``parse_zip`` returns the file-clock stamps as int64 minutes and the
four prices as float64; ``parse_zip_times`` reads the stamp column only (used by
the metadata checks, which must not see prices).
"""

from __future__ import annotations

import hashlib
import io
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

import numpy as np

PAGE = "https://www.histdata.com/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/{pair}/{period}"
GET = "https://www.histdata.com/get.php"
PAIR = "SPXUSD"
FIRST_YEAR = 2010
LAST_FULL_YEAR = 2025            # yearly zips; 2026 is served month by month
CUTOFF = date(2026, 8, 1)        # holdout start: nothing on/after this date
UA = "Mozilla/5.0 (research; metadata-respecting fetch)"


class FetchError(RuntimeError):
    pass


@dataclass(frozen=True)
class FileSpec:
    period: str          # "2012" or "2026/7" (URL form)
    datemonth: str       # "2012" or "202607" (form field)
    label: str           # "2012" or "2026-07"
    last_day: date       # last calendar day the file can contain


def files_to_fetch(cutoff: date = CUTOFF) -> List[FileSpec]:
    """Every file to request, decided before any request; all end before the cut-off."""
    out: List[FileSpec] = []
    for y in range(FIRST_YEAR, LAST_FULL_YEAR + 1):
        if date(y, 12, 31) >= cutoff:
            break
        out.append(FileSpec(str(y), str(y), str(y), date(y, 12, 31)))
    y = LAST_FULL_YEAR + 1
    for m in range(1, 13):
        first = date(y, m, 1)
        nxt = date(y + (m == 12), m % 12 + 1, 1)
        if nxt > cutoff:          # the month must END strictly before the cut-off
            break
        out.append(FileSpec(f"{y}/{m}", f"{y}{m:02d}", f"{y}-{m:02d}", nxt.fromordinal(nxt.toordinal() - 1)))
        del first
    for f in out:
        if f.last_day >= cutoff:   # defence in depth
            raise FetchError(f"{f.label}: would cross the holdout cut-off {cutoff}")
    return out


def _request(url: str, data: Optional[bytes] = None, referer: Optional[str] = None, timeout: int = 120) -> bytes:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **({"Referer": referer} if referer else {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch_file(spec: FileSpec, pair: str = PAIR, tries: int = 4, pause: float = 2.0) -> bytes:
    """Download one zip (page -> token -> POST). Retries transport errors only."""
    page_url = PAGE.format(pair=pair.lower(), period=spec.period)
    last_exc: Optional[Exception] = None
    for k in range(tries):
        try:
            html = _request(page_url).decode("utf-8", "ignore")
            m = re.search(r'name="tk"\s+id="tk"\s+value="([0-9a-f]+)"', html)
            if not m:
                raise FetchError(f"{spec.label}: no form token on {page_url}")
            form = {"tk": m.group(1), "date": spec.period.split("/")[0], "datemonth": spec.datemonth,
                    "platform": "ASCII", "timeframe": "M1", "fxpair": pair}
            body = _request(GET, urllib.parse.urlencode(form).encode(), referer=page_url)
            if body[:2] != b"PK":
                raise FetchError(f"{spec.label}: response is not a zip ({len(body)} bytes)")
            return body
        except (urllib.error.URLError, TimeoutError, OSError, FetchError) as exc:
            last_exc = exc
            time.sleep(pause * (k + 1))
    raise FetchError(f"{spec.label}: failed after {tries} tries: {last_exc}")


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _csv_member(z: zipfile.ZipFile) -> str:
    names = [n for n in z.namelist() if n.lower().endswith(".csv")]
    if len(names) != 1:
        raise FetchError(f"expected one csv member, got {names}")
    return names[0]


_EPOCH = np.datetime64("1970-01-01T00:00", "m")


def _stamp_to_minutes(stamps: np.ndarray) -> np.ndarray:
    """'YYYYMMDD HHMMSS' (bytes, S15) -> int64 minutes since epoch on the file clock (seconds must be 00)."""
    s = np.asarray(stamps, dtype="S15")
    if s.size == 0:
        return np.zeros(0, np.int64)
    b = s.view(np.uint8).reshape(-1, 15).astype(np.int64) - 48
    if np.any(b[:, 8] != (32 - 48)) or np.any((np.delete(b, 8, axis=1) < 0) | (np.delete(b, 8, axis=1) > 9)):
        raise FetchError("malformed HistData stamp")

    def num(lo: int, hi: int) -> np.ndarray:
        out = np.zeros(len(b), np.int64)
        for k in range(lo, hi):
            out = out * 10 + b[:, k]
        return out

    y, mo, d, hh, mi, ss = num(0, 4), num(4, 6), num(6, 8), num(9, 11), num(11, 13), num(13, 15)
    if np.any(ss != 0):
        raise FetchError("HistData M1 stamp with non-zero seconds")
    days = (np.array([f"{a:04d}-{m:02d}-{c:02d}" for a, m, c in zip(y, mo, d)], dtype="datetime64[D]")
            - np.datetime64("1970-01-01", "D")).astype(np.int64)
    return days * 1440 + hh * 60 + mi


def parse_zip_times(raw: bytes) -> np.ndarray:
    """File-clock stamps only (int64 minutes since epoch). Prices are not parsed."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        lines = z.read(_csv_member(z)).splitlines()
    stamps = np.array([ln.split(b";", 1)[0] for ln in lines if ln.strip()], dtype="S15")
    return _stamp_to_minutes(stamps)


def parse_zip(raw: bytes) -> Tuple[np.ndarray, np.ndarray]:
    """(file-clock minutes int64[n], OHLC float64[n,4]) of every row, sorted, de-duplicated."""
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        lines = [ln for ln in z.read(_csv_member(z)).splitlines() if ln.strip()]
    parts = [ln.split(b";") for ln in lines]
    if any(len(p) != 6 for p in parts):
        raise FetchError("HistData row without 6 fields")
    t = _stamp_to_minutes(np.array([p[0] for p in parts], dtype="S15"))
    px = np.array([[float(p[1]), float(p[2]), float(p[3]), float(p[4])] for p in parts], dtype=np.float64)
    order = np.argsort(t, kind="stable")
    t, px = t[order], px[order]
    keep = np.ones(t.size, bool)
    keep[1:] = t[1:] != t[:-1]          # duplicated stamp: first row wins
    return t[keep], px[keep]


def iter_specs(labels: Optional[Iterable[str]] = None) -> List[FileSpec]:
    specs = files_to_fetch()
    if labels is None:
        return specs
    want = set(labels)
    return [s for s in specs if s.label in want]


def download_all(out_dir: Path, pause: float = 1.5) -> List[dict]:
    """Fetch every file into ``out_dir/raw/`` (skips existing ones); returns manifest rows."""
    raw_dir = Path(out_dir) / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for spec in files_to_fetch():
        path = raw_dir / f"HISTDATA_ASCII_{PAIR}_M1_{spec.label}.zip"
        if not path.exists():
            body = fetch_file(spec)
            path.write_bytes(body)
            time.sleep(pause)
        body = path.read_bytes()
        rows.append({"file": f"raw/{path.name}", "label": spec.label, "bytes": len(body), "sha256": sha256(body),
                     "last_day_possible": spec.last_day.isoformat()})
    return rows
