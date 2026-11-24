"""
research/bad_news/recall.py — POST HOC diagnostic (no returns): does the crash rule see the known executive-scandal /
image / denied-news episodes of 2006-2015, and how does the frozen classifier label them at the entry instant?

Matching rule (logged in the registry before the episode list was read): an episode of ticker T with first-news date
D matches an event of T whose crash session t lies in [D - 1 session, D + 3 sessions] of the SPY calendar. No price,
return or outcome of any episode is computed here.
"""

from __future__ import annotations

from typing import Dict

import numpy as np
import pandas as pd

MATCH_BEFORE = 1
MATCH_AFTER = 3


def match(episodes: pd.DataFrame, events: pd.DataFrame, sessions: pd.DatetimeIndex, panel_tickers) -> pd.DataFrame:
    """One row per episode: in_panel, matched event (t, class primary/late, hits) or why not."""
    pos = np.searchsorted(sessions.values, pd.to_datetime(episodes["first_news_date"]).values)
    out = []
    ev_by = {k: g for k, g in events.groupby("ticker")}
    for i, ep in enumerate(episodes.itertuples(index=False)):
        tk = str(ep.ticker).strip().upper().replace(".", "-")
        row: Dict = {"company": ep.company, "ticker": tk, "first_news_date": ep.first_news_date, "kind": ep.kind,
                     "in_panel": tk in panel_tickers}
        p = int(pos[i])
        lo, hi = max(p - MATCH_BEFORE, 0), min(p + MATCH_AFTER, len(sessions) - 1)
        g = ev_by.get(tk)
        hit = None
        if g is not None:
            cand = g[(g["t"] >= sessions[lo]) & (g["t"] <= sessions[hi])]
            if len(cand):
                hit = cand.iloc[0]
        row["event"] = hit is not None
        if hit is not None:
            row.update({"t": str(hit["t"].date()), "cls_primary": hit["cls"], "cls_late": hit.get("cls_late"),
                        "items": hit.get("items"), "nf_hits": hit.get("nf_hits"), "struct_hits": hit.get("struct_hits")})
        out.append(row)
    return pd.DataFrame(out)
