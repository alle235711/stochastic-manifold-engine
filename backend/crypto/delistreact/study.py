"""Gates of the delisting-short study. Every step checks the registry before it runs:

events (metadata) -> prereg (line 1, pushed) -> fetch e0 -> e0 (gate E0) -> audit / amend (frozen code) -> fetch confirm
-> confirm (C-DL, one shot) -> [only if passed] g1-fetch -> g1 (G-DL1) -> [passed or not determinable] g2.
"""
from __future__ import annotations

import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from crypto import holdout
from crypto.annreact import stats as astats
from crypto.annreact.capture import first_bar
from crypto.delistreact import capture as cap
from crypto.delistreact import data as io_
from crypto.delistreact import events as evm
from crypto.delistreact import rules
from crypto.delistreact import stats
from research import registry

REPO = Path(__file__).resolve().parents[3]
PKG = Path(__file__).resolve().parent
REGISTRY = REPO / "docs" / "crypto" / "delist" / "registry.jsonl"
RESULTS = REPO / "docs" / "crypto" / "delist" / "results"
S = {k: f"delist.{k}" for k in ("prereg", "E0", "audit", "amendment", "C1.start", "C1", "G1.start", "G1", "G2")}


# ── registry helpers ────────────────────────────────────────────────────────────────────────────────────────────────
def trials() -> list:
    return registry.read_trials(REGISTRY) if REGISTRY.exists() else []


def studies() -> list:
    return [t["study"] for t in trials()]


def last(study: str):
    x = [t for t in trials() if t["study"] == study]
    return x[-1] if x else None


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


BACKEND = PKG.parents[1]
DEPENDENCIES = ("crypto/annreact/capture.py", "crypto/annreact/data.py", "crypto/annreact/parsers.py",
                "crypto/annreact/stats.py", "crypto/annreact/rules.py", "crypto/bulk.py", "crypto/holdout.py",
                "research/registry.py", "crypto/forcedflow/kraken.py", "crypto/forcedflow/parsers_kraken.py",
                "crypto/forcedflow/stats.py")


def code_hashes() -> dict:
    """sha256 of every module of the package and of the reused modules (amendment 1, audit note N1)."""
    out = {p.name: sha256_file(p) for p in sorted(PKG.glob("*.py"))}
    out.update({f"dep:{d}": sha256_file(BACKEND / d) for d in DEPENDENCIES})
    return out


def frozen_code_hashes() -> dict:
    """Code hashes of the latest of: audit line, amendment lines (the code C1 must run with)."""
    x = [t for t in trials() if t["study"] in (S["audit"], S["amendment"])]
    return x[-1]["config"]["code_sha256"] if x else {}


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o))


def write_json(name: str, obj) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    p = RESULTS / name
    p.write_text(json.dumps(obj, indent=1, sort_keys=True, default=_json_default))
    return p


# ── events (metadata only) ──────────────────────────────────────────────────────────────────────────────────────────
def load_catalog() -> pd.DataFrame:
    p = REPO / rules.CATALOG_FILE
    if sha256_file(p) != rules.CATALOG_SHA256:
        raise SystemExit("catalog 161 hash mismatch")
    c = pd.read_csv(p)
    if int(c["release_ms"].max()) >= holdout.holdout_start_ms():
        raise holdout.HoldoutViolation("catalog row inside the holdout")
    return c


def cmd_events() -> int:
    if S["prereg"] in studies():
        raise SystemExit("pre-registration written: the event table is frozen")
    cand = evm.confirmation_candidates(load_catalog())

    def one(r):
        with httpx.Client(timeout=60, follow_redirects=True) as c:
            av = io_.pair_availability(c, r.ticker, int(r.t0))
            sym, q = evm.choose_pair(r.ticker, av)
            one_s = io_.one_s_exists(c, sym, int(r.t0)) if sym else False
        return {**{f"has_{k}": v for k, v in av.items()}, "symbol": sym, "quote": q, "one_s_file": one_s}

    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(one, list(cand.itertuples())))
    out = pd.concat([cand.reset_index(drop=True), pd.DataFrame(res)], axis=1)
    out["status"] = np.where(out["symbol"].notna(), "pair", "no_pair")
    p = REPO / rules.EVENTS_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(p, index=False)
    print(out.to_string())
    print("sha256", sha256_file(p))
    return 0


