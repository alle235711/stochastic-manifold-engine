"""
research/oddlot/terms.py — offer terms and amendment outcomes from EDGAR text (pure, no I/O).

Deterministic regular expressions; every miss is a counted exclusion, never a guess.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Dict, Iterable, List, Optional, Sequence

from . import rules

_MONEY = r"\$\s?(\d{1,4}(?:,\d{3})*(?:\.\d{1,4})?)"
_PS = r"(?:\s*per\s+(?:share|Share))?"
_RANGE_PATTERNS = (
    # "not greater than $X nor less than $Y per share" (and "more"/"lower"/"or"/"and not")
    re.compile(_MONEY.join(["not\\s+(?:greater|more)\\s+than\\s+", _PS + r"\s*,?\s*(?:nor|and\s+not|or|but\s+not)\s+"
                                                                  r"(?:less|lower)\s+than\s+", _PS]), re.I),
    # "not less than $Y and not more than $X"
    re.compile(_MONEY.join(["not\\s+(?:less|lower)\\s+than\\s+", _PS + r"\s*,?\s*(?:nor|and\s+not|and|or|but\s+not)\s+"
                                                                 r"(?:greater|more|higher)\s+than\s+", _PS]), re.I),
    # "at a price (per share) of between $Y and $X"
    re.compile(r"price[s]?(?:\s+per\s+share)?\s+(?:of\s+)?between\s+" + _MONEY + r"\s+and\s+" + _MONEY, re.I),
    # "price range of $Y to $X"
    re.compile(r"price\s+range\s+(?:of\s+)?" + _MONEY + r"\s*(?:to|-)\s*" + _MONEY, re.I),
)
_FIXED_PATTERNS = (
    re.compile(r"(?:at|for)\s+a\s+(?:cash\s+)?(?:purchase\s+)?price\s+of\s+" + _MONEY + r"\s+per\s+(?:share|Share)", re.I),
    re.compile(r"purchase\s+price\s+(?:of|equal\s+to)\s+" + _MONEY + r"\s+per\s+(?:share|Share)", re.I),
    re.compile(_MONEY + r"\s+per\s+(?:share|Share),?\s+net\s+to\s+the\s+seller", re.I),
)
_DUTCH = re.compile(r"dutch\s+auction", re.I)
_MONTHS = ("january february march april may june july august september october november december").split()
_DATE = r"((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}\s*,\s*\d{4})"
_EXPIRE = re.compile(
    r"expire[sd]?\s+at\s+[^;]{0,120}?\b(?:on|of)\s+(?:\w+day\s*,\s*)?" + _DATE, re.I | re.S
)
_EXPIRE2 = re.compile(r"expiration\s+date[^;]{0,80}?\b(?:is|be|of)\s+[^;]{0,80}?" + _DATE, re.I | re.S)
_ODDLOT = re.compile(r"odd[\s-]+lots?", re.I)
_CASH_FOR_SHARES = re.compile(r"(common\s+stock|common\s+shares|ordinary\s+shares|class\s+a\s+common)", re.I)
_OFFER_TO_PURCHASE = re.compile(r"offer\s+to\s+purchase", re.I)
_OFFER_TO_EXCHANGE = re.compile(r"offer\s+to\s+exchange", re.I)
_COMPLETED = tuple(re.compile(p, re.I) for p in rules.COMPLETED_PATTERNS)
_TERMINATED = tuple(re.compile(p, re.I) for p in rules.TERMINATED_PATTERNS)
_EXTENSION = tuple(re.compile(p, re.I) for p in rules.EXTENSION_PATTERNS)
_RESULT = tuple(re.compile(p, re.I) for p in rules.RESULT_PATTERNS)


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def parse_date(s: str) -> Optional[date]:
    s = re.sub(r"\s+", " ", s.replace(" ,", ",")).strip()
    try:
        return datetime.strptime(s, "%B %d, %Y").date()
    except ValueError:
        return None


def offer_prices(text: str) -> Dict[str, List[float]]:
    """All range low ends, range high ends and fixed prices matched in `text` (plausible values only)."""
    lows: List[float] = []
    highs: List[float] = []
    for i, pat in enumerate(_RANGE_PATTERNS):
        for m in pat.finditer(text):
            a, b = _num(m.group(1)), _num(m.group(2))
            lo, hi = min(a, b), max(a, b)
            if 0.01 <= lo <= hi <= 10000 and hi <= 3 * lo:
                lows.append(lo)
                highs.append(hi)
    fixed: List[float] = []
    for pat in _FIXED_PATTERNS:
        for m in pat.finditer(text):
            v = _num(m.group(1))
            if 0.01 <= v <= 10000:
                fixed.append(v)
    return {"low": lows, "high": highs, "fixed": fixed}


def t_pess(price_sets: Iterable[Dict[str, List[float]]]) -> Optional[float]:
    """Minimum of every matched low end and fixed price over all documents read (pessimistic)."""
    vals: List[float] = []
    for ps in price_sets:
        vals.extend(ps.get("low", []))
        vals.extend(ps.get("fixed", []))
    return min(vals) if vals else None


def expiration(text: str, filed: Optional[date] = None, max_days: int = 120) -> Optional[date]:
    """First scheduled expiration date in the text (the cover / summary of the initial filing).

    With `filed`, only dates in [filed, filed + max_days] are accepted (an offer lasts >= 20 business days; dates of
    other instruments - notes, warrants, plans - are skipped)."""
    best = None
    for pat in (_EXPIRE, _EXPIRE2):
        for m in pat.finditer(text):
            d = parse_date(m.group(1))
            if d is None:
                continue
            if filed is not None and not (filed <= d <= filed + timedelta(days=max_days)):
                continue
            if best is None or m.start() < best[0]:
                best = (m.start(), d)
            break
    return best[1] if best else None


def classify_offer(text: str, offer_doc_head: str) -> Dict[str, object]:
    """Cash offer for common shares with an odd-lot clause? (`offer_doc_head`: first 6000 chars of the offer doc)."""
    head = offer_doc_head[:6000]
    return {
        "odd_lot_clause": bool(_ODDLOT.search(text)),
        "offer_to_purchase": bool(_OFFER_TO_PURCHASE.search(text)),
        "common_shares": bool(_CASH_FOR_SHARES.search(text)),
        "exchange_offer": bool(_OFFER_TO_EXCHANGE.search(head)),
        "dutch": bool(_DUTCH.search(text)),
    }


def eligible(c: Dict[str, object]) -> bool:
    return bool(c["odd_lot_clause"] and c["offer_to_purchase"] and c["common_shares"] and not c["exchange_offer"])


def amendment_flags(text: str) -> Dict[str, bool]:
    return {
        "completed": any(p.search(text) for p in _COMPLETED),
        "terminated": any(p.search(text) for p in _TERMINATED),
        "extension": any(p.search(text) for p in _EXTENSION),
        "results": any(p.search(text) for p in _RESULT),
    }


def outcome(amendments: Sequence[Dict[str, object]], e0: Optional[date] = None) -> Dict[str, object]:
    """amendments: [{'filing_date': date, 'completed', 'terminated', 'extension', 'results': bool}].

    COMPLETED needs an amendment filed on/after the scheduled expiration `e0` that matches the completion patterns
    and is not an extension-only amendment; TERMINATED any termination amendment when none is COMPLETED."""
    am = sorted(amendments, key=lambda a: a["filing_date"])

    def _is_completion(a) -> bool:
        if not a["completed"]:
            return False
        if e0 is not None and a["filing_date"] < e0:
            return False
        if a.get("extension") and not a.get("results"):
            return False
        return True

    comp = [a for a in am if _is_completion(a)]
    if comp:
        return {"status": "completed", "date": comp[0]["filing_date"]}
    term = [a for a in am if a["terminated"]]
    if term:
        return {"status": "terminated", "date": term[0]["filing_date"]}
    return {"status": "unknown", "date": None}


_TICK_PAREN = re.compile(r"\(([A-Z0-9.\-]{1,10}(?:,\s*[A-Z0-9.\-]{1,10})*)\)")


def ticker_from_display(name: str) -> Optional[str]:
    """'Xenia Hotels & Resorts, Inc.  (XHR)  (CIK 0001616000)' -> 'XHR'."""
    for m in _TICK_PAREN.finditer(name or ""):
        tok = m.group(1).split(",")[0].strip()
        if tok.startswith("CIK") or tok.isdigit():
            continue
        return tok
    return None
