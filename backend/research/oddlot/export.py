"""
python -m research.oddlot.export --out DIR   (from backend/)

Copies the QO1 inputs into a NEW folder of quantdesk-data: the discovery event table (EDGAR text-derived fields only)
and the raw cached Yahoo responses actually used, with a MANIFEST.json (sha256, bytes). Refuses an existing folder.
Not part of the pre-registered modules (it does not touch any number).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

from . import edgar_events


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    if out.exists():
        print(f"{out} exists; a new version is a new folder", file=sys.stderr)
        return 2
    root = edgar_events.data_root()
    ev = json.loads((root / "events_discovery.json").read_text(encoding="utf-8"))
    (out / "yahoo").mkdir(parents=True)
    slim = []
    for e in ev["events"]:
        e = {k: v for k, v in e.items() if k != "hit_docs"}
        slim.append(e)
    (out / "events_discovery.json").write_text(json.dumps({**{k: v for k, v in ev.items() if k != "events"},
                                                           "events": slim}, indent=1, default=str), encoding="utf-8")
    # copy every cached Yahoo response (all requested before the cut-off; bars >= cut-off never existed in them
    # because every request ended on or before 2023-12-29, except the split-only requests ending 2026-07-30)
    ysrc = root / "yahoo"
    for p in sorted(ysrc.rglob("*.gz")):
        shutil.copy2(p, out / "yahoo" / p.name)
    manifest = {"description": "QO1 odd-lot tender offers, discovery window 2016-2022: EDGAR-derived event table and "
                "raw Yahoo chart responses (gzip, keyed by sha256 of the request URL). No row dated on/after "
                "2026-08-01.", "files": {}}
    for p in sorted(out.rglob("*")):
        if p.is_file():
            b = p.read_bytes()
            manifest["files"][str(p.relative_to(out))] = {"sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b)}
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(len(manifest["files"]), "files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
