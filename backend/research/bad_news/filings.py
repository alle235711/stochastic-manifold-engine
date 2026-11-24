"""
research/bad_news/filings.py — EDGAR submissions JSON -> filing rows (pure).

Each row: cik, adsh, form, filing_date, accepted_utc (pandas Timestamp, UTC), items (tuple of 'x.yy'), primary_doc.
Rows filed or accepted on/after the cut-off are dropped inside the loop and only counted (`cutoff.keep`); rows outside
[lo, hi) (the exploration request window) are dropped and counted separately.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Dict, Iterable, List, Mapping, Optional, Sequence

import pandas as pd

from . import cutoff, rules

KEEP_FORMS = tuple(rules.FORMS_8K) + tuple(rules.FORMS_PERIODIC)


def _columns(block: Mapping) -> Mapping:
    return block["filings"]["recent"] if "filings" in block else block


def parse_block(raw: bytes | str | Mapping, cik: str, lo: str, hi: str, counter: Optional[Counter] = None) -> List[Dict]:
    counter = counter if counter is not None else Counter()
    data = json.loads(raw) if isinstance(raw, (bytes, str)) else raw
    cols = _columns(data)
    n = len(cols.get("accessionNumber", []))
    out: List[Dict] = []
    for i in range(n):
        form = cols["form"][i]
        fdate = cols["filingDate"][i]
        acc = cols.get("acceptanceDateTime", [None] * n)[i]
        if not cutoff.keep(fdate, counter, "filing"):
            continue
        if acc and not cutoff.keep(acc[:10], counter, "filing_accepted"):
            continue
        if form not in KEEP_FORMS:
            counter["filing:other_form"] += 1
            continue
        if not (lo <= fdate < hi):
            counter["filing:outside_window"] += 1
            continue
        if not acc:
            counter["filing:no_acceptance"] += 1
            continue
        items_raw = (cols.get("items", [""] * n)[i] or "").strip()
        items = tuple(sorted({x.strip() for x in items_raw.split(",") if x.strip()}))
        out.append({
            "cik": str(int(cik)), "adsh": cols["accessionNumber"][i], "form": form, "filing_date": fdate,
            "accepted_utc": pd.Timestamp(acc.replace("Z", "")).tz_localize("UTC") if acc.endswith("Z")
            else pd.Timestamp(acc).tz_convert("UTC"),
            "items": items, "primary_doc": cols.get("primaryDocument", [""] * n)[i],
        })
    return out


def older_files(raw: bytes | str | Mapping) -> List[Dict]:
    data = json.loads(raw) if isinstance(raw, (bytes, str)) else raw
    return list(data.get("filings", {}).get("files", []))


def needed_files(files: Sequence[Mapping], lo: str, hi: str) -> List[str]:
    """Names of the paginated submission files that overlap [lo, hi)."""
    out = []
    for f in files:
        if f.get("filingTo", "9999") >= lo and f.get("filingFrom", "0000") < hi:
            out.append(f["name"])
    return out


def to_frame(rows: Iterable[Dict]) -> pd.DataFrame:
    df = pd.DataFrame(list(rows))
    if df.empty:
        return pd.DataFrame(columns=["cik", "adsh", "form", "filing_date", "accepted_utc", "items", "primary_doc"])
    df = df.drop_duplicates("adsh").sort_values(["cik", "accepted_utc"]).reset_index(drop=True)
    cutoff.assert_clean(df["filing_date"], "filings")
    cutoff.assert_clean(df["accepted_utc"], "filings accepted")
    return df
