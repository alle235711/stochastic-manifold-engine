"""
research/fda_calendar/fda.py — Drugs@FDA data files and the sponsor -> SEC registrant match (pure on bytes).

The Drugs@FDA zip (fda.gov/media/89850/download) is a current snapshot: every submission row dated on/after the
cut-off is dropped INSIDE the parsing loop (counted, never stored). Applications/Products carry no dates; they are
only joined to the kept submissions. Known limit: sponsor names are those of the snapshot (a transfer after the
cut-off would show the new sponsor).

Sponsor matching: `normalize_name` reduces FDA and EDGAR names to a core (suffixes removed, the FDA abbreviations
PHARMS/LABS/THERAP expanded to a common stem); a sponsor matches a registrant iff the cores are equal and exactly one
registrant has that core.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections import Counter, defaultdict
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from . import cutoff

_SUFFIX = {
    "INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "LIMITED", "LLC", "PLC", "LP", "NV", "SA",
    "AG", "GMBH", "SE", "AB", "AS", "SPA", "BV", "KK", "HOLDINGS", "HOLDING", "GROUP", "THE", "US", "USA", "DE", "MD",
    "NJ", "NY", "CA", "MA", "PA", "OF", "AND", "DIV", "DIVISION", "SUB", "SUBSIDIARY", "NORTH", "AMERICA", "AMERICAS",
    "INTL", "INTERNATIONAL", "GLOBAL", "WORLDWIDE",
}
_STEM = [
    (r"^PHARMACEUTICALS?$|^PHARMS?$|^PHARMA$|^PHARMACEUTICA$", "PHARM"),
    (r"^LABORATORIES$|^LABORATORY$|^LABS?$", "LAB"),
    (r"^THERAPEUTICS?$|^THERAP$|^THERAPEUTIC$|^THERAPIES$", "THERAP"),
    (r"^BIOSCIENCES?$|^BIOSCI$", "BIOSCI"),
    (r"^BIOPHARMACEUTICALS?$|^BIOPHARMA$|^BIOPHARM$|^BIOPHARMS$", "BIOPHARM"),
    (r"^TECHNOLOGIES$|^TECHNOLOGY$|^TECH$|^TECHS$", "TECH"),
    (r"^MEDICAL$|^MED$", "MED"),
    (r"^PRODUCTS?$|^PRODS?$", "PROD"),
    (r"^SCIENCES?$|^SCI$", "SCI"),
    (r"^ONCOLOGY$|^ONCOL$", "ONCOL"),
    (r"^SYSTEMS?$|^SYS$", "SYS"),
]


def normalize_name(name: Optional[str]) -> str:
    if not name:
        return ""
    s = name.upper()
    s = re.sub(r"/[A-Z]{2,3}/?", " ", s)  # EDGAR state tags such as /DE/
    s = s.replace("&", " AND ")
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    out = []
    for t in s.split():
        if t in _SUFFIX:
            continue
        for rx, rep in _STEM:
            if re.match(rx, t):
                t = rep
                break
        out.append(t)
    return " ".join(out)


def _rows(z: zipfile.ZipFile, name: str):
    with z.open(name) as fh:
        txt = io.TextIOWrapper(fh, encoding="latin-1", newline="")
        yield from csv.DictReader(txt, delimiter="\t", quoting=csv.QUOTE_NONE)


def parse_drugsfda(raw_zip: bytes, counter: Optional[Counter] = None) -> Dict[str, Any]:
    """-> {'approvals': [...], 'applications': {...}, 'products': {...}}; submission rows >= cut-off are dropped."""
    counter = counter if counter is not None else Counter()
    z = zipfile.ZipFile(io.BytesIO(raw_zip))
    apps = {r["ApplNo"]: {"appl_type": r["ApplType"], "sponsor": r["SponsorName"]} for r in _rows(z, "Applications.txt")}
    prods: Dict[str, Dict[str, set]] = defaultdict(lambda: {"drug_names": set(), "ingredients": set()})
    for r in _rows(z, "Products.txt"):
        prods[r["ApplNo"]]["drug_names"].add((r.get("DrugName") or "").strip())
        prods[r["ApplNo"]]["ingredients"].add((r.get("ActiveIngredient") or "").strip())
    classes = {r["SubmissionClassCodeID"]: r["SubmissionClassCode"] for r in _rows(z, "SubmissionClass_Lookup.txt")}
    approvals: List[Dict[str, Any]] = []
    for r in _rows(z, "Submissions.txt"):
        day = (r.get("SubmissionStatusDate") or "")[:10]
        if not cutoff.keep(day or None, counter, "fda_submission"):
            continue
        if r.get("SubmissionStatus") != "AP":
            continue
        a = apps.get(r["ApplNo"], {})
        approvals.append(
            {
                "appl_no": r["ApplNo"],
                "appl_type": a.get("appl_type"),
                "sponsor": a.get("sponsor"),
                "submission_type": r.get("SubmissionType"),
                "submission_no": r.get("SubmissionNo"),
                "submission_class": classes.get(r.get("SubmissionClassCodeID") or "", None),
                "action_date": day,
                "review_priority": r.get("ReviewPriority"),
                "drug_names": sorted(prods[r["ApplNo"]]["drug_names"]),
                "ingredients": sorted(prods[r["ApplNo"]]["ingredients"]),
            }
        )
    cutoff.assert_clean((a["action_date"] for a in approvals), "drugsfda approvals")
    return {"approvals": approvals, "n_applications": len(apps), "dropped": dict(counter)}


def accn_year(accn: str) -> Optional[int]:
    m = re.match(r"^\d{10}-(\d{2})-\d{6}$", accn or "")
    return 2000 + int(m.group(1)) if m else None


def frames_for_year(frames: Dict[str, List[Dict[str, Any]]], year: int, counter: Optional[Counter] = None
                    ) -> Dict[str, Dict[str, Any]]:
    """Latest public float per CIK among frames CY<year-2>Q1I..CY<year-1>Q4I whose source filing is from <= 2025."""
    best: Dict[str, Dict[str, Any]] = {}
    for y in (year - 2, year - 1):
        for q in (1, 2, 3, 4):
            for r in frames.get(f"CY{y}Q{q}I", []):
                ay = accn_year(r.get("accn") or "")
                if ay is None or ay >= cutoff.cutoff_date().year:
                    if counter is not None:
                        counter["frame:filing_year_unknown_or_cutoff_year"] += 1
                    continue
                cur = best.get(r["cik"])
                if cur is None or r["end"] > cur["end"]:
                    best[r["cik"]] = r
    return best


def match_sponsor(sponsor: str, registrants: Dict[str, Dict[str, Any]]) -> Tuple[Optional[str], str]:
    """(cik, status) with status in {'unique', 'none', 'ambiguous'}."""
    core = normalize_name(sponsor)
    if not core:
        return None, "none"
    hits = [cik for cik, r in registrants.items() if r.get("_core") == core]
    if len(hits) == 1:
        return hits[0], "unique"
    return (None, "ambiguous") if hits else (None, "none")


def with_cores(registrants: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    for r in registrants.values():
        r["_core"] = normalize_name(r.get("name"))
    return registrants


def days_between(a: str, b: str) -> int:
    return (date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days
