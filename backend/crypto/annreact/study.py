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


# ───────────────────────────── G2 portfolio and post-hoc diagnostics (after C1) ─────────────────────────────
S_G2, S_POSTHOC = "annreact.G2", "annreact.posthoc"
G2_FRACTIONS, G2_COSTS, G2_MIN_PER_DAY = (0.5, 1.0, 2.0), (0.0010, 0.0020, 0.0080), 0.0010


def cmd_portfolio() -> int:
    from crypto.annreact import portfolio as pf
    names = studies()
    if S_C1 not in names:
        raise SystemExit("G2 runs only after C1")
    c1 = [t for t in registry.read_trials(REGISTRY) if t["study"] == S_C1][-1]
    if not c1["metrics"]["gate"]["passed"]:
        raise SystemExit("C1 did not pass: stop rule")
    if S_G2 in names:
        raise SystemExit("G2 already run")
    tab = pd.read_csv(RESULTS / "c1_events.csv")
    p = tab[tab["fam"].isin(rules.PRIMARY_FAMILIES)]
    cell = f"G{rules.PRIMARY[0]}_{rules.PRIMARY[1]}"
    out = {}
    for f in G2_FRACTIONS:
        for c in G2_COSTS:
            r = pf.simulate(p["t0"].to_numpy(), p[cell].to_numpy(), f, c, rules.CONFIRM_START_MS, rules.CONFIRM_END_MS)
            d = r.pop("daily_log")
            r["nw_se_per_day"] = pf.newey_west_se(d)
            r["ci90_log_growth_per_day"] = pf.day_bootstrap_ci(d, rules.SEED)
            r["mean_daily_simple_return"] = float(np.expm1(d).mean())
            out[f"f{f}_c{c}"] = r
    best = max(out[f"f{f}_c0.002"]["log_growth_per_day"] for f in (0.5, 1.0))
    res = {"cells": out, "gate_G2": {"rule": "fails if net < 0.10 % per day at f <= 1 and round-trip cost 0.20 % (read as: the "
                                             "better of f = 0.5 and f = 1, compound log growth per calendar day)",
                                     "best_log_growth_per_day_f_le_1_c_0.20pct": best, "passed": bool(best >= G2_MIN_PER_DAY)},
           "not_computed": "equal-weight buy-and-hold of the same coins over the whole window (no daily prices fetched)",
           "prices": "Binance prices at exchange timestamps (phase 3); NOT a venue the user can trade on"}
    (RESULTS / "g2_portfolio.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial(S_G2, label="exploratory", config={"fractions": G2_FRACTIONS, "costs": G2_COSTS, "nav0": 1000,
                                                              "one_position_at_a_time": "first in file order among equal t0"},
                          dataset_window={"start": "2024-01-01", "end_exclusive": "2026-07-31T23:30Z"}, metrics=res,
                          note="G2 portfolio at the C1 prices (DIRECTION_3 section 6, phase 5)", path=REGISTRY)
    for k, r in out.items():
        print(f"{k:14s} traded {r['traded']:3d} skipped {r['skipped_position_open']:2d} NAV {r['nav_end']:10.0f} "
              f"growth/day {100*r['log_growth_per_day']:+.3f}% CI90 [{100*r['ci90_log_growth_per_day'][0]:+.3f}, "
              f"{100*r['ci90_log_growth_per_day'][1]:+.3f}] NW se {100*r['nw_se_per_day']:.3f}% maxDD {100*r['max_drawdown_pct']:.1f}%")
    print(res["gate_G2"])
    return 0


