# flake8: noqa: E501  (long prose lines in docstrings / generated markdown)
"""
crypto/f1/robustness.py — the fade trade per (pct, tail, horizon), its legs, and how fragile its net is (pure: DataFrames).

Trade: FADE = long the perp after a LOW-funding extreme, short after a HIGH one (sign: lo -> +1, hi -> -1). Per event
  price   = sign * perp return over the window          (perp Open to perp Open)
  carry   = -sign * funding paid by a long              (a short receives what a long pays; fraction of the entry notional)
  gross   = price + carry
  net     = gross - 2 * taker fee                       (None if the fee is unknown: no net figure)
  net_s1  = net - S                                     (S = spread proxy of the 24 bars before the entry, round trip = one
  net_s2  = net - 2 S                                    full spread; 2x is a stress that also covers impact/slippage)
Events whose window has a funding hole (`cgap`) are excluded by default (carry unreliable); events with an incomplete
price window are excluded and counted by reason. Inference: cluster bootstrap by UTC day (events of one day share the
market shock), mean only. Slices (year, volume decile of the event pool, funding interval, BTC 7-day regime) and the
concentration checks are DESCRIPTIVE: each is one more look at the same data, not an independent test.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from ..events import STATUS_COMPLETE
from ..stats import cluster_bootstrap_means
from .build import hname

BTC_REGIME_EDGE = 0.05  # |7-day BTC return| below this = "flat"
TOP_FRACTIONS = (0.01, 0.05)
TOP_DAYS_DROPPED = 5


def sign_of(tail: str) -> float:
    return 1.0 if tail == "lo" else -1.0


def cell_frame(
    ev: pd.DataFrame, pct: float, tail: str, h: int, taker_fee: Optional[float], *, exclude_carry_gap: bool = True
) -> Dict[str, Any]:
    """The fade legs of one cell (events with a complete price window), plus counts of what was left out."""
    n = hname(h)
    g = ev[(ev["pct"] == pct) & (ev["tail"] == tail)]
    s = sign_of(tail)
    ret = g[f"ret_{n}"].to_numpy(float)
    complete = np.isfinite(ret) & (g[f"status_{n}"].to_numpy(str) == STATUS_COMPLETE)
    cgap = g[f"cgap_{n}"].to_numpy(float) > 0
    use = complete & ~(cgap if exclude_carry_gap else np.zeros_like(cgap))
    reasons: Dict[str, int] = {}
    for r in g.loc[~complete, f"status_{n}"].astype(str):
        reasons[r] = reasons.get(r, 0) + 1
    price = s * ret
    carry = -s * g[f"carry_long_{n}"].to_numpy(float)
    gross = price + carry
    fee = None if taker_fee is None else 2.0 * taker_fee
    net = gross - fee if fee is not None else np.full(gross.shape, np.nan)
    S = g["spread_perp"].to_numpy(float)
    df = pd.DataFrame(
        {
            "symbol": g["symbol"].to_numpy(str),
            "day": g["day"].to_numpy(str),
            "year": g["day"].str[:4].to_numpy(str),
            "interval_h": g["interval_h"].to_numpy(float),
            "qv24": g["qv24"].to_numpy(float),
            "btc_ret7d": g["btc_ret7d"].to_numpy(float),
            "rate": g["rate"].to_numpy(float),
            "spread": S,
            "price": price,
            "carry": carry,
            "gross": gross,
            "net": net,
            "net_s1": net - S,
            "net_s2": net - 2.0 * S,
        }
    )[use].reset_index(drop=True)
    return {
        "frame": df,
        "n_events": int(len(g)),
        "n_complete": int(complete.sum()),
        "n_incomplete_by_reason": dict(sorted(reasons.items())),
        "n_carry_gap": int((complete & cgap).sum()),
        "carry_gap_excluded": bool(exclude_carry_gap),
        "round_trip_taker_cost": fee,
    }


LEGS = ("price", "carry", "gross", "net")


def summarize(df: pd.DataFrame, columns: Sequence[str] = LEGS, *, B: int = 2000) -> Dict[str, Any]:
    if df.empty:
        return {"n": 0, "n_days": 0, **{c: {"mean": None, "lo": None, "hi": None} for c in columns}}
    res = cluster_bootstrap_means({c: df[c].to_numpy(float) for c in columns}, df["day"], B=B)
    out: Dict[str, Any] = {"n": int(len(df)), "n_days": int(df["day"].nunique())}
    for c in columns:
        out[c] = {k: res[c][k] for k in ("mean", "lo", "hi", "share_positive", "n")}
    return out


def concentration(net: np.ndarray, fractions: Sequence[float] = TOP_FRACTIONS) -> Dict[str, Any]:
    """How much of the SUM of the net comes from the best events, and what the mean is without them."""
    v = np.sort(np.asarray(net, float)[np.isfinite(net)])[::-1]
    n = v.size
    tot = float(v.sum()) if n else float("nan")
    out: Dict[str, Any] = {"n": int(n), "mean": float(v.mean()) if n else None, "sum": tot if n else None}
    for f in fractions:
        k = max(1, int(np.ceil(f * n))) if n else 0
        top = float(v[:k].sum()) if n else float("nan")
        rest = v[k:]
        out[f"top{f * 100:g}pct"] = {
            "k": int(k),
            "share_of_sum": (top / tot) if n and tot > 0 else None,  # undefined if the total is not positive
            "mean_top": float(v[:k].mean()) if n else None,
            "mean_without": float(rest.mean()) if rest.size else None,
        }
    return out


def _group_rows(
    df: pd.DataFrame, key: pd.Series, order: Optional[Sequence[str]] = None, *, B: int
) -> List[Dict[str, Any]]:
    rows = []
    groups = sorted(set(key.astype(str))) if order is None else [g for g in order if g in set(key.astype(str))]
    for gname in groups:
        sub = df[key.astype(str) == gname]
        rows.append({"group": gname, **summarize(sub, B=B)})
    return rows


def volume_decile_labels(qv24: np.ndarray) -> pd.Series:
    """D1 (lowest trailing 24 h quote volume) .. D10 over the events of the cell; 'n/a' where the volume is unknown."""
    q = pd.Series(np.asarray(qv24, float))
    lab = pd.Series("n/a", index=q.index, dtype=object)
    fin = q.notna()
    if fin.sum() >= 10:
        r = q[fin].rank(method="first")
        dec = np.ceil(r / (fin.sum() / 10.0)).clip(1, 10).astype(int)
        lab[fin] = "D" + dec.astype(str)
    return lab


def btc_regime_labels(r7: np.ndarray, edge: float = BTC_REGIME_EDGE) -> pd.Series:
    r = np.asarray(r7, float)
    return pd.Series(np.where(~np.isfinite(r), "n/a", np.where(r <= -edge, "down", np.where(r >= edge, "up", "flat"))))


def interval_labels(iv: np.ndarray) -> pd.Series:
    return pd.Series(["n/a" if not np.isfinite(x) else f"{x:g}h" for x in np.asarray(iv, float)])


def robustness(df: pd.DataFrame, *, B: int = 2000) -> Dict[str, Any]:
    """All the slices of ONE cell (frame from `cell_frame`)."""
    out: Dict[str, Any] = {"all": summarize(df, B=B), "concentration": concentration(df["net"].to_numpy(float))}
    if df.empty:
        return {
            **out,
            "by_year": [],
            "by_volume_decile": [],
            "by_interval": [],
            "by_btc_regime": [],
            "drop_top_days": None,
        }
    out["by_year"] = _group_rows(df, df["year"], B=B)
    out["by_volume_decile"] = _group_rows(
        df, volume_decile_labels(df["qv24"].to_numpy(float)), [f"D{i}" for i in range(1, 11)] + ["n/a"], B=B
    )
    out["by_interval"] = _group_rows(df, interval_labels(df["interval_h"].to_numpy(float)), B=B)
    out["by_btc_regime"] = _group_rows(
        df, btc_regime_labels(df["btc_ret7d"].to_numpy(float)), ["down", "flat", "up", "n/a"], B=B
    )
    counts = df.groupby("day").size().sort_values(ascending=False, kind="stable")
    dropped = sorted(counts.index[:TOP_DAYS_DROPPED].tolist())
    out["drop_top_days"] = {
        "dropped_days": dropped,
        "events_dropped": int(counts.iloc[:TOP_DAYS_DROPPED].sum()),
        **summarize(df[~df["day"].isin(dropped)], B=B),
    }
    return out


def spread_cost_table(df: pd.DataFrame, *, B: int = 2000) -> Dict[str, Any]:
    """Net with 0x / 1x / 2x the spread proxy, on the events that HAVE a proxy (the others are counted, not guessed)."""
    have = df[np.isfinite(df["spread"].to_numpy(float))]
    out = {"n_with_spread": int(len(have)), "n_without_spread": int(len(df) - len(have))}
    if have.empty:
        return {**out, "spread_mean": None, "spread_median": None, "net": None, "net_s1": None, "net_s2": None}
    res = cluster_bootstrap_means({c: have[c].to_numpy(float) for c in ("net", "net_s1", "net_s2")}, have["day"], B=B)
    out.update(
        spread_mean=float(have["spread"].mean()),
        spread_median=float(have["spread"].median()),
        **{c: {k: res[c][k] for k in ("mean", "lo", "hi")} for c in res},
    )
    return out
