"""
etf_scanner/currency_refresh.py — persistent listing-currency cache from EXPLICIT metadata (no Stage-1 call).
================================================================================
`fx.CurrencyResolver` resolves the price currency of a listing by the hierarchy: (1) explicit metadata carried by the
row, (2) the deterministic map of the strictly single-currency venues (`params.VENUE_SINGLE_CURRENCY`: NYSE, NASDAQ,
MIL, EPA, EAM), (3) the persistent cache `data/etf_scanner/currency_cache.json`, (4) a lazy Yahoo lookup. XETRA (2 USD
listings out of 374) and LSE (GBX / GBP / USD / EUR) are not single-currency, so a row WITHOUT a currency on those
venues is `currency_unknown` unless the cache knows it.

This module fills step (3) offline, from the `currency` column of the catalogue (`universe_1000.csv`: explicit,
checked against Yahoo at build time by `venues.yahoo_currency_matches`) for the chosen venues (default XETRA, LSE).
It never infers a currency from the size of a price. A catalogue row whose currency is blank stays unresolved (counted);
only with `yahoo=` (the explicit `fast_info["currency"]` metadata of one ticker, `fx.yahoo_currency`) are such rows
looked up, at most `max_fetch` of them, and only when the caller asks for it. It is called by the CLI subcommand
`python -m etf_scanner.runner refresh-currencies`, never by Stage 1 or the scan loop: Stage 1 makes the same
calls as before (zero added).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Dict, Iterable, Optional, Sequence

import pandas as pd

from etf_scanner import fx as FXM
from etf_scanner import params as PRM

DEFAULT_VENUES = ("XETRA", "LSE")
SOURCE_CATALOGUE = "catalogue_metadata"
SOURCE_YAHOO = "yahoo_fast_info"


def coverage(catalogue: pd.DataFrame, cache_path: Path, venues: Sequence[str] = DEFAULT_VENUES) -> Dict[str, Dict]:
    """Per venue, how many listings resolve for a row WITHOUT its own currency (no lookup, nothing fetched): through
    the venue map, the cache, or not at all (`currency_unknown`). The metadata of the catalogue row is deliberately
    not passed: this is the strict coverage that does not depend on the row carrying its currency."""
    res = FXM.CurrencyResolver(fetch_currency=lambda t: None, cache_path=cache_path, max_fetch=0)
    out: Dict[str, Dict] = {}
    for v in venues:
        sub = catalogue[catalogue["venue"] == v]
        how: Dict[str, int] = {}
        for t in sub["ticker"]:
            _, h = res.resolve(str(t), v, None, [0])
            how[h or "currency_unknown"] = how.get(h or "currency_unknown", 0) + 1
        out[v] = {"listings": int(len(sub)), "resolved": int(sum(n for k, n in how.items() if k != "currency_unknown")),
                  "by": how, "currency_unknown": how.get("currency_unknown", 0)}
    return out


def refresh(catalogue: pd.DataFrame, cache_path: Path, venues: Sequence[str] = DEFAULT_VENUES, overwrite: bool = False,
            yahoo: Optional[Callable[[str], Optional[str]]] = None, max_fetch: int = 50, dry_run: bool = False,
            clock: Callable[[], float] = time.time) -> Dict:
    """Seeds the currency cache from the explicit catalogue metadata of `venues`. Existing cache entries are kept
    unless `overwrite` (a different value is reported as a conflict, never silently replaced). Returns the report:
    coverage before / after, written, unchanged, conflicts, blank catalogue currencies, Yahoo lookups."""
    cache_path = Path(cache_path)
    before = coverage(catalogue, cache_path, venues)
    data = FXM._read_json(cache_path)
    rep = {"written": 0, "unchanged": 0, "conflicts": [], "blank_in_catalogue": [], "yahoo_filled": 0,
           "yahoo_attempted": 0, "yahoo_no_answer": 0, "skipped_venue_map": 0}
    budget = int(max_fetch)
    now = FXM._iso(clock())
    sel = catalogue[catalogue["venue"].isin(set(venues))]
    for _, r in sel.iterrows():
        t, v = str(r["ticker"]), str(r["venue"])
        key = t.upper()
        if v in PRM.VENUE_SINGLE_CURRENCY:
            rep["skipped_venue_map"] += 1                         # already deterministic (not used with XETRA / LSE)
            continue
        cur = str(r.get("currency", "") or "").strip()
        src = SOURCE_CATALOGUE
        if not cur or cur.lower() in ("nan", "none"):
            rep["blank_in_catalogue"].append(t)
            if yahoo is None or budget <= 0:
                continue
            budget -= 1
            rep["yahoo_attempted"] += 1
            try:
                cur = str(yahoo(t) or "").strip()
            except Exception:                                    # noqa: BLE001
                cur = ""
            if not cur:
                rep["yahoo_no_answer"] += 1
                continue
            src = SOURCE_YAHOO
        old = data.get(key)
        if isinstance(old, dict) and old.get("currency"):
            if str(old["currency"]) == cur:
                rep["unchanged"] += 1
                continue
            if not overwrite:
                rep["conflicts"].append({"ticker": t, "cache": str(old["currency"]), "explicit": cur})
                continue
        data[key] = {"currency": cur, "ts": now, "source": src}
        rep["written"] += 1
        if src == SOURCE_YAHOO:
            rep["yahoo_filled"] += 1
    if not dry_run and rep["written"]:
        FXM._write_json(cache_path, data)
    after = before if (dry_run or not rep["written"]) else coverage(catalogue, cache_path, venues)
    rep.update(before=before, after=after, cache_path=str(cache_path), dry_run=bool(dry_run),
               venues=list(venues))
    return rep


def default_cache_path(explicit: Optional[str] = None) -> Path:
    import os
    return Path(explicit or os.environ.get(FXM.CCY_CACHE_ENV) or FXM.DEFAULT_CCY_CACHE)
