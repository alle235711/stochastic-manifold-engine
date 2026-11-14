"""
python -m crypto.forcedflow fetch|events|confirm|transfer|replay|portfolio|all   (from backend/)

  fetch [--universe primary|broad] [--kraken]   Binance archive download (and, with --kraken, Kraken meta + event windows)
  events [--universe primary|broad]             R★ on the Binance windows (no price after T read)
  confirm                                       C1, one shot (confirmatory registry line)
  transfer                                      G1 (Kraken trade candles)
  replay [--sensitivities]                      G2 (Kraken prints)
  portfolio                                     G3 (1000 USDT)
  all                                           events -> confirm -> transfer -> replay -> portfolio, stopping at the first failed gate
"""

from __future__ import annotations

import argparse
import json
import sys


def _short(res: dict) -> str:
    return json.dumps(res.get("decision"), default=str)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m crypto.forcedflow")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--universe", default="primary", choices=["primary", "broad"])
    f.add_argument("--kraken", action="store_true")
    e = sub.add_parser("events")
    e.add_argument("--universe", default="primary", choices=["primary", "broad"])
    sub.add_parser("confirm")
    sub.add_parser("transfer")
    r = sub.add_parser("replay")
    r.add_argument("--sensitivities", action="store_true")
    sub.add_parser("portfolio")
    sub.add_parser("all")
    a = ap.parse_args(argv)

    from . import study
    if a.cmd == "fetch":
        from . import binance
        rc = binance.main(["download", "--universe", a.universe])
        if a.kraken:
            from . import kraken
            rc = rc or kraken.main(["meta"])
            rc = rc or kraken.main(["events", "--events-csv", str(study.WORK / "events_2025.csv")])
        return rc
    if a.cmd == "events":
        ev = study.build_events(a.universe)
        print(len(ev), "events")
        return 0
    if a.cmd == "confirm":
        print(_short(study.confirm()))
        return 0
    if a.cmd == "transfer":
        print(_short(study.transfer()))
        return 0
    if a.cmd == "replay":
        print(_short(study.replay(a.sensitivities)))
        return 0
    if a.cmd == "portfolio":
        print(_short(study.g3()))
        return 0
    if a.cmd == "all":
        study.build_events("primary")
        for step in (study.confirm, study.transfer, study.replay, study.g3):
            res = step()
            print(step.__name__, _short(res))
            if not res["decision"]["passed"]:
                print("gate failed: stop (report and no variant)")
                return 0
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