def load_confirm_events(expected_sha: str) -> pd.DataFrame:
    p = REPO / rules.EVENTS_FILE
    if sha256_file(p) != expected_sha:
        raise SystemExit("events file hash mismatch: the event set is not the pre-registered one")
    e = pd.read_csv(p)
    e["key"] = [f"DL_{tk}_{int(t)}" for tk, t in zip(e["ticker"], e["t0"])]
    return e


def e0_events() -> pd.DataFrame:
    p = REPO / rules.E0_EVENTS_FILE
    if sha256_file(p) != rules.E0_EVENTS_SHA256:
        raise SystemExit("E0 events file hash mismatch")
    e = pd.read_csv(p)
    e = e[(e["family"] == "DELIST_SPOT") & e["spot_before"].astype(bool)]
    e = e[(e["t0"] >= rules.E0_START_MS) & (e["t0"] < rules.E0_END_MS)].copy()
    e["symbol"] = e["ticker"].astype(str) + "USDT"
    e["key"] = [f"DL_{tk}_{int(t)}" for tk, t in zip(e["ticker"], e["t0"])]
    e["day"] = e["t0"] // rules.DAY_MS
    return e.reset_index(drop=True)


# ── prereg ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def design_power() -> dict:
    """Power of condition 2 from the day-level SD of the 2024-2026 DL events (already looked at; design only)."""
    ref = pd.read_csv(REPO / rules.E0_REFERENCE_FILE)
    dl = ref[ref["fam"] == "DL"]
    days, dm, _ = stats.daily_means(dl["G30_300"].to_numpy(), dl["day"].to_numpy())
    sd_all = float(dm.std(ddof=1))
    keep = dm > dm.min()
    sd_wo = float(dm[keep].std(ddof=1))
    grid = (0.01, 0.02, 0.0325, 0.04, 0.065)
    return {"days_confirmation": 12, "sd_day_2024_2026": sd_all, "sd_day_2024_2026_without_worst_day": sd_wo,
            "mean_of_day_means_2024_2026": float(dm.mean()), "worst_day_2024_2026": float(dm.min()),
            "power_condition2_sd_all": {str(m): stats.power_lower95(m, sd_all, 12) for m in grid},
            "power_condition2_sd_without_worst": {str(m): stats.power_lower95(m, sd_wo, 12) for m in grid},
            "mde_sd_all": rules.MDE_FACTOR * sd_all / np.sqrt(12),
            "mde_sd_without_worst": rules.MDE_FACTOR * sd_wo / np.sqrt(12)}


def cmd_prereg() -> int:
    if S["prereg"] in studies():
        raise SystemExit("pre-registration already written")
    ev_sha = sha256_file(REPO / rules.EVENTS_FILE)
    qc1_sha = sha256_file(REPO / rules.QC1_FILE)
    e = load_confirm_events(ev_sha)
    pw = design_power()
    cfg = dict(rules.PREREG, events_sha256=ev_sha, qc1_sha256=qc1_sha, code_sha256=code_hashes(), power=pw)
    m = {"status": "pre-registration; no price of the confirmation window downloaded yet",
         "events": int(len(e)), "events_with_pair": int((e["status"] == "pair").sum()),
         "days_with_pair": int(e.loc[e["status"] == "pair", "day"].nunique()),
         "by_quote": e["quote"].fillna("none").value_counts().to_dict()}
    line = registry.append_trial(S["prereg"], label="exploratory", config=cfg,
                                 dataset_window={"confirmation": "2022-02-17 <= t0 < 2024-01-01",
                                                 "e0": "2024-01-01 <= t0 < 2026-07-31T23:30Z",
                                                 "read_so_far": "titles, release times, archive file names (HEAD), "
                                                                "Kraken / Hyperliquid record timestamps"},
                                 metrics=m, note="written and pushed before any price of the confirmation window",
                                 path=REGISTRY)
    print(json.dumps({"entry_hash": line["entry_hash"], **m, "power": pw}, indent=1, default=_json_default))
    return 0


