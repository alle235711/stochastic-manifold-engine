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
`first_passage` works on (N, H) arrays at once; `first_passage_path` is the one-path wrapper the
tracker uses.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, Optional, Sequence

import numpy as np
import pandas as pd

STATUS_FILLED, STATUS_OPEN, STATUS_CENSORED = "filled", "open_at_hmax", "censored"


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
