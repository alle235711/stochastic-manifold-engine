"""
research/bad_news/events.py — crash events seen at the close of session t (pure, causal).

Rules: rules.EVENTS. Every input of the decision at t is either known before t (beta, sigma, eligibility from
sessions t-250..t-1 / t-60..t-1) or is the close of t itself (stock return, SPY return, same-sector returns). The open
of t+1 is only required to exist (it is the entry price), never used in the decision. Truncation invariance (the events
up to t do not change when the panel is cut after t+1) is tested.
"""

from __future__ import annotations

from typing import Dict, Mapping, Optional

import numpy as np
import pandas as pd

from . import rules

WIN = 250
MIN_OBS = 200
DV_WIN = 60
DV_MIN = 40


def rolling_beta_sigma(R: pd.DataFrame, m: pd.Series) -> Dict[str, pd.DataFrame]:
    """OLS of each column of R on m over the WIN sessions BEFORE t (t-250..t-1), joint valid obs only.

    Returns beta (unclipped), sigma (std ddof=1 of the OLS residuals) and the obs count, aligned on t.
    """
    M = pd.DataFrame(np.repeat(m.to_numpy()[:, None], R.shape[1], axis=1), index=R.index, columns=R.columns)
    valid = R.notna() & M.notna()
    x = M.where(valid)
    y = R.where(valid)
    roll = lambda df: df.rolling(WIN, min_periods=1).sum().shift(1)  # noqa: E731  (window ends at t-1)
    n = roll(valid.astype(float))
    sx, sy = roll(x.fillna(0.0)), roll(y.fillna(0.0))
    sxx, syy, sxy = roll((x * x).fillna(0.0)), roll((y * y).fillna(0.0)), roll((x * y).fillna(0.0))
    with np.errstate(invalid="ignore", divide="ignore"):
        cxx = sxx - sx * sx / n
        cyy = syy - sy * sy / n
        cxy = sxy - sx * sy / n
        beta = cxy / cxx
        ssr = (cyy - cxy * cxy / cxx).clip(lower=0.0)
        sigma = np.sqrt(ssr / (n - 1.0))
    ok = n >= MIN_OBS
    return {"beta": beta.where(ok), "sigma": sigma.where(ok), "n": n}


def eligibility(raw_close: pd.DataFrame, volume: pd.DataFrame) -> pd.DataFrame:
    """Price >= 5 at t-1 and 60-day median dollar volume (t-60..t-1, >= 40 values) >= 20e6 (known before t)."""
    e = rules.EVENTS["eligible"]
    dv = (raw_close * volume).rolling(DV_WIN, min_periods=DV_MIN).median().shift(1)
    px = raw_close.shift(1)
    return (px >= e["raw_close_prev_min_usd"]) & (dv >= e["median_dollar_volume_60d_min_usd"])


def dollar_volume_60(raw_close: pd.DataFrame, volume: pd.DataFrame) -> pd.DataFrame:
    return (raw_close * volume).rolling(DV_WIN, min_periods=DV_MIN).median().shift(1)


def sector_excess(r: pd.DataFrame, elig: pd.DataFrame, sector: Mapping[str, str], min_others: int = 5) -> pd.DataFrame:
    """s_{i,t} = r_{i,t} - mean of the other eligible same-sector members' r_{j,t}; NaN when < min_others."""
    out = pd.DataFrame(np.nan, index=r.index, columns=r.columns)
    rr = r.where(elig)
    secs = pd.Series({c: sector.get(c) for c in r.columns})
    for sec, cols in secs.groupby(secs).groups.items():
        cols = list(cols)
        block = rr[cols]
        tot = block.sum(axis=1, min_count=1)
        cnt = block.notna().sum(axis=1)
        for c in cols:
            own = block[c]
            others_n = cnt - own.notna().astype(int)
            others_sum = tot - own.fillna(0.0)
            mean_others = (others_sum / others_n).where(others_n >= min_others)
            out[c] = r[c] - mean_others
    return out


def detect(
    adj_open: pd.DataFrame,
    adj_close: pd.DataFrame,
    raw_close: pd.DataFrame,
    volume: pd.DataFrame,
    market: pd.Series,
    sector: Mapping[str, str],
    cik: Mapping[str, str],
    signal_first: str,
    signal_last: str,
    etf_mode: bool = False,
) -> pd.DataFrame:
    """Crash events (one row each), declustered per issuer. No post-event price is read."""
    sessions = adj_close.index
    r = adj_close / adj_close.shift(1) - 1.0
    mret = market / market.shift(1) - 1.0
    bs = rolling_beta_sigma(r, mret)
    beta = bs["beta"].clip(lower=0.0, upper=3.0)
    sigma = bs["sigma"]
    e = r - beta.mul(mret, axis=0)
    if etf_mode:
        elig = adj_close.shift(1).notna() & r.notna()
        s = e.copy()
        thr_floor = 0.03
    else:
        elig = eligibility(raw_close, volume)
        s = sector_excess(r, elig, sector)
        s = s.where(s.notna(), e)
        thr_floor = rules_floor()
    thr = np.maximum(thr_floor, 4.0 * sigma)
    entry_ok = adj_open.shift(-1).notna()  # the entry price must exist (not used in the decision)
    cond = elig & r.notna() & beta.notna() & sigma.notna() & (e <= -thr) & entry_ok
    if not etf_mode:
        cond &= s <= -0.05
    lo, hi = pd.Timestamp(signal_first), pd.Timestamp(signal_last)
    in_sig = np.asarray((sessions >= lo) & (sessions <= hi))
    cond &= pd.DataFrame(np.repeat(in_sig[:, None], r.shape[1], axis=1), index=sessions, columns=r.columns)
    dv = dollar_volume_60(raw_close, volume) if not etf_mode else pd.DataFrame(1.0, index=sessions, columns=r.columns)
    pos = {d: i for i, d in enumerate(sessions)}
    rows = []
    stacked = cond.stack()
    for (t, tk), flag in stacked[stacked].items():
        rows.append({
            "ticker": tk, "cik": str(cik.get(tk, tk)), "t": t, "t_idx": pos[t],
            "r": float(r.at[t, tk]), "mkt": float(mret.at[t]), "beta": float(beta.at[t, tk]),
            "sigma": float(sigma.at[t, tk]), "e": float(e.at[t, tk]), "s": float(s.at[t, tk]),
            "z": float(e.at[t, tk] / sigma.at[t, tk]), "dv60": float(dv.at[t, tk]),
            "sector": sector.get(tk, "ETF" if etf_mode else None),
        })
    ev = pd.DataFrame(rows)
    if ev.empty:
        return ev
    # one event per (CIK, t): the share class with the larger 60-day median dollar volume
    ev = ev.sort_values(["cik", "t", "dv60"], ascending=[True, True, False]).drop_duplicates(["cik", "t"])
    # decluster per issuer: after an event at t, nothing in t+1..t+20
    keep = []
    gap = 20
    for _, g in ev.sort_values(["cik", "t_idx"]).groupby("cik", sort=False):
        last = -10**9
        for idx, row in g.iterrows():
            if row["t_idx"] > last + gap:
                keep.append(idx)
                last = row["t_idx"]
    ev = ev.loc[keep].sort_values(["t", "ticker"]).reset_index(drop=True)
    return ev


def rules_floor() -> float:
    return 0.05
