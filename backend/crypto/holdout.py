"""
crypto/holdout.py — hard guard for the final-3-months holdout.
================================================================================
Rule (docs/crypto/CRYPTO_PLAN.md §5): the most recent 3 calendar months of any
historical dataset are NEVER read by exploratory code.

Definition (calendar-month aligned, so a monthly bulk file is either fully
readable or fully blocked):

    holdout_start(today) = first day of the calendar month that contains
                           (today - 3 calendar months)

e.g. today 2026-11-08 -> 2026-08-01: data with timestamp >= 2026-08-01 00:00 UTC
is holdout (the 3 full months Aug-Oct plus the current partial month; this is
deliberately at-least-3-months). An optional freeze file `holdout_freeze.json`
({"holdout_start": "YYYY-MM-DD"}) can only make the guard STRICTER:
effective start = min(rolling start, frozen start), so the holdout does not
quietly roll forward and become exploratory data a month later. There is no
confirmatory access path in C0 — adding one is a deliberate code change.

Enforcement points (defence in depth):
  1. `allowed_months` / `clip_end` decide WHICH files the bulk loader may even
     list or download;
  2. `assert_window` is called by every loader with the requested [start, end);
  3. `assert_frame_clean` re-checks the parsed timestamps of whatever was loaded.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable, List, Optional

HOLDOUT_MONTHS = 3
FREEZE_FILE = Path(__file__).resolve().parent / "holdout_freeze.json"


class HoldoutViolation(RuntimeError):
    """Exploratory code tried to touch holdout data."""


def _as_date(d) -> date:
    if isinstance(d, datetime):
        return (d.astimezone(timezone.utc) if d.tzinfo else d).date()
    return d


def rolling_holdout_start(today: Optional[date] = None, months: int = HOLDOUT_MONTHS) -> date:
    today = _as_date(today) if today else datetime.now(timezone.utc).date()
    idx = today.year * 12 + (today.month - 1) - months
    return date(idx // 12, idx % 12 + 1, 1)


def frozen_holdout_start(path: Path = FREEZE_FILE) -> Optional[date]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8")).get("holdout_start")
    except (OSError, ValueError):
        return None
    return date.fromisoformat(raw) if raw else None


def holdout_start(today: Optional[date] = None, freeze_path: Path = FREEZE_FILE) -> date:
    rolling = rolling_holdout_start(today)
    frozen = frozen_holdout_start(freeze_path)
    return min(rolling, frozen) if frozen else rolling


def holdout_start_ms(today: Optional[date] = None, freeze_path: Path = FREEZE_FILE) -> int:
    d = holdout_start(today, freeze_path)
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)


def allowed_months(first: date, today: Optional[date] = None, freeze_path: Path = FREEZE_FILE) -> List[str]:
    """'YYYY-MM' strings from `first`'s month up to the last month strictly before the holdout."""
    start = holdout_start(today, freeze_path)
    out: List[str] = []
    y, m = first.year, first.month
    while date(y, m, 1) < start:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def is_allowed_month(month: str, today: Optional[date] = None, freeze_path: Path = FREEZE_FILE) -> bool:
    y, m = int(month[:4]), int(month[5:7])
    return date(y, m, 1) < holdout_start(today, freeze_path)


def assert_window(
    start_ms: int, end_ms: int, *, what: str = "dataset", today: Optional[date] = None, freeze_path: Path = FREEZE_FILE
) -> None:
    """Raise unless the half-open window [start_ms, end_ms) lies entirely before the holdout."""
    limit = holdout_start_ms(today, freeze_path)
    if end_ms > limit:
        raise HoldoutViolation(
            f"{what}: requested window ends {datetime.fromtimestamp(end_ms / 1000, timezone.utc):%Y-%m-%d %H:%M} UTC, "
            f"but data from {holdout_start(today, freeze_path)} UTC on is holdout and cannot be read by "
            "exploratory code"
        )


def assert_times_clean(
    times_ms: Iterable[int], *, what: str = "dataset", today: Optional[date] = None, freeze_path: Path = FREEZE_FILE
) -> None:
    """Re-check parsed timestamps (ms since epoch): none may be in the holdout."""
    limit = holdout_start_ms(today, freeze_path)
    for t in times_ms:
        if t >= limit:
            raise HoldoutViolation(f"{what}: row with timestamp {t} ms falls inside the holdout (>= {limit})")


def clip_end_ms(end_ms: Optional[int], today: Optional[date] = None, freeze_path: Path = FREEZE_FILE) -> int:
    """Largest exclusive end an exploratory loader may use (None -> the holdout start)."""
    limit = holdout_start_ms(today, freeze_path)
    return limit if end_ms is None else min(end_ms, limit)


def describe(today: Optional[date] = None, freeze_path: Path = FREEZE_FILE) -> dict:
    return {
        "holdout_start": holdout_start(today, freeze_path).isoformat(),
        "rolling_start": rolling_holdout_start(today).isoformat(),
        "frozen_start": (frozen_holdout_start(freeze_path).isoformat() if frozen_holdout_start(freeze_path) else None),
        "months": HOLDOUT_MONTHS,
    }