# ── fetch ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _fetch_many(jobs, threads: int = 8) -> dict:
    def one(j):
        try:
            return io_.fetch_event(*j)
        except holdout.HoldoutViolation:
            raise
        except Exception as exc:  # retried by re-running fetch; never recorded as a status
            return {"key": j[0], "status": f"error:{type(exc).__name__}:{exc}"[:200]}
    with ThreadPoolExecutor(threads) as ex:
        res = list(ex.map(one, jobs))
    counts = {}
    for r in res:
        k = r["status"].split(":")[0]
        counts[k] = counts.get(k, 0) + 1
    errs = [r for r in res if r["status"].startswith("error")]
    for r in errs[:5]:
        print(r, file=sys.stderr)
    return counts


def cmd_fetch(which: str) -> int:
    pre = last(S["prereg"])
    if pre is None:
        raise SystemExit("pre-registration line missing")
    if which == "e0":
        ev = e0_events()
        jobs = [(r.key, r.symbol, int(r.t0), io_.ROOT / "e0") for r in ev.itertuples()]
    elif which == "confirm":
        e0 = last(S["E0"])
        if not (e0 and e0["metrics"].get("passed")):
            raise SystemExit("E0 has not passed: no confirmation price is downloaded")
        ev = load_confirm_events(pre["config"]["events_sha256"])
        ev = ev[ev["status"] == "pair"]
        jobs = [(r.key, r.symbol, int(r.t0), io_.ROOT / "confirm") for r in ev.itertuples()]
    else:
        raise SystemExit("fetch e0 | confirm")
    print(which, len(jobs), "events ->", _fetch_many(jobs), flush=True)
    return 0


# ── per-event table ─────────────────────────────────────────────────────────────────────────────────────────────────
def compute_table(ev: pd.DataFrame, root: Path) -> pd.DataFrame:
    rows = []
    for r in ev.itertuples():
        meta_p = root / f"{r.key}.json"
        meta = json.loads(meta_p.read_text()) if meta_p.exists() else {"status": "not_fetched"}
        row = {"key": r.key, "ticker": r.ticker, "t0": int(r.t0), "day": int(r.t0) // rules.DAY_MS,
               "year": int(evm.day_str(int(r.t0))[:4]), "symbol": getattr(r, "symbol", None),
               "data": meta["status"], "source": meta.get("source"), "status": meta["status"]}
        b = io_.load_bars(r.key, root) if meta["status"] == "ok" else None
        if meta["status"] == "ok" and b is None:
            row["status"] = "no_bars"
        if b is not None:
            t, hi, lo, cl = b
            s0 = int(r.t0) // 1000 * 1000
            row["status"] = cap.short_bar(t, hi, lo, int(r.t0), *rules.PRIMARY)[1]
            for d in rules.DELAYS:
                for x in rules.EXITS:
                    row[f"G{d}_{x}"] = cap.short_bar(t, hi, lo, int(r.t0), d, x)[0]
            row["W"] = cap.short_worst_window(t, hi, lo, int(r.t0))[0]
            row["G_noexit_worst"] = cap.short_no_exit_worst(t, hi, lo, int(r.t0), *rules.PRIMARY)[0]
            ib, ix = first_bar(t, s0, rules.PRIMARY[0]), first_bar(t, s0, rules.PRIMARY[1])
            if ib >= 0 and ix >= 0:
                row.update(sell=float(lo[ib]), buy=float(hi[ix]), t_sell=int(t[ib]), t_buy=int(t[ix]),
                           worst=cap.max_high_between(t, hi, int(t[ib]), int(t[ix])))
        rows.append(row)
    out = pd.DataFrame(rows)
    for c in RESULT_COLUMNS:                    # amendment 1 (audit 5b): every result column exists, NaN if no bar
        if c not in out:
            out[c] = np.nan
    return out


RESULT_COLUMNS = tuple(f"G{d}_{x}" for d in rules.DELAYS for x in rules.EXITS) + (
    "W", "G_noexit_worst", "sell", "buy", "t_sell", "t_buy", "worst")


