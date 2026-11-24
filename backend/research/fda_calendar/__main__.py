"""CLI: python -m research.fda_calendar <command>  (from backend/)."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from research import registry

from . import paths, rules


def cmd_prereg(args: argparse.Namespace) -> int:
    existing = registry.read_trials(paths.REGISTRY)
    if any(e.get("study") == "fda_calendar.D0.prereg" for e in existing):
        print("D0 pre-registration already in the registry; nothing written", file=sys.stderr)
        return 1
    cfg = rules.prereg_d0()
    e = registry.append_trial(
        "fda_calendar.D0.prereg",
        label="confirmatory",
        config=cfg,
        dataset_window={"from": rules.WINDOW_START.isoformat(), "to_exclusive": rules.CUTOFF.isoformat()},
        metrics={"written_before": "any validation statistic; extraction code not yet frozen"},
        note="Line 1: D0 pre-registration (procedure and thresholds of the calendar validation).",
        path=paths.REGISTRY,
    )
    print(json.dumps({"entry_hash": e["entry_hash"], "config_hash": e["config_hash"]}))
    return 0


def _client(args):
    from . import edgar

    return edgar.Client(offline=getattr(args, "offline", False))


def cmd_hits(args: argparse.Namespace) -> int:
    from . import harvest

    out = paths.data_root() / "hits.jsonl"
    res = harvest.stage_hits(_client(args), out)
    (paths.data_root() / "hits.summary.json").write_text(json.dumps(res, indent=1, sort_keys=True))
    print(json.dumps(res, indent=1, sort_keys=True))
    return 0


def cmd_docs(args: argparse.Namespace) -> int:
    from . import harvest

    res = harvest.stage_docs(_client(args), paths.data_root() / "hits.jsonl", paths.data_root() / "sentences.jsonl",
                             workers=args.workers)
    print(json.dumps(res, indent=1, sort_keys=True))
    return 0


def cmd_filings(args: argparse.Namespace) -> int:
    from . import harvest

    hits = harvest.read_jsonl(paths.data_root() / "hits.jsonl")
    ciks = sorted({h["cik"] for h in hits if h.get("cik")})
    res = harvest.stage_filings(_client(args), ciks, paths.data_root() / "filings.jsonl",
                                paths.data_root() / "registrants.json")
    print(json.dumps(res, indent=1, sort_keys=True))
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    from . import build, harvest

    root = paths.data_root()
    hits = harvest.read_jsonl(root / "hits.jsonl")
    docs = harvest.read_jsonl(root / "sentences.jsonl")
    filings = harvest.read_jsonl(root / "filings.jsonl")
    mentions, counts = build.mentions_from(hits, docs, filings)
    events = build.events_from(mentions)
    harvest._write_jsonl(root / "mentions.jsonl", mentions)
    harvest._write_jsonl(root / "events.jsonl", events)
    from collections import Counter

    prec = Counter(m["precision"] for m in mentions)
    res = {"mentions": len(mentions), "by_precision": dict(prec), "events": len(events), "counts": counts,
           "events_by_confidence": dict(Counter(e["confidence"] for e in events)),
           "events_known_before_T": sum(e["known_before_T"] for e in events)}
    print(json.dumps(res, indent=1, sort_keys=True))
    return 0


def cmd_fda(args: argparse.Namespace) -> int:
    """Download (cache) Drugs@FDA and the XBRL public-float frames; parse with the cut-off."""
    from collections import Counter

    from . import edgar, fda, harvest, parse

    c = _client(args)
    counter: Counter = Counter()
    raw = c.get("https://www.fda.gov/media/89850/download")
    d = fda.parse_drugsfda(raw, counter)
    harvest._write_jsonl(paths.data_root() / "drugsfda_approvals.jsonl", d["approvals"])
    frames = {}
    for y in range(rules.RECALL_FROM.year - 2, rules.CUTOFF.year):
        for q in (1, 2, 3, 4):
            per = f"CY{y}Q{q}I"
            try:
                frames[per] = parse.parse_frame(c.frame(per), counter)
            except edgar.EdgarError:  # a missing frame is recorded, not fatal; HoldoutViolation is never caught
                counter[f"frame_error:{per}"] += 1
                frames[per] = []
    (paths.data_root() / "frames.json").write_text(json.dumps(frames))
    res = {"approvals": len(d["approvals"]), "dropped": dict(counter), "frames": {k: len(v) for k, v in frames.items()}}
    print(json.dumps(res, indent=1, sort_keys=True))
    return 0


def cmd_outcome(args: argparse.Namespace) -> int:
    from collections import Counter

    from . import build, harvest, outcome

    root = paths.data_root()
    events = harvest.read_jsonl(root / "events.jsonl")
    if not args.skip_fetch:
        res = harvest.stage_outcome(_client(args), events, root / "outcome_sentences.jsonl", workers=args.workers)
        print(json.dumps(res, indent=1, sort_keys=True))
    docs = harvest.read_jsonl(root / "outcome_sentences.jsonl")
    inst = build.instants(harvest.read_jsonl(root / "filings.jsonl"))
    by_cik = {}
    for d in docs:
        f = inst.get(d["adsh"])
        if f is None or not f.get("acceptance_utc") or d.get("error"):
            continue
        by_cik.setdefault(d["cik"], []).append(
            {"instant_utc": f["acceptance_utc"], "adsh": d["adsh"], "sentences": [s["text"] for s in d["sentences"]]})
    for e in events:
        e.update(outcome.pick_outcome(e, by_cik.get(e["cik"], [])))
    # the frozen events.jsonl is never rewritten: the outcome lives in its own file
    harvest._write_jsonl(root / "events_outcome.jsonl", events)
    print(json.dumps(dict(Counter(e["outcome"] for e in events)), sort_keys=True))
    return 0


def _sha_file(p) -> str:
    import hashlib

    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def code_hashes() -> dict:
    pkg = paths.BACKEND / "research" / "fda_calendar"
    return {p.name: _sha_file(p) for p in sorted(pkg.glob("*.py"))}


def cmd_freeze(args: argparse.Namespace) -> int:
    """Registry line: the extractor/calendar code and the calendar file are frozen before any validation statistic."""
    root = paths.data_root()
    ev = root / "events.jsonl"
    from . import harvest

    events = harvest.read_jsonl(ev)
    e = registry.append_trial(
        "fda_calendar.D0.freeze",
        label="confirmatory",
        config={"frozen": True, "code_sha256": code_hashes(), "events_sha256": _sha_file(ev),
                "mentions_sha256": _sha_file(root / "mentions.jsonl"),
                "prompt_v1_sha256": _sha_file(paths.DOCS / "v1_second_reader_prompt.md"),
                "amendments": args.amend or []},
        dataset_window={"from": rules.WINDOW_START.isoformat(), "to_exclusive": rules.CUTOFF.isoformat()},
        metrics={"events": len(events), "written_before": "V0-V4 statistics"},
        note=args.note,
        path=paths.REGISTRY,
    )
    print(json.dumps({"entry_hash": e["entry_hash"]}))
    return 0


def cmd_v0(args: argparse.Namespace) -> int:
    """V0: acceptance instants of 30 random source filings, submissions JSON (UTC) vs SGML header (ET)."""
    import random

    from . import build, harvest, parse, validate

    root = paths.data_root()
    events = harvest.read_jsonl(root / "events.jsonl")
    inst = build.instants(harvest.read_jsonl(root / "filings.jsonl"))
    adshs = sorted({h["adsh"] for e in events for h in e["history"]})
    pick = random.Random(rules.SEED).sample(adshs, rules.V0_N_FILINGS)
    c = _client(args)
    pairs, detail = [], []
    for a in pick:
        f = inst[a]
        hdr = parse.parse_header_acceptance(c.header(f["cik"], a))
        pairs.append((f["acceptance_utc"], hdr))
        detail.append({"adsh": a, "json_utc": f["acceptance_utc"], "header_et": hdr.isoformat() if hdr else None})
    res = validate.v0_compare(pairs)
    res["filings"] = detail
    paths.RESULTS.mkdir(parents=True, exist_ok=True)
    (paths.RESULTS / "v0_acceptance.json").write_text(json.dumps(res, indent=1, sort_keys=True))
    print(json.dumps({k: v for k, v in res.items() if k != "filings"}, indent=1))
    return 0


def cmd_v1prep(args: argparse.Namespace) -> int:
    from . import harvest, validate

    root = paths.data_root()
    events = harvest.read_jsonl(root / "events.jsonl")
    mentions = harvest.read_jsonl(root / "mentions.jsonl")
    sents = {}
    for d in harvest.read_jsonl(root / "sentences.jsonl"):
        for s_ in d["sentences"]:
            sents[(d["adsh"], d["filename"], s_["offset"])] = s_
    by = {}
    for m in mentions:
        by.setdefault((m["cik"], m["goal_date"], m["adsh"]), m)
    sample = validate.v1_sample(events)
    items, key = [], []
    for i, e in enumerate(sample):
        refs = [("first", e["history"][0])] + ([("final", e["history"][-1])] if len(e["history"]) > 1 else [])
        for tag, h in refs:
            m = by.get((e["cik"], h["goal_date"], h["adsh"]))
            s_ = sents.get((m["adsh"], m["filename"], m["offset"]), {}) if m else {}
            excerpt = " ".join(x for x in (s_.get("prev", ""), s_.get("text", m["sentence"] if m else ""),
                                           s_.get("next", "")) if x)
            iid = f"v1-{i:03d}-{tag}"
            items.append({"item_id": iid, "company": e.get("company"), "document_date": h["known_from_utc"][:10],
                          "form": h.get("form"), "excerpt": excerpt[:2500]})
            key.append({"item_id": iid, "event_id": e["event_id"], "expected": h["goal_date"], "tag": tag,
                        "adsh": h["adsh"], "filename": m["filename"] if m else None})
    outd = paths.DOCS / "v1"
    outd.mkdir(parents=True, exist_ok=True)
    harvest._write_jsonl(outd / "items.jsonl", items)
    harvest._write_jsonl(root / "v1_key.jsonl", key)  # kept out of the reader's folder until the answers exist
    print(json.dumps({"events": len(sample), "items": len(items), "items_sha256": _sha_file(outd / "items.jsonl")}))
    return 0


def cmd_v1score(args: argparse.Namespace) -> int:
    """Compare the second reader's answers with the extraction (key); list disagreements for adjudication."""
    from . import harvest

    root = paths.data_root()
    key = {k["item_id"]: k for k in harvest.read_jsonl(root / "v1_key.jsonl")}
    ans = {}
    for f in sorted((paths.DOCS / "v1").glob("answers_*.jsonl")):
        for a in harvest.read_jsonl(f):
            ans[a["item_id"]] = a
    per_event = {}
    dis = []
    for iid, k in key.items():
        a = ans.get(iid)
        ok = bool(a and a.get("answer") == k["expected"])
        per_event.setdefault(k["event_id"], []).append(ok)
        if not ok:
            dis.append({"item_id": iid, "event_id": k["event_id"], "expected": k["expected"],
                        "reader": a.get("answer") if a else None, "reader_note": a.get("note") if a else None,
                        "adsh": k["adsh"], "filename": k["filename"]})
    n = len(per_event)
    agree = sum(all(v) for v in per_event.values())
    out = {"events": n, "items": len(key), "answered": sum(1 for i in key if i in ans), "raw_agree_events": agree,
           "raw_precision": agree / n if n else None, "disagreements": dis}
    paths.RESULTS.mkdir(parents=True, exist_ok=True)
    (paths.RESULTS / "v1_raw.json").write_text(json.dumps(out, indent=1, sort_keys=True))
    print(json.dumps({k: v for k, v in out.items() if k != "disagreements"}, indent=1))
    print(f"disagreements: {len(dis)}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    """V2, V3, V4 and coverage on the frozen calendar; writes results/ and appends one registry line."""
    from . import harvest, validate

    root = paths.data_root()
    events = harvest.read_jsonl(root / "events.jsonl")
    approvals = harvest.read_jsonl(root / "drugsfda_approvals.jsonl")
    frames = json.loads((root / "frames.json").read_text())
    r = validate.v2_v3(approvals, frames, events)
    v4 = validate.v4_count(events)
    cov = validate.coverage(events)
    paths.RESULTS.mkdir(parents=True, exist_ok=True)
    (paths.RESULTS / "v2_rows.json").write_text(json.dumps(r["rows"], indent=1, sort_keys=True))
    out = {"V2": r["V2"], "V3": r["V3"], "V4": v4, "coverage": cov, "events": len(events),
           "events_sha256": _sha_file(root / "events.jsonl")}
    (paths.RESULTS / "d0_validation.json").write_text(json.dumps(out, indent=1, sort_keys=True))
    if args.register:
        registry.append_trial(
            "fda_calendar.D0.validation",
            label="confirmatory",
            config={"frozen": True, "events_sha256": out["events_sha256"], "stats": ["V2", "V3", "V4"]},
            dataset_window={"from": rules.WINDOW_START.isoformat(), "to_exclusive": rules.CUTOFF.isoformat()},
            metrics={k: (v if k != "V2" else {kk: vv for kk, vv in v.items() if kk != "counts"})
                     for k, v in out.items() if k in ("V2", "V3", "V4")},
            note="V2 recall, V3 date accuracy, V4 count; V0 and V1 in their own lines",
            path=paths.REGISTRY,
        )
    print(json.dumps({k: out[k] for k in ("V2", "V3", "V4")}, indent=1, sort_keys=True))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.fda_calendar")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prereg")
    for name in ("hits", "filings", "build", "fda"):
        p = sub.add_parser(name)
        p.add_argument("--offline", action="store_true")
    p = sub.add_parser("docs")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--workers", type=int, default=4)
    p = sub.add_parser("freeze")
    p.add_argument("--note", default=None)
    p.add_argument("--amend", action="append")
    sub.add_parser("v1prep")
    sub.add_parser("v1score")
    p = sub.add_parser("validate")
    p.add_argument("--register", action="store_true")
    p = sub.add_parser("v0")
    p.add_argument("--offline", action="store_true")
    p = sub.add_parser("outcome")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--skip-fetch", action="store_true")
    p.add_argument("--workers", type=int, default=4)
    args = ap.parse_args(argv)
    commands = {
        "prereg": cmd_prereg, "hits": cmd_hits, "docs": cmd_docs, "filings": cmd_filings, "build": cmd_build,
        "fda": cmd_fda, "freeze": cmd_freeze, "v0": cmd_v0, "v1prep": cmd_v1prep, "v1score": cmd_v1score,
        "validate": cmd_validate, "outcome": cmd_outcome,
    }
    return commands[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
