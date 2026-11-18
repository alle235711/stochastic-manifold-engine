"""CLI: python -m research.listing_age prereg | e1 | c1 | report   (from backend/)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from research import registry

from . import rules

REPO = Path(__file__).resolve().parents[3]


def registry_path() -> Path:
    return REPO / rules.REGISTRY_REL


def cmd_prereg(_: argparse.Namespace) -> int:
    path = registry_path()
    if path.exists() and registry.read_trials(path):
        print(f"{path} already has lines: the pre-registration is line 1 and is written once", file=sys.stderr)
        return 2
    entry = registry.append_trial(
        f"{rules.STUDY}.prereg",
        label="exploratory",
        config=rules.preregistration_config(),
        dataset_window={"e1": list(rules.WINDOWS.e1), "c1": list(rules.WINDOWS.c1), "tail": list(rules.WINDOWS.tail)},
        metrics={"event": "preregistration", "prices_read": 0, "funding_read": 0},
        note="written and pushed before any price or funding value of explore_v1 was read in this study",
        path=path,
    )
    print(entry["entry_hash"])
    return 0


def cmd_e1(args: argparse.Namespace) -> int:
    from .study import run_e1

    res = run_e1(registry_path(), Path(args.out), root=Path(args.root) if args.root else None)
    print(json.dumps({"E1": res["E1"], "lambda_star": res["lambda_star"]}, default=float))
    return 0


def cmd_c1(args: argparse.Namespace) -> int:
    from .study import run_c1

    res = run_c1(registry_path(), Path(args.out), root=Path(args.root) if args.root else None)
    print(json.dumps({"C1": res["C1"], "T1": res["T1"]}, default=float))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.listing_age")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prereg").set_defaults(fn=cmd_prereg)
    for name, fn in (("e1", cmd_e1), ("c1", cmd_c1)):
        p = sub.add_parser(name)
        p.add_argument("--out", default=str(REPO / "docs/research/explore_x2/results"))
        p.add_argument("--root", default=None, help="explore_v1 folder (default: DATAKIT_ROOT or the loader default)")
        p.set_defaults(fn=fn)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