def cmd_posthoc() -> int:
    """Post-hoc diagnostics of the C1 measurement (declared post hoc; they decide nothing)."""
    if S_C1 not in studies():
        raise SystemExit("post-hoc diagnostics only after C1")
    tab = pd.read_csv(RESULTS / "c1_events.csv")
    p = tab[tab["fam"].isin(rules.PRIMARY_FAMILIES) & tab["G3_300"].notna()].copy()
    v, c = p["G3_300"].to_numpy(), p["day"].to_numpy()
    m = stats.boot_means(v, c)
    onset = []
    for r in p.itertuples():
        hit = [d for d in PROFILE if d >= 0 and p.loc[r.Index, f"A{d}"] >= 0.02]
        onset.append(hit[0] if hit else None)
    onset = pd.Series(onset)
    order = np.sort(v)[::-1]
    simple = np.expm1(v)
    res = {"post_hoc": True, "n": int(v.size),
           "bootstrap_share_of_means_le_0": float((m <= 0).mean()), "bootstrap_share_of_means_le_0.001": float((m <= 0.001).mean()),
           "t_cluster": float(v.mean() / m.std(ddof=1)),
           "mean_without_top_k_events": {str(k): float(order[k:].mean()) for k in (1, 3, 5, 10)},
           "share_of_total_from_top_k_events": {str(k): float(order[:k].sum() / v.sum()) for k in (1, 3, 5, 10)},
           "quantiles_G": {str(q): float(np.quantile(v, q)) for q in (0.05, 0.25, 0.5, 0.75, 0.95)},
           "mean_simple_return": float(simple.mean()), "kelly_fraction_zero_cost_grid": None,
           "first_profile_second_with_move_ge_2pct": onset.value_counts(dropna=False).sort_index().to_dict(),
           "jump_done_before_entry_A3_mean": float(p["A3"].mean()), "reaction_A300_mean": float(p["A300"].mean()),
           "by_family_year": {f"{f}_{y}": stats.summary(g["G3_300"].to_numpy(), g["day"].to_numpy())
                              for (f, y), g in p.groupby(["fam", "year"])},
           "kraken_perp_before_events": None}
    fs = np.linspace(0, 3, 301)
    growth = [float(np.mean(np.log(np.maximum(1 + f * (simple - 0.002), 1e-12)))) for f in fs]
    res["kelly_fraction_zero_cost_grid"] = {"cost": 0.002, "f_star": float(fs[int(np.argmax(growth))]), "growth_per_event_at_f_star": float(max(growth)),
                                            "growth_per_event_at_f_1": float(growth[100])}
    e = pd.read_csv(REPO / rules.EVENTS_FILE)
    k = e[e["kraken_perp_before"].astype(bool)][["family", "ticker", "t0"]]
    kk = p.merge(k, on=["ticker", "t0"])
    res["kraken_perp_before_events"] = {"n": int(len(kk)), "mean_G3_300_binance_prices": float(kk["G3_300"].mean()) if len(kk) else None}
    (RESULTS / "c1_posthoc.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial(S_POSTHOC, label="exploratory", config={"post_hoc": True, "what": "diagnostics of the C1 measurement; no new cell, nothing decided"},
                          dataset_window={"start": "2024-01-01", "end_exclusive": "2026-07-31T23:30Z"}, metrics=res,
                          note="post hoc, after C1", path=REGISTRY)
    print(json.dumps(registry._clean(res), indent=1))
    return 0


S_POSTHOC_ONSET = "annreact.posthoc_onset"
ONSET_MOVE = 0.02           # the market "has reacted" at the first bar at/after s0 whose HIGH is >= 2 % above the pre-price


def onset_table(ev: pd.DataFrame, root: Path) -> pd.DataFrame:
    """Post hoc: where is the pre-registered entry bar relative to the market's own reaction, and what does a FOLLOWER earn
    (entry at the HIGH of the first bar opening in [onset + k, onset + k + 5) s, same exit at s0 + 300 s)?"""
    rows = []
    for r in ev.itertuples():
        b = io_.load_bars(r.key, root)
        if b is None:
            continue
        t, hi, lo, cl = b
        s0 = r.t0 // 1000 * 1000
        pre = cap.price_before(t, cl, s0, 0)
        ib, ix = cap.first_bar(t, s0, rules.PRIMARY[0]), cap.first_bar(t, s0, rules.PRIMARY[1])
        i0 = int(np.searchsorted(t, s0, side="left"))
        j = np.nonzero((hi[i0:] >= pre * (1 + ONSET_MOVE)) & (t[i0:] < s0 + 60_000))[0]
        io = i0 + int(j[0]) if j.size else -1
        row = {"fam": r.fam, "ticker": r.ticker, "t0": r.t0, "day": r.day, "year": r.year,
               "onset_s": float((t[io] - s0) / 1000) if io >= 0 else np.nan,
               "entry_s": float((t[ib] - s0) / 1000) if ib >= 0 else np.nan,
               "jump_at_entry": float(np.log(hi[ib] / pre)) if ib >= 0 and np.isfinite(pre) else np.nan,
               "G3_300": float(np.log(lo[ix] / hi[ib])) if ib >= 0 and ix >= 0 else np.nan}
        row["entry_vs_onset"] = ("no_onset" if io < 0 else "no_entry" if ib < 0 else
                                 "before" if ib < io else "same_bar" if ib == io else "after")
        for k in (1, 2, 3):
            f = cap.first_bar(t, int(t[io]), k) if io >= 0 else -1
            row[f"F{k}_300"] = float(np.log(lo[ix] / hi[f])) if f >= 0 and ix >= 0 and t[f] < t[ix] else np.nan
        rows.append(row)
    return pd.DataFrame(rows)


