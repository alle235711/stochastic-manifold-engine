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

    from . import fda, harvest, parse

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
            except Exception as exc:  # noqa: BLE001 - a missing frame is recorded, not fatal
                counter[f"frame_error:{per}"] += 1
                frames[per] = []
    (paths.data_root() / "frames.json").write_text(json.dumps(frames))
    res = {"approvals": len(d["approvals"]), "dropped": dict(counter), "frames": {k: len(v) for k, v in frames.items()}}
    print(json.dumps(res, indent=1, sort_keys=True))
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
    args = ap.parse_args(argv)
    return {"prereg": cmd_prereg, "hits": cmd_hits, "docs": cmd_docs, "filings": cmd_filings, "build": cmd_build,
            "fda": cmd_fda}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
