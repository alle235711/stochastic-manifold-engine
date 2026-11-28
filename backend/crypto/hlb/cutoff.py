"""
crypto/hlb/cutoff.py — the date cut of Track B HL 01, enforced at the source, at parse time and at load time.

    CUTOFF_MS = 2026-08-01T00:00:00Z in epoch milliseconds. Nothing with a timestamp >= CUTOFF_MS is requested
    (request_end clips every endTime to CUTOFF_MS - 1), kept by a parser (drop_at_parse) or returned by a loader
    (assert_before_cutoff raises crypto.holdout.HoldoutViolation, which is never caught).

Discovery / validation split (registry line 1): discovery = t < SPLIT_MS (2026-01-01T00:00:00Z); validation =
SPLIT_MS <= t < CUTOFF_MS, readable only with the entry_hash of a frozen registry line.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Iterable, List, Tuple

import numpy as np

from crypto.holdout import HoldoutViolation

CUTOFF_MS = 1785542400000  # 2026-08-01T00:00:00Z
END_MS = CUTOFF_MS - 1
SPLIT_MS = 1767225600000  # 2026-01-01T00:00:00Z
CUTOFF_DATE = date(2026, 8, 1)
SPLIT_DATE = date(2026, 1, 1)

assert datetime.fromtimestamp(CUTOFF_MS / 1000, tz=timezone.utc) == datetime(2026, 8, 1, tzinfo=timezone.utc)
assert datetime.fromtimestamp(SPLIT_MS / 1000, tz=timezone.utc) == datetime(2026, 1, 1, tzinfo=timezone.utc)

__all__ = ["CUTOFF_MS", "END_MS", "SPLIT_MS", "CUTOFF_DATE", "SPLIT_DATE", "HoldoutViolation",
           "request_end", "check_request", "drop_at_parse", "assert_before_cutoff", "assert_date_allowed"]


def request_end(end_ms: int | None = None) -> int:
    """endTime to send: min(end_ms, CUTOFF_MS - 1); None means CUTOFF_MS - 1."""
    return END_MS if end_ms is None else min(int(end_ms), END_MS)


def check_request(start_ms: int, end_ms: int) -> None:
    """Raise before any request whose window reaches the cut."""
    if int(start_ms) >= CUTOFF_MS or int(end_ms) >= CUTOFF_MS:
        raise HoldoutViolation(f"request window [{start_ms}, {end_ms}] reaches the cut {CUTOFF_MS}")


def drop_at_parse(rows: Iterable[dict], key: str) -> Tuple[List[dict], int]:
    """Keep rows with row[key] < CUTOFF_MS; return (kept, dropped_count). Used inside every parser loop."""
    kept: List[dict] = []
    dropped = 0
    for r in rows:
        if int(r[key]) < CUTOFF_MS:
            kept.append(r)
        else:
            dropped += 1
    return kept, dropped


def assert_before_cutoff(ts_ms, what: str) -> None:
    """Loader-side assertion: every timestamp (ms) strictly before the cut, else HoldoutViolation."""
    a = np.asarray(ts_ms)
    if a.size and int(np.max(a)) >= CUTOFF_MS:
        raise HoldoutViolation(f"{what}: timestamp {int(np.max(a))} >= cut {CUTOFF_MS}")


def assert_date_allowed(d: date, what: str = "file") -> None:
    """Daily files: only dates strictly before 2026-08-01 may be requested or opened."""
    if d >= CUTOFF_DATE:
        raise HoldoutViolation(f"{what} dated {d.isoformat()} is on/after the cut {CUTOFF_DATE.isoformat()}")
