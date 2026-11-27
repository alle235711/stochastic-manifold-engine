"""
python -m research.bad_news <step>   (from backend/; data cache in $BAD_NEWS_DATA, default backend/data/bad_news)

Steps, in the order the registry enforces:
  etf          download SPY + sector SPDRs (request window only)
  events       crash events of the stock panel and of the ETFs (no post-event price)
  edgar        submissions JSON of the event issuers -> filings table (cut at read)
  texts        complete submissions of the 8-Ks in the event windows -> cleaned texts
  freeze       registry line: code sha256, amendment A1, events/classes hashes and counts (no returns)
  v0           acceptance timestamps JSON vs SGML header (10 filings)
  v1-sample    reader packets for validation V1 (blind: no class, no price)
  v1-score     reader labels -> precision per class, gate V1 (registry line)
  quick        ONE SHOT: returns per class, contrasts, arithmetic, survivorship bound (registry line)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from research import registry

from . import amend
from . import classify as clf
from . import paths, prices, rules, stats, study

A1 = ("A1 (before any return, after seeing only CIK/filing metadata): an event whose issuer CIK has no 8-K/10-K/10-Q "
      "filed in the 400 calendar days before t is class UNMAPPED (successor holding-company CIKs such as Alphabet, "
      "new Cigna, Medtronic plc, or foreign private issuers): excluded from every class, counted and reported.")
A2 = ("A2 (before V1): the V1 reader receives, per event, the cleaned window text truncated to its first 9000 "
      "characters (context budget of the reader); the classifier keeps the full text of rules.TEXT_MAX_CHARS_PER_DOC "
      "per document. Declared deviation from rules.VALIDATION['V1_reader'].")
PROMPT_V1 = Path(__file__).resolve().parents[3] / "docs" / "research" / "bad_news" / "v1" / "reader_prompt.md"


def _d() -> Path:
    return study.data_dir()


def _sessions() -> pd.DatetimeIndex:
    e = pd.read_csv(_d() / "etf" / "etf_panel.csv.gz")
    return pd.DatetimeIndex(sorted(pd.to_datetime(e.loc[e.ticker == "SPY", "date"])))


def _events() -> pd.DataFrame:
    return pd.read_csv(_d() / "events_stocks.csv", dtype={"cik": str}, parse_dates=["t"])


def _mapped(ev: pd.DataFrame, fl: pd.DataFrame) -> pd.Series:
    fl = fl.copy()
    fl["fd"] = pd.to_datetime(fl["filing_date"])
    by = {k: g["fd"].to_numpy() for k, g in fl.groupby("cik")}

    def ok(r):
        s = by.get(r.cik)
        if s is None:
            return False
        t = np.datetime64(r.t)
        return bool(((s >= t - np.timedelta64(400, "D")) & (s < t)).any())

    return ev.apply(ok, axis=1)


def cmd_freeze(_a) -> None:
    study.require_line("prereg")
    if any(e["study"].endswith(".freeze") for e in study.registry_lines()):
        raise SystemExit("freeze already written")
    s = _sessions()
    ev = _events()
    fl = pd.read_pickle(_d() / "filings.pkl")
    texts = pickle.load(open(_d() / "texts.pkl", "rb"))
    need = study.needed_adshs(ev, fl, s, 3)
    ev["mapped"] = _mapped(ev, fl)
    out = {}
    for k, name in [(1, "primary"), (3, "late")]:
        c = study.classify_events(ev, fl, s, texts, k)
        c.loc[~c["mapped"], "cls"] = "UNMAPPED"
        c.to_csv(_d() / f"classified_{name}.csv", index=False)
        out[name] = c
    ee = pd.read_csv(_d() / "events_etfs.csv", parse_dates=["t"])
    counts = {n: c["cls"].value_counts().to_dict() for n, c in out.items()}
    by_year = out["primary"].groupby([out["primary"]["t"].dt.year, "cls"]).size().unstack(fill_value=0)
    summary = {
        "events_stocks": int(len(ev)), "events_etfs": int(len(ee)), "issuers": int(ev["cik"].nunique()),
        "class_counts": counts, "class_by_year_primary": by_year.to_dict(orient="index"),
        "struct_by_primary": out["primary"]["struct_by"].value_counts().to_dict(),
        "texts": {"needed_8k": len(need), "fetched": len(texts), "missing": len([x for x in need if x[1] not in texts])},
        "filings_rows": int(len(fl)),
    }
    study.write_json(summary, paths.RESULTS / "freeze_counts.json")
    entry = registry.append_trial(
        f"{rules.STUDY}.freeze", label="exploratory",
        config={"code_sha256": study.code_hashes(), "amendments": [A1, A2, amend.A3],
                "events_sha256": study.frame_sha256(ev.drop(columns=["mapped"])),
                "classified_primary_sha256": study.frame_sha256(out["primary"]),
                "classified_late_sha256": study.frame_sha256(out["late"]),
                "etf_events_sha256": study.frame_sha256(ee),
                "etf_panel_sha256": prices.sha256_file(_d() / "etf" / "etf_panel.csv.gz")},
        dataset_window={"signal": [rules.EXPLORATION["signal_first"], rules.EXPLORATION["signal_last"]]},
        metrics={**summary, "returns_computed": False},
        note="Line 2: code and classification frozen before V0/V1 and before any post-event return.",
        path=paths.REGISTRY)
    print(entry["entry_hash"], json.dumps(counts))


def cmd_v0(_a) -> None:
    study.require_line("freeze")
    c = study._edgar_client()
    pr = pd.read_csv(_d() / "classified_primary.csv", dtype={"cik": str})
    fl = pd.read_pickle(_d() / "filings.pkl").set_index("adsh")
    adshs = sorted({a for x in pr["adshs"].dropna() for a in str(x).split(";")
                    if a and fl.loc[a, "form"] in rules.FORMS_8K})
    rng = np.random.default_rng(rules.QUICK_CHECK["bootstrap"]["seed"])
    pick = list(rng.choice(adshs, size=10, replace=False))
    rows = []
    for a in pick:  # SEC-HEADER of the complete submission (same <ACCEPTANCE-DATETIME> as -index-headers.html)
        cik = fl.loc[a, "cik"]
        raw = c.get(study.submission_url(cik, a)).decode("utf-8", errors="replace")[:20000]
        m = re.search(r"<ACCEPTANCE-DATETIME>(\d{14})", raw)
        hdr = pd.Timestamp(m.group(1)).tz_localize(clf.ET) if m else None
        js = fl.loc[a, "accepted_utc"]
        rows.append({"adsh": a, "json_utc": js.isoformat(), "header_et": hdr.isoformat() if hdr is not None else None,
                     "equal": bool(hdr is not None and hdr.tz_convert("UTC") == js)})
    ok = sum(r["equal"] for r in rows)
    study.write_json(rows, paths.RESULTS / "v0_timestamps.json")
    e = registry.append_trial(f"{rules.STUDY}.v0", label="exploratory", config={"n": 10},
                              metrics={"equal": ok, "n": len(rows), "pass": ok == len(rows), "rows": rows},
                              note="V0: EDGAR acceptance timestamps, JSON (UTC) vs SGML header (ET).",
                              path=paths.REGISTRY)
    print(e["entry_hash"], ok, "/", len(rows))


def cmd_v1_sample(_a) -> None:
    study.require_line("freeze")
    pr = pd.read_csv(_d() / "classified_primary.csv", dtype={"cik": str}, parse_dates=["t"])
    texts = pickle.load(open(_d() / "texts.pkl", "rb"))
    v = rules.VALIDATION["V1_sample"]
    rng = np.random.default_rng(v["seed"])
    parts = []

    def take(df, n):
        if len(df) <= n:
            return df
        return df.iloc[sorted(rng.choice(len(df), size=n, replace=False))]

    parts.append(take(pr[pr.cls == "NF"], 40))
    parts.append(take(pr[pr.cls == "GOV"], v["GOV"]))
    parts.append(take(pr[pr.cls == "OTHER"], v["OTHER"]))
    parts.append(take(pr[(pr.cls == "STRUCT") & (pr.struct_by == "text")], v["STRUCT_text_only"]))
    parts.append(take(pr[(pr.cls == "STRUCT") & (pr.struct_by == "mech")], v["STRUCT_items_or_forms"]))
    smp = pd.concat(parts)
    smp = smp.iloc[rng.permutation(len(smp))].reset_index(drop=True)
    smp["vid"] = [f"E{i:03d}" for i in range(len(smp))]
    cons = study.constituents().set_index("ticker")["Security"].to_dict()
    vdir = _d() / "v1"
    vdir.mkdir(exist_ok=True)
    key = smp[["vid", "ticker", "t", "cls", "struct_by"]]
    key.to_csv(vdir / "v1_key.csv", index=False)  # kept away from the reader
    chunks = np.array_split(np.arange(len(smp)), 4)
    for j, ix in enumerate(chunks):
        lines = []
        for i in ix:
            r = smp.iloc[i]
            txt = " \n ".join(texts.get(a, "") for a in str(r["adshs"]).split(";") if a)[:9000]
            lines.append(f"=== EVENT {r['vid']} | ticker {r['ticker']} | company {cons.get(r['ticker'], '?')} | "
                         f"crash session {r['t'].date()} | EDGAR forms in window: {r['forms']} | 8-K items: "
                         f"{r['items']} ===\n{txt}\n")
        (vdir / f"packet_{j}.txt").write_text("\n".join(lines), encoding="utf-8")
    print(len(smp), key["cls"].value_counts().to_dict(), [len(c) for c in chunks])
    print("prompt sha256", hashlib.sha256(PROMPT_V1.read_bytes()).hexdigest())


def cmd_v1_score(_a) -> None:
    study.require_line("freeze")
    vdir = _d() / "v1"
    key = pd.read_csv(vdir / "v1_key.csv")
    lab = pd.concat([pd.read_csv(p) for p in sorted(vdir.glob("labels_*.csv"))])
    lab["label"] = lab["label"].str.strip().str.upper()
    m = key.merge(lab[["vid", "label", "reason"]], on="vid", how="left")
    m.to_csv(paths.RESULTS / "v1_labels.csv", index=False)
    res = {}
    for cls, target in [("STRUCT", "STRUCTURAL"), ("NF", "NON_FUNDAMENTAL")]:
        g = m[m.cls == cls]
        res[cls] = stats.wilson(int((g.label == target).sum()), int(len(g)))
    comp = {c: g["label"].value_counts().to_dict() for c, g in m.groupby("cls")}
    comp_struct_by = {str(c): g["label"].value_counts().to_dict() for c, g in m[m.cls == "STRUCT"].groupby("struct_by")}
    gate = rules.VALIDATION["V1_gate"]
    pass_s = res["STRUCT"]["p"] is not None and res["STRUCT"]["p"] >= gate["precision_STRUCT_min"]
    nf_ok_n = res["NF"]["n"] >= gate["NF_min_n_for_gate"]
    pass_nf = nf_ok_n and res["NF"]["p"] is not None and res["NF"]["p"] >= gate["precision_NF_min"]
    metrics = {"precision": res, "composition": comp, "struct_by_composition": comp_struct_by,
               "pass_STRUCT": pass_s, "pass_NF": pass_nf, "NF_n_sufficient": nf_ok_n, "n_labelled": int(m.label.notna().sum()),
               "prompt_sha256": hashlib.sha256(PROMPT_V1.read_bytes()).hexdigest()}
    study.write_json(metrics, paths.RESULTS / "v1_validation.json")
    e = registry.append_trial(f"{rules.STUDY}.v1", label="exploratory", config={"gate": gate, "reader": "Claude Sonnet subagents (4 packets)"},
                              metrics=metrics, note="V1: second reader on the frozen classes, before any return.",
                              path=paths.REGISTRY)
    print(e["entry_hash"], json.dumps(res), pass_s, pass_nf)


def _deflation_count() -> dict:
    root = Path(__file__).resolve().parents[3] / "docs"
    files = list(root.glob("research/**/registry*.jsonl")) + list(root.glob("crypto/**/registry*.jsonl"))
    n = sum(sum(1 for ln in open(f, encoding="utf-8") if ln.strip()) for f in files)
    return {"registry_files": len(files), "lines": n}


def cmd_quick(_a) -> None:
    for s_ in ("freeze", "v0", "v1"):
        study.require_line(s_)
    if any(e["study"].endswith(".quick") for e in study.registry_lines()):
        raise SystemExit("quick check already run: one shot")
    v1 = study.require_line("v1")["metrics"]
    inp = study.load_inputs()
    st, et = inp["stock"], inp["etf"]
    q = rules.QUICK_CHECK
    B, seed = q["bootstrap"]["B"], q["bootstrap"]["seed"]
    cost, stress = rules.TRADES["costs_round_trip_bp"]["base"] / 1e4, rules.TRADES["costs_round_trip_bp"]["stress"] / 1e4
    prim = pd.read_csv(_d() / "classified_primary.csv", dtype={"cik": str}, parse_dates=["t"])
    late = pd.read_csv(_d() / "classified_late.csv", dtype={"cik": str}, parse_dates=["t"])
    prim = prim[prim.cls != "UNMAPPED"].reset_index(drop=True)
    late = late[late.cls != "UNMAPPED"].reset_index(drop=True)
    ee = pd.read_csv(_d() / "events_etfs.csv", parse_dates=["t"])
    out = {"n_sessions_signal": None, "cells": {}, "contrasts": {}, "late": {}, "etf": {}}
    sess = inp["sessions"]
    sig = (sess >= rules.EXPLORATION["signal_first"]) & (sess <= rules.EXPLORATION["signal_last"])
    nsess = int(sig.sum())
    out["n_sessions_signal"] = nsess
    rets = {}
    for h in [5, 1, 10, 20]:
        rets[h] = study.trade_returns(prim, st, et, 1, h)
    out["flags"] = {h: r["flag"].value_counts().to_dict() for h, r in rets.items()}
    n_nf = int((prim.cls == "NF").sum())
    n_nfg = int(prim.cls.isin(["NF", "GOV"]).sum())
    primary = "NF" if n_nf >= 30 else ("NF+GOV" if n_nfg >= 30 else "insufficient")
    out["primary_class"] = primary

    def sel(df, name):
        if name == "ALL":
            return np.ones(len(df), bool)
        if name == "NF+GOV":
            return df.cls.isin(["NF", "GOV"]).to_numpy()
        return (df.cls == name).to_numpy()

    names = list(rules.CLASSES) + ["ALL", "NF+GOV"]
    for h, r in rets.items():
        for nm in names:
            m_ = sel(prim, nm) & r["X"].notna().to_numpy()
            x = r["X"].to_numpy()[m_]
            raw = r["R"].to_numpy()[m_]
            cell = {"excess_gross": stats.describe(x, prim.loc[m_, "t"], B, seed),
                    "excess_net_base": stats.describe(x - cost, prim.loc[m_, "t"], B, seed),
                    "excess_net_stress_mean": float((x - stress).mean()) if len(x) else None,
                    "raw_vs_cash_gross": stats.describe(raw, prim.loc[m_, "t"], B, seed)}
            out["cells"][f"h{h}:{nm}"] = cell
    r5 = rets[5]
    wk = stats.week_key(prim["t"])
    for a_, b_ in [("NF", "STRUCT"), ("NF+GOV", "STRUCT"), ("NONE", "STRUCT"), ("OTHER", "STRUCT"), ("GOV", "STRUCT")]:
        ma, mb = sel(prim, a_) & r5["X"].notna().to_numpy(), sel(prim, b_) & r5["X"].notna().to_numpy()
        out["contrasts"][f"{a_} - {b_}"] = stats.cluster_boot_diff(r5["X"].to_numpy()[ma], wk[ma], r5["X"].to_numpy()[mb],
                                                                   wk[mb], B, seed)
    lr = study.trade_returns(late, st, et, 3, 7)
    for nm in names:
        m_ = sel(late, nm) & lr["X"].notna().to_numpy()
        out["late"][nm] = stats.describe(lr["X"].to_numpy()[m_] - cost, late.loc[m_, "t"], B, seed)
    er = study.trade_returns(ee.assign(ticker=ee["ticker"]), et, et, 1, 5)
    out["etf"] = stats.describe(er["X"].to_numpy()[er["X"].notna().to_numpy()] - cost, ee.loc[er["X"].notna(), "t"], B, seed)

    # arithmetic toward ln(1.005)
    arith = {}
    for nm in names:
        c = out["cells"][f"h5:{nm}"]["excess_net_base"]
        g = out["cells"][f"h5:{nm}"]["excess_gross"]
        if not c.get("n") or c.get("sd") is None:
            continue
        nu = c["n"] / nsess
        k_open = max(nu * 5, 1.0)
        rows = {}
        for L in (2, 5):
            for K in (1000, 10000):
                d = 20.0 / (21 * K)
                rows[f"L{L}_K{K}"] = {
                    "g_point": stats.growth(c["mean"], c["sd"], nu, L, k_open, d)["g"],
                    "g_upper90": stats.growth(c["hi"], c["sd"], nu, L, k_open, d)["g"] if c["hi"] is not None else None,
                    "gross_needed_per_event": stats.gross_needed(c["sd"], nu, L, k_open, d, cost),
                }
        arith[nm] = {"nu_per_session": nu, "k_open": k_open, "sd": c["sd"], "net_mean": c["mean"], "gross_mean": g["mean"],
                     "by_leverage_capital": rows}
    out["arithmetic"] = {"target": stats.G_TARGET, "classes": arith}

    # survivorship pessimistic bound
    surv = json.loads((paths.RESULTS / "survivorship_membership.json").read_text(encoding="utf-8"))
    tot = surv["coverage"]["member_days_total"]
    miss = surv["coverage"]["member_days_missing"]
    covered = (tot - miss) if (tot and miss) else None
    sb = {}
    if covered:
        for nm in names:
            c = out["cells"][f"h5:{nm}"]["excess_net_base"]
            if not c.get("n"):
                continue
            m_c = c["n"] / covered * miss
            sb[nm] = {"expected_missing_events": m_c, "mean": c["mean"], "p05": c["p05"],
                      "bound_mean": (c["n"] * c["mean"] + m_c * c["p05"]) / (c["n"] + m_c)}
    out["survivorship_bound"] = {"member_days_total": tot, "member_days_missing": miss, "classes": sb}

    # verdict (rules.QUICK_CHECK['promising_if'])
    verdict = {"primary": primary}
    if primary != "insufficient":
        c = out["cells"][f"h5:{primary}"]["excess_net_base"]
        a = c["mean"] is not None and c["mean"] > 0 and c["lo"] is not None and c["lo"] > 0
        con = out["contrasts"][f"{primary} - STRUCT"]
        b = con["diff"] is not None and con["diff"] > 0
        cc = bool(v1.get("pass_NF"))
        best = max((v["g_upper90"] or -1) for v in arith.get(primary, {}).get("by_leverage_capital", {}).values()) \
            if primary in arith else -1
        d_ = best >= stats.G_TARGET
        verdict.update({"a": a, "b": b, "c_V1_NF": cc, "d_arith_upper": d_, "best_g_upper90": best})
        verdict["verdict"] = ("promising" if (a and b and cc and d_) else
                              "effect_possible_objective_excluded" if (a and b and cc) else "not_promising")
        verdict["distinction_changes_result"] = bool(con["lo"] is not None and (con["lo"] > 0 or con["hi"] < 0))
    else:
        verdict["verdict"] = "not_promising (insufficient events in the non-fundamental classes)"
    out["verdict"] = verdict
    out["deflation"] = _deflation_count()
    study.write_json(out, paths.RESULTS / "quick_check.json")
    e = registry.append_trial(f"{rules.STUDY}.quick", label="exploratory",
                              config={"cost_bp": rules.TRADES["costs_round_trip_bp"], "B": B, "seed": seed},
                              dataset_window={"signal": [rules.EXPLORATION["signal_first"], rules.EXPLORATION["signal_last"]]},
                              metrics={"verdict": verdict, "primary_class": primary,
                                       "h5_net_base": {nm: {k: out["cells"][f"h5:{nm}"]["excess_net_base"].get(k)
                                                            for k in ("n", "mean", "lo", "hi", "median")} for nm in names},
                                       "contrasts_h5": out["contrasts"], "deflation": out["deflation"]},
                              note="Quick check (one shot): returns per class on the exploration window.",
                              path=paths.REGISTRY)
    print(e["entry_hash"], json.dumps(verdict))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m research.bad_news")
    p.add_argument("step", choices=["freeze", "v0", "v1-sample", "v1-score", "quick"])
    a = p.parse_args(argv)
    {"freeze": cmd_freeze, "v0": cmd_v0, "v1-sample": cmd_v1_sample, "v1-score": cmd_v1_score,
     "quick": cmd_quick}[a.step](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