# ── E0 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def cmd_e0() -> int:
    if S["prereg"] not in studies():
        raise SystemExit("pre-registration line missing")
    ref_p = REPO / rules.E0_REFERENCE_FILE
    if sha256_file(ref_p) != rules.E0_REFERENCE_SHA256:
        raise SystemExit("E0 reference table hash mismatch")
    ev = e0_events()
    tab = compute_table(ev, io_.ROOT / "e0")
    ref = pd.read_csv(ref_p)
    ref = ref[ref["fam"] == "DL"].set_index(["ticker", "t0"])
    tol, tol_ev = rules.E0_REFERENCE["tolerance"], rules.E0_REFERENCE["per_event_tolerance"]
    mism = []
    for r in tab.itertuples():
        x = ref.loc[(r.ticker, r.t0)]
        # annreact's status is the status of ITS primary cell (3, 300): the G values are compared, not that status
        for c in ("G3_300", "G30_300", "G30_900", "G10_300", "G3_900", "G10_900"):
            a, b = getattr(r, c, np.nan), x[c]
            if not ((np.isnan(a) and np.isnan(b)) or (np.isfinite(a) and np.isfinite(b) and abs(a - b) <= tol_ev)):
                mism.append({"ticker": r.ticker, "t0": int(r.t0), "cell": c, "new": a, "ref": b, "status": r.status})
    got = {}
    for c in ("G30_300", "G3_300"):
        s = astats.summary(tab[c].to_numpy(), tab["day"].to_numpy())
        got[c] = {k: s.get(k) for k in ("n", "days", "mean", "ci90", "se", "mde")}
    ok_sum = all(got[c]["n"] == rules.E0_REFERENCE[c]["n"] and got[c]["days"] == rules.E0_REFERENCE[c]["days"]
                 and abs(got[c]["mean"] - rules.E0_REFERENCE[c]["mean"]) < tol
                 and all(abs(a - b) < tol for a, b in zip(got[c]["ci90"], rules.E0_REFERENCE[c]["ci90"]))
                 for c in got)
    passed = bool(ok_sum and not mism)
    design = {c: stats.day_summary(tab[c].to_numpy(), tab["day"].to_numpy()) for c in ("G30_300", "G3_300", "W")}
    res = {"got": got, "per_event_mismatches": mism[:20], "n_mismatches": len(mism), "passed": passed,
           "sources": tab["source"].value_counts(dropna=False).to_dict(),
           "day_level_on_e0_events_descriptive": design}
    write_json("e0.json", res)
    tab.to_csv(RESULTS / "e0_events.csv", index=False)
    registry.append_trial(S["E0"], label="exploratory",
                          config={"reference": rules.E0_REFERENCE, "reference_sha256": rules.E0_REFERENCE_SHA256,
                                  "code_sha256": code_hashes()},
                          dataset_window={"start": "2024-01-01", "end_exclusive": "2026-07-31T23:30Z"},
                          metrics=res, note="equivalence with ANNOUNCEMENTS.md section 4 (family DL)", path=REGISTRY)
    print(json.dumps(res, indent=1, default=_json_default))
    return 0 if passed else 1


# ── audit / amendments (no data) ────────────────────────────────────────────────────────────────────────────────────
def cmd_audit(findings_json: str, study: str = "audit") -> int:
    if S["C1.start"] in studies():
        raise SystemExit("C1 already started: no audit line can be added")
    f = json.loads(Path(findings_json).read_text())
    registry.append_trial(S[study], label="exploratory", config={"code_sha256": code_hashes(), **f.get("config", {})},
                          metrics=f.get("metrics", {}), note=f.get("note"), path=REGISTRY)
    print(S[study], "written; code frozen at", json.dumps(code_hashes(), indent=1))
    return 0


