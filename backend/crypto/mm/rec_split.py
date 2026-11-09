"""
The PROPOSED rule for recorded (live) data, C1_THEORY §6.3 — implemented as an explicit parameter, NOT active.

Everything the recorder writes is after the C0 holdout start (2026-08-01), so by the C0 rule it is holdout. The
proposal: before the first replay of recorded data the user writes and commits a JSON file

    {"dev_start": "2026-11-10T00:00:00Z", "dev_end": "2026-11-24T00:00:00Z",
     "frozen_at": "2026-11-09T18:00:00Z", "note": "first two weeks of continuous recording"}

dev = records with receive time rx in [dev_start, dev_end); everything from dev_end on stays unread holdout.
Guards (defence in depth, like crypto/holdout.py): the requested window must lie inside dev; every record's rx is
re-checked; and the split is refused if the trial registry already holds a replay/calibration on recorded data
from BEFORE `frozen_at` (the split would have been fixed after looking at the data). The sha256 of the file goes
into every registry line. This branch does not create the file: whether and how to split is the user's decision.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from ..holdout import HoldoutViolation


class RecSplitError(RuntimeError):
    pass


def _parse_ts(s: str) -> datetime:
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _ns(d: datetime) -> int:
    return int(d.timestamp() * 1_000_000_000)


@dataclass(frozen=True)
class RecSplit:
    dev_start: datetime
    dev_end: datetime
    frozen_at: datetime
    sha256: str
    path: str

    @property
    def dev_start_ns(self) -> int:
        return _ns(self.dev_start)

    @property
    def dev_end_ns(self) -> int:
        return _ns(self.dev_end)

    def assert_window(self, start_ns: int, end_ns: int) -> None:
        if start_ns < self.dev_start_ns or end_ns > self.dev_end_ns:
            raise HoldoutViolation(
                f"recorded data: window [{start_ns}, {end_ns}) is outside the frozen dev split "
                f"[{self.dev_start.isoformat()}, {self.dev_end.isoformat()}) of {self.path}"
            )

    def assert_record(self, rx_ns: int) -> None:
        if not (self.dev_start_ns <= rx_ns < self.dev_end_ns):
            raise HoldoutViolation(f"recorded data: record at rx={rx_ns} is outside the frozen dev split")

    def describe(self) -> dict:
        return {
            "dev_start": self.dev_start.isoformat(),
            "dev_end": self.dev_end.isoformat(),
            "frozen_at": self.frozen_at.isoformat(),
            "sha256": self.sha256,
            "path": self.path,
        }


def load(path: Path) -> RecSplit:
    raw = Path(path).read_bytes()
    try:
        d = json.loads(raw)
        split = RecSplit(
            dev_start=_parse_ts(d["dev_start"]),
            dev_end=_parse_ts(d["dev_end"]),
            frozen_at=_parse_ts(d["frozen_at"]),
            sha256=hashlib.sha256(raw).hexdigest(),
            path=str(path),
        )
    except (KeyError, ValueError, TypeError) as exc:
        raise RecSplitError(f"{path}: needs dev_start, dev_end, frozen_at as ISO-8601 UTC ({exc})") from exc
    if not split.dev_start < split.dev_end:
        raise RecSplitError(f"{path}: dev_start must precede dev_end")
    return split


def check_not_peeked(split: RecSplit, registry_path: Optional[Path], now: Optional[datetime] = None) -> None:
    """Refuse a split frozen in the future, or one frozen after a crypto_mm trial on recorded data was logged."""
    from research import registry  # local import: research is shared, keep crypto.mm import-light

    now = now or datetime.now(timezone.utc)
    if split.frozen_at > now:
        raise RecSplitError(f"{split.path}: frozen_at {split.frozen_at.isoformat()} is in the future")
    try:
        trials = registry.read_trials(registry_path)
    except FileNotFoundError:
        return
    for t in trials:
        if not str(t.get("study", "")).startswith("crypto_mm"):
            continue
        if (t.get("config") or {}).get("source") != "rec":
            continue
        if _parse_ts(t["ts"]) < split.frozen_at:
            raise RecSplitError(
                f"{split.path}: frozen_at {split.frozen_at.isoformat()} is AFTER a registered run on recorded data "
                f"({t['ts']}, study {t['study']}): the split was not fixed before looking at the data"
            )
