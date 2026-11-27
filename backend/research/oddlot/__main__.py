"""
python -m research.oddlot prereg | events --window dev|discovery | qo1 [--offline]   (from backend/)

prereg  appends the pre-registration line (rules + sha256 of every module) to the registry; refuses if it exists.
events  builds the EDGAR event table of a window (text only, no prices) under data_root()/events_<window>.json.
qo1     refuses unless the pre-registration line exists and the code hashes still match it; fetches the daily bars of
        the discovery events (and SPY), computes R_OL, the statistics and the gate, writes
        docs/research/direction_next/results/qo1.json and appends ONE result line. Refuses a second run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from research import registry

from . import edgar_events, prices, rules, study

PKG = Path(__file__).resolve().parent
REPO = PKG.parents[2]
REGISTRY = REPO / "docs" / "research" / "direction_next" / "registry.jsonl"
RESULTS = REPO / "docs" / "research" / "direction_next" / "results"
STUDY_PREREG = "direction_next2_QO1_prereg"
STUDY_RESULT = "direction_next2_QO1"
MODULES = ("__init__.py", "__main__.py", "rules.py", "terms.py", "edgar_events.py", "prices.py", "study.py")


def code_hashes() -> dict:
    return {m: hashlib.sha256((PKG / m).read_bytes()).hexdigest() for m in MODULES}


def _lines() -> list:
    if not REGISTRY.exists():
        return []
    return [json.loads(x) for x in REGISTRY.read_text(encoding="utf-8").splitlines() if x.strip()]


def cmd_prereg(_args) -> int:
    if any(x["study"] == STUDY_PREREG for x in _lines()):
        print("pre-registration already in the registry; refusing", file=sys.stderr)
        return 2
    cfg = {"prereg": rules.prereg(), "code_sha256": code_hashes(), "frozen": True}
    line = registry.append_trial(
        STUDY_PREREG, label="exploratory", metrics={}, config=cfg,
        dataset_window={"discovery_initial_filing": [str(x) for x in rules.WINDOWS["discovery"]]},
        note="QO1 pre-registration, written and pushed before any price of any tender-offer issuer is requested. "
        "Parser developed on EDGAR text of 2015 offers only (window dev, never priced).",
        path=REGISTRY)
    print(line["entry_hash"])
    return 0


def _events_path(window: str) -> Path:
    return edgar_events.data_root() / f"events_{window}.json"


def cmd_events(args) -> int:
    out = edgar_events.build_events(args.window, offline=args.offline)
    p = _events_path(args.window)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, default=str, indent=1), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("window", "n_hits", "n_offers", "status_counts", "counters")}, indent=1))
    return 0


def cmd_qo1(args) -> int:
    lines = _lines()
    pre = [x for x in lines if x["study"] == STUDY_PREREG]
    if not pre:
        print("no pre-registration line; run prereg first", file=sys.stderr)
        return 2
    if any(x["study"] == STUDY_RESULT for x in lines):
        print("QO1 already evaluated; one shot only", file=sys.stderr)
        return 2
    frozen = pre[-1]["config"]["code_sha256"]
    now = code_hashes()
    if frozen != now:
        print(f"code differs from the pre-registration: {[m for m in now if now[m] != frozen.get(m)]}", file=sys.stderr)
        return 2
    evp = _events_path("discovery")
    data = json.loads(evp.read_text(encoding="utf-8")) if evp.exists() else edgar_events.build_events("discovery")
    evs = data["events"]
    yc = prices.YahooClient(edgar_events.data_root() / "yahoo", offline=args.offline)
    counter: Counter = Counter()
    last = rules.PRICE_LAST_DAY["discovery"]
    rows = []
    for ev in evs:
        if ev["status"] != "event":
            continue
        e0 = date.fromisoformat(ev["e0"])
        start = study.entry_session(e0) - timedelta(days=10)
        od = date.fromisoformat(ev["outcome_date"]) if ev.get("outcome_date") else e0
        end = min(max(od, e0) + timedelta(days=20), last)
        bars = yc.daily(ev["ticker"], start, end, last, counter)
        if not bars:
            rows.append({"adsh": ev["adsh"], "ticker": ev["ticker"], "status": "excluded:no_price"})
            continue
        rt = study.round_trip(ev, bars, rules.COSTS)
        rows.append({"adsh": ev["adsh"], "ticker": ev["ticker"], "name": ev["display_name"][:60],
                     "dutch": ev.get("dutch"), "outcome": ev.get("outcome"), **rt})
    # integrity filter, then the primary set
    ok = [r for r in rows if r["status"] == "outcome" and r["integrity_ok"]]
    bad_int = [r for r in rows if r["status"] in ("outcome", "unknown") and not r.get("integrity_ok", True)]
    unk = [r for r in rows if r["status"] == "unknown" and r.get("integrity_ok", True)]
    clusters = [r["entry_date"][:7] for r in ok]
    res = {"n_offers": data["n_offers"], "status_counts_edgar": data["status_counts"],
           "status_counts_price": dict(Counter(r["status"] for r in rows)), "counters": dict(counter),
           "integrity_excluded": [{k: r.get(k) for k in ("ticker", "entry_date", "ratio", "status")} for r in bad_int]}
    res["primary"] = study.summarize([r["net"]["primary"] for r in ok], clusters)
    for k in ("ibkr_like", "gross"):
        res[k] = study.summarize([r["net"][k] for r in ok], clusters)
    eligible_n = sum(1 for e in evs if e["status"] in ("event", "excluded:no_terms", "excluded:no_ticker"))
    n_excl = eligible_n - len(ok)
    res["gate"] = study.gate(res["primary"], eligible_n, n_excl)
    res["gate"]["eligible_offers"] = eligible_n
    # secondaries (never decisive)
    by_year = {}
    for y in sorted({r["entry_date"][:4] for r in ok}):
        sub = [r for r in ok if r["entry_date"][:4] == y]
        by_year[y] = study.summarize([r["net"]["primary"] for r in sub], [r["entry_date"][:7] for r in sub])
    res["by_year"] = by_year
    for name, pred in (("dutch", lambda r: r.get("dutch")), ("fixed", lambda r: not r.get("dutch")),
                       ("completed", lambda r: r["outcome"] == "completed"),
                       ("terminated", lambda r: r["outcome"] == "terminated")):
        sub = [r for r in ok if pred(r)]
        res[f"sub_{name}"] = study.summarize([r["net"]["primary"] for r in sub], [r["entry_date"][:7] for r in sub])
    s_unk = ok + [u for u in unk if "net_unk" in u]
    res["S_UNK"] = study.summarize([r["net"]["primary"] if "net" in r else r["net_unk"]["primary"] for r in s_unk],
                                   [r["entry_date"][:7] for r in s_unk])
    # market adjustment with SPY over [D, exit]
    spy = yc.daily("SPY", date(2015, 12, 1), last, last, counter)
    spy_c = {b["date"]: b["close"] for b in spy}
    adj = []
    for r in ok:
        d0, d1 = date.fromisoformat(r["entry_date"]), date.fromisoformat(r["exit_date"])
        c0 = spy_c.get(d0)
        c1 = next((spy_c[d] for d in sorted(spy_c) if d >= d1), None)
        if c0 and c1:
            adj.append((r["net"]["primary"] - (c1 / c0 - 1.0), r["entry_date"][:7]))
    res["market_adjusted"] = study.summarize([a for a, _ in adj], [c for _, c in adj])
    a, b = rules.WINDOWS["discovery"]
    res["book"] = {k: study.book(ok + [u for u in unk if u.get("unk_exit")] if k == "primary_with_unknown" else ok,
                                 a, max(date.fromisoformat(r["exit_date"]) for r in ok) if ok else b,
                                 "primary")
                   for k in ("primary", "primary_with_unknown")}
    res["book_ibkr_like"] = study.book(ok, a, max(date.fromisoformat(r["exit_date"]) for r in ok) if ok else b,
                                       "ibkr_like")
    res["rows"] = rows
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "qo1.json").write_text(json.dumps(res, default=str, indent=1), encoding="utf-8")
    metrics = {k: res[k] for k in ("gate", "primary", "ibkr_like", "gross", "S_UNK", "market_adjusted", "book",
                                   "book_ibkr_like", "status_counts_price")}
    registry.append_trial(STUDY_RESULT, label="exploratory", metrics=metrics,
                          config={"prereg_entry_hash": pre[-1]["entry_hash"], "code_sha256": now},
                          dataset_window={"discovery_initial_filing": [str(a), str(b)],
                                          "price_last_day": str(last)},
                          note="QO1 one-shot evaluation on the discovery window", path=REGISTRY)
    print(json.dumps(metrics, indent=1, default=str))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="research.oddlot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prereg")
    e = sub.add_parser("events")
    e.add_argument("--window", choices=["dev", "discovery"], required=True)
    e.add_argument("--offline", action="store_true")
    q = sub.add_parser("qo1")
    q.add_argument("--offline", action="store_true")
    args = ap.parse_args(argv)
    return {"prereg": cmd_prereg, "events": cmd_events, "qo1": cmd_qo1}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
