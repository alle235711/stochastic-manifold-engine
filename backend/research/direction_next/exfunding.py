"""
research/direction_next/exfunding.py — pure maths of the ex-funding capture (no I/O, numpy/pandas only).

Events are built from ONE symbol's 1-hour bars and settlements (see rules.py for every definition):
    k = |f|, x = -s ln(O+/C-), G = k + x, a = -s ln(C-/O-), b = -s ln(C+/O+), s = sign(f).
Statistics: means per cell, a cluster bootstrap over UTC days (event-weighted), per-day means, the verdict rule.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from . import rules

HOUR_MS = rules.HOUR_MS
DAY_MS = 24 * HOUR_MS

EVENT_COLUMNS = [
    "symbol", "T", "day", "f", "f_prev", "s", "k", "x", "G", "a", "b", "volume_plus",
]


def normalize_instant(t_ms: int, tol_ms: int = rules.INSTANT_TOLERANCE_MS) -> Optional[int]:
    """Nearest exact hour of a settlement time, or None if it is farther than `tol_ms` from it."""
    t = int(round(int(t_ms) / 1000.0)) * 1000  # sub-second jitter first (as crypto.f1.carry does)
    h = int(round(t / HOUR_MS)) * HOUR_MS
    return h if abs(t - h) <= tol_ms else None


def build_events(
    symbol: str,
    bars: pd.DataFrame,
    settlements: pd.DataFrame,
    *,
    t_from_ms: int,
    t_to_ms: int,
    volume_col: str = "notional",
) -> Dict[str, object]:
    """Events of one symbol.

    bars: columns open_time (ms, bar start), open, close, n (trades), and `volume_col` (notional of the bar);
    settlements: columns time (ms), f. Only instants T with t_from_ms <= T <= t_to_ms are kept, and only if both
    bars B- = [T-1h, T) and B+ = [T, T+1h) exist with n >= 1. Returns {"events": DataFrame, "counts": dict}.
    """
    counts = {"settlements": int(len(settlements)), "off_hour": 0, "out_of_window": 0, "duplicate_instant": 0,
              "missing_bar": 0, "no_trade_bar": 0, "zero_or_nan_f": 0, "kept": 0}
    if len(settlements) == 0:
        return {"events": pd.DataFrame(columns=EVENT_COLUMNS), "counts": counts}
    st = settlements[["time", "f"]].copy()
    st["T"] = [normalize_instant(t) for t in st["time"].to_numpy()]
    counts["off_hour"] = int(st["T"].isna().sum())
    st = st.dropna(subset=["T"])
    st["T"] = st["T"].astype("int64")
    st = st.sort_values(["T", "time"])
    dup = st["T"].duplicated(keep="first")
    counts["duplicate_instant"] = int(dup.sum())
    st = st[~dup]
    # previous settlement of the same symbol (causal selector), computed before the window cut
    st["f_prev"] = st["f"].shift(1)
    inwin = (st["T"] >= t_from_ms) & (st["T"] <= t_to_ms)
    counts["out_of_window"] = int((~inwin).sum())
    st = st[inwin]
    bad_f = ~np.isfinite(st["f"].to_numpy(dtype=float)) | (st["f"].to_numpy(dtype=float) == 0.0)
    counts["zero_or_nan_f"] = int(bad_f.sum())
    st = st[~bad_f]

    b = bars.set_index("open_time")
    if not b.index.is_unique:
        b = b[~b.index.duplicated(keep="first")]
    T = st["T"].to_numpy(dtype="int64")
    minus = b.reindex(T - HOUR_MS)
    plus = b.reindex(T)
    missing = minus["open"].isna().to_numpy() | plus["open"].isna().to_numpy()
    no_trade = (~missing) & ((minus["n"].fillna(0).to_numpy() < 1) | (plus["n"].fillna(0).to_numpy() < 1))
    counts["missing_bar"] = int(missing.sum())
    counts["no_trade_bar"] = int(no_trade.sum())
    ok = ~missing & ~no_trade
    f = st["f"].to_numpy(dtype=float)[ok]
    s = np.sign(f)
    o_m, c_m = minus["open"].to_numpy(dtype=float)[ok], minus["close"].to_numpy(dtype=float)[ok]
    o_p, c_p = plus["open"].to_numpy(dtype=float)[ok], plus["close"].to_numpy(dtype=float)[ok]
    k = np.abs(f)
    x = -s * np.log(o_p / c_m)
    ev = pd.DataFrame({
        "symbol": symbol,
        "T": T[ok],
        "day": T[ok] // DAY_MS,
        "f": f,
        "f_prev": st["f_prev"].to_numpy(dtype=float)[ok],
        "s": s,
        "k": k,
        "x": x,
        "G": k + x,
        "a": -s * np.log(c_m / o_m),
        "b": -s * np.log(c_p / o_p),
        "volume_plus": plus[volume_col].to_numpy(dtype=float)[ok],
    })
    counts["kept"] = int(len(ev))
    return {"events": ev[EVENT_COLUMNS], "counts": counts}


def causal_capture(ev: pd.DataFrame) -> pd.DataFrame:
    """Re-sign the events with the side chosen from f_prev (known before the instant): G_c = s_prev (f - ln(O+/C-))."""
    out = ev[np.isfinite(ev["f_prev"].to_numpy(dtype=float)) & (ev["f_prev"].to_numpy(dtype=float) != 0)].copy()
    sp = np.sign(out["f_prev"].to_numpy(dtype=float))
    # ln(O+/C-) = -s x  (s = sign(f) of the event)
    lnr = -out["s"].to_numpy(dtype=float) * out["x"].to_numpy(dtype=float)
    out["G"] = sp * (out["f"].to_numpy(dtype=float) - lnr)
    out["k"] = sp * out["f"].to_numpy(dtype=float)
    out["x"] = -sp * lnr
    out["s"] = sp
    return out


def select(ev: pd.DataFrame, threshold: float, side: str, key: str = "f") -> pd.DataFrame:
    v = ev[key].to_numpy(dtype=float)
    m = np.abs(v) >= threshold
    if side == "long":
        m &= v < 0
    elif side == "short":
        m &= v > 0
    elif side != "pooled":
        raise ValueError(f"unknown side {side!r}")
    return ev[m]


def cluster_bootstrap_mean(values: np.ndarray, clusters: np.ndarray, *, B: int, seed: int) -> Dict[str, float]:
    """Event-weighted mean with a percentile CI from resampling whole clusters (days) with replacement."""
    values = np.asarray(values, dtype=float)
    clusters = np.asarray(clusters)
    n = len(values)
    if n == 0:
        return {"n": 0, "n_days": 0, "mean": float("nan"), "lo90": float("nan"), "hi90": float("nan"),
                "se": float("nan")}
    uniq, inv = np.unique(clusters, return_inverse=True)
    S = np.bincount(inv, weights=values)
    N = np.bincount(inv).astype(float)
    rng = np.random.default_rng(seed)
    D = len(uniq)
    idx = rng.integers(0, D, size=(B, D))
    num = S[idx].sum(axis=1)
    den = N[idx].sum(axis=1)
    boot = num / den
    return {
        "n": int(n),
        "n_days": int(D),
        "mean": float(values.mean()),
        "lo90": float(np.quantile(boot, 0.05)),
        "hi90": float(np.quantile(boot, 0.95)),
        "se": float(boot.std(ddof=1)) if B > 1 else float("nan"),
    }


def per_day_mean(values: np.ndarray, clusters: np.ndarray) -> float:
    if len(values) == 0:
        return float("nan")
    uniq, inv = np.unique(np.asarray(clusters), return_inverse=True)
    S = np.bincount(inv, weights=np.asarray(values, dtype=float))
    N = np.bincount(inv)
    return float(np.mean(S / N))


def drop_best_days(ev: pd.DataFrame, value: np.ndarray, n_days: int) -> np.ndarray:
    """Mask that removes the `n_days` days with the largest summed `value`."""
    s = pd.Series(value, index=ev.index).groupby(ev["day"]).sum().sort_values(ascending=False)
    worst = set(s.index[:n_days])
    return ~ev["day"].isin(worst).to_numpy()


def verdict(stat: Mapping[str, float], cost: float) -> str:
    m = stat["mean"] - cost
    if not np.isfinite(m):
        return "NO_EVENTS"
    if stat["lo90"] - cost > 0:
        return "PASS"
    if m <= 0:
        return "NEGATIVE"
    return "INDETERMINATE"


def cell_summary(ev: pd.DataFrame, cost_grid: Sequence[float], *, B: int, seed: int) -> Dict[str, object]:
    """Everything reported for one (threshold, side) selection."""
    out: Dict[str, object] = {"n": int(len(ev))}
    if len(ev) == 0:
        return out
    G = ev["G"].to_numpy(dtype=float)
    days = ev["day"].to_numpy()
    st = cluster_bootstrap_mean(G, days, B=B, seed=seed)
    out.update({
        "n_days": st["n_days"],
        "G": st,
        "k_mean": float(ev["k"].mean()),
        "x_mean": float(ev["x"].mean()),
        "a_mean": float(ev["a"].mean()),
        "b_mean": float(ev["b"].mean()),
        "lambda": float(-ev["x"].mean() / ev["k"].mean()) if ev["k"].mean() != 0 else float("nan"),
        "G_per_day_mean": per_day_mean(G, days),
        "G_median": float(np.median(G)),
        "share_G_positive": float((G > 0).mean()),
        "net": {f"{c:.4f}": {"mean": st["mean"] - c, "lo90": st["lo90"] - c, "hi90": st["hi90"] - c,
                             "verdict": verdict(st, c)} for c in cost_grid},
    })
    if st["n_days"] > 5:
        m = drop_best_days(ev, G, 5)
        out["G_without_5_best_days"] = float(G[m].mean()) if m.any() else float("nan")
    return out


def by_year(ev: pd.DataFrame) -> Dict[str, Dict[str, float]]:
    yrs = pd.to_datetime(ev["T"], unit="ms", utc=True).dt.year
    res = {}
    for y, g in ev.groupby(yrs.to_numpy()):
        res[str(int(y))] = {"n": int(len(g)), "G_mean": float(g["G"].mean()), "k_mean": float(g["k"].mean()),
                            "x_mean": float(g["x"].mean())}
    return res


def capacity_bound(ev: pd.DataFrame, *, cost: float, capital: float, leverage: Iterable[float], phi: float,
                   n_days: float) -> Dict[str, float]:
    """Upper bound of the daily return on capital at the measured G (rules.Q3)."""
    out = {}
    G = ev["G"].to_numpy(dtype=float)
    V = ev["volume_plus"].to_numpy(dtype=float)
    for L in leverage:
        notional = np.minimum(L * capital, phi * np.nan_to_num(V, nan=0.0))
        pnl = notional * (G - cost)
        out[f"L{int(L)}"] = float(pnl.sum() / capital / n_days) if n_days > 0 else float("nan")
    out["events_per_day"] = float(len(ev) / n_days) if n_days > 0 else float("nan")
    out["median_notional_cap_usd"] = float(np.median(phi * V)) if len(V) else float("nan")
    return out


def run_grid(ev: pd.DataFrame, spec: Mapping[str, object], *, B: int, seed: int,
             capacity_floor: float = 1e5) -> Dict[str, object]:
    """All cells of a quick check (rules.Q1 / rules.Q2), the causal and capacity variants, per year."""
    res: Dict[str, object] = {"cells": {}, "causal": {}, "capacity_screen": {}, "per_year": {}}
    costs = list(spec["costs"])  # type: ignore[arg-type]
    for th in spec["thresholds"]:  # type: ignore[union-attr]
        for side in spec["sides"]:  # type: ignore[union-attr]
            sel = select(ev, th, side)
            res["cells"][f"{th:.5f}|{side}"] = cell_summary(sel, costs, B=B, seed=seed)
        sel = select(ev, th, "pooled")
        res["per_year"][f"{th:.5f}"] = by_year(sel) if len(sel) else {}
        big = sel[sel["volume_plus"].to_numpy(dtype=float) >= capacity_floor]
        res["capacity_screen"][f"{th:.5f}"] = cell_summary(big, costs, B=B, seed=seed)
        cz = causal_capture(select(ev, th, "pooled", key="f_prev"))
        res["causal"][f"{th:.5f}"] = cell_summary(cz, costs, B=B, seed=seed)
    return res