# ── C1 (one shot) ───────────────────────────────────────────────────────────────────────────────────────────────────
def analyse_confirm(tab: pd.DataFrame) -> dict:
    cell = f"G{rules.PRIMARY[0]}_{rules.PRIMARY[1]}"
    v, day, year = tab[cell].to_numpy(dtype=float), tab["day"].to_numpy(), tab["year"].to_numpy()
    gate = stats.gate_cdl(v, day, year)
    sec = {f"D{d}_X{x}": stats.day_summary(tab[f"G{d}_{x}"].to_numpy(dtype=float), day)
           for d in rules.DELAYS for x in rules.EXITS}
    per_event = {c: astats.summary(tab[c].to_numpy(dtype=float), day) for c in (cell, "W")}
    by_quote = {q: stats.day_summary(tab.loc[tab["quote"] == q, cell].to_numpy(dtype=float),
                                     tab.loc[tab["quote"] == q, "day"].to_numpy())
                for q in rules.QUOTES if (tab["quote"] == q).any()}
    days, dm, n = stats.daily_means(v, day)
    return {"primary_cell": cell, "gate": gate, "secondary_cells_day_level": sec,
            "W_day_level": stats.day_summary(tab["W"].to_numpy(dtype=float), day),
            "no_exit_bought_at_worst_day_level": stats.day_summary(tab["G_noexit_worst"].to_numpy(dtype=float), day),
            "per_event_mean": per_event, "by_quote": by_quote,
            "without_best_1_day": stats.without_best_days(v, day, 1),
            "without_best_3_days": stats.without_best_days(v, day, 3),
            "daily_means": {evm.day_str(int(d) * rules.DAY_MS): {"mean": float(m), "events": int(k)}
                            for d, m, k in zip(days, dm, n)},
            "status_counts": tab["status"].value_counts().to_dict(),
            "events_total": int(len(tab))}


def confirm_precheck(ev: pd.DataFrame, root: Path) -> pd.DataFrame:
    """Amendment 1 (audit 5b): the full table is built BEFORE C1.start; every pair event must have been fetched with
    status ok or no_file (none missing, none in error) and every result column must exist. Nothing is printed."""
    pairs = ev[ev["status"] == "pair"]
    bad = []
    for r in pairs.itertuples():
        p = root / f"{r.key}.json"
        st = json.loads(p.read_text())["status"] if p.exists() else "not_fetched"
        if st not in ("ok", "no_file"):
            bad.append((r.key, st))
    if bad:
        raise SystemExit(f"confirmation data incomplete ({len(bad)} events, e.g. {bad[:3]}): run `fetch confirm` again")
    tab = compute_table(pairs, root)
    tab = tab.merge(pairs[["key", "quote"]], on="key", how="left")
    nopair = ev[ev["status"] != "pair"]
    tab = pd.concat([tab, pd.DataFrame({"key": nopair["key"], "ticker": nopair["ticker"], "t0": nopair["t0"],
                                        "day": nopair["t0"] // rules.DAY_MS, "year": nopair["year"],
                                        "status": "no_pair", "quote": None})], ignore_index=True)
    missing = [c for c in RESULT_COLUMNS if c not in tab]
    if missing or len(tab) != len(ev):
        raise SystemExit(f"table malformed: missing {missing}, rows {len(tab)} vs {len(ev)}")
    return tab


def cmd_confirm() -> int:
    done = studies()
    if S["C1.start"] in done:
        raise SystemExit("C1 is one-shot and has already been started (registry)")
    pre = last(S["prereg"])
    e0 = last(S["E0"])
    if pre is None or not (e0 and e0["metrics"].get("passed")):
        raise SystemExit("pre-registration missing or E0 not passed")
    if S["audit"] not in done:
        raise SystemExit("the audit line (frozen code) is missing")
    if code_hashes() != frozen_code_hashes():
        raise SystemExit("the code differs from the audited / amended code")
    if e0["config"].get("code_sha256") != frozen_code_hashes():      # amendment 1 (audit 5c)
        raise SystemExit("the last passed E0 was not run with the frozen code: run `e0` again")
    ev = load_confirm_events(pre["config"]["events_sha256"])
    tab = confirm_precheck(ev, io_.ROOT / "confirm")
    registry.append_trial(S["C1.start"], label="confirmatory",
                          config={"events_sha256": pre["config"]["events_sha256"], "code_sha256": code_hashes()},
                          dataset_window={"start": "2022-02-17", "end_exclusive": "2024-01-01"},
                          metrics={"status": "C1 started; one shot"}, path=REGISTRY)
    nopair = ev[ev["status"] != "pair"]
    res = analyse_confirm(tab)
    res["events_without_pair"] = nopair["ticker"].tolist()
    tab.to_csv(RESULTS / "c1_events.csv", index=False)
    write_json("c1_confirm.json", res)
    registry.append_trial(S["C1"], label="confirmatory",
                          config={"prereg_entry_hash": pre["entry_hash"], "code_sha256": code_hashes()},
                          dataset_window={"start": "2022-02-17", "end_exclusive": "2024-01-01"},
                          metrics=res, note="C-DL, one shot", path=REGISTRY)
    g = res["gate"]
    print(json.dumps({"passed": g["passed"], "label": g["label"], "conditions": g["conditions"],
                      "summary": g["summary"], "by_year": g["by_year"], "without_best_days": g["without_best_days"]},
                     indent=1, default=_json_default))
    return 0 if g["passed"] else 1


