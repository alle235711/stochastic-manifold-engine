"""python -m research.index_close prereg|fetch|design|confirm|portfolio|report"""
from __future__ import annotations

import argparse
import json
import sys

from research.index_close import study


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.index_close")
    ap.add_argument("cmd", choices=["prereg", "power"])
    a = ap.parse_args(argv)
    if a.cmd == "prereg":
        e = study.prereg()
        print("line", e["entry_hash"][:16], "rules", e["config"]["rules_sha256"][:16])
    elif a.cmd == "power":
        print(json.dumps(study.apriori_power(), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
