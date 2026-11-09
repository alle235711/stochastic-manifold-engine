"""
Causality guard (C1_THEORY §6.1): a quantity used by a policy at decision time t may depend only on
events whose timestamp is STRICTLY smaller than t − latency. Violations raise `LookAheadError`
(an exception, never an `assert`, so it survives `python -O`).
"""

from __future__ import annotations

from typing import Optional


class LookAheadError(RuntimeError):
    """A causal estimate was asked for at a time that the information already ingested lies after."""


class CausalClock:
    """
    Tracks the largest event timestamp ingested by an estimator and checks every query against it.

    `ingest(ts)` must be called with non-decreasing timestamps (an out-of-order event is itself a
    look-ahead symptom of the caller's merge logic and is refused). `check(decision_ts, latency)` raises
    unless every ingested event satisfies ts < decision_ts − latency.
    """

    __slots__ = ("last_ts", "name")

    def __init__(self, name: str = "estimator"):
        self.last_ts: Optional[int] = None
        self.name = name

    def ingest(self, ts: int) -> None:
        if self.last_ts is not None and ts < self.last_ts:
            raise LookAheadError(f"{self.name}: event at {ts} ingested after one at {self.last_ts} (out of order)")
        self.last_ts = ts

    def check(self, decision_ts: int, latency: int) -> int:
        """Return the information horizon decision_ts − latency, or raise if it is not respected."""
        horizon = decision_ts - latency
        if self.last_ts is not None and self.last_ts >= horizon:
            raise LookAheadError(
                f"{self.name}: decision at {decision_ts} with latency {latency} may use events with ts < {horizon}, "
                f"but an event at {self.last_ts} was already ingested"
            )
        return horizon
