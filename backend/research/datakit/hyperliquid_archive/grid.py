"""
research/datakit/hyperliquid_archive/grid.py — per-coin synchronous 1-minute grid and the mark bracket (pure; arrays in,
arrays out).

`compute_coin` takes one coin's contiguous minute grid (one or several consecutive UTC days) with the observed CEX
series
(NaN = no candle that minute), the Hyperliquid 4h bars and the hourly funding rows, and returns the columns of outputs A
(grid),
D (pessimistic execution) and E (mark bracket) plus the hourly integral diagnostic. No forward fill is blind: each
series is
carried for at most MAX_CARRY = 3 minutes, its age is stored (`age_*`, minutes since the last observed candle, 0 =
observed)
and the three continuity thresholds are nested subsets of the same rows:

    valid_g0  every required series observed this minute (no carry at all)
    valid_g1  every required series observed within the last 1 minute (carry of at most 1 minute)
    valid_g3  every required series observed within the last 3 minutes (carry of at most 3 minutes)

Rows with gap_class > 3 carry NaN prices. A row valid under max_gap = g has the same values in the max_gap = g grid as
here.

Hyperliquid funding rows are stamped at the END of the hour they average ([T − 1 h, T)); the convention is measured, not
assumed
(`stamp_convention_check` in derive.py reports the correlation of the premium with the CEX basis of both candidate
windows).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import markmath as mm
from .symbols import C3_WEIGHTS, RECONSTRUCTED_SOURCES

MINUTE_MS = 60_000
HOUR_MS = 3_600_000
FOUR_H_MS = 14_400_000
MAX_CARRY = 3
SOURCES = RECONSTRUCTED_SOURCES  # ("binance", "okx", "bybit")
WEIGHTS = np.array([C3_WEIGHTS[s] for s in SOURCES], dtype=np.float64)
SLIP_BP_BY_TIER = {
    2: 5.0,
    1: 15.0,
    0: 30.0,
}  # registered H5 cost model (large / mid / small); unknown tier -> 30 bp (small)


@dataclass
class CoinInputs:
    coin: str
    ts_ms: np.ndarray  # int64, strictly increasing, minute aligned
    index_close: np.ndarray
    index_low: np.ndarray
    perp_close: Dict[str, np.ndarray]  # keys among SOURCES, prices in HL units (scaled)
    perp_low: Dict[str, np.ndarray]
    binance_mark_close: Optional[np.ndarray] = None
    bars_4h: Optional[Dict[str, np.ndarray]] = (
        None  # t (open ms), o, h, l, c, v, n   (n == 0 -> synthetic range, unusable)
    )
    funding: Optional[Dict[int, Tuple[float, float]]] = None  # stamp_ms (rounded to the hour) -> (premium, fundingRate)
    slip_bp: Optional[np.ndarray] = None  # per minute


def _nan(n: int) -> np.ndarray:
    return np.full(n, np.nan)


def _series(inp: Dict[str, np.ndarray], key: str, n: int) -> np.ndarray:
    return np.asarray(inp[key], float) if key in inp else _nan(n)


def hl_hour_stamp(ts_ms: np.ndarray) -> np.ndarray:
    """Stamp (ms) of the funding row that averages the hour containing each minute (end-of-interval stamp)."""
    return (np.asarray(ts_ms, dtype=np.int64) // HOUR_MS + 1) * HOUR_MS


def compute_coin(inp: CoinInputs) -> Dict[str, np.ndarray]:
    ts = np.asarray(inp.ts_ms, dtype=np.int64)
    n = ts.size
    t_s = ts / 1000.0
    out: Dict[str, np.ndarray] = {"ts_ms": ts}

    # ── observed series, ages, carry (<= 3 minutes) ─────────────────────────────────────────────────────────────
    obs = {"index": np.asarray(inp.index_close, float), "index_low": np.asarray(inp.index_low, float)}
    for s in SOURCES:
        obs[f"{s}_perp"] = _series(inp.perp_close, s, n)
        obs[f"{s}_perp_low"] = _series(inp.perp_low, s, n)
    ages = {k: mm.gap_ages(np.isfinite(v)) for k, v in obs.items()}
    filled = {k: mm.carry_forward(v, MAX_CARRY) for k, v in obs.items()}
    O, O_lo = filled["index"], filled["index_low"]

    closes = np.column_stack([filled[f"{s}_perp"] for s in SOURCES])
    lows = np.column_stack([filled[f"{s}_perp_low"] for s in SOURCES])
    c3, used, tot_w = mm.weighted_median_rows(closes, WEIGHTS)
    c3_lo, _, _ = mm.weighted_median_rows(lows, WEIGHTS)
    names = np.array(["B", "O", "Y"])
    used_str = np.array(["+".join(names[u]) if u.any() else "" for u in used], dtype=object)

    required_age = np.maximum(ages["index"], ages["binance_perp"])
    gap_class = np.where(np.isfinite(required_age), np.minimum(required_age, MAX_CARRY + 1), MAX_CARRY + 1).astype(
        np.int8
    )
    has_ref = np.isfinite(O) & np.isfinite(c3)

    out.update(
        {
            "oracle_proxy": O,
            "oracle_proxy_low": O_lo,
            "binance_perp": filled["binance_perp"],
            "binance_perp_low": filled["binance_perp_low"],
            "binance_mark": (
                mm.carry_forward(inp.binance_mark_close, MAX_CARRY) if inp.binance_mark_close is not None else _nan(n)
            ),
            "okx_perp": filled["okx_perp"],
            "okx_perp_low": filled["okx_perp_low"],
            "bybit_perp": filled["bybit_perp"],
            "bybit_perp_low": filled["bybit_perp_low"],
            "c3_weighted_median": c3,
            "c3_weighted_median_low": c3_lo,
            "c3_sources_used": used_str,
            "c3_total_weight": tot_w,
            "age_index": np.minimum(ages["index"], 99).astype(np.int16),
            "age_binance": np.minimum(ages["binance_perp"], 99).astype(np.int16),
            "age_okx": np.minimum(ages["okx_perp"], 99).astype(np.int16),
            "age_bybit": np.minimum(ages["bybit_perp"], 99).astype(np.int16),
            "gap_class": gap_class,
            "valid_g0": gap_class == 0,
            "valid_g1": gap_class <= 1,
            "valid_g3": gap_class <= 3,
            "has_cex_reference": has_ref,
        }
    )

    # ── Hyperliquid bars (4h) and hourly funding rows broadcast to the minutes ────────────────────────────────────
    L_bar, H_bar, bar_id = _nan(n), _nan(n), np.full(n, -1, dtype=np.int64)
    hl = {k: _nan(n) for k in ("low", "close", "volume", "trades_n")}
    n0 = np.zeros(n, dtype=bool)
    bars = inp.bars_4h
    if bars is not None and len(bars["t"]):
        bt = np.asarray(bars["t"], dtype=np.int64)
        pos = np.searchsorted(bt, ts, side="right") - 1
        ok = (pos >= 0) & (ts < bt[np.clip(pos, 0, None)] + FOUR_H_MS)
        pos = np.where(ok, pos, 0)
        bar_id = np.where(ok, bt[pos], -1)
        nn = np.asarray(bars["n"], float)[pos]
        real = ok & (nn > 0)
        n0 = ok & (nn == 0)
        # the 4h endpoint omits the bars without trades: inside the span of the series an ABSENT bar means zero trades
        # (before the first bar the buffer simply does not reach: unknown, not n = 0)
        in_span = (ts >= bt[0]) & (ts < bt[-1] + FOUR_H_MS)
        absent = in_span & ~ok
        n0 = n0 | absent
        L_bar = np.where(real, np.asarray(bars["l"], float)[pos], np.nan)
        H_bar = np.where(real, np.asarray(bars["h"], float)[pos], np.nan)
        hl["low"], hl["close"] = L_bar, np.where(real, np.asarray(bars["c"], float)[pos], np.nan)
        hl["volume"] = np.where(real, np.asarray(bars["v"], float)[pos], np.nan)
        hl["trades_n"] = np.where(ok, nn, np.where(absent, 0.0, np.nan))
    out.update(
        {
            "hl_4h_low": hl["low"],
            "hl_4h_close": hl["close"],
            "hl_4h_volume": hl["volume"],
            "hl_4h_trades_n": hl["trades_n"],
            "hl_4h_n0": n0,
        }
    )

    stamp = hl_hour_stamp(ts)
    fund = inp.funding or {}
    prem_by_stamp = {s: v[0] for s, v in fund.items()}
    out["hl_1h_premium"] = np.array([fund[s][0] if s in fund else np.nan for s in stamp.tolist()])
    out["hl_1h_funding"] = np.array([fund[s][1] if s in fund else np.nan for s in stamp.tolist()])

    # ── reconstructed HL deviation, EMA, the four scenarios ────────────────────────────────────────────────────────
    x = np.where(np.isfinite(O) & np.isfinite(filled["binance_perp"]), (filled["binance_perp"] - O) / O, np.nan)
    x = np.where(np.isfinite(x), x, np.where(np.isfinite(O) & np.isfinite(c3), (c3 - O) / O, np.nan))
    d_hat, d_status, lam = mm.premium_constrained_deviation(
        x, stamp, prem_by_stamp, lo=L_bar / O - 1.0, hi=H_bar / O - 1.0
    )
    d_series = np.where(np.isfinite(x) | (d_status == 1), d_hat, np.nan)
    p_tilde = mm.ema_irregular(t_s, d_series, mm.TAU_S)
    p30 = mm.ema_irregular(t_s, d_series, mm.TAU30_S)
    C1 = O * (1.0 + p_tilde)
    C2 = O * (1.0 + d_series)
    mid_raw = mm.median3(C1, C2, c3, ema30_c2=O * (1.0 + p30))
    mark_opt = np.where(np.isfinite(c3), np.fmax(O, c3), O)

    # pessimistic scenarios: the bar low L placed at the CEX panic minute of each 4h bar (observed minutes only)
    panic = np.fmin(
        np.where(ages["index_low"] == 0, obs["index_low"], np.nan),
        np.where(ages["binance_perp_low"] == 0, obs["binance_perp_low"], np.nan),
    )
    base_mid = np.minimum(mid_raw, mark_opt)
    ref_exec = np.fmin(
        np.fmin(O_lo, filled["binance_perp_low"]), np.fmin(filled["okx_perp_low"], filled["bybit_perp_low"])
    )
    sync = base_mid.copy()
    exec_sync = ref_exec.copy()
    t_star_of_bar: Dict[int, int] = {}
    for b in np.unique(bar_id[bar_id >= 0]):
        sel = bar_id == b
        Lb = L_bar[sel][0] if sel.any() else np.nan
        pb = np.where(sel, panic, np.nan)
        if not np.isfinite(Lb) or not np.isfinite(pb).any():
            continue
        t_star = int(ts[int(np.nanargmin(pb))])
        t_star_of_bar[int(b)] = t_star
        g = mm.sync_gate(ts, float(t_star))
        sync = np.fmin(sync, mm.pess_sync(base_mid, Lb, g))
        exec_sync = np.fmin(exec_sync, mm.pess_sync(ref_exec, Lb, g))
    has_L = np.isfinite(L_bar)
    sync = np.where(has_L, sync, np.nan)
    pess_bar, pess_sync, mid, opt = mm.enforce_bracket(np.where(has_L, L_bar, np.nan), sync, base_mid, mark_opt)

    slip = (np.asarray(inp.slip_bp, float) if inp.slip_bp is not None else np.full(n, SLIP_BP_BY_TIER[0])) / 1e4
    out.update(
        {
            "mark_pess_bar": pess_bar,
            "mark_pess_sync": pess_sync,
            "mark_mid": mid,
            "mark_opt": opt,
            "mid_status": d_status,
            "d_hat": d_series,
            "p_tilde": p_tilde,
            # relative amount by which the CEX basket low of the minute is below the pessimistic synchronous path (0 =
            # never below);
            # threshold-free: the reader decides what is material
            "cex_low_below_pess": np.where(
                np.isfinite(pess_sync) & np.isfinite(c3_lo), np.maximum(0.0, (pess_sync - c3_lo) / pess_sync), np.nan
            ),
            "exec_ref_cex": ref_exec,
            "slip_bp": slip * 1e4,
            "exec_pess_bar": np.where(has_L, L_bar * (1.0 - slip), np.nan),
            "exec_pess_sync": np.where(has_L, exec_sync * (1.0 - slip), np.nan),
        }
    )
    out["_t_star"] = np.array(sorted(t_star_of_bar.items()), dtype=np.int64).reshape(-1, 2)
    out["_x"] = x
    out["_lambda"] = lam
    return out


def hourly_diagnostic(
    coin: str,
    ts: np.ndarray,
    res: Dict[str, np.ndarray],
    bars_4h: Optional[Dict[str, np.ndarray]],
    funding: Optional[Dict[int, Tuple[float, float]]],
) -> List[dict]:
    """One row per (coin, funding stamp) of the grid: the integral reading of `premium` against the CEX basis and the HL
    bar low.
    D = |bar low vs index at the panic minute| (largest relative HL dislocation of the 4h bar, 0 if the low is above the
    index).
    """
    stamp = hl_hour_stamp(ts)
    x = res["_x"]
    orc = res["oracle_proxy"]
    bar_lo = res["hl_4h_low"]
    t_star = {b: t for b, t in res["_t_star"].tolist()}
    rows: List[dict] = []
    fund = funding or {}
    for s in np.unique(stamp):
        sel = stamp == s
        xs = x[sel]
        Os = orc[sel]
        row = {
            "hour_start_ms": int(s)
            - HOUR_MS,  # the hour averaged by the row stamped s (never s itself: s can be 2026-01-01)
            "coin": coin,
            "n_minutes": int(sel.sum()),
            "premium_avg": fund.get(int(s), (np.nan, np.nan))[0],
            "funding_rate": fund.get(int(s), (np.nan, np.nan))[1],
            "cex_basis_mean": float(np.nanmean(xs)) if np.isfinite(xs).any() else np.nan,
            "cex_basis_min": float(np.nanmin(xs)) if np.isfinite(xs).any() else np.nan,
            "index_open": float(Os[np.isfinite(Os)][0]) if np.isfinite(Os).any() else np.nan,
            "index_min_low": (
                float(np.nanmin(res["oracle_proxy_low"][sel]))
                if np.isfinite(res["oracle_proxy_low"][sel]).any()
                else np.nan
            ),
            "lambda": res["_lambda"].get(int(s), np.nan),
        }
        L = bar_lo[sel]
        L = L[np.isfinite(L)]
        if L.size:
            Lv = float(L[0])
            ref = np.nan
            for b, t0 in t_star.items():
                if b <= int(ts[sel][0]) < b + FOUR_H_MS:
                    k = int(np.searchsorted(ts, t0))
                    ref = float(orc[k]) if np.isfinite(orc[k]) else np.nan
                    break
            dev = (Lv - ref) / ref if np.isfinite(ref) and ref > 0 else np.nan
            row["hl_4h_low"] = Lv
            row["hl_low_dev"] = dev
            D = max(0.0, -dev) if np.isfinite(dev) else np.nan
            d = (
                mm.dislocation_duration_bound(abs(row["premium_avg"]) if np.isfinite(row["premium_avg"]) else np.nan, D)
                if D and np.isfinite(D)
                else {"rho": np.nan, "min_duration_s": np.nan}
            )
            row["rho"], row["min_duration_s"] = d["rho"], d["min_duration_s"]
        else:
            row.update({"hl_4h_low": np.nan, "hl_low_dev": np.nan, "rho": np.nan, "min_duration_s": np.nan})
        rows.append(row)
    return rows
