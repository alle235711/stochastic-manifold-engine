"""
research/bad_news/classify.py — the frozen cause classifier (pure). Rules: rules.CLASS_RULE.

Only documents accepted in (16:00 ET of session t-1, 09:00 ET of session t+k] enter (k = 1 primary, 3 late entry):
everything a market-on-open order at t+k could have known from EDGAR.
"""

from __future__ import annotations

import re
from typing import Dict, List, Mapping, Sequence, Tuple
from zoneinfo import ZoneInfo

import pandas as pd

from . import amend, rules

ET = ZoneInfo("America/New_York")
_STRUCT = [re.compile(p, re.I) for p in amend.STRUCT_TEXT]
_NF = [re.compile(p, re.I) for p in amend.NONFUND_TEXT]


def et(day: pd.Timestamp, hh: int, mm: int = 0) -> pd.Timestamp:
    return pd.Timestamp(year=day.year, month=day.month, day=day.day, hour=hh, minute=mm, tz=ET).tz_convert("UTC")


def window(sessions: Sequence[pd.Timestamp], t_idx: int, k_end: int) -> Tuple[pd.Timestamp, pd.Timestamp]:
    """(start exclusive, end inclusive) in UTC for an event at sessions[t_idx]."""
    if t_idx < 1 or t_idx + k_end >= len(sessions):
        raise IndexError("window outside the session calendar")
    return et(sessions[t_idx - 1], 16, 0), et(sessions[t_idx + k_end], 9, 0)


def in_window(filings: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    if filings.empty:
        return filings
    m = (filings["accepted_utc"] > start) & (filings["accepted_utc"] <= end)
    return filings.loc[m]


def hits(patterns: Sequence[re.Pattern], text: str) -> List[str]:
    out = []
    for p in patterns:
        m = p.search(text)
        if m:
            out.append(m.group(0)[:80])
    return out


def classify(win: pd.DataFrame, texts: Mapping[str, str]) -> Dict:
    """win = filings of the issuer in the window; texts = adsh -> cleaned text (8-K / 8-K/A only)."""
    if win is None or win.empty:
        return {"cls": "NONE", "n_filings": 0, "items": [], "forms": [], "struct": [], "nf": [], "missing_text": 0}
    items = sorted({i for its in win["items"] for i in its})
    forms = sorted(set(win["form"]))
    struct_mech = [f"form:{f}" for f in forms if f in rules.STRUCT_FORMS]
    struct_mech += [f"item:{i}" for i in items if i in rules.STRUCT_ITEMS]
    eightk = win.loc[win["form"].isin(rules.FORMS_8K)]
    missing = int(sum(1 for a in eightk["adsh"] if a not in texts))
    txt = " \n ".join(texts.get(a, "") for a in eightk["adsh"])
    s_hits = hits(_STRUCT, txt)
    n_hits = hits(_NF, txt)
    base = {"n_filings": int(len(win)), "items": items, "forms": forms, "struct": struct_mech + s_hits, "nf": n_hits,
            "missing_text": missing}
    if struct_mech or s_hits:
        cls = "STRUCT"
    elif n_hits:
        cls = "NF"
    elif any(i in rules.GOV_ITEMS for i in items):
        cls = "GOV"
    elif len(eightk):
        cls = "OTHER"
    else:  # only forms outside both lists cannot be here (filtered upstream)
        cls = "OTHER"
    return {"cls": cls, **base, "struct_by": "mech" if struct_mech else ("text" if s_hits else None)}
