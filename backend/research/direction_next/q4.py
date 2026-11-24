"""
research/direction_next/q4.py — QN4, "pre-instant drift": an exploratory check declared POST HOC.

Origin (declared): QN1's secondary statistic a (drift of the hour before the instant, signed for the receiver) was
+0.71 % on the QN1 primary cell, with the REALISED funding as selector (which, for an entry one hour before the
instant, contains part of the future: the last hour weighs in the funding average). QN1b showed that holding ACROSS
the instant is a race of seconds (the price falls by more than the funding within the first minute). QN4 asks
whether the drift BEFORE the instant survives a causal selector, a full exit before the last two minutes and the
worst price of each minute. It never holds a position at the instant, so it neither receives nor pays the funding.

Pre-registered in RULES_Q4 (sha256 of this file in the registry line written BEFORE any statistic of QN4 is computed
and before any of its 1-minute bars is read). Interpretation fixed in advance: PASS => a confirmation prompt on
untouched data (explore_v1 validation through a frozen trial) is written; NEGATIVE or INDETERMINATE => closed.

    python -m research.direction_next.q4 prereg
    python -m research.direction_next.q4 run --root EXPLORE_V1 --cache DIR --out QUANTDESK_DATA/direction_next_binance_1m_v2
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
H = rules.HOUR_MS
RULES_Q4 = {
    "name": "QN4_binance_pre_instant_drift",
    "status": "exploratory, declared post hoc (motivated by QN1 secondary a)",
    "window": rules.Q1["window"],
    "events": "Binance settlements T (explore_v1 discovery) with |f_prev| >= 0.25 % (f_prev = the previous settlement "
    "of the same symbol, known before T - 1 h), funding interval at T >= 4 h (so the hour before T is not the hour "
    "after the previous instant), side sigma = -sign(f_prev) (the side that would receive at T if the sign persists)",
    "sample": "numpy default_rng(20261124).choice of 1500 events without replacement (events sorted by T, symbol)",
    "sample_size": 1500,
    "sample_seed": 20261124,
    "data": "data.binance.vision futures/um daily 1m klines, .CHECKSUM verified, holdout checked at parse",
    "entry": "1m bar opening at T - 60 min: HIGH if sigma = +1 (buy), LOW if sigma = -1 (sell)",
    "exit": "1m bar opening at T - 3 min (it ends at T - 2 min): LOW if sigma = +1, HIGH if sigma = -1",
    "drift": "D = sigma * ln(exit / entry); no funding is received or paid (flat at T)",
    "cost": 0.0010,
    "primary": "mean(D) - 0.10 % over the sampled events with an outcome, cluster bootstrap by UTC day (B 2000, seed "
    "20261124)",
    "verdict": rules.VERDICT_RULE,
    "secondary_reported_never_decisive": [
        "close-to-close (entry close of [T-61m, T-60m), exit close of [T-3m, T-2m))",
        "|f_prev| >= 0.5 % and >= 1 % inside the sample", "per year",
        "1-hour bars, ALL causal events (not sampled): D_1h = sigma ln(C(B-)/O(B-)) minus 0.20 % (resolution "
        "artefact risk: the last trade before T)",
        "1-hour bars, the realised selector |f(T)| >= 0.25 % (look-ahead contaminated, as a contrast only)",
    ],
    "missing": "an absent bar or a bar with count 0 => event without outcome, counted, never filled",
    "interpretation": "PASS => confirmation prompt on untouched data; otherwise closed",
}

REPO = Path(__file__).resolve().parents[3]
REGISTRY = REPO / "docs" / "research" / "direction_next" / "registry.jsonl"
RESULTS = REPO / "docs" / "research" / "direction_next" / "results"


def drift(sigma: float, T: int, bars: pd.DataFrame, *, worst: bool = True) -> float:
    b = bars.set_index("open_time")
    e_t, x_t = T - 60 * MIN_MS, T - 3 * MIN_MS
    if e_t not in b.index or x_t not in b.index:
        return float("nan")
    e, x = b.loc[e_t], b.loc[x_t]
    if int(e["count"]) < 1 or int(x["count"]) < 1:
        return float("nan")
    if worst:
        p_in = float(e["high"]) if sigma > 0 else float(e["low"])
        p_out = float(x["low"]) if sigma > 0 else float(x["high"])
    else:
        p0 = T - 61 * MIN_MS
        if p0 not in b.index:
            return float("nan")
        p_in, p_out = float(b.loc[p0, "close"]), float(x["close"])
    return sigma * float(np.log(p_out / p_in))


def days_needed(T: int) -> List[str]:
    lo = datetime.fromtimestamp((T - 62 * MIN_MS) / 1000, timezone.utc).date()
    hi = datetime.fromtimestamp((T - 2 * MIN_MS) / 1000, timezone.utc).date()
    out, d = [], lo
    while d <= hi:
        out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def causal_events(sym: str, kl: pd.DataFrame, fu: pd.DataFrame, t_from: int, t_to: int, th: float) -> Dict[str, pd.DataFrame]:
    """Causal events (|f_prev| >= th, interval >= 4 h) with the 1-hour drift; also the realised-selector contrast."""
    st = pd.DataFrame({"time": fu["calc_time"].astype("int64").to_numpy(), "f": fu["last_funding_rate"].to_numpy(),
                       "iv": fu["funding_interval_hours"].to_numpy()})
    st["T"] = [exfunding.normalize_instant(t) for t in st["time"]]
    st = st.dropna(subset=["T"]).astype({"T": "int64"}).sort_values("T").drop_duplicates("T")
    st["f_prev"] = st["f"].shift(1)
    st = st[(st["T"] >= t_from) & (st["T"] <= t_to)]
    b = kl.set_index("open_time")
    o = b["open"].reindex(st["T"] - H).to_numpy(dtype=float)
    c = b["close"].reindex(st["T"] - H).to_numpy(dtype=float)
    n = b["count"].reindex(st["T"] - H).fillna(0).to_numpy()
    st = st.assign(o=o, c=c, n=n, symbol=sym, day=st["T"] // exfunding.DAY_MS)
    ok = np.isfinite(o) & np.isfinite(c) & (n >= 1)
    caus = st[ok & (st["f_prev"].abs() >= th) & (st["iv"] >= 4)].copy()
    caus["sigma"] = -np.sign(caus["f_prev"])
    caus["D_1h"] = caus["sigma"] * np.log(caus["c"] / caus["o"])
    real = st[ok & (st["f"].abs() >= th)].copy()
    real["D_1h"] = -np.sign(real["f"]) * np.log(real["c"] / real["o"])
    return {"causal": caus, "realised": real}


def _file_sha() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def cmd_prereg(_: argparse.Namespace) -> int:
    lines = registry.read_trials(REGISTRY)
    if any((e.get("config") or {}).get("step") == "q4_prereg" for e in lines):
        raise SystemExit("QN4 already pre-registered")
    git = registry.git_state(REPO)
    if git.get("git_dirty"):
        raise SystemExit("commit q4.py first")
    e = registry.append_trial(rules.STUDY, label="exploratory", metrics={},
                              config={"step": "q4_prereg", "frozen": True, "rules": RULES_Q4, "q4_sha256": _file_sha(),
                                      "prereg_entry": lines[0]["entry_hash"]},
                              dataset_window=rules.Q1["window"],
                              note="QN4 pre-registered AFTER QN1/QN1b were read (post hoc origin declared) and BEFORE any "
                                   "QN4 statistic or 1-minute bar is read", path=REGISTRY, git=git)
    print("QN4 prereg:", e["entry_hash"])
    return 0


def cmd_run(a: argparse.Namespace) -> int:
    from crypto.bulk import BulkClient, parse_klines_zip
    from research.datakit.loader import load

    lines = registry.read_trials(REGISTRY)
    pre = [e for e in lines if (e.get("config") or {}).get("step") == "q4_prereg"]
    if not pre or pre[0]["config"]["q4_sha256"] != _file_sha():
        raise SystemExit("QN4 not pre-registered or q4.py changed since")
    if any((e.get("config") or {}).get("step") == "q4" for e in lines):
        raise SystemExit("QN4 already run")
    root = Path(a.root)
    t_from, t_to = rules._ms(RULES_Q4["window"]["T_from"]), rules._ms(RULES_Q4["window"]["T_to_inclusive"])
    caus, real = [], []
    for sym in load("universe", root=root)["symbol"].tolist():
        kl = load("klines_perp", [sym], period="discovery", root=root)
        fu = load("funding", [sym], period="discovery", root=root)
        if len(kl) == 0 or len(fu) == 0:
            continue
        r = causal_events(sym, kl, fu, t_from, t_to, 0.0025)
        caus.append(r["causal"])
        real.append(r["realised"])
    C = pd.concat(caus, ignore_index=True).sort_values(["T", "symbol"]).reset_index(drop=True)
    R = pd.concat(real, ignore_index=True)
    B, seed, cost = rules.BOOTSTRAP["B"], rules.BOOTSTRAP["seed"], RULES_Q4["cost"]
    res: Dict[str, object] = {"n_causal_events": int(len(C)), "cells": {}}
    st = exfunding.cluster_bootstrap_mean(C["D_1h"].to_numpy(), C["day"].to_numpy(), B=B, seed=seed)
    res["D_1h_causal_all"] = {**st, "net_0.20": st["mean"] - 0.002, "verdict_0.20": exfunding.verdict(st, 0.002)}
    st = exfunding.cluster_bootstrap_mean(R["D_1h"].to_numpy(), R["day"].to_numpy(), B=B, seed=seed)
    res["D_1h_realised_contrast"] = st
    idx = np.sort(np.random.default_rng(RULES_Q4["sample_seed"]).choice(len(C), size=min(RULES_Q4["sample_size"], len(C)),
                                                                        replace=False))
    smp = C.iloc[idx].reset_index(drop=True)
    client = BulkClient(cache_dir=Path(a.cache))
    rows, keep = [], []
    missing = 0
    for i, ev in enumerate(smp.itertuples(index=False), 1):
        parts = []
        for day in days_needed(int(ev.T)):
            if day >= "2025-01-01":
                raise holdout.HoldoutViolation("QN4 must not read 2025+ (discovery only)")
            data = client.fetch(f"data/futures/um/daily/klines/{ev.symbol}/1m/{ev.symbol}-1m-{day}.zip")
            if data is None:
                missing += 1
                continue
            parts.append(parse_klines_zip(data, check_holdout=True, what=f"{ev.symbol} {day}"))
        r = {"symbol": ev.symbol, "T": int(ev.T), "f_prev": float(ev.f_prev), "f": float(ev.f), "sigma": float(ev.sigma),
             "day": int(ev.day), "D_w": float("nan"), "D_c": float("nan")}
        if parts:
            b = pd.concat(parts, ignore_index=True)
            b = b[(b["open_time"] >= ev.T - 62 * MIN_MS) & (b["open_time"] < ev.T)]
            keep.append(b.assign(symbol=ev.symbol))
            r["D_w"] = drift(float(ev.sigma), int(ev.T), b, worst=True)
            r["D_c"] = drift(float(ev.sigma), int(ev.T), b, worst=False)
        rows.append(r)
        if i % 100 == 0:
            print(f"{i}/{len(smp)} events, {client.downloads} downloads", flush=True)
    df = pd.DataFrame(rows)
    for col in ("D_w", "D_c"):
        d = df[np.isfinite(df[col].to_numpy(dtype=float))]
        s = exfunding.cluster_bootstrap_mean(d[col].to_numpy(dtype=float), d["day"].to_numpy(), B=B, seed=seed)
        res["cells"][col] = {**s, "net_mean": s["mean"] - cost, "net_lo90": s["lo90"] - cost,
                             "verdict": exfunding.verdict(s, cost), "median": float(d[col].median()),
                             "share_positive": float((d[col] > 0).mean())}
    d = df[np.isfinite(df["D_w"].to_numpy(dtype=float))].copy()
    d["year"] = pd.to_datetime(d["T"], unit="ms", utc=True).dt.year
    res["per_year"] = {str(y): {"n": int(len(g)), "mean": float(g["D_w"].mean())} for y, g in d.groupby("year")}
    res["by_f_prev"] = {str(th): {"n": int((d["f_prev"].abs() >= th).sum()),
                                  "mean": float(d.loc[d["f_prev"].abs() >= th, "D_w"].mean())} for th in (0.005, 0.01)}
    res["counts"] = {"sample": int(len(smp)), "files_missing": missing, "with_outcome": int(len(d))}
    res["primary"] = {"column": "D_w", **res["cells"]["D_w"]}
    out = Path(a.out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} not empty")
    out.mkdir(parents=True, exist_ok=True)
    allb = pd.concat(keep, ignore_index=True)
    holdout.assert_times_clean(allb["open_time"].tolist(), what="q4 bars")
    allb.to_parquet(out / "bars_1m_pre_instant.parquet", index=False, compression="zstd")
    df.to_parquet(out / "q4_events.parquet", index=False, compression="zstd")
    man = {"dataset": "direction_next_binance_1m_v2", "source": "data.binance.vision futures/um daily 1m klines",
           "window": "[T-62 min, T) before the QN4 sample settlements, 2020..2024 (discovery)",
           "files": {f.name: {"sha256": hashlib.sha256(f.read_bytes()).hexdigest()} for f in sorted(out.glob("*.parquet"))}}
    (out / "MANIFEST.json").write_text(json.dumps(man, indent=1, sort_keys=True), encoding="utf-8")
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "q4.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True), encoding="utf-8")
    registry.append_trial(rules.STUDY, label="exploratory",
                          metrics={"primary": res["primary"], "D_1h_causal_all": res["D_1h_causal_all"],
                                   "counts": res["counts"]},
                          config={"step": "q4", "q4_prereg": pre[0]["entry_hash"]}, dataset_window=RULES_Q4["window"],
                          note="QN4 results in docs/research/direction_next/results/q4.json", path=REGISTRY)
    print(json.dumps({"primary": res["primary"], "D_1h_causal_all": res["D_1h_causal_all"]}, indent=1))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.direction_next.q4")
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
