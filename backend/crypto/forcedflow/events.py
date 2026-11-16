"""
crypto/forcedflow/events.py — the event rule R★ and the outcome R (pure; numpy/pandas only, no I/O).

`declustered_candidates` is a line-by-line port of `events_for_symbol` of
docs/research/direction_2/quickcheck_forced_flow.py restricted to one window length `w` and one threshold `Z`
(the V1 function loops over w in (1, 3) and Z in (4, 6)); `tests/test_crypto_forcedflow_events.py` checks that it
returns the same candidates at the same times as V1's own function on one month of 2022.

Causality. Everything about a bar labelled T (its close time) uses C_{<=T} and OI_{<=T} only: sigma and the OI std are
computed on the 288 bars strictly BEFORE T (`shift(1)`), r15 and dOI15 on [T-15m, T]. The declustering state at T
depends only on candidates at times <= T. The outcome R uses prices after T and is computed by a separate function.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

import numpy as np
import pandas as pd

from .rules import EventRule, OutcomeRule

BAR = pd.Timedelta(minutes=5)


def window_grid(window_start: pd.Timestamp, window_end: pd.Timestamp) -> pd.DatetimeIndex:
    """Close-time grid [warm-up start + 5 min, window end) with the warm-up = the one day before the window."""
    warm = window_start - pd.Timedelta(days=1)
    return pd.date_range(warm + BAR, window_end, freq="5min", inclusive="left")


def align(grid: pd.DatetimeIndex, close: pd.Series, oi: pd.Series) -> Tuple[np.ndarray, np.ndarray]:
    """Closes and open interest on the grid (exact timestamps only: no forward fill). OI <= 0 -> NaN (as V1)."""
    C = np.array(close.reindex(grid).to_numpy(), dtype=float)
    O = np.array(oi.reindex(grid).to_numpy(), dtype=float)
    O[O <= 0] = np.nan
    return C, O


def zscores(C: np.ndarray, O: np.ndarray, w: int, lookback: int = 288, min_valid: int = 250) -> Dict[str, np.ndarray]:
    """V1 arithmetic for one window length w (bars)."""
    lr = np.log(C)
    r = lr - np.roll(lr, w)
    r[:w] = np.nan
    r1 = lr - np.roll(lr, 1)
    r1[:1] = np.nan
    sig = pd.Series(r1).shift(1).rolling(lookback, min_periods=min_valid).std().to_numpy() * np.sqrt(w)
    z = r / sig
    doi = O / np.roll(O, w) - 1
    doi[:w] = np.nan
    doi1 = O / np.roll(O, 1) - 1
    doi1[:1] = np.nan
    soi = pd.Series(doi1).shift(1).rolling(lookback, min_periods=min_valid).std().to_numpy() * np.sqrt(w)
    zoi = doi / soi
    return {"r": r, "sig": sig, "z": z, "doi": doi, "zoi": zoi}


def declustered_candidates(
    C: np.ndarray, O: np.ndarray, *, w: int, Z: float, decluster: int = 12, lookback: int = 288, min_valid: int = 250
) -> Tuple[List[int], int, Dict[str, np.ndarray]]:
    """V1 declustering: candidates |z| >= Z of both signs, walked in time order; a candidate less than `decluster` bars
    after the previous KEPT one is dropped; a kept candidate without a finite zOI is discarded (counted) but still
    moves the state. Returns (indices kept with finite zOI, number discarded for missing OI, the z-score arrays)."""
    a = zscores(C, O, w, lookback, min_valid)
    cand = np.where(np.abs(a["z"]) >= Z)[0]
    last = -(10**9)
    kept: List[int] = []
    n_no_oi = 0
    for i in cand:
        if i - last < decluster:
            continue
        last = i
        if not np.isfinite(a["zoi"][i]):
            n_no_oi += 1
            continue
        kept.append(int(i))
    return kept, n_no_oi, a


@dataclass(frozen=True)
class SymbolEvents:
    symbol: str
    events: pd.DataFrame  # one row per R★ event (eligible or not), see detect()
    counts: Dict[str, int]


def detect(
    symbol: str,
    close: pd.Series,
    oi: pd.Series,
    window_start: pd.Timestamp,
    window_end: pd.Timestamp,
    rule: EventRule = EventRule(),
    max_bars_after: int = 49,
) -> SymbolEvents:
    """R★ on one symbol and one window. Returns the events with T >= window start, flagged `eligible` when the
    largest cell's exit bar (T + 49 bars) is still on the grid. No price after T is read here."""
    grid = window_grid(window_start, window_end)
    C, O = align(grid, close, oi)
    kept, n_no_oi, a = declustered_candidates(
        C, O, w=rule.w, Z=rule.z_threshold, decluster=rule.decluster_bars, lookback=rule.sigma_lookback,
        min_valid=rule.sigma_min_valid,
    )
    rows = []
    n_warm = n_up = n_small = n_oi = 0
    for i in kept:
        T = grid[i]
        if T < window_start:
            n_warm += 1
            continue
        r, z, zoi = a["r"][i], a["z"][i], a["zoi"][i]
        if not r < 0:
            n_up += 1
            continue
        if not (r <= rule.max_r15 and z <= rule.max_z15):
            n_small += 1
            continue
        if not zoi <= rule.max_zoi15:
            n_oi += 1
            continue
        rows.append({"symbol": symbol, "i": i, "T": T, "r15": float(r), "z15": float(z), "doi15": float(a["doi"][i]),
                     "zoi15": float(zoi), "eligible": bool(i + max_bars_after <= len(grid) - 1)})
    ev = pd.DataFrame(rows, columns=["symbol", "i", "T", "r15", "z15", "doi15", "zoi15", "eligible"])
    counts = {"candidates_kept_with_oi": len(kept), "candidates_no_oi": n_no_oi, "kept_in_warmup": n_warm,
              "kept_up_moves": n_up, "kept_below_amplitude": n_small, "kept_oi_not_collapsing": n_oi,
              "events": len(ev), "events_truncated_at_window_end": int((~ev["eligible"]).sum()) if len(ev) else 0,
              "grid_bars": len(grid), "close_missing_bars": int(np.isnan(C).sum()), "oi_missing_bars": int(np.isnan(O).sum())}
    return SymbolEvents(symbol, ev, counts)


def outcomes(close: pd.Series, events: pd.DataFrame, window_start: pd.Timestamp, window_end: pd.Timestamp,
             cells: Sequence[Tuple[int, int]] = None) -> pd.DataFrame:
    """R_{d,h} = C_{T+(d+h)} / C_{T+d} - 1 (long, gross) on the same grid; NaN price -> NaN. Reads prices AFTER T:
    called only by the confirmation step, never by event detection."""
    cells = list(cells) if cells is not None else [OutcomeRule().primary, *OutcomeRule().secondary]
    grid = window_grid(window_start, window_end)
    C = np.array(close.reindex(grid).to_numpy(), dtype=float)
    out = events.copy()
    for d, h in cells:
        vals = []
        for i in events["i"].to_numpy():
            j0, j1 = int(i) + d, int(i) + d + h
            vals.append(C[j1] / C[j0] - 1 if j1 < len(C) and np.isfinite(C[j0]) and np.isfinite(C[j1]) else np.nan)
        out[f"R_d{d}_h{h}"] = np.array(vals, dtype=float)
    return out


def cell_col(d: int, h: int) -> str:
    return f"R_d{d}_h{h}"
