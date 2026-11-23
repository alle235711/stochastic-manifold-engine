"""
research/fda_calendar/parse.py — pure parsers of the EDGAR responses. The cut-off is applied INSIDE each loop.

* `parse_efts(raw, counter)`        -> (rows, total): one row per full-text-search hit (a document of a filing)
* `parse_submissions(raw, counter)` -> (meta, filings, extra_files): registrant metadata and its filings
* `parse_header_acceptance(raw)`    -> the SGML <ACCEPTANCE-DATETIME> (ET, naive) of a filing
* `parse_frame(raw, counter)`       -> rows {cik, name, end, val} of an XBRL frame (dei:EntityPublicFloat)
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from . import cutoff

_TICKER_IN_NAME = re.compile(r"\(([A-Z0-9.\-, ]{1,40})\)\s+\(CIK\s+(\d{10})\)")


def parse_efts(raw: bytes, counter: Optional[Counter] = None) -> Tuple[List[Dict[str, Any]], int]:
    d = json.loads(raw)
    hits = d.get("hits", {})
    total = int((hits.get("total") or {}).get("value") or 0)
    out: List[Dict[str, Any]] = []
    for h in hits.get("hits", []):
        s = h.get("_source", {})
        if not cutoff.keep(s.get("file_date"), counter, "efts_hit"):
            continue
        _id = h.get("_id", "")
        adsh, _, filename = _id.partition(":")
        names = s.get("display_names") or []
        tick = None
        if names:
            m = _TICKER_IN_NAME.search(names[0])
            if m:
                tick = m.group(1).split(",")[0].strip()
        out.append(
            {
                "adsh": adsh or s.get("adsh"),
                "filename": filename,
                "cik": (s.get("ciks") or [None])[0],
                "ciks": s.get("ciks") or [],
                "display_name": names[0] if names else None,
                "efts_ticker": tick,
                "form": s.get("form"),
                "root_form": (s.get("root_forms") or [None])[0],
                "file_type": s.get("file_type"),
                "file_date": s.get("file_date"),
                "sics": s.get("sics") or [],
                "items": s.get("items") or [],
            }
        )
    return out, total


def _utc(s: str) -> Optional[datetime]:
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _filings_block(block: Dict[str, Any], counter: Optional[Counter]) -> List[Dict[str, Any]]:
    keys = list(block.keys())
    n = len(block.get("accessionNumber", []))
    out = []
    for i in range(n):
        row = {k: block[k][i] for k in keys}
        if not cutoff.keep(row.get("filingDate"), counter, "filing"):
            continue
        acc = _utc(row.get("acceptanceDateTime") or "")
        if acc is not None and acc.date() >= cutoff.cutoff_date():
            counter is not None and counter.update(["filing:accepted_after_cutoff"])
            continue
        out.append(
            {
                "adsh": row.get("accessionNumber"),
                "form": row.get("form"),
                "filing_date": row.get("filingDate"),
                "acceptance_utc": acc.isoformat() if acc else None,
                "primary_document": row.get("primaryDocument"),
                "items": row.get("items"),
            }
        )
    return out


def parse_submissions(raw: bytes, counter: Optional[Counter] = None):
    """Main submissions JSON -> (meta, filings, names of the older-filings pages)."""
    d = json.loads(raw)
    meta = {
        "cik": f"{int(d.get('cik')):010d}" if d.get("cik") else None,
        "name": d.get("name"),
        "sic": d.get("sic"),
        "sic_description": d.get("sicDescription"),
        "category": d.get("category"),
        "tickers_current": d.get("tickers") or [],
        "exchanges_current": d.get("exchanges") or [],
        "former_names": d.get("formerNames") or [],
        "state_of_incorporation": d.get("stateOfIncorporation"),
    }
    filings = _filings_block(d.get("filings", {}).get("recent", {}), counter)
    files = [f.get("name") for f in d.get("filings", {}).get("files", []) if f.get("name")]
    return meta, filings, files


def parse_submissions_page(raw: bytes, counter: Optional[Counter] = None) -> List[Dict[str, Any]]:
    return _filings_block(json.loads(raw), counter)


_ACC = re.compile(rb"<ACCEPTANCE-DATETIME>\s*(\d{14})")


def parse_header_acceptance(raw: bytes) -> Optional[datetime]:
    """ET wall-clock acceptance (naive datetime) from the filing's SGML header."""
    m = _ACC.search(raw)
    return datetime.strptime(m.group(1).decode(), "%Y%m%d%H%M%S") if m else None


def parse_frame(raw: bytes, counter: Optional[Counter] = None) -> List[Dict[str, Any]]:
    d = json.loads(raw)
    out = []
    for r in d.get("data", []):
        if not cutoff.keep(r.get("end"), counter, "frame"):
            continue
        out.append({"cik": f"{int(r['cik']):010d}", "name": r.get("entityName"), "end": r.get("end"),
                    "val": r.get("val"), "accn": r.get("accn")})
    return out