def cmd_posthoc_onset() -> int:
    if S_C1 not in studies():
        raise SystemExit("post-hoc diagnostics only after C1")
    ev = load_events()
    ev = ev[ev["fam"].isin(rules.PRIMARY_FAMILIES)]
    o = onset_table(ev, io_.ROOT / "confirm")
    o.to_csv(RESULTS / "c1_posthoc_onset.csv", index=False)
    ok = o[o["G3_300"].notna()]
    day = lambda d: d["day"].to_numpy()  # noqa: E731
    res = {"post_hoc": True, "onset_definition": "first bar at/after s0 (within 60 s) whose HIGH >= pre-price * 1.02",
           "onset_second_counts": o["onset_s"].round().value_counts(dropna=False).sort_index().to_dict(),
           "entry_vs_onset_counts": ok["entry_vs_onset"].value_counts().to_dict(),
           "G3_300_by_entry_vs_onset": {k: stats.summary(g["G3_300"].to_numpy(), day(g)) for k, g in ok.groupby("entry_vs_onset")},
           "sum_G3_300_by_entry_vs_onset": {k: float(g["G3_300"].sum()) for k, g in ok.groupby("entry_vs_onset")},
           "jump_at_entry_mean": float(ok["jump_at_entry"].mean()), "jump_at_entry_median": float(ok["jump_at_entry"].median()),
           "follower": {f"onset+{k}s": stats.summary(o[f"F{k}_300"].to_numpy(), day(o)) for k in (1, 2, 3)},
           "follower_by_year": {f"onset+1s_{y}": stats.summary(g["F1_300"].to_numpy(), day(g)) for y, g in o.groupby("year")},
           "follower_without_best_5_days": stats.without_best_days(o["F1_300"].to_numpy(), day(o), 5)}
    (RESULTS / "c1_posthoc_onset.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial(S_POSTHOC_ONSET, label="exploratory",
                          config={"post_hoc": True, "onset_move": ONSET_MOVE, "what": "position of the pre-registered entry relative to "
                                  "the market's own reaction; follower entry k seconds after the onset bar; a deflation check, decides nothing"},
                          dataset_window={"start": "2024-01-01", "end_exclusive": "2026-07-31T23:30Z"}, metrics=res,
                          note="post hoc, after C1: how much of C1 needs to be faster than the first movers", path=REGISTRY)
    f = lambda s: f"n={s['n']} mean {100*s['mean']:+.2f}% med {100*s['median']:+.2f}% pos {s['share_pos']:.2f}" + (f" CI90 [{100*s['ci90'][0]:+.2f}, {100*s['ci90'][1]:+.2f}]" if "ci90" in s else "")  # noqa: E731
    print("onset second:", res["onset_second_counts"])
    print("entry vs onset:", res["entry_vs_onset_counts"], "sum G:", {k: round(v, 3) for k, v in res["sum_G3_300_by_entry_vs_onset"].items()})
    for k, s_ in res["G3_300_by_entry_vs_onset"].items():
        print("  G3_300", k, f(s_))
    print("  jump already in the entry price: mean", round(100 * res["jump_at_entry_mean"], 2), "% median", round(100 * res["jump_at_entry_median"], 2), "%")
    for k, s_ in res["follower"].items():
        print("  follower", k, f(s_))
    for k, s_ in res["follower_by_year"].items():
        print("  follower", k, f(s_))
    print("  follower onset+1s without best 5 days:", res["follower_without_best_5_days"])
    return 0


S_POSTHOC_SIDES = "annreact.posthoc_sides"


