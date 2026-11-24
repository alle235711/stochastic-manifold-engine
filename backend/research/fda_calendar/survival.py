"""
research/fda_calendar/survival.py — how many calendar companies left the exchange before the cut-off (pure).

Metadata only (EDGAR filings already parsed with the cut-off): a CIK is "delisted at d" if it has, before the
cut-off, a Form 25 / 25-NSE (removal from listing) or a Form 15 (15-12B, 15-12G, 15-15D: termination of
registration). This is the D1 step-1 measure of how much a price source WITHOUT delisted companies would lose
(survivorship), computed without reading a single price. Current EDGAR tickers (post cut-off) are never used.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional

from . import calendar as cal
from . import rules

DEREGISTER_FORMS = ("15-12B", "15-12G", "15-15D", "15")  # termination of registration: the stock stops trading
REMOVAL_FORMS = ("25", "25-NSE")  # removal from an exchange: also exchange transfers and non-equity classes
DELIST_FORMS = DEREGISTER_FORMS + REMOVAL_FORMS


def delisting_dates(filings: List[Dict[str, Any]], forms=DEREGISTER_FORMS) -> Dict[str, str]:
    """CIK -> first filing date of one of `forms` (all rows already before the cut-off)."""
    out: Dict[str, str] = {}
    for f in filings:
        if f.get("form") in forms:
            d = f["filing_date"]
            if f["cik"] not in out or d < out[f["cik"]]:
                out[f["cik"]] = d
    return out


def survivorship(events: List[Dict[str, Any]], delist: Dict[str, str], lo: str, hi: str,
                 lead_days: int = rules.COUNT_LEAD_DAYS) -> Dict[str, Any]:
    ev = [e for e in events if lo <= e["T"] < hi and cal.lead_days(e) >= lead_days]
    gone = [e for e in ev if e["cik"] in delist and delist[e["cik"]] > e["first_instant_utc"][:10]]
    gone_before_T = [e for e in gone if delist[e["cik"]] <= e["T"]]
    by_year = Counter(e["T"][:4] for e in ev)
    gone_year = Counter(e["T"][:4] for e in gone)
    return {
        "window": [lo, hi],
        "events": len(ev),
        "events_of_companies_delisted_before_cutoff": len(gone),
        "share": (len(gone) / len(ev)) if ev else None,
        "delisted_before_T": len(gone_before_T),
        "ciks": len({e["cik"] for e in ev}),
        "ciks_delisted": len({e["cik"] for e in gone}),
        "by_T_year": {y: {"events": n, "delisted_later": gone_year.get(y, 0)} for y, n in sorted(by_year.items())},
    }


def first_after(delist: Dict[str, str], cik: str, day: str) -> Optional[str]:
    d = delist.get(cik)
    return d if d and d > day else None
