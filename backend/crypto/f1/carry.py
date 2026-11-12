"""
crypto/f1/carry.py — funding carry of a position over a window, from the REAL settlements (pure, numpy only).

Convention (one rule, tested): an order sent at time T acts AFTER the funding snapshot taken at T. So a position
entered at T_e does not pay/receive the settlement at T_e, and a position exited at T_x still pays/receives the
settlement at T_x:   carry window = (T_e, T_x]  (open at the entry, closed at the exit).

Settlement times in the archive may carry a few ms of jitter (e.g. 16:00:00.004). They are normalised to the
nearest SECOND before any comparison, otherwise the boundary settlement is counted or not depending on the sign of
the jitter (a silent asymmetry between entry and exit).

Sign: `carry_long` = Σ rate over the settlements of the window = what a LONG PAYS (a negative number = a long
receives). A short receives what a long pays. Mixed funding intervals (8 h / 4 h / 1 h, changing over time) need no
special handling for the SUM — each row is one real settlement — but the SERIES can have holes (a missing row would
silently lose a payment): `gap` flags a settlement pair, overlapping the window, whose spacing exceeds 1.5 x the
interval declared by the later row. A window with a gap has an unreliable carry and is flagged, never repaired.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

import numpy as np

SECOND_MS = 1000
HOUR_MS = 3_600_000
GAP_FACTOR = 1.5


def normalize_settlement_ms(calc_time) -> np.ndarray:
    """Epoch ms rounded to the nearest second (removes the archive's sub-second jitter)."""
    t = np.asarray(calc_time, dtype=np.int64)
    return ((t + SECOND_MS // 2) // SECOND_MS) * SECOND_MS


@dataclass(frozen=True)
class FundingSeries:
    st: np.ndarray  # normalised settlement times (ms), strictly increasing
    rate: np.ndarray  # rate per settlement (fraction of notional)
    interval_h: np.ndarray  # declared interval of each settlement (hours; NaN if the file has no such column)
    gap: np.ndarray  # gap[j] True if the pair (j-1, j) is spaced > 1.5 x interval_h[j]
    _cum: np.ndarray
    _gcum: np.ndarray

    @classmethod
    def build(cls, calc_time, rate, interval_h=None) -> "FundingSeries":
        ct = normalize_settlement_ms(calc_time)
        r = np.asarray(rate, dtype=float)
        iv = np.full(ct.size, np.nan) if interval_h is None else np.asarray(interval_h, dtype=float)
        if not (ct.size == r.size == iv.size):
            raise ValueError("calc_time, rate and interval_h must have the same length")
        order = np.argsort(ct, kind="stable")
        ct, r, iv = ct[order], r[order], iv[order]
        if ct.size:  # two rows in the same second after normalisation: keep the last one
            keep = np.concatenate([ct[1:] != ct[:-1], [True]])
            ct, r, iv = ct[keep], r[keep], iv[keep]
        gap = np.zeros(ct.size, bool)
        if ct.size > 1:
            spacing_h = np.diff(ct) / HOUR_MS
            ok = np.isfinite(iv[1:])
            gap[1:] = ok & (spacing_h > GAP_FACTOR * np.where(ok, iv[1:], 1.0))
        return cls(ct, r, iv, gap, np.concatenate([[0.0], np.cumsum(r)]), np.concatenate([[0], np.cumsum(gap)]))

    def __len__(self) -> int:
        return int(self.st.size)

    def window_index(self, entry_ms, exit_ms) -> Tuple[np.ndarray, np.ndarray]:
        """[lo, hi): settlements with entry < s <= exit."""
        lo = np.searchsorted(self.st, np.asarray(entry_ms), side="right")
        hi = np.searchsorted(self.st, np.asarray(exit_ms), side="right")
        return lo, np.maximum(hi, lo)

    def carry_long(self, entry_ms, exit_ms) -> np.ndarray:
        """Funding PAID by a long over (entry, exit]."""
        lo, hi = self.window_index(entry_ms, exit_ms)
        return self._cum[hi] - self._cum[lo]

    def count(self, entry_ms, exit_ms) -> np.ndarray:
        lo, hi = self.window_index(entry_ms, exit_ms)
        return hi - lo

    def has_gap(self, entry_ms, exit_ms) -> np.ndarray:
        """True where a settlement pair overlapping (entry, exit] is spaced more than 1.5 x its declared interval."""
        entry_ms, exit_ms = np.asarray(entry_ms), np.asarray(exit_ms)
        lo, hi = self.window_index(entry_ms, exit_ms)
        n = len(self)
        # pairs (j-1, j) with s_j > entry and s_{j-1} < exit  <=>  j in [lo, jmax]; jmax = hi unless s_{hi-1} == exit
        jmax = np.minimum(hi, n - 1)
        exact = (hi > lo) & (self.st[np.maximum(hi - 1, 0)] == exit_ms)
        jmax = np.where(exact, hi - 1, jmax)
        jlo = np.minimum(lo, n)
        valid = jmax >= jlo
        cnt = self._gcum[np.clip(jmax + 1, 0, n)] - self._gcum[np.clip(jlo, 0, n)]
        return valid & (cnt > 0)

    def interval_at(self, ts_ms) -> np.ndarray:
        """Declared interval (h) of the settlement at `ts_ms` (normalised), NaN if absent."""
        ts = np.asarray(ts_ms)
        idx = np.searchsorted(self.st, ts)
        idx_c = np.clip(idx, 0, max(len(self) - 1, 0))
        hit = (idx < len(self)) & (self.st[idx_c] == ts) if len(self) else np.zeros(ts.shape, bool)
        return np.where(hit, self.interval_h[idx_c], np.nan) if len(self) else np.full(ts.shape, np.nan)
