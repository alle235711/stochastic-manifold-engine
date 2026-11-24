"""
research/fda_calendar/outcome.py — outcome announced by the company (pure classification + I/O harvest).

For every event, the 8-K documents of the same CIK accepted in [T-120 d, T+45 d] that EDGAR full-text search finds
for the phrases `rules.OUTCOME_QUERIES` are read; each sentence is classified:

  CRL       "complete response letter" (or "complete response") with FDA context;
  APPROVED  FDA / Food and Drug Administration + approv* in the same sentence, without negation / future tense
            ("seeking", "potential", "if approved", "expects", "anticipate", "would", "may", "could", "upon approval");

and the event takes the earliest classified document whose sentence names the event's drug (drug key), or, when the
event has no drug or the sentence names none, a document accepted in [T-14 d, T+14 d]. Outcome date = the document's
EDGAR acceptance instant (the company's announcement; the FDA action date can be a day earlier). Documents accepted
on/after the cut-off are dropped in the parser (an event whose outcome would come later stays `unknown`).
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from . import extract

_CRL = re.compile(r"complete response", re.I)
_APPROVED = re.compile(r"\b(FDA|Food and Drug Administration)\b[^.]{0,160}?\bapprov(ed|al)\b|\bapprov(ed|al)\b[^.]{0,160}?"
                       r"\b(FDA|Food and Drug Administration)\b", re.I)
_NEG = re.compile(r"\b(seek|seeking|potential(ly)?|if approved|expects?|expected|anticipate[sd]?|would|may|could|"
                  r"upon approval|pending|plans? to|intends?|subject to|in order to|whether|not been approved|"
                  r"no assurance|cannot|hope|submit|submission|accept(ed|ance)? (for|of) (filing|review))\b", re.I)


def classify_sentence(s: str) -> Optional[str]:
    if _CRL.search(s) and re.search(r"\bFDA\b|Food and Drug|complete response letter", s, re.I):
        return "CRL"
    if _APPROVED.search(s) and not _NEG.search(s):
        return "APPROVED"
    return None


def pick_outcome(event: Dict[str, Any], docs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """docs: [{instant_utc, adsh, sentences:[text]}] of the event's CIK. Returns the outcome fields."""
    T = date.fromisoformat(event["T"])
    lo, hi = T - timedelta(days=120), T + timedelta(days=45)
    keys = {extract.drug_key(d) for d in (event.get("drugs_all") or []) if d}
    best: Optional[Tuple[str, str, str, str]] = None
    for d in sorted(docs, key=lambda x: x["instant_utc"]):
        day = date.fromisoformat(d["instant_utc"][:10])
        if not (lo <= day <= hi):
            continue
        if day < date.fromisoformat(event["first_instant_utc"][:10]):
            continue
        for s in d["sentences"]:
            kind = classify_sentence(s)
            if kind is None:
                continue
            low = re.sub(r"[^a-z0-9]", "", s.lower())
            named = any(k and k in low for k in keys)
            if not named and abs((day - T).days) > 14:
                continue
            best = (kind, d["instant_utc"], d["adsh"], s[:400])
            break
        if best:
            break
    if best is None:
        return {"outcome": "unknown", "outcome_instant_utc": None, "outcome_adsh": None, "outcome_text": None}
    return {"outcome": best[0], "outcome_instant_utc": best[1], "outcome_adsh": best[2], "outcome_text": best[3]}
