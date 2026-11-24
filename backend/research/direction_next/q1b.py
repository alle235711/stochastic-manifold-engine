"""
research/direction_next/q1b.py — QN1b, a STRICTER diagnostic added after QN1 (declared as such).

Why: QN1 (registry line 3) passed at 1-hour-bar resolution: the first trade after the funding instant is about the
same price as the last trade before it (x ~ -0.02 %), but the receiver's price falls by ~|f| over the following hour
(b ~ -0.55 %). 1-hour bars cannot tell "after the instant" from "in the first minute after it", and Binance settles
with a tolerance of up to 15 s, so a real round trip must be in before T-15 s and out after T+15 s. QN1b re-measures
the QN1 primary events with 1-minute bars and the WORST price of the minute on each side.

Pre-registered (RULES_Q1B, sha256 of this file in the registry line written BEFORE any 1-minute bar is read).
Interpretation fixed in advance: QN1b can only weaken the direction. NEGATIVE => the direction is closed at the quick
check whatever QN1/QN2 say; PASS => the direction gate of rules.DIRECTION_GATE is unchanged.

    python -m research.direction_next.q1b prereg
    python -m research.direction_next.q1b run --root EXPLORE_V1 --cache DIR --out QUANTDESK_DATA/direction_next_binance_1m_v1
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

from crypto import holdout
from research import registry

from . import exfunding, rules

MIN_MS = 60_000
RULES_Q1B = {
    "name": "QN1b_binance_minute_worst_print",
    "events": "QN1 primary cell (|f| >= 0.25 %, pooled, 2020-01-01 01:00 .. 2024-12-31 23:00), rebuilt with the "
    "same code; a seeded random sample of 1500 events (numpy default_rng(20261124).choice without replacement)",
    "sample_size": 1500,
    "sample_seed": 20261124,
    "data": "data.binance.vision futures/um daily 1m klines of the symbol for the day(s) of the bars, .CHECKSUM "
    "verified; holdout checked at parse (all days <= 2024-12-31)",
    "entry": "1m bar with open_time T - 2 min (wholly before T - 60 s): HIGH if the receiver is long (f < 0), LOW if "
    "short",
    "exit_offsets_min": [0, 1, 2, 5, 10],
    "primary_exit_offset_min": 1,
    "exit": "1m bar with open_time T + j min: LOW if long, HIGH if short (primary j = 1: bar [T+1m, T+2m), wholly "
    "after T + 15 s)",
    "capture": "G_b = |f| + sigma * ln(exit / entry), sigma = +1 long, -1 short",
    "cost": 0.0010,
    "cost_rationale": "two Binance taker fees 0.05 %; the worst trade of a minute already embeds the spread",
    "primary": "mean(G_b) - 0.10 % over the sampled events, cluster bootstrap by UTC day (B 2000, seed 20261124)",
    "verdict": rules.VERDICT_RULE,
    "secondary_reported_never_decisive": [
        "exit offsets 0, 2, 5, 10 min", "close-to-close variant (entry close of [T-1m, T), exit close of the exit "
        "bar)", "per year", "|f| >= 0.5 % and >= 1 % inside the sample",
    ],
    "missing": "an event whose entry or exit bar is absent or has count 0 is excluded and counted, never filled",
    "interpretation": "QN1b NEGATIVE => direction closed at the quick check; PASS => gate unchanged",
}

REPO = Path(__file__).resolve().parents[3]
REGISTRY = REPO / "docs" / "research" / "direction_next" / "registry.jsonl"
RESULTS = REPO / "docs" / "research" / "direction_next" / "results"


# ------------------------------------------------------------------------------------------------ pure
def minute_capture(f: float, T: int, bars: pd.DataFrame, exit_offset_min: int, *, worst: bool = True) -> float:
    """G_b of one event from 1m bars (columns open_time, high, low, close, count). NaN if a bar is missing/empty."""
    b = bars.set_index("open_time")
    e_t, x_t = T - 2 * MIN_MS, T + exit_offset_min * MIN_MS
    if e_t not in b.index or x_t not in b.index:
        return float("nan")
    e, x = b.loc[e_t], b.loc[x_t]
    if int(e["count"]) < 1 or int(x["count"]) < 1:
        return float("nan")
    sigma = 1.0 if f < 0 else -1.0
    if worst:
        p_in = float(e["high"]) if sigma > 0 else float(e["low"])
        p_out = float(x["low"]) if sigma > 0 else float(x["high"])
    else:
        p_in = float(b.loc[T - MIN_MS, "close"]) if (T - MIN_MS) in b.index else float("nan")
        p_out = float(x["close"])
    return abs(f) + sigma * float(np.log(p_out / p_in))


def sample_events(ev: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    ev = ev.sort_values(["T", "symbol"]).reset_index(drop=True)
    if len(ev) <= n:
        return ev
    idx = np.sort(np.random.default_rng(seed).choice(len(ev), size=n, replace=False))
    return ev.iloc[idx].reset_index(drop=True)


def days_needed(T: int) -> List[str]:
    lo = datetime.fromtimestamp((T - 2 * MIN_MS) / 1000, timezone.utc).date()
    hi = datetime.fromtimestamp((T + 11 * MIN_MS) / 1000, timezone.utc).date()
    out, d = [], lo
    while d <= hi:
        out.append(d.isoformat())
        d += timedelta(days=1)
    return out


# ------------------------------------------------------------------------------------------------ CLI
def _file_sha() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def cmd_prereg(_: argparse.Namespace) -> int:
    lines = registry.read_trials(REGISTRY)
    if any((e.get("config") or {}).get("step") == "q1b_prereg" for e in lines):
        raise SystemExit("QN1b already pre-registered")
    git = registry.git_state(REPO)
    if git.get("git_dirty"):
        raise SystemExit("commit q1b.py first")
    e = registry.append_trial(rules.STUDY, label="exploratory", metrics={},
                              config={"step": "q1b_prereg", "frozen": True, "rules": RULES_Q1B, "q1b_sha256": _file_sha(),
                                      "prereg_entry": lines[0]["entry_hash"]},
                              dataset_window=rules.Q1["window"],
                              note="QN1b pre-registered AFTER QN1 was read and BEFORE any 1-minute bar is read; a "
                                   "stricter diagnostic that can only weaken the direction", path=REGISTRY, git=git)
    print("QN1b prereg:", e["entry_hash"])
    return 0


def cmd_run(a: argparse.Namespace) -> int:
    from crypto.bulk import BulkClient, parse_klines_zip
    from research.datakit.loader import load

    lines = registry.read_trials(REGISTRY)
    pre = [e for e in lines if (e.get("config") or {}).get("step") == "q1b_prereg"]
    if not pre or pre[0]["config"]["q1b_sha256"] != _file_sha():
        raise SystemExit("QN1b not pre-registered or q1b.py changed since")
    if any((e.get("config") or {}).get("step") == "q1b" for e in lines):
        raise SystemExit("QN1b already run")
    root = Path(a.root)
    t_from = rules._ms(rules.Q1["window"]["T_from"])
    t_to = rules._ms(rules.Q1["window"]["T_to_inclusive"])
    p = rules.Q1["primary"]
    evs = []
    for sym in load("universe", root=root)["symbol"].tolist():
        kl = load("klines_perp", [sym], period="discovery", root=root)
        fu = load("funding", [sym], period="discovery", root=root)
        if len(kl) == 0 or len(fu) == 0:
            continue
        bars = pd.DataFrame({"open_time": kl["open_time"].astype("int64"), "open": kl["open"], "close": kl["close"],
                             "n": kl["count"], "notional": kl["quote_volume"]})
        st = pd.DataFrame({"time": fu["calc_time"].astype("int64"), "f": fu["last_funding_rate"]})
        ev = exfunding.build_events(sym, bars, st, t_from_ms=t_from, t_to_ms=t_to)["events"]
        evs.append(exfunding.select(ev, p["threshold"], p["side"]))
    cell = pd.concat(evs, ignore_index=True)
    smp = sample_events(cell, RULES_Q1B["sample_size"], RULES_Q1B["sample_seed"])
    client = BulkClient(cache_dir=Path(a.cache))
    keep_bars = []
    counts = {"events": int(len(smp)), "file_missing": 0}
    rows = []
    for i, ev in enumerate(smp.itertuples(index=False), 1):
        parts = []
        for day in days_needed(int(ev.T)):
            if day >= "2025-01-01":
                raise holdout.HoldoutViolation("QN1b must not read 2025+ (discovery only)")
            key = f"data/futures/um/daily/klines/{ev.symbol}/1m/{ev.symbol}-1m-{day}.zip"
            data = client.fetch(key)
            if data is None:
                counts["file_missing"] += 1
                continue
            parts.append(parse_klines_zip(data, check_holdout=True, what=key))
        if not parts:
            rows.append({"symbol": ev.symbol, "T": int(ev.T), "f": float(ev.f)})
            continue
        b = pd.concat(parts, ignore_index=True)
        b = b[(b["open_time"] >= ev.T - 3 * MIN_MS) & (b["open_time"] <= ev.T + 11 * MIN_MS)]
        keep_bars.append(b.assign(symbol=ev.symbol))
        r = {"symbol": ev.symbol, "T": int(ev.T), "f": float(ev.f)}
        for j in RULES_Q1B["exit_offsets_min"]:
            r[f"G_w{j}"] = minute_capture(float(ev.f), int(ev.T), b, j, worst=True)
            r[f"G_c{j}"] = minute_capture(float(ev.f), int(ev.T), b, j, worst=False)
        rows.append(r)
        if i % 100 == 0:
            print(f"{i}/{len(smp)} events, {client.downloads} downloads", flush=True)
    df = pd.DataFrame(rows)
    df["day"] = df["T"] // exfunding.DAY_MS
    B, seed, c = rules.BOOTSTRAP["B"], rules.BOOTSTRAP["seed"], RULES_Q1B["cost"]
    res: Dict[str, object] = {"counts": counts, "cells": {}}
    for col in [f"G_{k}{j}" for k in ("w", "c") for j in RULES_Q1B["exit_offsets_min"]]:
        if col not in df:
            continue
        d = df[np.isfinite(df[col].to_numpy(dtype=float))]
        st = exfunding.cluster_bootstrap_mean(d[col].to_numpy(dtype=float), d["day"].to_numpy(), B=B, seed=seed)
        res["cells"][col] = {**st, "net_mean": st["mean"] - c, "net_lo90": st["lo90"] - c, "verdict":
                             exfunding.verdict(st, c), "median": float(d[col].median()) if len(d) else None,
                             "share_positive": float((d[col] > 0).mean()) if len(d) else None}
    prim = f"G_w{RULES_Q1B['primary_exit_offset_min']}"
    d = df[np.isfinite(df[prim].to_numpy(dtype=float))].copy()
    d["year"] = pd.to_datetime(d["T"], unit="ms", utc=True).dt.year
    res["per_year"] = {str(y): {"n": int(len(g)), "mean": float(g[prim].mean())} for y, g in d.groupby("year")}
    res["by_f"] = {}
    for th in (0.005, 0.01):
        g = d[d["f"].abs() >= th]
        res["by_f"][f"{th}"] = {"n": int(len(g)), "mean": float(g[prim].mean()) if len(g) else None}
    res["primary"] = {"column": prim, **res["cells"][prim]}
    res["k_mean_sample"] = float(df["f"].abs().mean())
    out = Path(a.out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} not empty")
    out.mkdir(parents=True, exist_ok=True)
    allb = pd.concat(keep_bars, ignore_index=True)
    holdout.assert_times_clean(allb["open_time"].tolist(), what="q1b bars")
    allb.to_parquet(out / "bars_1m_event_windows.parquet", index=False, compression="zstd")
    df.to_parquet(out / "q1b_events.parquet", index=False, compression="zstd")
    man = {"dataset": "direction_next_binance_1m_v1", "source": "data.binance.vision futures/um daily 1m klines",
           "window": "[T-3 min, T+11 min] around the QN1b sample events, 2020..2024 (discovery)",
           "files": {f.name: {"sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
                     for f in sorted(out.glob("*.parquet"))}}
    (out / "MANIFEST.json").write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "q1b.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True), encoding="utf-8")
    registry.append_trial(rules.STUDY, label="exploratory", metrics={"primary": res["primary"], "counts": counts},
                          config={"step": "q1b", "q1b_prereg": pre[0]["entry_hash"]}, dataset_window=rules.Q1["window"],
                          note="QN1b results in docs/research/direction_next/results/q1b.json", path=REGISTRY)
    print(json.dumps(res["primary"], indent=1))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.direction_next.q1b")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prereg").set_defaults(fn=cmd_prereg)
    r = sub.add_parser("run")
    r.add_argument("--root", required=True)
    r.add_argument("--cache", required=True)
    r.add_argument("--out", required=True)
    r.set_defaults(fn=cmd_run)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
