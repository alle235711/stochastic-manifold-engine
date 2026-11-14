"""Study window and the holdout cut for thinbook. Nothing at or after `cutoff_ms()` may enter an array or a file."""

from __future__ import annotations

import numpy as np

from crypto import holdout
from crypto.holdout import HoldoutViolation

START_MS = 1762819200000  # 2025-11-11T00:00:00Z


def cutoff_ms() -> int:
    """First millisecond of the holdout (exclusive upper bound of every dataset)."""
    return holdout.holdout_start_ms()


def assert_clean(ts, what: str = "thinbook") -> None:
    """Vectorised re-check: raise HoldoutViolation if any timestamp (ms) is at or after the cutoff (count only)."""
    a = np.asarray(ts)
    if a.size == 0:
        return
    limit = cutoff_ms()
    n = int((a >= limit).sum())
    if n:
        raise HoldoutViolation(f"{what}: {n} row(s) with timestamp >= holdout start ({limit} ms)")
