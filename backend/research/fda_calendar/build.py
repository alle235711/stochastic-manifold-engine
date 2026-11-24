"""
research/fda_calendar/build.py — hits + sentences + filings -> mentions -> events (pure on in-memory rows).
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any, Dict, List, Tuple

from . import calendar as cal
from . import cutoff, extract


def instants(filings: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """adsh -> filing row (acceptance_utc, form, filing_date). The first CIK listing an accession wins."""
    out: Dict[str, Dict[str, Any]] = {}
    for f in filings:
        out.setdefault(f["adsh"], f)
    return out


def mentions_from(hits: List[Dict[str, Any]], docs: List[Dict[str, Any]], filings: List[Dict[str, Any]]
                  ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    counter: Counter = Counter()
    inst = instants(filings)
    docmap = {f"{d['adsh']}:{d['filename']}": d for d in docs}
    out: List[Dict[str, Any]] = []
    for h in hits:
        d = docmap.get(f"{h['adsh']}:{h['filename']}")
        if d is None or d.get("error"):
            counter["doc:missing_or_error"] += 1
            continue
        f = inst.get(h["adsh"])
        if f is None or not f.get("acceptance_utc"):
            counter["doc:no_acceptance_instant"] += 1
            continue
        if not cutoff.keep(f["acceptance_utc"][:10], counter, "mention_doc"):
            continue
        accepted = date.fromisoformat(h["file_date"])
        ticker = (d.get("tickers_in_text") or [None])[0]
        tsrc = "document_text" if ticker else ("efts_display_name" if h.get("efts_ticker") else None)
        ticker = ticker or h.get("efts_ticker")
        n_doc = 0
        for s in d["sentences"]:
            for m in extract.mentions(s["text"], s.get("prev", ""), accepted):
                row = m.as_dict()
                row.update(
                    {
                        "cik": h["cik"],
                        "adsh": h["adsh"],
                        "filename": h["filename"],
                        "form": h.get("root_form") or h.get("form"),
                        "file_type": h.get("file_type"),
                        "file_date": h["file_date"],
                        "instant_utc": f["acceptance_utc"],
                        "ticker_at_time": ticker,
                        "ticker_source": tsrc,
                        "display_name": h.get("display_name"),
                        "sentence": s["text"],
                        "prev": s.get("prev", "")[-300:],
                        "offset": s.get("offset"),
                        "drug_key": extract.drug_key(m.drug),
                    }
                )
                out.append(row)
                n_doc += 1
        counter["doc:with_mentions" if n_doc else "doc:no_mention"] += 1
    # the same (document, date) can be stated by several sentences: keep the first, count the rest
    seen = set()
    uniq = []
    rank = {"high": 0, "medium": 1, "low": 2}
    out.sort(key=lambda r: ("third_party" in r["notes"], rank[r["confidence"]]))  # stable: document order kept
    for r in out:
        k = (r["adsh"], r["filename"], r["goal_date"], r["precision"])
        if k in seen:
            counter["mention:duplicate_in_document"] += 1
            continue
        seen.add(k)
        uniq.append(r)
    uniq.sort(key=lambda r: (r["instant_utc"], r["adsh"], r["filename"], r["offset"] or 0))
    cutoff.assert_clean((r["instant_utc"][:10] for r in uniq), "mentions")
    return uniq, dict(counter)


def events_from(mentions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Events from the mentions; a mention flagged `third_party` (a competitor's or another sponsor's product)
    never creates or extends an event (it stays in mentions.jsonl)."""
    ev = cal.build_events([m for m in mentions if "third_party" not in (m.get("notes") or [])])
    # registrant name / ticker at the time of the first revealing document
    by_doc = {(m["adsh"], m["goal_date"]): m for m in mentions}
    for e in ev:
        m = by_doc.get((e["first_adsh"], e["T_first"]))
        if m:
            e["company"] = m.get("display_name")
            e["ticker_at_time"] = m.get("ticker_at_time")
            e["ticker_source"] = m.get("ticker_source")
    return ev
