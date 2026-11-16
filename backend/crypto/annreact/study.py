"""Gates of the announcement-reaction study: pre-registration, E0 equivalence, one-shot C1. I/O lives here and in data.py."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from crypto.annreact import rules
from research import registry

REPO = Path(__file__).resolve().parents[3]
REGISTRY = REPO / "docs" / "crypto" / "annreact" / "registry_annreact.jsonl"
RESULTS = REPO / "docs" / "crypto" / "annreact" / "results"
S_PREREG, S_E0, S_C1_START, S_C1 = "annreact.prereg", "annreact.E0", "annreact.C1.start", "annreact.C1"


def events_sha256() -> str:
    return hashlib.sha256((REPO / rules.EVENTS_FILE).read_bytes()).hexdigest()


def studies() -> list:
    return [t["study"] for t in registry.read_trials(REGISTRY)] if REGISTRY.exists() else []


def cmd_prereg() -> int:
    if S_PREREG in studies():
        raise SystemExit("pre-registration already written")
    if events_sha256() != rules.EVENTS_SHA256:
        raise SystemExit("events file hash mismatch")
    e = registry.append_trial(S_PREREG, label="exploratory", config=rules.PREREG,
                              dataset_window={"start": "2024-01-01", "end_exclusive": "2026-07-31T23:30Z"},
                              metrics={"status": "pre-registration; no price of the confirmation window downloaded yet"},
                              note="written and pushed before any fetch of the confirmation window", path=REGISTRY)
    print(e["entry_hash"])
    return 0


# ───────────────────────────── events ─────────────────────────────
import sys  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from crypto.annreact import capture as cap  # noqa: E402
from crypto.annreact import data as io_  # noqa: E402
from crypto.annreact import stats  # noqa: E402

EXPLORE_EVENTS = REPO / "docs" / "research" / "direction_3" / "data" / "futlaunch_events.csv"
PROFILE = (-30, -10, -5, -2, -1, 0, 1, 2, 3, 5, 10, 20, 30, 60, 120, 300, 900)


def load_events() -> pd.DataFrame:
    """The frozen confirmation events (hash-pinned), one row per (family code, announcement, token)."""
    if events_sha256() != rules.EVENTS_SHA256:
        raise SystemExit("events file hash mismatch: the event set is not the pre-registered one")
    e = pd.read_csv(REPO / rules.EVENTS_FILE)
    rows = []
    for code, (fam, col, src, side) in rules.FAMILIES.items():
        x = e[(e["family"] == fam) & e[col].astype(bool)]
        for r in x.itertuples():
            t0 = int(r.t0)
            if not (rules.CONFIRM_START_MS <= t0 < rules.CONFIRM_END_MS):
                continue
            rows.append({"fam": code, "ticker": str(r.ticker), "t0": t0, "source": src, "side": side,
                         "key": f"{code}_{r.ticker}_{t0}", "day": t0 // rules.DAY_MS, "year": int(io_.day_str(t0)[:4])})
    return pd.DataFrame(rows)


def explore_events() -> pd.DataFrame:
    ev = pd.read_csv(EXPLORE_EVENTS)
    ev = ev[ev["status"] == "ok"]
    return pd.DataFrame({"spot": ev["spot"].astype(str), "t0": ev["t0"].astype("int64"),
                         "key": ["EX_" + s + "_" + str(int(t)) for s, t in zip(ev["spot"], ev["t0"])],
                         "day": ev["t0"].astype("int64") // rules.DAY_MS,
                         "year": [int(io_.day_str(int(t))[:4]) for t in ev["t0"]]})


def _fetch_many(jobs, threads: int = 8) -> dict:
    def one(j):
        try:
            return io_.fetch_event(*j)
        except io_.holdout.HoldoutViolation:
            raise
        except Exception as exc:  # a failed download is retried by re-running fetch; never recorded as a status
            return {"key": j[0], "status": f"error:{type(exc).__name__}:{exc}"[:200]}
    with ThreadPoolExecutor(threads) as ex:
        res = list(ex.map(one, jobs))
    counts = {}
    for r in res:
        k = r["status"].split(":")[0]
        counts[k] = counts.get(k, 0) + 1
    return counts


def cmd_fetch(which: str) -> int:
    if S_PREREG not in studies():
        raise SystemExit("pre-registration line missing")
    if which == "explore":
        ev = explore_events()
        root = io_.ROOT / "explore"
        jobs = [(r.key, "spot", r.spot, int(r.t0), root, "2024-01-01") for r in ev.itertuples()]
        r0 = ev[ev["year"] == 2023].iloc[0]                 # E0b: spot aggTrades of one exploration event
        jobs.append((f"E0B_{r0.spot}_{int(r0.t0)}", "spot_agg", r0.spot, int(r0.t0), root, "2024-01-01"))
    else:
        ev = load_events()
        fams = rules.PRIMARY_FAMILIES if which == "primary" else tuple(which.split(","))
        ev = ev[ev["fam"].isin(fams)]
        root = io_.ROOT / "confirm"
        jobs = [(r.key, r.source, (r.ticker + "USDT") if r.source == "spot" else r.ticker, int(r.t0), root, rules.HOLDOUT_DAY)
                for r in ev.itertuples()]
    print(which, len(jobs), "events ->", _fetch_many(jobs), flush=True)
    return 0


# ───────────────────────────── E0 ─────────────────────────────
def cmd_equiv() -> int:
    ev = explore_events()
    root = io_.ROOT / "explore"
    g, missing = [], 0
    for r in ev.itertuples():
        b = io_.load_bars(r.key, root)
        if b is None:
            missing += 1
            g.append(np.nan)
            continue
        g.append(cap.capture(b[0], b[1], b[2], int(r.t0), *rules.PRIMARY)[0])
    g = np.array(g)
    y23 = ev["year"].to_numpy() == 2023
    got = {"all": {"n": int(np.isfinite(g).sum()), "mean": float(np.nanmean(g))},
           "2023": {"n": int(np.isfinite(g[y23]).sum()), "mean": float(np.nanmean(g[y23]))}}
    want, tol = rules.EQUIVALENCE_E0, rules.EQUIVALENCE_E0["tolerance"]
    ok = all(got[k]["n"] == want[k]["n"] and abs(got[k]["mean"] - want[k]["mean"]) < tol for k in ("all", "2023"))
    # E0b: bars built from spot aggTrades == spot 1s klines on the same event window
    r0 = ev[ev["year"] == 2023].iloc[0]
    a, k = io_.load_bars(f"E0B_{r0.spot}_{int(r0.t0)}", root), io_.load_bars(r0.key, root)
    e0b = {"event": r0.key, "bars_klines": None if k is None else int(k[0].size), "bars_aggtrades": None if a is None else int(a[0].size)}
    e0b["equal"] = bool(a is not None and k is not None and a[0].size == k[0].size and np.array_equal(a[0], k[0])
                        and np.allclose(a[1], k[1], rtol=0, atol=1e-12) and np.allclose(a[2], k[2], rtol=0, atol=1e-12))
    passed = bool(ok and e0b["equal"])
    registry.append_trial(S_E0, label="exploratory", config={"gate_E0": want, "E0b": "spot aggTrades bars == spot 1s klines"},
                          dataset_window={"start": "2020-01-01", "end_exclusive": "2023-12-20"},
                          metrics={"got": got, "missing_events": missing, "E0b": e0b, "passed": passed},
                          note="equivalence with quickcheck_futlaunch_seconds.json on the exploration events", path=REGISTRY)
    print(json.dumps({"got": got, "missing": missing, "E0b": e0b, "passed": passed}, indent=1))
    return 0 if passed else 1


# ───────────────────────────── C1 ─────────────────────────────
def compute_table(ev: pd.DataFrame, root: Path) -> pd.DataFrame:
    rows = []
    for r in ev.itertuples():
        meta_p = root / f"{r.key}.json"
        meta = json.loads(meta_p.read_text()) if meta_p.exists() else {"status": "not_fetched"}
        row = {"fam": r.fam, "ticker": r.ticker, "t0": r.t0, "day": r.day, "year": r.year, "data": meta["status"],
               "symbol": meta.get("symbol"), "status": meta["status"]}
        b = io_.load_bars(r.key, root) if meta["status"] == "ok" else None
        if meta["status"] == "ok" and b is None:
            row["status"] = "no_bars"
        if b is not None:
            t, hi, lo, cl = b
            s0 = r.t0 // 1000 * 1000
            row["status"] = cap.capture(t, hi, lo, r.t0, *rules.PRIMARY, side=r.side)[1]
            for d in rules.DELAYS:
                for x in rules.EXITS:
                    row[f"G{d}_{x}"] = cap.capture(t, hi, lo, r.t0, d, x, side=r.side)[0]
            base = cap.price_before(t, cl, s0, -60)
            for d in PROFILE:
                p = cap.price_before(t, cl, s0, d)
                row[f"A{d}"] = float(np.log(p / base)) if np.isfinite(p) and np.isfinite(base) else np.nan
        rows.append(row)
    return pd.DataFrame(rows)


def analyse(tab: pd.DataFrame) -> dict:
    cell = f"G{rules.PRIMARY[0]}_{rules.PRIMARY[1]}"
    for c in [f"G{d}_{x}" for d in rules.DELAYS for x in rules.EXITS] + [f"A{d}" for d in PROFILE]:
        if c not in tab:
            tab[c] = np.nan
    prim = tab[tab["fam"].isin(rules.PRIMARY_FAMILIES)]
    v, c = prim[cell].to_numpy(), prim["day"].to_numpy()
    pooled = stats.summary(v, c)
    by_family = {f: stats.summary(tab.loc[tab["fam"] == f, cell].to_numpy(), tab.loc[tab["fam"] == f, "day"].to_numpy())
                 for f in rules.FAMILIES if (tab["fam"] == f).any()}
    res = {"primary_cell": cell, "pooled": pooled, "by_family": by_family,
           "gate": stats.gate_c1(pooled, {f: by_family[f] for f in rules.PRIMARY_FAMILIES if f in by_family}),
           "by_year": {str(y): stats.summary(prim.loc[prim["year"] == y, cell].to_numpy(), prim.loc[prim["year"] == y, "day"].to_numpy())
                       for y in sorted(prim["year"].unique())},
           "without_best_5_days": stats.without_best_days(v, c, 5),
           "secondary_cells": {f"D{d}_X{x}": stats.summary(prim[f"G{d}_{x}"].to_numpy(), c) for d in rules.DELAYS for x in rules.EXITS},
           "status_counts": {f: tab.loc[tab["fam"] == f, "status"].value_counts().to_dict() for f in rules.FAMILIES if (tab["fam"] == f).any()},
           "profile_descriptive_not_preregistered": {
               f: {str(d): {"mean": float(np.nanmean(tab.loc[tab["fam"] == f, f"A{d}"])) if tab.loc[tab["fam"] == f, f"A{d}"].notna().any() else None,
                            "median": float(np.nanmedian(tab.loc[tab["fam"] == f, f"A{d}"])) if tab.loc[tab["fam"] == f, f"A{d}"].notna().any() else None}
                   for d in PROFILE} for f in rules.FAMILIES if (tab["fam"] == f).any()}}
    return res


def cmd_confirm() -> int:
    done = studies()
    if S_C1 in done or S_C1_START in done:
        raise SystemExit("C1 is one-shot: it was already started or run (see the registry)")
    if S_PREREG not in done:
        raise SystemExit("pre-registration line missing")
    e0 = [t for t in registry.read_trials(REGISTRY) if t["study"] == S_E0]
    if not e0 or not e0[-1]["metrics"].get("passed"):
        raise SystemExit("gate E0 (equivalence) has not passed")
    ev = load_events()
    root = io_.ROOT / "confirm"
    need = ev[ev["fam"].isin(rules.PRIMARY_FAMILIES)]
    bad = [k for k in need["key"] if not (root / f"{k}.json").exists()]
    if bad:
        raise SystemExit(f"{len(bad)} primary events not fetched yet; run fetch first")
    fetched = [f for f in rules.FAMILIES if all((root / f"{k}.json").exists() for k in ev.loc[ev["fam"] == f, "key"])]
    registry.append_trial(S_C1_START, label="confirmatory", config={"events_sha256": rules.EVENTS_SHA256, "families_fetched": fetched},
                          dataset_window={"start": "2024-01-01", "end_exclusive": "2026-07-31T23:30Z"},
                          metrics={"status": "C1 started; no return computed yet"}, note="one shot", path=REGISTRY)
    tab = compute_table(ev[ev["fam"].isin(fetched)], root)
    res = analyse(tab)
    res["families_fetched"] = fetched
    RESULTS.mkdir(parents=True, exist_ok=True)
    tab.to_csv(RESULTS / "c1_events.csv", index=False)
    (RESULTS / "c1_confirm.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial(S_C1, label="confirmatory", config={"prereg": rules.PREREG, "events_sha256": rules.EVENTS_SHA256},
                          dataset_window={"start": "2024-01-01", "end_exclusive": "2026-07-31T23:30Z"}, metrics=res,
                          note="one-shot confirmation C1 of the announcement reaction", path=REGISTRY)
    print_result(res)
    return 0


def print_result(res: dict) -> None:
    f = lambda s: (f"n={s['n']} days={s['days']} mean {100*s['mean']:+.3f}% med {100*s['median']:+.3f}% pos {s['share_pos']:.2f} "  # noqa: E731
                   + (f"CI90 [{100*s['ci90'][0]:+.3f}, {100*s['ci90'][1]:+.3f}] SE {100*s['se']:.3f}% MDE {100*s['mde']:.3f}%" if "ci90" in s else "")) if "mean" in s else str(s)
    print("C1 primary", res["primary_cell"], "FL u SL:", f(res["pooled"]))
    print("gate:", res["gate"])
    for k, s in res["by_family"].items():
        print("  family", k, f(s))
    for k, s in res["by_year"].items():
        print("  year", k, f(s))
    print("  without best 5 days:", res["without_best_5_days"])
    for k, s in res["secondary_cells"].items():
        print("  ", k, f(s))
    print("  status:", res["status_counts"])


def cmd_report() -> int:
    print_result(json.loads((RESULTS / "c1_confirm.json").read_text()))
    return 0
