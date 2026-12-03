"""
research/datakit/hyperliquid_archive/guard.py — the date guard (anti-leakage), centralised.

    VALIDATION_START_MS   read from line 1 (index 0) of docs/research/track_b_hl_01/registry.jsonl at import time
                          (`config.split.validation` = "[2026-01-01T00:00Z, 2026-08-01T00:00Z) ..."). If that date is
                          not
                          the expected 2026-01-01T00:00:00Z the import raises `ValidationStartMismatch` and nothing
                          runs.
    HARD_CUTOFF_MS        2026-08-01T00:00:00Z (the project holdout, crypto/holdout_freeze.json)
    LIMIT_MS              min of the two: no timestamp >= LIMIT_MS may be requested, read from disk, parsed or written.

    assert_pre_validation_timestamp(ts_ms)   scalar / array / iterable of epoch MILLISECONDS; raises
                                             `PreValidationViolation` (a `crypto.holdout.HoldoutViolation`) otherwise.
    guarded(*arg_names)                      decorator: checks the named arguments before the call.

There is no CLI flag, environment variable or parameter that disables or moves the limit. `PreValidationViolation` is
never caught anywhere in this package (tests/test_hl_archive_guard.py checks that by AST).
"""

from __future__ import annotations

import functools
import inspect
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import numpy as np

from crypto.holdout import HoldoutViolation

REPO_ROOT = Path(__file__).resolve().parents[4]
REGISTRY_PATH = REPO_ROOT / "docs" / "research" / "track_b_hl_01" / "registry.jsonl"
EXPECTED_VALIDATION_START = "2026-01-01T00:00:00Z"
HARD_CUTOFF_MS = 1785542400000  # 2026-08-01T00:00:00Z
MIN_PLAUSIBLE_MS = 10**11  # 1973: anything smaller is seconds by mistake, never silently accepted

_START_RE = re.compile(r"\[\s*(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?Z")


class PreValidationViolation(HoldoutViolation):
    """A timestamp on or after the start of the validation window (or the holdout)."""


class ValidationStartMismatch(RuntimeError):
    """Line 1 of the registry does not carry the expected validation start. Stop everything and report it."""


def _iso_to_ms(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)


EXPECTED_VALIDATION_START_MS = _iso_to_ms(EXPECTED_VALIDATION_START)


def read_validation_start_ms(registry_path: Path) -> int:
    """Start of the validation window as declared by line 1 (index 0) of a registry file, in ms."""
    with open(registry_path, "r", encoding="utf-8") as fh:
        first = fh.readline()
    entry = json.loads(first)
    text = str(((entry.get("config") or {}).get("split") or {}).get("validation", ""))
    m = _START_RE.search(text)
    if not m:
        raise ValidationStartMismatch(
            f"{registry_path}: line 1 has no parseable config.split.validation ({text[:80]!r})"
        )
    d, hh, mm, ss = m.group(1), m.group(2), m.group(3), m.group(4) or "00"
    return _iso_to_ms(f"{d}T{hh}:{mm}:{ss}Z")


def _load_validation_start() -> int:
    ms = read_validation_start_ms(REGISTRY_PATH)
    if ms != EXPECTED_VALIDATION_START_MS:
        got = datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        raise ValidationStartMismatch(
            f"registry line 1 says the validation starts at {got}; expected {EXPECTED_VALIDATION_START}. Stop and "
            f"report."
        )
    return ms


VALIDATION_START_MS = _load_validation_start()
LIMIT_MS = min(VALIDATION_START_MS, HARD_CUTOFF_MS)
LAST_ALLOWED_MS = LIMIT_MS - 1


def assert_pre_validation_timestamp(ts_ms: Any, what: str = "timestamp") -> None:
    """Raise `PreValidationViolation` if any timestamp (epoch ms) is >= the validation start; ValueError
    if implausible."""
    a = np.asarray(
        list(ts_ms)
        if isinstance(ts_ms, (set, frozenset))
        or (hasattr(ts_ms, "__iter__") and not hasattr(ts_ms, "shape") and not isinstance(ts_ms, (str, bytes)))
        else ts_ms
    )
    if a.size == 0:
        return
    if a.dtype.kind == "f":
        if not np.isfinite(a).all():
            raise ValueError(f"{what}: non-finite timestamp")
        hi, lo = float(a.max()), float(a.min())
    elif a.dtype.kind in "iu":
        hi, lo = int(a.max()), int(a.min())
    else:
        raise ValueError(f"{what}: timestamps must be numeric epoch milliseconds, got dtype {a.dtype}")
    if lo < MIN_PLAUSIBLE_MS:
        raise ValueError(f"{what}: {lo} is not epoch milliseconds (seconds by mistake?)")
    if hi >= LIMIT_MS:
        raise PreValidationViolation(f"{what}: {int(hi)} ms >= validation start {LIMIT_MS} ms (2026-01-01T00:00:00Z)")


def assert_date_pre_validation(day: str, what: str = "day") -> None:
    """`YYYY-MM-DD` (a whole UTC day): the day must END before the validation start."""
    d = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    assert_pre_validation_timestamp(int(d.timestamp() * 1000) + 86_399_999, what=f"{what} {day}")


def guarded(*arg_names: str) -> Callable:
    """Decorator: `assert_pre_validation_timestamp` on the named arguments (None is skipped) before the call."""

    def deco(fn: Callable) -> Callable:
        sig = inspect.signature(fn)
        unknown = [n for n in arg_names if n not in sig.parameters]
        if unknown:
            raise TypeError(f"{fn.__name__}: guarded() names unknown arguments {unknown}")

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any):
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            for n in arg_names:
                v = bound.arguments[n]
                if v is not None:
                    assert_pre_validation_timestamp(v, what=f"{fn.__name__}({n})")
            return fn(*args, **kwargs)

        return wrapper

    return deco
