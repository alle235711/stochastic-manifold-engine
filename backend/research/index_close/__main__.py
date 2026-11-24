"""python -m research.index_close prereg|power|design|descriptive|confirm|stop"""
from __future__ import annotations

import argparse
import json
import sys

from research.index_close import study


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.index_close")
    ap.add_argument("cmd", choices=["prereg", "power", "design", "descriptive", "confirm", "stop", "amend"])
    a = ap.parse_args(argv)
    if a.cmd == "prereg":
        e = study.prereg()
        print("line", e["entry_hash"][:16], "rules", e["config"]["rules_sha256"][:16])
    elif a.cmd == "design":
        out = study.design()
        for r in out["variants"]:
            print(r["variant"]["id"], r["trades"], r["evaluated_sessions"], {k: round(v, 3) if isinstance(v, float) else v
                  for k, v in r["net_stress"].items()})
        print(json.dumps(out["G0"], indent=1, default=str))
        print(json.dumps(out["frozen_candidate"], default=str))
    elif a.cmd == "descriptive":
        out = study.descriptive_design()
        print(json.dumps(out["account_selected_variant"], indent=1, default=str))
    elif a.cmd == "confirm":
        study.confirm()
    elif a.cmd == "amend":
        e = study.audit_amendment()
        print("amendment line", e["entry_hash"][:16])
    elif a.cmd == "stop":
        e = study.stop_line()
        print("stop line", e["entry_hash"][:16], json.dumps(e["metrics"], default=str))
    elif a.cmd == "power":
        print(json.dumps(study.apriori_power(), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