# ── G-DL1 ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def g1_events() -> pd.DataFrame:
    pre = last(S["prereg"])
    q = pd.read_csv(REPO / rules.QC1_FILE)
    if sha256_file(REPO / rules.QC1_FILE) != pre["config"]["qc1_sha256"]:
        raise SystemExit("QC1 file hash mismatch")
    q = q[q["kraken"].astype(bool)].copy()
    q["key"] = [f"DL_{tk}_{int(t)}" for tk, t in zip(q["ticker"], q["t0"])]
    q["day"] = q["t0"] // rules.DAY_MS
    return q.reset_index(drop=True)


def _require_c1_passed():
    c1 = last(S["C1"])
    if not (c1 and c1["metrics"]["gate"]["passed"]):
        raise SystemExit("C-DL has not passed: G-DL1 is not run (stop rule)")


def cmd_g1_fetch() -> int:
    _require_c1_passed()
    from crypto.delistreact import kraken_io
    ev = g1_events()
    res = [kraken_io.fetch_event(r.key, r.ticker, int(r.t0)) for r in ev.itertuples()]
    print(pd.DataFrame(res).to_string())
    return 0


def cmd_g1() -> int:
    _require_c1_passed()
    from crypto.delistreact import kraken_io
    if S["G1"] in studies():
        raise SystemExit("G-DL1 already evaluated")
    ev = g1_events()
    e0tab = pd.read_csv(RESULTS / "e0_events.csv").set_index("key")
    rows = []
    for r in ev.itertuples():
        pr, cd = kraken_io.load_event(r.key)
        row = {"key": r.key, "ticker": r.ticker, "t0": int(r.t0), "day": int(r.day), "date": evm.day_str(int(r.t0)),
               "spot_G30_300": float(e0tab.loc[r.key, "G30_300"]) if r.key in e0tab.index else np.nan}
        if pr is None:
            row["status"] = "not_fetched"
        else:
            row["prints"] = int(len(pr))
            k = cap.kraken_short(pr["ts_ms"], pr["price"], pr["taker_side"], pr["maker_order_type"], int(r.t0))
            row.update({f"k_{a}": b for a, b in k.items()})
            row["status"], row["source"] = k["status"], "prints"
            if len(pr) == 0 and cd is not None and len(cd) and (cd["volume"] > 0).any():
                c = cap.kraken_short_candles(cd["ts_ms"], cd["high"], cd["low"], cd["volume"], int(r.t0))
                row.update(status=c["status"], k_sell=c["sell"], k_buy=c["buy"], source="candles_1m")
            if row["status"] == "ok":
                hold = ((row.get("k_t_buy") or int(r.t0) + 330_000) - (row.get("k_t_sell") or int(r.t0) + 30_000)) / 1000
                row["hold_s"] = hold
                row["gross"] = float(np.log(row["k_sell"] / row["k_buy"]))
                row["net"] = cap.net_log(row["k_sell"], row["k_buy"], hold)
                if row["source"] == "prints":
                    ok = cap.eligible(pr["maker_order_type"].to_numpy())
                    m = ok & (pr["ts_ms"] >= row["k_t_sell"]) & (pr["ts_ms"] <= row["k_t_buy"])
                    row["worst"] = float(pr.loc[m, "price"].max()) if m.any() else row["k_buy"]
                else:
                    row["worst"] = row["k_buy"]
        rows.append(row)
    tab = pd.DataFrame(rows)
    has_any = bool((tab["status"] == "ok").any())
    res = {"events": int(len(tab)), "status_counts": tab["status"].value_counts().to_dict(),
           "determinable": has_any}
    if has_any:
        res["gate"] = stats.gate_g1(tab["net"].to_numpy(dtype=float), tab["spot_G30_300"].to_numpy(dtype=float),
                                    tab["day"].to_numpy())
        res["gross"] = stats.day_summary(tab["gross"].to_numpy(dtype=float), tab["day"].to_numpy())
        res["per_event_net"] = astats.summary(tab["net"].to_numpy(dtype=float), tab["day"].to_numpy())
        res["sources"] = tab["source"].value_counts().to_dict()
    else:
        res["gate"] = {"passed": False, "label": "not determinable from history"}
    tab.to_csv(RESULTS / "g1_events.csv", index=False)
    write_json("g1_kraken.json", res)
    registry.append_trial(S["G1"], label="exploratory",
                          config={"code_sha256": code_hashes(), "rule": rules.PREREG["gate_G_DL1"]},
                          dataset_window={"events": "2024-01-01 <= t0 < 2026-07-31", "venue": "Kraken Futures"},
                          metrics=res, note="G-DL1 (semi-blind: Binance outcome known, Kraken prices not)",
                          path=REGISTRY)
    print(json.dumps(res, indent=1, default=_json_default))
    return 0


