"""
Storage: hourly gzip'd NDJSON, plus the disk-budget guard.

FORMAT DECISION (documented because it is a one-way door for 100s of GB):
  NDJSON + gzip (stdlib), one file per (exchange, market, kind, UTC hour), all symbols interleaved:
      <root>/<exchange>/<market>/<kind>/<YYYY-MM-DD>/<kind>_<YYYYMMDD_HH>.ndjson.gz
  * no new dependency (Parquet would need pyarrow, ~150 MB, plus a buffered write-then-close cycle that loses
    up to an hour on a crash; zstd would need `zstandard`); gzip is ~8-10x on this repetitive JSON.
  * crash-safe: the stream is SYNC-flushed every `flush_s` (default 5 s) so at most that tail is lost; a restart
    inside the same hour APPENDS a new gzip member (multi-member gzip is valid and `zcat`/Python read it whole).
  * readable with anything (`zcat file | head`, pandas.read_json(lines=True)); reading code must tolerate a
    truncated final member (EOFError) — see `iter_records`.
  * the hour is taken from the RECEIVE timestamp (`rx`), so a file never contains a record from another hour.
"""

from __future__ import annotations

import gzip
import json
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Optional


def hour_path(root: Path, exchange: str, market: str, kind: str, rx_ns: int) -> Path:
    t = datetime.fromtimestamp(rx_ns / 1e9, timezone.utc)
    return root / exchange / market / kind / t.strftime("%Y-%m-%d") / f"{kind}_{t:%Y%m%d_%H}.ndjson.gz"


class HourlyGzWriter:
    def __init__(
        self,
        root: Path,
        exchange: str,
        market: str,
        kind: str,
        *,
        flush_s: float = 5.0,
        level: int = 6,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.root, self.exchange, self.market, self.kind = Path(root), exchange, market, kind
        self.flush_s, self.level, self._clock = flush_s, level, clock
        self._path: Optional[Path] = None
        self._fh: Optional[gzip.GzipFile] = None
        self._last_flush = clock()
        self.lines = 0
        self.raw_bytes = 0

    def write(self, rec: Dict[str, Any]) -> None:
        path = hour_path(self.root, self.exchange, self.market, self.kind, rec["rx"])
        if path != self._path:
            self.close()
            path.parent.mkdir(parents=True, exist_ok=True)
            self._fh = gzip.GzipFile(filename=str(path), mode="ab", compresslevel=self.level)
            self._path = path
        line = (json.dumps(rec, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
        assert self._fh is not None
        self._fh.write(line)
        self.lines += 1
        self.raw_bytes += len(line)
        if self._clock() - self._last_flush >= self.flush_s:
            self.flush()

    def flush(self) -> None:
        if self._fh is not None:
            self._fh.flush()  # zlib Z_SYNC_FLUSH: everything so far is decodable
            self._fh.fileobj.flush()
        self._last_flush = self._clock()

    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
        self._fh, self._path = None, None


def iter_records(path: Path) -> Iterator[Dict[str, Any]]:
    """Yield records of a (multi-member, possibly truncated-at-the-tail) file."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    yield json.loads(line)
    except (EOFError, gzip.BadGzipFile):  # unflushed/truncated tail of a live or crashed file
        return


class DiskGuard:
    """
    Stops writing when free space on the data volume falls below `min_free_bytes`; resumes only above
    `min_free_bytes * (1 + hysteresis)`. `ok()` re-measures at most every `check_interval_s`.
    Transitions are reported through `on_change(tripped: bool, free_bytes: int)`.
    """

    def __init__(
        self,
        path: Path,
        min_free_bytes: int,
        *,
        check_interval_s: float = 30.0,
        hysteresis: float = 0.10,
        usage: Callable[[str], Any] = shutil.disk_usage,
        clock: Callable[[], float] = time.monotonic,
        on_change: Optional[Callable[[bool, int], None]] = None,
    ):
        self.path, self.min_free, self.interval, self.hyst = (
            Path(path),
            int(min_free_bytes),
            check_interval_s,
            hysteresis,
        )
        self._usage, self._clock, self._on_change = usage, clock, on_change
        self._last = -1e18
        self.tripped = False
        self.free_bytes: Optional[int] = None

    def _measure(self) -> int:
        p = self.path
        while not p.exists() and p != p.parent:
            p = p.parent
        return int(self._usage(str(p)).free)

    def ok(self) -> bool:
        now = self._clock()
        if now - self._last >= self.interval:
            self._last = now
            free = self._measure()
            self.free_bytes = free
            was = self.tripped
            if not self.tripped and free < self.min_free:
                self.tripped = True
            elif self.tripped and free >= self.min_free * (1 + self.hyst):
                self.tripped = False
            if was != self.tripped and self._on_change:
                self._on_change(self.tripped, free)
        return not self.tripped
