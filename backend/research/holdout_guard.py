"""Window guard: development data only (design 2.2/2.3, invariant I3/I6, minimal version).

The windows are read from the draft protocol (single source of truth, never hard-coded):
``funnel.stage2.{safe_start, development, holdout}``. FAIL CLOSED: a missing or malformed
protocol file refuses everything. There is no override flag: opening the holdout is the job of
the future ``research.holdout_lock`` (slice R4), not of a CLI option.

``assert_development_only(start, end)`` refuses a window that
  * intersects the holdout (``HoldoutLockedError``), or
  * is not entirely inside ``[safe_start, development.to]`` (``WindowGuardError``): before the
    safe start the scorers' knowledge cutoff is not covered; after the development end it is
    quarantine / holdout / live.
The ``end`` must include the exit dates of the positions (a development position exits by
``development.to``)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_PROTOCOL = BACKEND / "agent" / "protocol" / "reader_protocol_v1.draft.json"


class WindowGuardError(RuntimeError):
    pass


class HoldoutLockedError(WindowGuardError):
    pass


@dataclass(frozen=True)
class Windows:
    safe_start: date
    dev_from: date
    dev_to: date
    holdout_from: date
    holdout_to: date
    source: str


def load_windows(path: Optional[Path] = None) -> Windows:
    p = Path(path or DEFAULT_PROTOCOL)
    try:
        st2 = json.loads(p.read_text(encoding="utf-8"))["funnel"]["stage2"]
        w = Windows(safe_start=date.fromisoformat(st2["safe_start"]),
                    dev_from=date.fromisoformat(st2["development"]["from"]),
                    dev_to=date.fromisoformat(st2["development"]["to"]),
                    holdout_from=date.fromisoformat(st2["holdout"]["from"]),
                    holdout_to=date.fromisoformat(st2["holdout"]["to"]), source=str(p))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise WindowGuardError(f"cannot read the study windows from {p} ({type(exc).__name__}): refusing "
                               f"(the guard fails closed)") from exc
    if not (w.safe_start <= w.dev_from <= w.dev_to < w.holdout_from <= w.holdout_to):
        raise WindowGuardError(f"inconsistent windows in {p}: {w}")
    return w


def assert_development_only(start: date, end: date, *, what: str = "window",
                            windows: Optional[Windows] = None) -> Windows:
    w = windows or load_windows()
    if end < start:
        raise WindowGuardError(f"{what}: end {end} before start {start}")
    if start <= w.holdout_to and end >= w.holdout_from:
        raise HoldoutLockedError(
            f"{what} {start}..{end} intersects the HOLDOUT {w.holdout_from}..{w.holdout_to}: "
            f"returns on the holdout are locked (opened once, by research.holdout_lock, after the "
            f"stage-2 freeze). Nothing was computed.")
    if start < w.safe_start or end > w.dev_to:
        raise WindowGuardError(
            f"{what} {start}..{end} is not inside the development window {w.safe_start}..{w.dev_to} "
            f"(safe start = knowledge cutoff + 5 months; later dates are quarantine/live).")
    return w
