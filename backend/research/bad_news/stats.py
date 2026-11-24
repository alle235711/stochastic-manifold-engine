"""research/bad_news/stats.py — week-cluster bootstrap and the growth arithmetic (pure)."""

from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np
import pandas as pd


def week_key(ts: pd.Series) -> np.ndarray:
    iso = pd.to_datetime(ts).dt.isocalendar()
    return (iso["year"].astype(int) * 100 + iso["week"].astype(int)).to_numpy()


def cluster_boot_mean(x: np.ndarray, clusters: np.ndarray, B: int, seed: int, ci: float = 0.90) -> Dict:
    x = np.asarray(x, float)
    n = len(x)
    out = {"n": int(n)}
    if n == 0:
        return {**out, "mean": None, "lo": None, "hi": None}
    out["mean"] = float(x.mean())
    if n < 2:
        return {**out, "lo": None, "hi": None}
    uniq, inv = np.unique(clusters, return_inverse=True)
    G = len(uniq)
    sums = np.bincount(inv, weights=x, minlength=G)
    cnts = np.bincount(inv, minlength=G).astype(float)
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, G, size=(B, G))
    bs = sums[draws].sum(1) / cnts[draws].sum(1)
    a = (1 - ci) / 2
    out.update({"lo": float(np.quantile(bs, a)), "hi": float(np.quantile(bs, 1 - a)), "clusters": int(G),
                "se": float(bs.std(ddof=1))})
    return out


def cluster_boot_diff(xa: np.ndarray, ca: np.ndarray, xb: np.ndarray, cb: np.ndarray, B: int, seed: int,
                      ci: float = 0.90) -> Dict:
    """mean(a) - mean(b), the two classes resampled jointly by the union of week clusters."""
    xa, xb = np.asarray(xa, float), np.asarray(xb, float)
    if len(xa) == 0 or len(xb) == 0:
        return {"diff": None, "lo": None, "hi": None}
    uniq = np.unique(np.concatenate([ca, cb]))
    ia, ib = np.searchsorted(uniq, ca), np.searchsorted(uniq, cb)
    G = len(uniq)
    sa = np.bincount(ia, weights=xa, minlength=G); na = np.bincount(ia, minlength=G).astype(float)
    sb = np.bincount(ib, weights=xb, minlength=G); nb = np.bincount(ib, minlength=G).astype(float)
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, G, size=(B, G))
    with np.errstate(invalid="ignore", divide="ignore"):
        d = sa[draws].sum(1) / na[draws].sum(1) - sb[draws].sum(1) / nb[draws].sum(1)
    d = d[np.isfinite(d)]
    a = (1 - ci) / 2
    return {"diff": float(xa.mean() - xb.mean()), "lo": float(np.quantile(d, a)), "hi": float(np.quantile(d, 1 - a)),
            "n_a": int(len(xa)), "n_b": int(len(xb))}


def describe(x: np.ndarray, t: pd.Series, B: int, seed: int) -> Dict:
    x = np.asarray(x, float)
    out = cluster_boot_mean(x, week_key(t), B, seed)
    if len(x) == 0:
        return out
    tot = x.sum()
    top5 = np.sort(x)[::-1][:5].sum()
    out.update({
        "median": float(np.median(x)), "share_pos": float((x > 0).mean()), "sd": float(x.std(ddof=1)) if len(x) > 1 else None,
        "top5_share_of_total": float(top5 / tot) if tot > 0 else None,
        "p05": float(np.quantile(x, 0.05)),
        "per_year": {int(y): {"n": int(len(g)), "mean": float(g.mean())}
                     for y, g in pd.Series(x, index=pd.to_datetime(t).dt.year.to_numpy()).groupby(level=0)},
    })
    return out


def wilson(k: int, n: int, z: float = 1.6449) -> Dict:
    if n == 0:
        return {"k": k, "n": n, "p": None, "lo": None, "hi": None}
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return {"k": k, "n": n, "p": p, "lo": c - h, "hi": c + h}


G_TARGET = math.log(1.005)


def growth(e: float, s: float, nu: float, L: float, k_open: float, d: float) -> Dict:
    """max_f nu*(f e - f^2 s^2/2) - d with 0 <= f <= L / max(k_open, 1) (rules.ARITHMETIC)."""
    cap = L / max(k_open, 1.0)
    if s <= 0 or nu <= 0:
        return {"f": 0.0, "g": -d}
    f = min(max(e / (s * s), 0.0), cap)
    g = nu * (f * e - 0.5 * f * f * s * s) - d
    return {"f": f, "g": g, "f_cap": cap}


def gross_needed(s: float, nu: float, L: float, k_open: float, d: float, cost: float) -> Optional[float]:
    """Smallest gross mean per event e_g with growth(e_g - cost) >= G_TARGET (bisection)."""
    lo, hi = 0.0, 5.0
    if growth(hi - cost, s, nu, L, k_open, d)["g"] < G_TARGET:
        return None
    for _ in range(100):
        mid = (lo + hi) / 2
        if growth(mid - cost, s, nu, L, k_open, d)["g"] >= G_TARGET:
            hi = mid
        else:
            lo = mid
    return hi
