"""
research/oddlot/edgar_events.py — the event table of QO1 from public EDGAR (I/O; GET only, no key, no prices).

Reuses, unchanged, the rate-limited cached client and the HTML-to-text helper of `research.fda_calendar` (generic
User-Agent without personal data; own cache directory). Every EDGAR row dated on/after the cut-off is dropped in the
loop that reads it (`fda_calendar.cutoff.keep`) and the finished table is re-checked (`assert_clean`, which raises
`crypto.holdout.HoldoutViolation`, never caught here).
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from research.fda_calendar import cutoff as _cut
from research.fda_calendar.edgar import Client, EdgarError
from research.fda_calendar.text import html_to_text

from . import rules, terms

BACKEND = Path(__file__).resolve().parents[2]
QUERIES = ('"odd lot"', '"odd lots"')
_DOC = re.compile(r"<DOCUMENT>(.*?)</DOCUMENT>", re.S | re.I)
_TYPE = re.compile(r"<TYPE>([^\n<]+)", re.I)
_TEXT = re.compile(r"<TEXT>(.*?)</TEXT>", re.S | re.I)


def data_root() -> Path:
    return Path(os.environ.get("ODDLOT_DATA") or BACKEND / "data" / "oddlot")


def client(offline: bool = False) -> Client:
    return Client(cache_dir=data_root() / "http", offline=offline)


def _year_ranges(a: date, b: date) -> List[Tuple[str, str]]:
    out = []
    for y in range(a.year, b.year + 1):
        s, e = max(a, date(y, 1, 1)), min(b, date(y, 12, 31))
        out.append((s.isoformat(), e.isoformat()))
    return out


def search_hits(cl: Client, window: str, counter: Counter) -> List[dict]:
    """EFTS hits (documents) of initial SC TO-I filings in the window, both phrases, de-duplicated by doc id."""
    a, b = rules.WINDOWS[window]
    _cut.assert_window(a, b, f"efts {window}")
    seen: Dict[str, dict] = {}
    for q in QUERIES:
        for s, e in _year_ranges(a, b):
            start = 0
            while True:
                d = json.loads(cl.efts(q, "SC TO-I", s, e, start))
                hits = d["hits"]["hits"]
                total = d["hits"]["total"]["value"]
                for h in hits:
                    src = h["_source"]
                    if not _cut.keep(src.get("file_date"), counter, "efts_hit"):
                        continue
                    if src.get("form") != "SC TO-I":
                        counter["efts_hit:not_initial_form"] += 1
                        continue
                    seen[h["_id"]] = {"id": h["_id"], **{k: src.get(k) for k in
                                                         ("adsh", "ciks", "display_names", "file_date", "sics",
                                                          "file_type", "form")}}
                start += len(hits)
                if not hits or start >= total or start >= 9900:
                    if start >= 9900:
                        counter["efts:truncated_at_9900"] += 1
                    break
    return list(seen.values())


def group_offers(hits: List[dict]) -> List[dict]:
    by: Dict[str, List[dict]] = defaultdict(list)
    for h in hits:
        by[h["adsh"]].append(h)
    offers = []
    for adsh, hs in sorted(by.items(), key=lambda kv: (kv[1][0]["file_date"], kv[0])):
        h0 = hs[0]
        sics = [s for s in (h0.get("sics") or []) if s]
        offers.append({
            "adsh": adsh,
            "cik": (h0.get("ciks") or [None])[0],
            "display_name": (h0.get("display_names") or [""])[0],
            "file_date": h0["file_date"],
            "sic": int(sics[0]) if sics else None,
            "hit_docs": sorted({h["id"].split(":", 1)[-1] for h in hs}),
        })
    return offers


def full_submission_docs(cl: Client, cik: str, adsh: str) -> List[Dict[str, str]]:
    """[{type, text}] of every <DOCUMENT> of the full submission .txt (HTML converted to text)."""
    raw = cl.get(f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh.replace('-', '')}/{adsh}.txt")
    s = raw.decode("utf-8", errors="replace")
    out = []
    for m in _DOC.finditer(s):
        body = m.group(1)
        t = _TYPE.search(body)
        typ = t.group(1).strip() if t else ""
        if typ.upper() in ("GRAPHIC", "ZIP", "EXCEL", "PDF", "JSON", "XML") or typ.upper().startswith("EX-101"):
            continue
        tx = _TEXT.search(body)
        out.append({"type": typ, "text": html_to_text((tx.group(1) if tx else body).encode("utf-8"))})
    return out


def _submissions_rows(cl: Client, cik: str) -> Tuple[List[dict], List[str]]:
    sub = json.loads(cl.submissions(cik))
    tickers = list(sub.get("tickers") or [])
    cols = sub["filings"]["recent"]
    rows = [dict(zip(cols.keys(), vals)) for vals in zip(*cols.values())]
    for f in sub["filings"].get("files") or []:
        older = json.loads(cl.submissions_file(f["name"]))
        rows.extend(dict(zip(older.keys(), vals)) for vals in zip(*older.values()))
    return rows, tickers


def build_offer(cl: Client, off: dict, counter: Counter) -> dict:
    """Terms, eligibility, ticker and amendment outcome of one initial filing (EDGAR text only)."""
    ev = dict(off)
    if ev["sic"] is None or ev["sic"] in rules.FUND_SICS:
        ev["status"] = "excluded:fund_or_no_sic"
        return ev
    docs = full_submission_docs(cl, ev["cik"], ev["adsh"])
    text = "\n".join(d["text"] for d in docs)
    heads = [d["text"] for d in docs if re.search(r"offer\s+to\s+(purchase|exchange)", d["text"][:3000], re.I)]
    head = (max(heads, key=len) if heads else text)[:6000]
    cls = terms.classify_offer(text, head)
    ev.update(cls)
    if not terms.eligible(cls):
        ev["status"] = "excluded:not_cash_common_oddlot"
        return ev
    price_sets = [terms.offer_prices(text)]
    ev["e0"] = terms.expiration(text, date.fromisoformat(ev["file_date"]))
    rows, tickers = _submissions_rows(cl, ev["cik"])
    ev["ticker"] = terms.ticker_from_display(ev["display_name"]) or (tickers[0] if tickers else None)
    me = [r for r in rows if r.get("accessionNumber") == ev["adsh"]]
    fileno = me[0].get("fileNumber") if me else None
    ev["file_number"] = fileno
    f0 = date.fromisoformat(ev["file_date"])
    horizon = f0 + timedelta(days=rules.OUTCOME_HORIZON_DAYS)
    ams = []
    for r in rows:
        if r.get("form") != "SC TO-I/A" or not fileno or r.get("fileNumber") != fileno:
            continue
        fd = r.get("filingDate")
        if not _cut.keep(fd, counter, "amendment"):
            continue
        d = date.fromisoformat(fd)
        if not (f0 < d <= horizon):
            continue
        try:
            adocs = full_submission_docs(cl, ev["cik"], r["accessionNumber"])
        except EdgarError:
            counter["amendment:fetch_error"] += 1
            continue
        atext = "\n".join(x["text"] for x in adocs)
        price_sets.append(terms.offer_prices(atext))
        ams.append({"filing_date": d, "adsh": r["accessionNumber"], **terms.amendment_flags(atext)})
    ev["n_amendments"] = len(ams)
    ev["amendments"] = [{**a, "filing_date": a["filing_date"].isoformat()} for a in sorted(ams, key=lambda a: a["filing_date"])]
    out = terms.outcome(ams, ev["e0"])
    ev["outcome"] = out["status"]
    ev["outcome_date"] = out["date"].isoformat() if out["date"] else None
    ev["t_pess"] = terms.t_pess(price_sets)
    ev["price_matches"] = price_sets[0]
    if ev["e0"] is None or ev["t_pess"] is None:
        ev["status"] = "excluded:no_terms"
    elif not ev["ticker"]:
        ev["status"] = "excluded:no_ticker"
    else:
        ev["status"] = "event"
    ev["e0"] = ev["e0"].isoformat() if ev["e0"] else None
    return ev


def build_events(window: str, offline: bool = False, limit: Optional[int] = None) -> dict:
    cl = client(offline)
    counter: Counter = Counter()
    hits = search_hits(cl, window, counter)
    offers = group_offers(hits)
    if limit:
        offers = offers[:limit]
    events = []
    for off in offers:
        try:
            events.append(build_offer(cl, off, counter))
        except EdgarError as exc:
            counter["offer:fetch_error"] += 1
            events.append({**off, "status": f"excluded:fetch_error:{exc}"[:200]})
    _cut.assert_clean([e.get("file_date") for e in events], "oddlot events")
    _cut.assert_clean([a["filing_date"] for e in events for a in e.get("amendments", [])], "oddlot amendments")
    a, b = rules.WINDOWS[window]
    return {
        "window": window,
        "window_dates": [a.isoformat(), b.isoformat()],
        "n_hits": len(hits),
        "n_offers": len(offers),
        "status_counts": dict(Counter(e["status"].split(":")[0] + ":" + e["status"].split(":")[1]
                                      if ":" in e["status"] else e["status"] for e in events)),
        "counters": dict(counter),
        "http": dict(cl.stats),
        "events": events,
    }
