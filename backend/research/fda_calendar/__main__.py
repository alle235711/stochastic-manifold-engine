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


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.fda_calendar")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prereg")
    args = ap.parse_args(argv)
    return {"prereg": cmd_prereg}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