def side_capture(ts, price, qty, taker_buy, t0: int, d: int, x: int, slot_s: int = 5) -> dict:
    """Rule G1 of DIRECTION_3 section 6 applied to the venue's own prints: buy at the HIGHEST taker-BUY print in
    [t0 + d, t0 + d + 5] s, sell at the LOWEST taker-SELL print in [t0 + x, t0 + x + 5] s; none on the right side -> no trade."""
    a = (ts >= t0 + d * 1000) & (ts <= t0 + (d + slot_s) * 1000) & taker_buy
    b = (ts >= t0 + x * 1000) & (ts <= t0 + (x + slot_s) * 1000) & ~taker_buy
    out = {"buy_usd_in_entry_window": float((price[a] * qty[a]).sum()), "sell_usd_in_exit_window": float((price[b] * qty[b]).sum())}
    if not a.any():
        return {**out, "status": "no_entry", "G": float("nan")}
    if not b.any():
        return {**out, "status": "no_exit", "G": float("nan")}
    return {**out, "status": "ok", "G": float(np.log(price[b].min() / price[a].max()))}


def cmd_posthoc_sides() -> int:
    if S_C1 not in studies():
        raise SystemExit("post-hoc diagnostics only after C1")
    ev = load_events()
    ev = ev[ev["fam"].isin(rules.PRIMARY_FAMILIES)]
    root, croot = io_.ROOT / "confirm_prints", io_.ROOT / "confirm"
    jobs = []
    for r in ev.itertuples():
        sym = json.loads((croot / f"{r.key}.json").read_text())["symbol"]
        jobs.append((r.key, r.source, sym, int(r.t0), root, rules.HOLDOUT_DAY))
    with ThreadPoolExecutor(8) as ex:
        metas = list(ex.map(lambda j: io_.fetch_prints(*j), jobs))
    rows = []
    for r, m in zip(ev.itertuples(), metas):
        if m["status"] != "ok":
            rows.append({"fam": r.fam, "ticker": r.ticker, "t0": r.t0, "day": r.day, "year": r.year, "status": m["status"]})
            continue
        df = pd.read_parquet(root / f"{r.key}.parquet")
        ts, px, q, tb = df["ts"].to_numpy(), df["price"].to_numpy(), df["qty"].to_numpy(), df["taker_buy"].to_numpy(dtype=bool)
        row = {"fam": r.fam, "ticker": r.ticker, "t0": r.t0, "day": r.day, "year": r.year}
        for d in (3, 10, 30):
            c = side_capture(ts, px, q, tb, int(r.t0), d, 300)
            row[f"S{d}_300"] = c["G"]
            if d == 3:
                row.update(status=c["status"], buy_usd=c["buy_usd_in_entry_window"], sell_usd=c["sell_usd_in_exit_window"])
        rows.append(row)
    o = pd.DataFrame(rows)
    o.to_csv(RESULTS / "c1_posthoc_sides.csv", index=False)
    day = o["day"].to_numpy()
    res = {"post_hoc": True, "rule": "G1 rule on Binance prints: highest taker-buy print in [t0+D, t0+D+5] s, lowest taker-sell print in "
                                     "[t0+300, t0+305] s (t0 to the millisecond, not floored)",
           "status_counts": o["status"].value_counts().to_dict(),
           "S3_300": stats.summary(o["S3_300"].to_numpy(), day), "S10_300": stats.summary(o["S10_300"].to_numpy(), day),
           "S30_300": stats.summary(o["S30_300"].to_numpy(), day),
           "S3_300_by_family": {f: stats.summary(g["S3_300"].to_numpy(), g["day"].to_numpy()) for f, g in o.groupby("fam")},
           "S3_300_by_year": {str(y): stats.summary(g["S3_300"].to_numpy(), g["day"].to_numpy()) for y, g in o.groupby("year")},
           "S3_300_without_best_5_days": stats.without_best_days(o["S3_300"].to_numpy(), day, 5),
           "taker_buy_usd_in_entry_window_quantiles": {str(q_): float(o["buy_usd"].quantile(q_)) for q_ in (0.05, 0.25, 0.5, 0.75)},
           "taker_sell_usd_in_exit_window_quantiles": {str(q_): float(o["sell_usd"].quantile(q_)) for q_ in (0.05, 0.25, 0.5, 0.75)},
           "events_with_entry_window_buy_usd_below_10000": int((o["buy_usd"] < 10_000).sum())}
    (RESULTS / "c1_posthoc_sides.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial(S_POSTHOC_SIDES, label="exploratory",
                          config={"post_hoc": True, "what": "taker-side-aware worst print in a 5-second window (rule G1 of DIRECTION_3 on "
                                  "Binance prints); a deflation check of the bar-high / bar-low prices of C1, decides nothing"},
                          dataset_window={"start": "2024-01-01", "end_exclusive": "2026-07-31T23:30Z"}, metrics=res,
                          note="post hoc, after C1: are the C1 prices attainable by a taker on the right side?", path=REGISTRY)
    f = lambda s: f"n={s['n']} mean {100*s['mean']:+.2f}% med {100*s['median']:+.2f}% pos {s['share_pos']:.2f}" + (f" CI90 [{100*s['ci90'][0]:+.2f}, {100*s['ci90'][1]:+.2f}]" if "ci90" in s else "")  # noqa: E731
    print("status", res["status_counts"])
    for k in ("S3_300", "S10_300", "S30_300"):
        print(" ", k, f(res[k]))
    for k, s_ in {**res["S3_300_by_family"], **res["S3_300_by_year"]}.items():
        print("  S3_300", k, f(s_))
    print("  without best 5 days", res["S3_300_without_best_5_days"])
    print("  taker-buy USD in the entry window:", res["taker_buy_usd_in_entry_window_quantiles"], "below 10k:", res["events_with_entry_window_buy_usd_below_10000"])
    print("  taker-sell USD in the exit window:", res["taker_sell_usd_in_exit_window_quantiles"])
    return 0


