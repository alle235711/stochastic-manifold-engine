"""
research/oddlot/study.py — returns of the round trip R_OL, statistics, book simulation and the QO1 gate (pure).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Dict, List, Optional, Sequence

import numpy as np

from research import nyse_calendar as cal

from . import rules


def _d(x) -> Optional[date]:
    if x is None or isinstance(x, date):
        return x
    return date.fromisoformat(str(x)[:10])


def anchor_session(d: date) -> date:
    return d if cal.is_session(d) else cal.previous_session(d)


def entry_session(e0: date) -> date:
    return cal.add_sessions(anchor_session(e0), -rules.ENTRY_SESSIONS_BEFORE_E0)


def bar_on(bars: Sequence[dict], day: date) -> Optional[dict]:
    for b in bars:
        if b["date"] == day:
            return b
    return None


def first_bar_after(bars: Sequence[dict], day: date) -> Optional[dict]:
    for b in bars:
        if b["date"] > day:
            return b
    return None


def round_trip(ev: dict, bars: Sequence[dict], costs: Dict[str, Dict[str, float]]) -> dict:
    """Outcome of one event under rule R_OL. Never raises on missing data: returns a status."""
    e0 = _d(ev["e0"])
    D = entry_session(e0)
    b = bar_on(bars, D)
    if b is None:
        return {"status": "excluded:no_entry_bar", "entry_date": D.isoformat()}
    entry = b["high"]
    t = float(ev["t_pess"])
    ratio = t / entry if entry > 0 else float("inf")
    res = {"entry_date": D.isoformat(), "entry": entry, "t_pess": t, "ratio": ratio,
           "split_factor": b.get("split_factor", 1.0)}
    if entry > rules.CAPITAL_USD:
        return {**res, "status": "excluded:price_above_capital"}
    shares = min(rules.SHARES_MAX, int(math.floor(rules.CAPITAL_USD / entry)))
    notional = shares * entry
    res.update(shares=shares, notional=notional)
    out = ev.get("outcome")
    if out == "completed":
        pay = cal.add_sessions(anchor_session(_d(ev["outcome_date"])), rules.PAYMENT_SESSIONS_AFTER_COMPLETION)
        exit_px, exit_date = t, pay
    elif out == "terminated":
        nb = first_bar_after(bars, _d(ev["outcome_date"]))
        if nb is None:
            return {**res, "status": "excluded:no_exit_bar"}
        exit_px, exit_date = nb["low"], nb["date"]
    else:
        nb = bar_on(bars, cal.add_sessions(anchor_session(e0), 2))
        res["unk_exit"] = None if nb is None else nb["low"]
        res["status"] = "unknown"
        if nb is not None:
            g = nb["low"] / entry - 1.0
            res["gross_unk"] = g
            res["net_unk"] = {k: g - c["prop"] - c["fixed_usd"] / notional for k, c in costs.items()}
        res["exit_date"] = cal.add_sessions(anchor_session(e0), 2).isoformat()
        res["integrity_ok"] = 0.5 <= ratio <= 2.0
        return res
    g = exit_px / entry - 1.0
    res.update(exit=exit_px, exit_date=exit_date.isoformat(), gross=g,
               net={k: g - c["prop"] - c["fixed_usd"] / notional for k, c in costs.items()},
               hold_days=(exit_date - D).days, integrity_ok=0.5 <= ratio <= 2.0, status="outcome")
    return res


def cluster_bootstrap(values: Sequence[float], clusters: Sequence[str], n_boot: int, seed: int) -> np.ndarray:
    """Means of resampled clusters (clusters drawn with replacement, all their events kept)."""
    by: Dict[str, List[float]] = defaultdict(list)
    for v, c in zip(values, clusters):
        by[c].append(v)
    keys = sorted(by)
    sums = np.array([sum(by[k]) for k in keys])
    cnts = np.array([len(by[k]) for k in keys])
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(keys), size=(n_boot, len(keys)))
    return sums[idx].sum(axis=1) / cnts[idx].sum(axis=1)


def summarize(values: Sequence[float], clusters: Sequence[str], n_boot: int = rules.N_BOOT,
              seed: int = rules.SEED) -> dict:
    v = np.asarray(values, dtype=float)
    if len(v) == 0:
        return {"n": 0}
    boots = cluster_bootstrap(v, clusters, n_boot, seed)
    srt = np.sort(v)
    return {
        "n": int(len(v)),
        "n_clusters": len(set(clusters)),
        "mean": float(v.mean()),
        "median": float(np.median(v)),
        "share_pos": float((v > 0).mean()),
        "sd": float(v.std(ddof=1)) if len(v) > 1 else None,
        "se_boot": float(boots.std(ddof=1)),
        "ci90": [float(np.quantile(boots, 0.05)), float(np.quantile(boots, 0.95))],
        "lb95_one_sided": float(np.quantile(boots, 0.05)),
        "mean_wo_best3": float(srt[:-3].mean()) if len(v) > 3 else None,
        "min": float(v.min()),
        "max": float(v.max()),
    }


def gate(primary: dict, n_eligible: int, n_excluded: int) -> dict:
    g = rules.GATE
    excl_share = n_excluded / n_eligible if n_eligible else 1.0
    if primary.get("n", 0) < g["min_events_with_outcome"] or excl_share > g["max_excluded_share"]:
        return {"verdict": "INDETERMINATE", "excluded_share": excl_share, "conditions": None}
    cond = {
        "mean_ge_0.5pct": primary["mean"] >= 0.005,
        "lb95_gt_0": primary["lb95_one_sided"] > 0,
        "mean_wo_best3_gt_0": (primary["mean_wo_best3"] or -1) > 0,
        "median_gt_0": primary["median"] > 0,
    }
    return {"verdict": "PASS" if all(cond.values()) else "FAIL", "excluded_share": excl_share, "conditions": cond}


def book(trades: Sequence[dict], start: date, end: date, cost_key: str = "primary") -> dict:
    """Cash book of CAPITAL_USD: take each event in entry order if enough cash is free for its shares; P&L at exit.

    Position size is recomputed on current equity (shares = min(99, floor(free_cash / entry))). Growth reported as
    ln(final / initial) per calendar day of [start, end]."""
    cash = rules.CAPITAL_USD
    open_pos: List[dict] = []
    taken = skipped = 0
    events = sorted(trades, key=lambda t: (t["entry_date"], t.get("adsh", "")))
    for t in events:
        D = _d(t["entry_date"])
        still = []
        for p in open_pos:
            if _d(p["exit_date"]) <= D:
                cash += p["proceeds"]
            else:
                still.append(p)
        open_pos = still
        sh = min(rules.SHARES_MAX, int(math.floor(cash / t["entry"])))
        if sh < 1:
            skipped += 1
            continue
        c = rules.COSTS[cost_key]
        cost_out = sh * t["entry"] * (1 + c["prop"]) + c["fixed_usd"]
        if cost_out > cash:
            skipped += 1
            continue
        cash -= cost_out
        exit_px = t["exit"] if "exit" in t else t["unk_exit"]
        open_pos.append({"exit_date": t["exit_date"], "proceeds": sh * exit_px})
        taken += 1
    final = cash + sum(p["proceeds"] for p in open_pos)
    days = max((end - start).days, 1)
    g = math.log(final / rules.CAPITAL_USD) / days
    return {"taken": taken, "skipped": skipped, "final_usd": final, "days": days,
            "log_growth_per_day": g, "pct_per_day": math.expm1(g) * 100}
