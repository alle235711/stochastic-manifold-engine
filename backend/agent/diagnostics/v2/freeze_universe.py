"""
agent/diagnostics/v2/freeze_universe.py — Phase 1.2: freeze the v2 universe.

Reads the Phase-0.3 candidates (docs/agent_v2/phase0/universe_candidates.json,
GATE 0: S&P 100 + DEFAULT_BASKET, ADR-09 filters) and writes
backend/agent/universe_v2.csv sorted by ticker, one row per admitted ticker:
ticker, name, sector, source (sp100 | basket | sp100+basket), first_bar and
the filter values at the freeze date. Prints the file's SHA-256 (recorded in
agent_config_v2.json). Offline: it never downloads.

    cd backend && ../venv/bin/python -m agent.diagnostics.v2.freeze_universe
"""

from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

from agent.config import UNIVERSE_V2_PATH, file_sha256

DOCS = Path(__file__).resolve().parents[4] / "docs" / "agent_v2" / "phase0"
FIELDS = ["ticker", "name", "sector", "source", "first_bar", "history",
          "adv21_usd", "last_close"]


def build_rows(doc):
    sp = {r["symbol"]: r for r in doc["sp100"]["constituents"]}
    basket = set(doc["default_basket"])
    rows = []
    for r in sorted(doc["rows"], key=lambda x: x["ticker"]):
        if not r["included"]:
            continue
        t = r["ticker"]
        src = "+".join(x for x, ok in (("sp100", t in sp),
                                        ("basket", t in basket)) if ok)
        info = sp.get(t, {})
        rows.append({"ticker": t, "name": info.get("name", ""),
                     "sector": info.get("sector", ""), "source": src,
                     "first_bar": r["first_bar"], "history": r["history"],
                     "adv21_usd": f"{r['adv21_usd']:.0f}",
                     "last_close": f"{r['last_close']:.4f}"})
    return rows


def main() -> int:
    doc = json.loads((DOCS / "universe_candidates.json").read_text())
    rows = build_rows(doc)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    UNIVERSE_V2_PATH.write_text(buf.getvalue())
    print(f"{len(rows)} tickers -> {UNIVERSE_V2_PATH}")
    print(f"sha256 {file_sha256(UNIVERSE_V2_PATH)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
