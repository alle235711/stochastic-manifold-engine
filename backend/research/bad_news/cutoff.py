"""
research/bad_news/cutoff.py — the 2026-08-01 cut, applied inside every parser loop (pure).

A row (price bar, EDGAR filing, membership change) dated on/after the cut-off never enters a table: parsers call
`keep(day, counter)` per row and only count what they drop. `assert_clean` re-checks a finished table and raises
`crypto.holdout.HoldoutViolation`, which is never caught anywhere in this package. The effective cut-off is the
stricter of `rules.CUTOFF` and `crypto.holdout.holdout_start()`.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timezone
from typing import Iterable, Optional, Union

from crypto.holdout import HoldoutViolation, holdout_start

from . import rules

DayLike = Union[date, datetime, str]


def cutoff_date() -> date:
    return min(rules.CUTOFF, holdout_start())


def as_date(d: DayLike) -> date:
    if isinstance(d, datetime):
        return (d.astimezone(timezone.utc) if d.tzinfo else d).date()
    if isinstance(d, date):
        return d
    return date.fromisoformat(str(d).strip()[:10])


def keep(d: Optional[DayLike], counter: Optional[Counter] = None, what: str = "row") -> bool:
    if d is None or (isinstance(d, str) and not d.strip()):
        if counter is not None:
            counter[f"{what}:undated"] += 1
        return False
    if as_date(d) >= cutoff_date():
        if counter is not None:
            counter[f"{what}:after_cutoff"] += 1
        return False
    return True


def assert_clean(days: Iterable[Optional[DayLike]], what: str = "table") -> None:
    limit = cutoff_date()
    for d in days:
        if d is None:
            continue
        if as_date(d) >= limit:
            raise HoldoutViolation(f"{what}: row dated {as_date(d)} is on/after the cut-off {limit}")