# ── G2 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def cmd_g2() -> int:
    from crypto.delistreact import portfolio
    _require_c1_passed()
    g1 = last(S["G1"])
    if g1 is None:
        raise SystemExit("G-DL1 not evaluated")
    gate1 = g1["metrics"]["gate"]
    if gate1.get("passed"):
        tab = pd.read_csv(RESULTS / "g1_events.csv")
        tab = tab[tab["status"] == "ok"].rename(columns={"k_sell": "sell", "k_buy": "buy"})
        window, prices = ("2024-01-01", "2026-07-31"), "kraken"
    elif not g1["metrics"].get("determinable", True):
        tab = pd.read_csv(RESULTS / "c1_events.csv")
        tab = tab[tab["status"] == "ok"].copy()
        tab["hold_s"] = (tab["t_buy"] - tab["t_sell"]) / 1000
        window, prices = ("2022-02-17", "2023-12-31"), "binance (G-DL1 not determinable)"
    else:
        raise SystemExit("G-DL1 failed: G2 is not run (stop rule)")
    tab["date"] = [evm.day_str(int(t)) for t in tab["t0"]]
    cells = {str(f): portfolio.simulate(tab[["date", "ticker", "sell", "buy", "worst", "hold_s"]], *window, f)
             for f in rules.G2["f_grid"]}
    res = {"prices": prices, "window": window, "cells": cells, "gate": portfolio.gate_g2(cells[str(rules.G2["f_primary"])])}
    write_json("g2_portfolio.json", res)
    registry.append_trial(S["G2"], label="exploratory", config={"code_sha256": code_hashes(), "rule": rules.G2},
                          dataset_window={"window": list(window), "prices": prices}, metrics=res, path=REGISTRY)
    print(json.dumps(res, indent=1, default=_json_default))
    return 0


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if not a:
        raise SystemExit(__doc__)
    cmd = a[0]
    if cmd == "events":
        return cmd_events()
    if cmd == "prereg":
        return cmd_prereg()
    if cmd == "fetch":
        return cmd_fetch(a[1])
    if cmd == "e0":
        return cmd_e0()
    if cmd in ("audit", "amendment"):
        return cmd_audit(a[1], cmd)
    if cmd == "confirm":
        return cmd_confirm()
    if cmd == "g1-fetch":
        return cmd_g1_fetch()
    if cmd == "g1":
        return cmd_g1()
    if cmd == "g2":
        return cmd_g2()
    raise SystemExit(__doc__)
