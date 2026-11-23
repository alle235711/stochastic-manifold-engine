"""
research/fda_calendar/calendar.py — point-in-time calendar of FDA goal dates from extracted mentions (pure).

Input: mention rows (one per (document, goal date)) carrying `cik`, `instant_utc` (EDGAR acceptance of the document),
`goal_date`, `precision`, `extension`, `old_date`, `drug_key`, plus provenance. Output: events.

  1. announced dates: exact-day mentions grouped by (cik, goal_date); first instant = min instant; sources sorted.
  2. supersession (rinvio): announced date B of a CIK supersedes an earlier-known date A of the same CIK when
     B - A in [EXTENSION_MIN_DAYS, EXTENSION_MAX_DAYS], A is still open (A >= instant(B) date) and
       (a) a mention revealing B is flagged `extension` with old_date == A, or
       (b) a mention revealing B is flagged `extension` and A has the same drug key (or A/B have no drug key and A
           is the only open date of the CIK in that range);
     superseded_at(A) = first instant of B.
  3. events = chains A -> B -> C ...; the event's T is the last date of the chain; `history` keeps every date with
     the instant it became known (point-in-time: at instant t the operative date is the last link known by t).

Mentions with precision month/quarter/half go to `imprecise` (never a T).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from . import rules


def _d(s: str) -> date:
    return date.fromisoformat(s[:10])


def announced_dates(mentions: List[Dict[str, Any]]) -> Dict[Tuple[str, str], Dict[str, Any]]:
    out: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for m in mentions:
        if m["precision"] != "day" or not m.get("instant_utc"):
            continue
        key = (m["cik"], m["goal_date"])
        a = out.get(key)
        if a is None:
            a = out[key] = {
                "cik": m["cik"],
                "goal_date": m["goal_date"],
                "first_instant_utc": m["instant_utc"],
                "first": m,
                "sources": [],
                "drug_keys": set(),
                "drugs": set(),
                "applications": set(),
                "extension_revealed": False,
                "old_dates": set(),
            }
        a["sources"].append(m)
        if m["instant_utc"] < a["first_instant_utc"]:
            a["first_instant_utc"] = m["instant_utc"]
            a["first"] = m
        if m.get("drug_key"):
            a["drug_keys"].add(m["drug_key"])
            a["drugs"].add(m["drug"])
        if m.get("application"):
            a["applications"].add(m["application"])
    for a in out.values():
        first_inst = a["first_instant_utc"]
        for m in a["sources"]:
            if m["instant_utc"] == first_inst and m.get("extension"):
                a["extension_revealed"] = True
                if m.get("old_date"):
                    a["old_dates"].add(m["old_date"])
    return out


def build_events(mentions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ann = announced_dates(mentions)
    by_cik: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for a in ann.values():
        by_cik[a["cik"]].append(a)
    events: List[Dict[str, Any]] = []
    for cik, lst in by_cik.items():
        lst.sort(key=lambda a: (a["first_instant_utc"], a["goal_date"]))
        succ: Dict[str, str] = {}
        pred: Dict[str, str] = {}
        for b in lst:
            if not b["extension_revealed"]:
                continue
            b_day = _d(b["goal_date"])
            b_inst = _d(b["first_instant_utc"])
            cands = []
            for a in lst:
                if a is b or a["goal_date"] in succ:
                    continue
                if a["first_instant_utc"] > b["first_instant_utc"]:
                    continue
                gap = (b_day - _d(a["goal_date"])).days
                if not (rules.EXTENSION_MIN_DAYS <= gap <= rules.EXTENSION_MAX_DAYS):
                    continue
                if _d(a["goal_date"]) < b_inst:  # already passed when B was revealed
                    continue
                if a["goal_date"] in b["old_dates"]:
                    cands.append((0, a))
                elif a["drug_keys"] & b["drug_keys"]:
                    cands.append((1, a))
                elif not a["drug_keys"] or not b["drug_keys"]:
                    cands.append((2, a))
            if not cands:
                continue
            cands.sort(key=lambda t: t[0])
            if cands[0][0] == 2 and sum(1 for c in cands if c[0] == 2) > 1:
                continue  # ambiguous: several open dates without drug keys
            a = cands[0][1]
            succ[a["goal_date"]] = b["goal_date"]
            pred[b["goal_date"]] = a["goal_date"]
        idx = {a["goal_date"]: a for a in lst}
        for a in lst:
            if a["goal_date"] in pred:
                continue
            chain = [a]
            while chain[-1]["goal_date"] in succ:
                chain.append(idx[succ[chain[-1]["goal_date"]]])
            last = chain[-1]
            first = chain[0]
            drugs = set().union(*(c["drugs"] for c in chain))
            apps = set().union(*(c["applications"] for c in chain))
            fm = first["first"]
            conf_rank = {"high": 0, "medium": 1, "low": 2}
            best_conf = min((m["confidence"] for c in chain for m in c["sources"]), key=lambda x: conf_rank[x])
            events.append(
                {
                    "event_id": f"{cik}:{first['goal_date']}",
                    "cik": cik,
                    "T": last["goal_date"],
                    "T_first": first["goal_date"],
                    "first_instant_utc": first["first_instant_utc"],
                    "T_instant_utc": last["first_instant_utc"],
                    "n_extensions": len(chain) - 1,
                    "history": [
                        {"goal_date": c["goal_date"], "known_from_utc": c["first_instant_utc"],
                         "adsh": c["first"]["adsh"], "form": c["first"].get("form")}
                        for c in chain
                    ],
                    "drug": sorted(drugs, key=lambda x: (len(x), x))[0] if drugs else None,
                    "drugs_all": sorted(drugs),
                    "application": sorted(apps)[0] if len(apps) == 1 else ("|".join(sorted(apps)) or None),
                    "n_sources": sum(len(c["sources"]) for c in chain),
                    "confidence": best_conf,
                    "first_adsh": fm["adsh"],
                    "first_filename": fm.get("filename"),
                    "first_form": fm.get("form"),
                    "first_text": fm.get("sentence", "")[:700],
                    "known_before_T": first["first_instant_utc"][:10] < first["goal_date"],
                }
            )
    events.sort(key=lambda e: (e["first_instant_utc"], e["cik"], e["T"]))
    return events


def operative_date(event: Dict[str, Any], at_utc: str) -> Optional[str]:
    """The goal date of `event` known at instant `at_utc` (ISO UTC), None if nothing was known yet."""
    known = [h for h in event["history"] if h["known_from_utc"] <= at_utc]
    return known[-1]["goal_date"] if known else None


def lead_days(event: Dict[str, Any]) -> int:
    """Calendar days between the instant the final T became known and T (negative: revealed after T)."""
    return (_d(event["T"]) - datetime.fromisoformat(event["T_instant_utc"]).date()).days
