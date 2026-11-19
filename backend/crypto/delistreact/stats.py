"""Pure statistics: the announcement day is the unit (mean of daily means, bootstrap of days), gates, power."""
from __future__ import annotations

import math

import numpy as np
from scipy.stats import norm

from crypto.delistreact import rules


def daily_means(v, day) -> tuple:
    """(days, daily means, events per day) over the finite values only; days sorted."""
    v = np.asarray(v, dtype=float)
    day = np.asarray(day)
    ok = np.isfinite(v)
    v, day = v[ok], day[ok]
    if v.size == 0:
        return np.zeros(0, dtype=np.int64), np.zeros(0), np.zeros(0, dtype=np.int64)
    uniq, inv = np.unique(day, return_inverse=True)
    s = np.bincount(inv, weights=v, minlength=uniq.size)
    n = np.bincount(inv, minlength=uniq.size)
    return uniq, s / n, n


def boot_day_means(dm, seed: int = rules.SEED, draws: int = rules.DRAWS) -> np.ndarray:
    dm = np.asarray(dm, dtype=float)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, dm.size, size=(draws, dm.size))
    return dm[pick].mean(axis=1)


def day_summary(v, day, year=None) -> dict:
    """Mean of daily means, bootstrap of days: lower95 (5 % quantile), ci90, SE, MDE, t; plus descriptive numbers."""
    days, dm, n = daily_means(v, day)
    vv = np.asarray(v, dtype=float)
    out = {"events": int(np.isfinite(vv).sum()), "days": int(days.size)}
    if days.size == 0:
        return out
    out.update(mean=float(dm.mean()), median_day=float(np.median(dm)), share_days_pos=float((dm > 0).mean()),
               sd_days=float(dm.std(ddof=1)) if dm.size > 1 else float("nan"),
               min_day=float(dm.min()), max_day=float(dm.max()))
    if days.size >= 2:
        b = boot_day_means(dm)
        se = float(b.std(ddof=1))
        out.update(lower95=float(np.quantile(b, 0.05)), ci90=[float(np.quantile(b, 0.05)), float(np.quantile(b, 0.95))],
                   lower90=float(np.quantile(b, 0.10)), se=se, t=float(dm.mean() / se) if se > 0 else float("nan"),
                   mde=float(rules.MDE_FACTOR * se), share_boot_le_0=float((b <= 0).mean()))
    return out


def without_best_days(v, day, k: int) -> dict:
    days, dm, n = daily_means(v, day)
    if days.size == 0:
        return {"k": k, "days": 0, "mean": float("nan")}
    order = np.argsort(dm)[::-1]
    keep = np.sort(order[k:])
    return {"k": int(min(k, days.size)), "days": int(keep.size),
            "mean": float(dm[keep].mean()) if keep.size else float("nan"),
            "best_days": [int(days[i]) for i in order[:k]],
            "share_of_sum_from_best": float(dm[order[:k]].sum() / dm.sum()) if dm.sum() != 0 else float("nan")}


def gate_cdl(v, day, year) -> dict:
    """The pre-registered gate C-DL on the primary cell. `year` aligned with `v`."""
    g = rules.GATE_CDL
    s = day_summary(v, day)
    v = np.asarray(v, dtype=float)
    day = np.asarray(day)
    year = np.asarray(year)
    c1 = s.get("mean", float("nan")) >= g["mean_min"]
    c2 = s.get("lower95", float("nan")) > g["lower95_min"]
    by_year = {}
    for y in g["years"]:
        m = year == y
        by_year[str(y)] = day_summary(v[m], day[m]) if m.any() else {"events": 0, "days": 0}
    c3 = all(by_year[str(y)].get("mean", float("nan")) > 0 for y in g["years"])
    wb = without_best_days(v, day, g["drop_best_days"])
    c4 = wb["mean"] > 0
    passed = bool(c1 and c2 and c3 and c4)
    if passed:
        label = "confirmed"
    elif s.get("mean", 0) > 0 and s.get("mde", 0) > 0.01:
        label = "not confirmed (power)"
    else:
        label = "not confirmed"
    return {"passed": passed, "label": label, "summary": s, "by_year": by_year, "without_best_days": wb,
            "conditions": {"mean_ge_1pct": bool(c1), "lower95_gt_0.3pct": bool(c2), "each_year_positive": bool(c3),
                           "positive_without_2_best_days": bool(c4)}}


def gate_g1(net, spot, day) -> dict:
    """G-DL1 on the events with a Kraken outcome: net day-mean > 0.5 %, >= half the Binance day-mean on the same
    events (and days), one-sided 90 % lower bound > 0."""
    net = np.asarray(net, dtype=float)
    spot = np.asarray(spot, dtype=float)
    day = np.asarray(day)
    both = np.isfinite(net) & np.isfinite(spot)
    s_net = day_summary(net[both], day[both])
    s_spot = day_summary(spot[both], day[both])
    g = rules.GATE_G1
    c1 = s_net.get("mean", float("nan")) > g["net_mean_min"]
    c2 = (s_spot.get("mean", float("nan")) > 0
          and s_net.get("mean", float("nan")) >= g["share_of_spot_min"] * s_spot.get("mean", float("nan")))
    c3 = s_net.get("lower90", float("nan")) > g["lower90_min"]
    return {"passed": bool(c1 and c2 and c3), "net": s_net, "spot_same_events": s_spot,
            "net_all_kraken_outcomes": day_summary(net, day),
            "conditions": {"net_mean_gt_0.5pct": bool(c1), "net_ge_half_spot": bool(c2), "lower90_gt_0": bool(c3)}}


def power_lower95(mu: float, sd_day: float, days: int, threshold: float = rules.GATE_CDL["lower95_min"]) -> float:
    """Normal approximation of P(lower95 > threshold) for a true mean mu (condition 2 of C-DL only)."""
    se = sd_day / math.sqrt(days)
    return float(norm.cdf((mu - threshold - 1.645 * se) / se))
