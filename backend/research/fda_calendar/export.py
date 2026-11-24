"""
research/fda_calendar/export.py — write the frozen calendar `fda_calendar_v1/` for quantdesk-data (I/O).

    fda_calendar_v1/
      MANIFEST.json        sha256 / rows / first-last dates of every file, cut-off, registry entries, code hashes
      README.md            what each file is, how it was built, what is not verified
      events.csv           one row per event (cycle), flattened; history as JSON text
      events.jsonl         the same, nested (the file whose sha256 the registry freezes)
      mentions.jsonl       every extracted (document, goal date) pair, with the sentence
      imprecise.csv        month / quarter / half mentions (never a T)
      registrants.csv      CIK, name, SIC, filer category (EDGAR metadata; current tickers NOT exported)
      validation/          V0..V4 results and the V1 sample, answers and adjudication

Never overwrites an existing folder (a new version is a new folder).
"""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Dict, List

from . import cutoff, paths, rules


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _rows(p: Path) -> int:
    with open(p, "rb") as fh:
        return sum(1 for _ in fh) - (1 if p.suffix == ".csv" else 0)


def export(dest: Path, registry_entries: Dict[str, str], code_hashes: Dict[str, str]) -> Dict[str, Any]:
    dest = Path(dest)
    if dest.exists():
        raise FileExistsError(f"{dest} exists: a new version is a new folder")
    root = paths.data_root()
    events = [json.loads(x) for x in open(root / "events.jsonl", encoding="utf-8")]
    mentions = [json.loads(x) for x in open(root / "mentions.jsonl", encoding="utf-8")]
    cutoff.assert_clean((e["first_instant_utc"] for e in events), "export events")
    cutoff.assert_clean((m["instant_utc"] for m in mentions), "export mentions")
    dest.mkdir(parents=True)
    (dest / "validation").mkdir()
    shutil.copy(root / "events.jsonl", dest / "events.jsonl")
    with open(dest / "mentions.jsonl", "w", encoding="utf-8") as fh:
        for m in mentions:
            fh.write(json.dumps(m, ensure_ascii=False, sort_keys=True) + "\n")
    cols = ["event_id", "cik", "company", "ticker_at_time", "ticker_source", "drug", "application", "T", "T_first",
            "first_instant_utc", "T_instant_utc", "n_extensions", "known_before_T", "outcome", "outcome_instant_utc",
            "confidence", "n_sources", "first_form", "first_adsh", "first_filename", "first_text", "history"]
    with open(dest / "events.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for e in events:
            w.writerow([json.dumps(e.get(c), ensure_ascii=False) if c == "history" else e.get(c) for c in cols])
    imp = [m for m in mentions if m["precision"] != "day"]
    with open(dest / "imprecise.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["cik", "adsh", "form", "instant_utc", "precision", "period_start", "period_end", "drug",
                    "sentence"])
        for m in imp:
            w.writerow([m["cik"], m["adsh"], m["form"], m["instant_utc"], m["precision"], m["goal_date"],
                        m["period_end"], m.get("drug"), m["sentence"][:500]])
    regs = json.loads((root / "registrants.json").read_text())
    with open(dest / "registrants.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["cik", "name", "sic", "sic_description", "category"])
        for cik, r in sorted(regs.items()):
            w.writerow([cik, r.get("name"), r.get("sic"), r.get("sic_description"), r.get("category")])
    for p in sorted(paths.RESULTS.glob("*.json")):
        shutil.copy(p, dest / "validation" / p.name)
    for p in sorted((paths.DOCS / "v1").glob("*.jsonl")):
        shutil.copy(p, dest / "validation" / f"v1_{p.name}")
    files = {}
    for p in sorted(dest.rglob("*")):
        if p.is_file():
            files[str(p.relative_to(dest))] = {"sha256": _sha(p), "bytes": p.stat().st_size, "rows": _rows(p)}
    manifest = {
        "dataset": "fda_calendar_v1",
        "cutoff_exclusive": rules.CUTOFF.isoformat(),
        "window_from": rules.WINDOW_START.isoformat(),
        "events": len(events),
        "mentions": len(mentions),
        "first_instant": min(e["first_instant_utc"] for e in events),
        "last_instant": max(e["first_instant_utc"] for e in events),
        "registry": registry_entries,
        "code_sha256": code_hashes,
        "files": files,
        "built_by": "python -m research.fda_calendar (stochastic-manifold-engine, branch research/fda-calendar)",
    }
    (dest / "MANIFEST.json").write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    return manifest
