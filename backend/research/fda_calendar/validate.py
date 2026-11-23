"""
research/fda_calendar/validate.py — the D0 validation statistics (pure). Thresholds live in rules.py.

  V0  acceptance instants: JSON (UTC) == SGML header (ET wall clock -> UTC)
  V1  second-reader precision on a random sample of events (sample drawn here, reading done outside)
  V2  recall against Drugs@FDA original approvals of matched small/mid registrants
  V3  date accuracy of the V2 hits
  V4  number of events usable by D1 (T in the confirmation window, lead >= 30 days)
"""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from . import calendar as cal
from . import fda, rules

ET = ZoneInfo(rules.TZ_EDGAR)


def wilson(k: int, n: int, z: float = 1.959963984540054) -> Tuple[Optional[float], Optional[float]]:
    if n == 0:
        return None, None
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, c - h), min(1.0, c + h)


def et_to_utc(naive_et: datetime) -> datetime:
    return naive_et.replace(tzinfo=ET).astimezone(timezone.utc)


def v0_compare(pairs: List[Tuple[str, datetime]]) -> Dict[str, Any]:
    """pairs = [(json acceptance ISO UTC, header ET naive)] -> agreement to the second."""
    ok = 0
    bad = []
    for js, hdr in pairs:
        a = datetime.fromisoformat(js)
        b = et_to_utc(hdr)
        if abs((a - b).total_seconds()) < 1:
            ok += 1
        else:
            bad.append({"json_utc": js, "header_et": hdr.isoformat(), "header_utc": b.isoformat()})
    return {"n": len(pairs), "agree": ok, "pass": ok == len(pairs) == rules.V0_N_FILINGS, "disagreements": bad}


def v1_sample(events: List[Dict[str, Any]], n: int = rules.V1_N_EVENTS, seed: int = rules.SEED) -> List[Dict]:
    pool = sorted((e for e in events), key=lambda e: e["event_id"])
    rng = random.Random(seed)
    return rng.sample(pool, min(n, len(pool)))


def v4_count(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    lo, hi = rules.COUNT_FROM.isoformat(), rules.CUTOFF.isoformat()
    usable = [e for e in events if lo <= e["T"] < hi and cal.lead_days(e) >= rules.COUNT_LEAD_DAYS]
    by_year = Counter(e["T"][:4] for e in usable)
    return {"n": len(usable), "by_year": dict(sorted(by_year.items())), "pass": len(usable) >= rules.V4_MIN_EVENTS}


def coverage(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    by_t = Counter(e["T"][:4] for e in events)
    by_i = Counter(e["first_instant_utc"][:4] for e in events)
    lead_ok = Counter(e["T"][:4] for e in events if cal.lead_days(e) >= rules.COUNT_LEAD_DAYS)
    return {"by_T_year": dict(sorted(by_t.items())), "by_instant_year": dict(sorted(by_i.items())),
            "lead30_by_T_year": dict(sorted(lead_ok.items()))}


def v2_v3(
    approvals: List[Dict[str, Any]],
    frames: Dict[str, List[Dict[str, Any]]],
    events: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Recall (V2) and date accuracy (V3) of the calendar against Drugs@FDA original NDA/BLA approvals."""
    counter: Counter = Counter()
    ev_by_cik: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in events:
        ev_by_cik[e["cik"]].append(e)
    reg_cache: Dict[int, Dict[str, Dict[str, Any]]] = {}
    rows = []
    for a in approvals:
        if a["submission_type"] != "ORIG" or a["appl_type"] not in ("NDA", "BLA"):
            continue
        if not (rules.RECALL_FROM.isoformat() <= a["action_date"] < rules.CUTOFF.isoformat()):
            continue
        y = int(a["action_date"][:4])
        if y not in reg_cache:
            reg_cache[y] = fda.with_cores(fda.frames_for_year(frames, y, counter))
        regs = reg_cache[y]
        cik, status = fda.match_sponsor(a["sponsor"], regs)
        counter[f"match:{status}"] += 1
        if cik is None:
            continue
        flt = regs[cik].get("val")
        if flt is None or flt >= rules.SMALL_FLOAT_MAX_USD:
            counter["excluded:float_ge_5bn_or_missing"] += 1
            continue
        # hit: an event of the CIK known before the approval day with approval in [T-90, T+7] (any date of history)
        best = None
        for e in ev_by_cik.get(cik, []):
            for h in e["history"]:
                if h["known_from_utc"][:10] >= a["action_date"]:
                    continue
                gap = fda.days_between(a["action_date"], h["goal_date"])  # approval - T
                if -rules.RECALL_EARLY_DAYS <= gap <= rules.RECALL_LATE_DAYS:
                    if best is None or abs(gap) < abs(best[0]):
                        best = (gap, e, h)
        rows.append(
            {
                "appl_no": a["appl_no"],
                "appl_type": a["appl_type"],
                "sponsor": a["sponsor"],
                "cik": cik,
                "registrant": regs[cik].get("name"),
                "public_float": flt,
                "action_date": a["action_date"],
                "drug_names": a["drug_names"],
                "submission_class": a["submission_class"],
                "review_priority": a["review_priority"],
                "hit": best is not None,
                "gap_days": best[0] if best else None,
                "event_id": best[1]["event_id"] if best else None,
                "T_matched": best[2]["goal_date"] if best else None,
                "accurate": bool(best and -rules.V3_EARLY_DAYS <= best[0] <= rules.V3_LATE_DAYS),
                "n_events_of_cik": len(ev_by_cik.get(cik, [])),
            }
        )
    n = len(rows)
    k = sum(r["hit"] for r in rows)
    k3 = sum(r["accurate"] for r in rows)
    by_year: Dict[str, Dict[str, int]] = defaultdict(lambda: {"n": 0, "hit": 0})
    for r in rows:
        by_year[r["action_date"][:4]]["n"] += 1
        by_year[r["action_date"][:4]]["hit"] += int(r["hit"])
    gaps = Counter(r["gap_days"] for r in rows if r["hit"])
    v2 = {"n": n, "hits": k, "recall": k / n if n else None, "wilson95": wilson(k, n),
          "pass": bool(n and k / n >= rules.V2_MIN_RECALL), "by_year": dict(sorted(by_year.items())),
          "counts": dict(counter)}
    v3 = {"n": k, "accurate": k3, "accuracy": k3 / k if k else None, "wilson95": wilson(k3, k),
          "pass": bool(k and k3 / k >= rules.V3_MIN_ACCURACY),
          "gap_hist": {str(g): c for g, c in sorted(gaps.items())}}
    return {"V2": v2, "V3": v3, "rows": rows}
