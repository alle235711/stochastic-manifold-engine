"""
etf_scanner/hitting.py — first passage of a take-profit level on daily bars (pure: no I/O, no state).
================================================================================
Position: bought at the entry price E at (or just before) the close of the trigger session t0; a
multiday (GTC) limit sell at P_tp = E * (1 + delta) rests from session t0 + 1 on. On the bars
t0 + 1 ... t0 + H (sessions of the listing's own venue, in order):

  * a bar is VALID when its high, low and close are finite (the data-quality guard turns degenerate
    bars into NaN); the first invalid bar before a fill CENSORS the path (the outcome is "not
    evaluable", never guessed);
  * gap up: Open_j >= P_tp with a valid open (low <= open <= high) -> filled at Open_j (the
    resting limit executes at the opening price, above the limit);
  * else High_j >= P_tp -> filled at P_tp;
  * the first such bar j is the fill; days_to_fill = j (sessions);
  * cash dividends going ex on t0 + 1 ... t0 + j (or t0 + H) belong to the holder and are added
    to the return; the limit order itself only sees market prices (no adjustment);
  * MAE (maximum adverse excursion) = min(0, min Low / E - 1) over the bars of the holding:
      - `mae`: conservative — on a touch fill the low of the fill session counts (the order of the
        session's high and low is unknown); on a gap fill only the bars before j;
      - `mae_prior`: only the bars strictly before the fill session;
      - a path not filled by H: every bar 1..H;
  * not filled by H (all bars valid): marked to market at Close_{t0+H} (+ dividends).

The policy return for a horizon h <= H is "take profit if filled by h, else sell at Close_{t0+h}":
it is defined on every evaluable path (filled before any invalid bar, or fully observed for H bars).
`first_passage` works on (N, H) arrays at once; `first_passage_path` is its one-path wrapper.
`first_passage` is the definition of the closed study etf_hitting_time and is left unchanged.

Double barrier (peak-recovery levels, used by the live tracker and explore_rebound_drivers)
--------------------------------------------------------------------------------------------
Levels fixed at the trigger: P_tp = P_peak * (1 - tp_gap) (default tp_gap 0.005), P_sl =
P_entry * (1 - sl_pct) (default 0.01); P_peak = ref_k of the drop (signals.reference_high:
max of the k closes before t0, dividend-corrected). A GTC limit sell at P_tp and a stop at
P_sl race on the bars t0 + 1 ... t0 + H; same validity / censoring rule as above.

  stop_mode "intrabar" (stop order resting in the book):
    * valid open >= P_tp  -> TP at the open (gap);  valid open <= P_sl -> SL at the open (gap);
      the open comes first, so a gap decides the bar whatever happens later in it
    * else High >= P_tp and Low <= P_sl on the same bar: the order inside the bar is unknown
      (`ambiguous`): the CONSERVATIVE outcome is SL at P_sl, the OPTIMISTIC one TP at P_tp
    * else High >= P_tp -> TP at P_tp; Low <= P_sl -> SL at P_sl
  stop_mode "close" (stop evaluated on the close, sold at the close):
    * valid open >= P_tp -> TP at the open; else High >= P_tp -> TP at P_tp (the resting limit
      fills during the session, before the close: no ambiguity)
    * else Close <= P_sl -> SL at Close (a gap below P_sl waits for the close)
  * no exit by H (all bars valid) -> EXPIRED, marked at Close_{t0+H}
  * dividends going ex on t0 + 1 ... exit bar are added to the return (the levels are not moved)
  * MAE = min(0, min over the held bars of the low / E - 1); on the exit bar the low counts
    except for an intrabar SL (the realised price: P_sl or the gap open) and a TP gap (the open)
`double_barrier` works on (N, H) arrays; `double_barrier_path` is the one-path wrapper of the
tracker (status "open" while fewer than H bars are closed and no barrier was hit).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, Optional, Sequence

import numpy as np
import pandas as pd

STATUS_FILLED, STATUS_OPEN, STATUS_CENSORED = "filled", "open_at_hmax", "censored"
DB_TP, DB_SL, DB_EXPIRED, DB_CENSORED, DB_OPEN, DB_INVALID = "tp", "sl", "expired", "censored", "open", "invalid"
STOP_MODES = ("intrabar", "close")
TP_GAP, SL_PCT = 0.005, 0.01


def _arr(x, shape=None) -> np.ndarray:
    a = np.asarray(x, dtype=float)
    if a.ndim == 1:
        a = a[None, :]
    if shape is not None and a.shape != shape:
        raise ValueError(f"shape {a.shape} != {shape}")
    return a


def first_passage(entry, delta: float, opens, highs, lows, closes, dividends=None) -> Dict[str, np.ndarray]:
    """Vectorised first passage. `entry`: (N,); price arrays: (N, H) with bar j-1 = session t0 + j.

    Returns arrays of length N: status (str), filled (bool), censored (bool), days (float, NaN unless
    filled), gap (bool), fill_price, ret_fill (fill + dividends, NaN unless filled), mae, mae_prior,
    mtm_h (MTM at the last bar, NaN unless fully observed), censor_at (1-based bar of the first invalid
    one, NaN if none), and `policy` (N, H): the policy return for every horizon h = 1..H (NaN where
    the path is not evaluable up to h).
    """
    if not delta > 0:
        raise ValueError("delta > 0")
    E = np.asarray(entry, dtype=float).reshape(-1)
    H = _arr(highs)
    N, Hm = H.shape
    if E.shape[0] != N:
        raise ValueError("entry and bars disagree on N")
    O, L, C = _arr(opens, (N, Hm)), _arr(lows, (N, Hm)), _arr(closes, (N, Hm))
    D = np.zeros((N, Hm)) if dividends is None else np.nan_to_num(_arr(dividends, (N, Hm)), nan=0.0)
    P = E * (1.0 + delta)
    valid = np.isfinite(H) & np.isfinite(L) & np.isfinite(C)
    open_ok = np.isfinite(O) & (O >= L) & (O <= H) & valid
    with np.errstate(invalid="ignore"):
        gap = open_ok & (O >= P[:, None])
        touch = valid & (H >= P[:, None])
    hit = gap | touch
    any_bad = (~valid).any(axis=1)
    first_bad = np.where(any_bad, np.argmax(~valid, axis=1), Hm)
    any_hit = hit.any(axis=1)
    first_hit = np.where(any_hit, np.argmax(hit, axis=1), Hm)
    ok_entry = np.isfinite(E) & (E > 0)
    filled = ok_entry & any_hit & (first_hit < first_bad)
    censored = ok_entry & ~filled & (first_bad < Hm)
    open_end = ok_entry & ~filled & ~censored
    rows = np.arange(N)
    fh = np.minimum(first_hit, Hm - 1)
    gap_fill = filled & gap[rows, fh]
    fill_price = np.where(filled, np.where(gap_fill, O[rows, fh], P), np.nan)
    dcum = np.cumsum(D, axis=1)
    ret_fill = np.where(filled, (fill_price + dcum[rows, fh]) / E - 1.0, np.nan)
    # running minimum of the lows (NaN-safe: invalid bars only occur after the fill or in censored paths)
    Lf = np.where(np.isfinite(L), L, np.inf)
    runmin = np.minimum.accumulate(Lf, axis=1)
    prior_min = np.concatenate([np.full((N, 1), np.inf), runmin[:, :-1]], axis=1)
    m_incl = np.where(gap_fill, prior_min[rows, fh], runmin[rows, fh])
    m_prior = prior_min[rows, fh]
    m_all = runmin[:, -1]
    with np.errstate(divide="ignore", invalid="ignore"):
        mae = np.where(filled, m_incl / E - 1.0, np.where(open_end, m_all / E - 1.0, np.nan))
        mae_prior = np.where(filled, m_prior / E - 1.0, np.where(open_end, m_all / E - 1.0, np.nan))
    mae = np.where(np.isfinite(mae), np.minimum(mae, 0.0), np.where(filled | open_end, 0.0, np.nan))
    mae_prior = np.where(np.isfinite(mae_prior), np.minimum(mae_prior, 0.0),
                         np.where(filled | open_end, 0.0, np.nan))
    mtm_h = np.where(open_end, (C[:, -1] + dcum[:, -1]) / E - 1.0, np.nan)
    # policy return for every horizon h (column h-1)
    hs = np.arange(1, Hm + 1)[None, :]
    days = np.where(filled, first_hit + 1.0, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        mtm_path = (C + dcum) / E[:, None] - 1.0
        filled_by = filled[:, None] & (days[:, None] <= hs)
        observed = (first_bad[:, None] >= hs) & ok_entry[:, None]
    policy = np.where(filled_by, ret_fill[:, None], np.where(observed, mtm_path, np.nan))
    status = np.where(filled, STATUS_FILLED, np.where(censored, STATUS_CENSORED,
                                                      np.where(open_end, STATUS_OPEN, "invalid_entry")))
    return {"status": status, "filled": filled, "censored": censored, "open_at_hmax": open_end, "days": days,
            "gap": gap_fill, "fill_price": fill_price, "ret_fill": ret_fill, "mae": mae, "mae_prior": mae_prior,
            "mtm_h": mtm_h, "censor_at": np.where(censored, first_bad + 1.0, np.nan), "policy": policy,
            "target": P}


@dataclass(frozen=True)
class Passage:
    status: str
    target: float
    days: Optional[int]
    gap: bool
    fill_price: Optional[float]
    ret_fill: Optional[float]
    mae: Optional[float]
    mae_prior: Optional[float]
    mtm_h: Optional[float]
    censor_at: Optional[int]
    bars_seen: int

    def as_dict(self) -> Dict:
        return asdict(self)


def _f(x) -> Optional[float]:
    return float(x) if x is not None and np.isfinite(x) else None


def first_passage_path(entry: float, delta: float, bars: pd.DataFrame, h_max: Optional[int] = None,
                       dividend_col: str = "dividend") -> Passage:
    """One path: `bars` = the sessions after t0 in order (columns open, high, low, close[, dividend]); at most
    h_max of them are used. With fewer than h_max bars and no fill the status is `open` (still running)."""
    b = bars.iloc[: h_max] if h_max is not None else bars
    n = len(b)
    if n == 0:
        return Passage("open", entry * (1.0 + delta), None, False, None, None, None, None, None, None, 0)
    div = b[dividend_col].to_numpy(dtype=float) if dividend_col in b.columns else None
    r = first_passage([entry], delta, b["open"].to_numpy(dtype=float), b["high"].to_numpy(dtype=float),
                      b["low"].to_numpy(dtype=float), b["close"].to_numpy(dtype=float), div)
    st = str(r["status"][0])
    if st == STATUS_OPEN and h_max is not None and n < h_max:
        st = "open"
    days = r["days"][0]
    cen = r["censor_at"][0]
    return Passage(st, float(r["target"][0]), int(days) if np.isfinite(days) else None, bool(r["gap"][0]),
                   _f(r["fill_price"][0]), _f(r["ret_fill"][0]), _f(r["mae"][0]), _f(r["mae_prior"][0]),
                   _f(r["mtm_h"][0]), int(cen) if np.isfinite(cen) else None, n)


def forward_matrix(values: np.ndarray, idx: Sequence[int], h_max: int) -> np.ndarray:
    """values[t0 + 1 .. t0 + h_max] for every t0 in idx, NaN past the end: (len(idx), h_max)."""
    v = np.asarray(values, dtype=float)
    n = len(v)
    pos = np.asarray(idx, dtype=int)[:, None] + np.arange(1, h_max + 1)[None, :]
    out = np.full(pos.shape, np.nan)
    ok = pos < n
    out[ok] = v[pos[ok]]
    return out


# ── double barrier: P_tp = P_peak (1 - tp_gap), P_sl = P_entry (1 - sl_pct) ───────────────
def barrier_levels(peak, entry, tp_gap: float = TP_GAP, sl_pct: float = SL_PCT) -> Dict[str, np.ndarray]:
    """P_tp, P_sl and the expected gain P_tp / P_entry - 1 (arrays or scalars)."""
    if not 0 <= tp_gap < 1 or not 0 < sl_pct < 1:
        raise ValueError("0 <= tp_gap < 1, 0 < sl_pct < 1")
    pk = np.asarray(peak, dtype=float)
    e = np.asarray(entry, dtype=float)
    tp = pk * (1.0 - tp_gap)
    with np.errstate(divide="ignore", invalid="ignore"):
        gain = tp / e - 1.0
    return {"tp": tp, "sl": e * (1.0 - sl_pct), "expected_gain": gain}


def double_barrier(entry, tp, sl, opens, highs, lows, closes, dividends=None,
                   stop_mode: str = "intrabar") -> Dict[str, np.ndarray]:
    """Vectorised race between P_tp (`tp`) and P_sl (`sl`), see the module docstring. `entry`, `tp`, `sl`: (N,);
    price arrays (N, H), bar j-1 = session t0 + j. A path needs 0 < sl < entry < tp (else `invalid`).

    Returns arrays of length N: status / status_opt (tp, sl, expired, censored, invalid: conservative and
    optimistic resolution of an ambiguous bar), days (exit bar, 1-based, NaN if no exit), exit_price /
    exit_price_opt, ret / ret_opt (exit price + dividends, or the MTM at the last bar when expired; NaN when
    censored), ambiguous, gap, mae, censor_at, tp, sl."""
    if stop_mode not in STOP_MODES:
        raise ValueError(f"stop_mode in {STOP_MODES}")
    E = np.asarray(entry, dtype=float).reshape(-1)
    H = _arr(highs)
    N, Hm = H.shape
    TP = np.broadcast_to(np.asarray(tp, dtype=float).reshape(-1), (N,)).astype(float)
    SL = np.broadcast_to(np.asarray(sl, dtype=float).reshape(-1), (N,)).astype(float)
    if E.shape[0] != N:
        raise ValueError("entry and bars disagree on N")
    O, L, C = _arr(opens, (N, Hm)), _arr(lows, (N, Hm)), _arr(closes, (N, Hm))
    D = np.zeros((N, Hm)) if dividends is None else np.nan_to_num(_arr(dividends, (N, Hm)), nan=0.0)
    ok_entry = np.isfinite(E) & np.isfinite(TP) & np.isfinite(SL) & (SL > 0) & (SL < E) & (E < TP)
    valid = np.isfinite(H) & np.isfinite(L) & np.isfinite(C)
    open_ok = np.isfinite(O) & (O >= L) & (O <= H) & valid
    tpc, slc = TP[:, None], SL[:, None]
    with np.errstate(invalid="ignore"):
        gap_tp = open_ok & (O >= tpc)
        touch_tp = valid & (H >= tpc)
        if stop_mode == "intrabar":
            gap_sl = open_ok & (O <= slc) & ~gap_tp
            touch_sl = valid & (L <= slc)
            amb = valid & ~gap_tp & ~gap_sl & touch_tp & touch_sl
        else:
            gap_sl = np.zeros_like(valid)
            touch_sl = valid & (C <= slc)
            amb = np.zeros_like(valid)
    exit_bar = gap_tp | gap_sl | touch_tp | touch_sl
    any_bad = (~valid).any(axis=1)
    first_bad = np.where(any_bad, np.argmax(~valid, axis=1), Hm)
    any_exit = exit_bar.any(axis=1)
    first_exit = np.where(any_exit, np.argmax(exit_bar, axis=1), Hm)
    exited = ok_entry & any_exit & (first_exit < first_bad)
    censored = ok_entry & ~exited & (first_bad < Hm)
    expired = ok_entry & ~exited & ~censored
    rows = np.arange(N)
    j = np.minimum(first_exit, Hm - 1)
    g_tp, g_sl, t_tp = gap_tp[rows, j], gap_sl[rows, j], touch_tp[rows, j]
    a = exited & amb[rows, j]
    # conservative: SL wins an ambiguous bar; a gap decides the bar
    is_tp = exited & (g_tp | (~g_sl & t_tp & ~a))
    is_sl = exited & ~is_tp
    is_tp_opt = exited & (g_tp | (~g_sl & t_tp))
    o_j, c_j = O[rows, j], C[rows, j]
    if stop_mode == "intrabar":
        sl_px = np.where(g_sl, o_j, SL)
    else:
        sl_px = c_j
    tp_px = np.where(g_tp, o_j, TP)
    px = np.where(is_tp, tp_px, np.where(is_sl, sl_px, np.nan))
    px_opt = np.where(is_tp_opt, tp_px, np.where(exited, sl_px, np.nan))
    dcum = np.cumsum(D, axis=1)
    d_j = dcum[rows, j]
    with np.errstate(divide="ignore", invalid="ignore"):
        mtm = (C[:, -1] + dcum[:, -1]) / E - 1.0
        ret = np.where(exited, (px + d_j) / E - 1.0, np.where(expired, mtm, np.nan))
        ret_opt = np.where(exited, (px_opt + d_j) / E - 1.0, np.where(expired, mtm, np.nan))
    # MAE: lows of the bars before the exit bar + the exit bar's contribution
    Lf = np.where(np.isfinite(L), L, np.inf)
    runmin = np.minimum.accumulate(Lf, axis=1)
    prior_min = np.concatenate([np.full((N, 1), np.inf), runmin[:, :-1]], axis=1)[rows, j]
    if stop_mode == "intrabar":
        last = np.where(g_tp, o_j, np.where(is_sl, sl_px, L[rows, j]))
    else:
        last = np.where(g_tp, o_j, L[rows, j])
    with np.errstate(divide="ignore", invalid="ignore"):
        m = np.where(exited, np.minimum(prior_min, last), np.where(expired, runmin[:, -1], np.nan)) / E - 1.0
    mae = np.where(exited | expired, np.minimum(np.where(np.isfinite(m), m, 0.0), 0.0), np.nan)

    def lab(tp_mask):
        return np.where(tp_mask, DB_TP, np.where(exited, DB_SL, np.where(
            censored, DB_CENSORED, np.where(expired, DB_EXPIRED, DB_INVALID))))
    return {"status": lab(is_tp), "status_opt": lab(is_tp_opt), "days": np.where(exited, first_exit + 1.0, np.nan),
            "exit_price": px, "exit_price_opt": px_opt, "ret": ret, "ret_opt": ret_opt, "ambiguous": a,
            "gap": exited & np.where(is_tp, g_tp, g_sl), "mae": mae,
            "censor_at": np.where(censored, first_bad + 1.0, np.nan), "tp": TP, "sl": SL}


@dataclass(frozen=True)
class Exit:
    status: str                     # tp, sl, expired, censored, open, invalid (conservative)
    status_opt: str                 # same with an ambiguous bar resolved as TP
    tp: float
    sl: float
    stop_mode: str
    days: Optional[int]
    exit_price: Optional[float]
    exit_price_opt: Optional[float]
    ret: Optional[float]
    ret_opt: Optional[float]
    ambiguous: bool
    gap: bool
    mae: Optional[float]
    censor_at: Optional[int]
    bars_seen: int

    def as_dict(self) -> Dict:
        return asdict(self)


def double_barrier_path(entry: float, tp: float, sl: float, bars: pd.DataFrame, h_max: Optional[int] = None,
                        stop_mode: str = "intrabar", dividend_col: str = "dividend") -> Exit:
    """One path: `bars` = the sessions after t0 in order (open, high, low, close[, dividend]); at most h_max are
    used. Without an exit and with fewer than h_max bars the status is `open` (still running)."""
    b = bars.iloc[: h_max] if h_max is not None else bars
    n = len(b)
    if n == 0:
        return Exit(DB_OPEN, DB_OPEN, float(tp), float(sl), stop_mode, None, None, None, None, None, False, False,
                    None, None, 0)
    div = b[dividend_col].to_numpy(dtype=float) if dividend_col in b.columns else None
    r = double_barrier([entry], [tp], [sl], b["open"].to_numpy(dtype=float), b["high"].to_numpy(dtype=float),
                       b["low"].to_numpy(dtype=float), b["close"].to_numpy(dtype=float), div, stop_mode=stop_mode)
    st, st_opt = str(r["status"][0]), str(r["status_opt"][0])
    if st == DB_EXPIRED and h_max is not None and n < h_max:
        st = st_opt = DB_OPEN
    days, cen = r["days"][0], r["censor_at"][0]
    running = st == DB_OPEN
    return Exit(st, st_opt, float(tp), float(sl), stop_mode, int(days) if np.isfinite(days) else None,
                _f(r["exit_price"][0]), _f(r["exit_price_opt"][0]), None if running else _f(r["ret"][0]),
                None if running else _f(r["ret_opt"][0]), bool(r["ambiguous"][0]), bool(r["gap"][0]),
                _f(r["mae"][0]), int(cen) if np.isfinite(cen) else None, n)
