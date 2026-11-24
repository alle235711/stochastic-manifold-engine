"""
python -m research.direction_next prereg | fetch-hl --out DIR | q1 --root EXPLORE_V1 | q2 --root HL_DIR | verdict

Run from backend/. Every command appends one line to docs/research/direction_next/registry.jsonl; `prereg` must be
committed and pushed before `fetch-hl`, `q1` or `q2` read a price. `q1` and `q2` refuse to run twice.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from research import registry

from . import exfunding, hl_data, rules

REPO = Path(__file__).resolve().parents[3]
DOCS = REPO / "docs" / "research" / "direction_next"
REGISTRY = DOCS / "registry.jsonl"
RESULTS = DOCS / "results"
CODE_FILES = ("rules.py", "exfunding.py", "hl_data.py", "__main__.py")


def code_hashes() -> Dict[str, str]:
    here = Path(__file__).resolve().parent
    return {f: hashlib.sha256((here / f).read_bytes()).hexdigest() for f in CODE_FILES}


def _lines() -> List[Dict[str, Any]]:
    return registry.read_trials(REGISTRY) if REGISTRY.exists() else []


def _already(step: str) -> bool:
    return any((e.get("config") or {}).get("step") == step for e in _lines())


def _require_prereg() -> Dict[str, Any]:
    lines = _lines()
    if not lines or (lines[0].get("config") or {}).get("step") != "prereg":
        raise SystemExit("no pre-registration line: run `prereg`, commit and push it first")
    registry.verify(REGISTRY)
    pre = lines[0]
    if pre["config"]["code_sha256"]["rules.py"] != code_hashes()["rules.py"]:
        raise SystemExit("rules.py differs from the pre-registered one: refused")
    return pre


def _write(name: str, obj: Any) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    p = RESULTS / name
    p.write_text(json.dumps(registry._clean(obj), indent=1, sort_keys=True), encoding="utf-8")
    return p


def cmd_prereg(_: argparse.Namespace) -> int:
    if _lines():
        raise SystemExit("the registry already has lines: the pre-registration is line 1 and is written once")
    git = registry.git_state(REPO)
    if git.get("git_dirty"):
        raise SystemExit("commit the code first (git status is dirty): line 1 must point at a clean commit")
    cfg = {"step": "prereg", "frozen": True, "prereg": rules.PREREG, "code_sha256": code_hashes()}
    e = registry.append_trial(rules.STUDY, label="exploratory", metrics={}, config=cfg,
                              dataset_window={"cutoff": rules.CUTOFF_ISO, "Q1": rules.Q1["window"],
                                              "Q2": rules.PART_A, "reserved": rules.PART_B},
                              note="pre-registration of QN1-QN3; written before any price or funding of the event "
                                   "sets is read", path=REGISTRY, git=git)
    print("line 1:", e["entry_hash"])
    return 0


def cmd_fetch_hl(a: argparse.Namespace) -> int:
    pre = _require_prereg()
    if _already("fetch_hl"):
        raise SystemExit("already fetched (registry)")
    man = hl_data.fetch_all(Path(a.out), min_interval=a.min_interval, log=lambda s: print(s, flush=True))
    registry.append_trial(rules.STUDY, label="exploratory",
                          metrics={"files": {k: {"rows": v["rows"], "sha256": v["sha256"]} for k, v in man["files"].items()},
                                   "rows_cut_at_parse": man["rows_cut_at_parse"], "coin_errors": len(man["coin_errors"]),
                                   "coins": man["coins"]},
                          config={"step": "fetch_hl", "prereg_entry": pre["entry_hash"], "dataset": man["dataset"]},
                          dataset_window={"from": man["fetch_from"], "split": man["part_split"], "cutoff": man["cutoff"]},
                          note="Hyperliquid data fetched; part B written sealed (no statistic computed)", path=REGISTRY)
    print(json.dumps({k: man[k] for k in ("coins", "rows_cut_at_parse")}, indent=1), len(man["coin_errors"]), "errors")
    return 0


def _primary(res: Dict[str, Any], spec: Dict[str, Any]) -> Dict[str, Any]:
    p = spec["primary"]
    cell = res["cells"][f"{p['threshold']:.5f}|{p['side']}"]
    net = cell.get("net", {}).get(f"{p['cost']:.4f}", {})
    return {"threshold": p["threshold"], "side": p["side"], "cost": p["cost"], "n": cell.get("n", 0),
            "n_days": cell.get("n_days", 0), "G": cell.get("G"), "net": net,
            "verdict": net.get("verdict", "NO_EVENTS"), "lambda": cell.get("lambda")}


def cmd_q1(a: argparse.Namespace) -> int:
    from research.datakit.loader import load

    pre = _require_prereg()
    if _already("q1"):
        raise SystemExit("QN1 already run (registry): one shot")
    root = Path(a.root)
    uni = load("universe", root=root)
    t_from = rules._ms(rules.Q1["window"]["T_from"])
    t_to = rules._ms(rules.Q1["window"]["T_to_inclusive"])
    evs, counts = [], {}
    for i, sym in enumerate(uni["symbol"].tolist(), 1):
        kl = load("klines_perp", [sym], period="discovery", root=root)
        fu = load("funding", [sym], period="discovery", root=root)
        if len(kl) == 0 or len(fu) == 0:
            counts[sym] = {"no_data": True}
            continue
        bars = pd.DataFrame({"open_time": kl["open_time"].astype("int64"), "open": kl["open"], "close": kl["close"],
                             "n": kl["count"], "notional": kl["quote_volume"]})
        st = pd.DataFrame({"time": fu["calc_time"].astype("int64"), "f": fu["last_funding_rate"]})
        r = exfunding.build_events(sym, bars, st, t_from_ms=t_from, t_to_ms=t_to)
        counts[sym] = r["counts"]
        if len(r["events"]):
            evs.append(r["events"])
        if i % 100 == 0:
            print(f"{i}/{len(uni)} symbols", flush=True)
    ev = pd.concat(evs, ignore_index=True)
    res = exfunding.run_grid(ev, rules.Q1, B=rules.BOOTSTRAP["B"], seed=rules.BOOTSTRAP["seed"])
    tot = pd.DataFrame([c for c in counts.values() if "kept" in c]).sum().to_dict()
    res["counts"] = {"symbols": len(uni), "symbols_without_data": sum(1 for c in counts.values() if "no_data" in c),
                     **{k: int(v) for k, v in tot.items()}}
    res["n_days_window"] = (t_to + rules.HOUR_MS - t_from) / exfunding.DAY_MS
    res["primary"] = _primary(res, rules.Q1)
    p = _write("q1.json", res)
    registry.append_trial(rules.STUDY, label="exploratory", metrics={"primary": res["primary"], "counts": res["counts"]},
                          config={"step": "q1", "prereg_entry": pre["entry_hash"], "spec": rules.Q1["name"]},
                          dataset_window=rules.Q1["window"], note=f"QN1 results in {p.relative_to(REPO)}", path=REGISTRY)
    print(json.dumps(res["primary"], indent=1))
    return 0


def cmd_q2(a: argparse.Namespace) -> int:
    pre = _require_prereg()
    if _already("q2"):
        raise SystemExit("QN2 already run (registry): one shot")
    cand, fund = hl_data.load_part(Path(a.root), "A")
    t_from = rules._ms(rules.PART_A["T_from"])
    t_to = rules._ms(rules.PART_A["T_to_inclusive"])
    evs, counts = [], {}
    fund_by = dict(tuple(fund.groupby("coin")))
    for coin, bars in cand.groupby("coin"):
        if coin not in fund_by:
            counts[coin] = {"no_funding": True}
            continue
        st = fund_by[coin][["time", "f"]]
        r = exfunding.build_events(coin, bars[["open_time", "open", "close", "n", "notional"]], st,
                                   t_from_ms=t_from, t_to_ms=t_to)
        counts[coin] = r["counts"]
        if len(r["events"]):
            evs.append(r["events"])
    ev = pd.concat(evs, ignore_index=True)
    res = exfunding.run_grid(ev, rules.Q2, B=rules.BOOTSTRAP["B"], seed=rules.BOOTSTRAP["seed"])
    tot = pd.DataFrame([c for c in counts.values() if "kept" in c]).sum().to_dict()
    res["counts"] = {"coins_with_bars": int(cand["coin"].nunique()),
                     "coins_without_funding": sum(1 for c in counts.values() if "no_funding" in c),
                     **{k: int(v) for k, v in tot.items()}}
    n_days = (t_to + rules.HOUR_MS - t_from) / exfunding.DAY_MS
    res["n_days_window"] = n_days
    res["primary"] = _primary(res, rules.Q2)
    p2 = rules.Q2["primary"]
    sel = exfunding.select(ev, p2["threshold"], p2["side"])
    res["Q3"] = exfunding.capacity_bound(sel, cost=p2["cost"], capital=rules.Q3["capital_usd"],
                                         leverage=rules.Q3["leverage"], phi=rules.Q3["participation_cap"],
                                         n_days=n_days)
    res["Q3"]["fixed_cost_per_day"] = 20.0 / 30.4 / 1000.0
    p = _write("q2.json", res)
    registry.append_trial(rules.STUDY, label="exploratory",
                          metrics={"primary": res["primary"], "Q3": res["Q3"], "counts": res["counts"]},
                          config={"step": "q2", "prereg_entry": pre["entry_hash"], "spec": rules.Q2["name"]},
                          dataset_window=rules.PART_A, note=f"QN2/QN3 results in {p.relative_to(REPO)}", path=REGISTRY)
    print(json.dumps({"primary": res["primary"], "Q3": res["Q3"]}, indent=1))
    return 0


def cmd_verdict(_: argparse.Namespace) -> int:
    pre = _require_prereg()
    if _already("verdict"):
        raise SystemExit("verdict already written")
    q1 = json.loads((RESULTS / "q1.json").read_text())["primary"]
    q2 = json.loads((RESULTS / "q2.json").read_text())["primary"]
    go = q1["verdict"] == "PASS" and (q2.get("net", {}).get("mean", float("-inf")) or float("-inf")) > 0
    out = {"Q1": q1["verdict"], "Q2_point_net": q2.get("net", {}).get("mean"), "Q2": q2["verdict"],
           "direction": "to confirmation" if go else "closed at the quick check"}
    registry.append_trial(rules.STUDY, label="exploratory", metrics=out,
                          config={"step": "verdict", "prereg_entry": pre["entry_hash"], "rule": rules.DIRECTION_GATE},
                          note="gate of the direction (rules.DIRECTION_GATE)", path=REGISTRY)
    print(json.dumps(out, indent=1))
    return 0


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.direction_next")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prereg").set_defaults(fn=cmd_prereg)
    f = sub.add_parser("fetch-hl")
    f.add_argument("--out", required=True)
    f.add_argument("--min-interval", type=float, default=2.0)
    f.set_defaults(fn=cmd_fetch_hl)
    q = sub.add_parser("q1")
    q.add_argument("--root", required=True)
    q.set_defaults(fn=cmd_q1)
    q = sub.add_parser("q2")
    q.add_argument("--root", required=True)
    q.set_defaults(fn=cmd_q2)
    sub.add_parser("verdict").set_defaults(fn=cmd_verdict)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