S_POSTHOC_SPLIT = "annreact.posthoc_sides_split"


def cmd_posthoc_split() -> int:
    """Post hoc: split the gap between C1 (+3.74 %) and the 5-second worst-print rule (+1.21 %) into side and timing."""
    if S_POSTHOC_SIDES not in studies():
        raise SystemExit("run posthoc-sides first")
    ev = load_events()
    ev = ev[ev["fam"].isin(rules.PRIMARY_FAMILIES)]
    root = io_.ROOT / "confirm_prints"
    rows = []
    for r in ev.itertuples():
        p = root / f"{r.key}.parquet"
        if not p.exists():
            continue
        df = pd.read_parquet(p)
        ts, px, tb = df["ts"].to_numpy(), df["price"].to_numpy(), df["taker_buy"].to_numpy(dtype=bool)
        s0 = r.t0 // 1000 * 1000
        row = {"day": r.day, "year": r.year, "fam": r.fam}
        # (a) C1 timing (first traded second of the slot, s0-based), prints of the RIGHT side only
        tbuy, pbuy = ts[tb], px[tb]
        tsel, psel = ts[~tb], px[~tb]
        tb_, hb, _, _ = cap.bars_from_trades(tbuy, pbuy)
        ts_, _, ls, _ = cap.bars_from_trades(tsel, psel)
        ib, ix = cap.first_bar(tb_, s0, 3), cap.first_bar(ts_, s0, 300)
        row["first_second_right_side"] = float(np.log(ls[ix] / hb[ib])) if ib >= 0 and ix >= 0 else np.nan
        # (b) entry: worst right-side print in windows of growing length from s0 + 3; exit as in (a)
        for w in (1, 2, 3, 5):
            a = (tbuy >= s0 + 3000) & (tbuy < s0 + (3 + w) * 1000)
            row[f"entry_worst_of_{w}s"] = float(np.log(ls[ix] / pbuy[a].max())) if a.any() and ix >= 0 else np.nan
        # (c) entry as in (a); exit: worst right-side print of 5 s
        b = (tsel >= s0 + 300_000) & (tsel < s0 + 305_000)
        row["exit_worst_of_5s"] = float(np.log(psel[b].min() / hb[ib])) if ib >= 0 and b.any() else np.nan
        rows.append(row)
    o = pd.DataFrame(rows)
    day = o["day"].to_numpy()
    cols = ["first_second_right_side", "entry_worst_of_1s", "entry_worst_of_2s", "entry_worst_of_3s", "entry_worst_of_5s", "exit_worst_of_5s"]
    res = {"post_hoc": True, "cells": {c: stats.summary(o[c].to_numpy(), day) for c in cols},
           "first_second_right_side_by_year": {str(y): stats.summary(g["first_second_right_side"].to_numpy(), g["day"].to_numpy()) for y, g in o.groupby("year")}}
    (RESULTS / "c1_posthoc_sides_split.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial(S_POSTHOC_SPLIT, label="exploratory", config={"post_hoc": True, "what": "side vs timing split of the gap between C1 and the 5-second worst-print rule"},
                          dataset_window={"start": "2024-01-01", "end_exclusive": "2026-07-31T23:30Z"}, metrics=res, note="post hoc, after C1", path=REGISTRY)
    for c, s_ in {**res["cells"], **{"first_second_right_side " + k: v for k, v in res["first_second_right_side_by_year"].items()}}.items():
        print(f"  {c:32s} n={s_['n']} mean {100*s_['mean']:+.2f}% med {100*s_['median']:+.2f}% CI90 [{100*s_['ci90'][0]:+.2f}, {100*s_['ci90'][1]:+.2f}]")
    return 0


ONSET_BAND = (0.14, 0.16)       # a first sweep that stops between +14 % and +16 %: the signature of a +15 % price band


def entry_exit_detail(ts, price, qty, taker_buy, t0: int, pre_price: float, d: int = 3, x: int = 300, slot_s: int = 5) -> dict:
    """Post hoc, descriptive: what printed in the C1 entry second and in the C1 exit second of one event.

    Entry second = first traded second opening in [s0 + d, s0 + d + slot) (C1 buys at its HIGH); exit second = first traded
    second in [s0 + x, s0 + x + slot) (C1 sells at its LOW). `pre_price` = last price before s0 (from the bars).
    Onset second = first second from s0 whose highest print is >= 2 % above `pre_price`. `first_sweep_stops_at_15pct` = the
    onset second's highest print is +14 % .. +16 % above the pre-price; `entry_at_or_above_first_stop` = no print of the
    entry second is more than 1 % below that level. Both true on a USD-M perpetual = the entry is at the price band
    (the band itself is inferred from the prints: the exchange filter was not read)."""
    ts = np.asarray(ts, dtype=np.int64)
    price, qty, taker_buy = np.asarray(price, float), np.asarray(qty, float), np.asarray(taker_buy, bool)
    s0 = int(t0) // 1000 * 1000
    sec = ts // 1000 * 1000
    usd = price * qty
    out = {"pre_price": float(pre_price)}

    def first_second(off):
        m = (sec >= s0 + off * 1000) & (sec < s0 + (off + slot_s) * 1000)
        return int(sec[m].min()) if m.any() else None

    after = sec >= s0
    onset_stop = float("nan")
    hit = after & (price >= pre_price * 1.02)
    if hit.any():
        o = int(sec[hit].min())
        onset_stop = float(price[sec == o].max())
        out.update(onset_second_s=(o - s0) / 1000, onset_high_vs_pre=onset_stop / pre_price - 1,
                   onset_usd_taker_buy=float(usd[(sec == o) & taker_buy].sum()))
    out["first_sweep_stops_at_15pct"] = bool(ONSET_BAND[0] <= onset_stop / pre_price - 1 <= ONSET_BAND[1]) if hit.any() else False
    e, q = first_second(d), first_second(x)
    if e is not None:
        m = sec == e
        hi, lo = float(price[m].max()), float(price[m].min())
        mb = m & taker_buy
        out.update(entry_second_s=(e - s0) / 1000, entry_price=hi, entry_vs_pre=hi / pre_price - 1, entry_low_vs_pre=lo / pre_price - 1,
                   entry_distinct_prices=int(np.unique(price[m]).size),
                   entry_max_taker_buy_price=float(price[mb].max()) if mb.any() else float("nan"),
                   entry_usd_taker_buy=float(usd[mb].sum()), entry_usd_taker_sell=float(usd[m & ~taker_buy].sum()),
                   entry_usd_taker_buy_5s=float(usd[(ts >= t0 + d * 1000) & (ts <= t0 + (d + slot_s) * 1000) & taker_buy].sum()),
                   entry_at_or_above_first_stop=bool(hit.any() and lo >= onset_stop * 0.99))
    if q is not None:
        m = sec == q
        lo = float(price[m].min())
        ms = m & ~taker_buy
        out.update(exit_second_s=(q - s0) / 1000, exit_price=lo, exit_vs_pre=lo / pre_price - 1,
                   exit_min_taker_sell_price=float(price[ms].min()) if ms.any() else float("nan"),
                   exit_usd_taker_sell=float(usd[ms].sum()), exit_usd_taker_buy=float(usd[m & taker_buy].sum()),
                   exit_usd_taker_sell_5s=float(usd[(ts >= t0 + x * 1000) & (ts <= t0 + (x + slot_s) * 1000) & ~taker_buy].sum()))
    if e is not None and q is not None:
        out["G"] = float(np.log(out["exit_price"] / out["entry_price"]))
    return out
