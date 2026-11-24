"""
research/fda_calendar/harvest.py — I/O stages of D0 (no prices are ever requested).

  hits      EDGAR full-text search: one query per (phrase, form, quarter), paginated  -> hits.jsonl
  docs      fetch every hit document, keep only the sentences with a goal-date keyword -> sentences.jsonl
  filings   submissions JSON of every CIK: acceptance instants, names, current tickers  -> filings.jsonl, registrants.json
  outcome   8-K outcome documents of the calendar CIKs near their dates                  -> outcome_sentences.jsonl

Every stage is resumable through the HTTP cache (edgar.Client) and writes atomically.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

from . import cutoff, edgar, parse, paths, rules, text


def _write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    n = 0
    with open(tmp, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
            n += 1
    tmp.replace(path)
    return n


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


def quarters(start: date, cut: date) -> List[Tuple[str, str]]:
    out = []
    y, q = start.year, (start.month - 1) // 3
    while True:
        s = date(y, 3 * q + 1, 1)
        if s >= cut:
            break
        e = date(y + (q == 3), (3 * q + 3) % 12 + 1, 1) - timedelta(days=1)
        e = min(e, cut - timedelta(days=1))
        cutoff.assert_window(s, e, "efts quarter")
        out.append((s.isoformat(), e.isoformat()))
        y, q = (y + 1, 0) if q == 3 else (y, q + 1)
    return out


def stage_hits(client: edgar.Client, out: Path) -> Dict[str, Any]:
    counter: Counter = Counter()
    seen: Dict[str, Dict[str, Any]] = {}
    per_query: Counter = Counter()
    for q in rules.EFTS_QUERIES:
        for form in rules.FORMS:
            for s, e in quarters(rules.WINDOW_START, cutoff.cutoff_date()):
                start = 0
                while True:
                    rows, total = parse.parse_efts(client.efts(q, form, s, e, start), counter)
                    if total >= 10000:
                        raise RuntimeError(f"EFTS cap reached for {q} {form} {s}: narrow the slice")
                    for r in rows:
                        key = f"{r['adsh']}:{r['filename']}"
                        per_query[(q, form)] += 1
                        if key in seen:
                            seen[key]["queries"] = sorted(set(seen[key]["queries"]) | {q})
                        else:
                            r["queries"] = [q]
                            r["search_form"] = form
                            seen[key] = r
                    start += 100
                    if start >= total:
                        break
            print(f"  hits {q} {form}: {per_query[(q, form)]} (unique so far {len(seen)})", file=sys.stderr)
    cutoff.assert_clean((r["file_date"] for r in seen.values()), "hits")
    n = _write_jsonl(out, sorted(seen.values(), key=lambda r: (r["file_date"], r["adsh"], r["filename"])))
    return {"unique_documents": n, "dropped": dict(counter), "per_query": {f"{a}|{b}": c for (a, b), c in per_query.items()}}


def _fetch_doc(client: edgar.Client, h: Dict[str, Any], keywords) -> Dict[str, Any]:
    try:
        raw = client.document(h["cik"], h["adsh"], h["filename"])
    except edgar.EdgarError as exc:
        return {"adsh": h["adsh"], "filename": h["filename"], "error": str(exc)[:200], "sentences": []}
    txt = text.html_to_text(raw)
    sents = text.keyword_sentences(txt, keywords)
    return {
        "adsh": h["adsh"],
        "filename": h["filename"],
        "chars": len(txt),
        "tickers_in_text": text.exchange_tickers(txt),
        "sentences": sents,
    }


def stage_docs(client: edgar.Client, hits_path: Path, out: Path, workers: int = 4) -> Dict[str, Any]:
    hits = read_jsonl(hits_path)
    done: Dict[str, Dict[str, Any]] = {}
    with ThreadPoolExecutor(workers) as ex:
        for i, r in enumerate(ex.map(lambda h: _fetch_doc(client, h, text.GOAL_KEYWORDS), hits)):
            done[f"{r['adsh']}:{r['filename']}"] = r
            if i % 500 == 0:
                print(f"  docs {i}/{len(hits)} net={client.stats['net']} cache={client.stats['cache']}",
                      file=sys.stderr)
    n = _write_jsonl(out, (done[f"{h['adsh']}:{h['filename']}"] for h in hits))
    errors = sum(1 for r in done.values() if r.get("error"))
    return {"documents": n, "errors": errors, "with_sentences": sum(1 for r in done.values() if r["sentences"])}


def stage_filings(client: edgar.Client, ciks: List[str], out_filings: Path, out_meta: Path) -> Dict[str, Any]:
    counter: Counter = Counter()
    metas: Dict[str, Any] = {}
    rows: List[Dict[str, Any]] = []
    for i, cik in enumerate(sorted(set(ciks))):
        try:
            meta, filings, files = parse.parse_submissions(client.submissions(cik), counter)
        except edgar.EdgarError as exc:
            metas[cik] = {"cik": cik, "error": str(exc)[:200]}
            continue
        for f in files:
            try:
                filings += parse.parse_submissions_page(client.submissions_file(f), counter)
            except edgar.EdgarError:
                counter["submissions_page:error"] += 1
        metas[cik] = meta
        for f in filings:
            f["cik"] = cik
            rows.append(f)
        if i % 100 == 0:
            print(f"  filings {i}/{len(set(ciks))}", file=sys.stderr)
    cutoff.assert_clean((r["filing_date"] for r in rows), "filings")
    _write_jsonl(out_filings, rows)
    out_meta.write_text(json.dumps(metas, indent=1, sort_keys=True), encoding="utf-8")
    return {"ciks": len(metas), "filings": len(rows), "dropped": dict(counter)}


OUTCOME_Q = ('"complete response letter" OR "complete response" OR "has approved" OR "FDA approval" OR '
             '"FDA approved" OR "approved by the"')


def merged_windows(events: List[Dict[str, Any]]) -> Dict[str, List[Tuple[date, date]]]:
    """Per CIK, the union of [T-120 d, T+45 d] windows (clipped to the day before the cut-off)."""
    lo_d, hi_d = rules.OUTCOME_WINDOW_DAYS
    last = cutoff.cutoff_date() - timedelta(days=1)
    per: Dict[str, List[Tuple[date, date]]] = {}
    for e in events:
        T = date.fromisoformat(e["T"])
        a, b = T + timedelta(days=lo_d), min(T + timedelta(days=hi_d), last)
        if a > b:
            continue
        per.setdefault(e["cik"], []).append((a, b))
    out = {}
    for cik, ws in per.items():
        ws.sort()
        m = [ws[0]]
        for a, b in ws[1:]:
            if a <= m[-1][1] + timedelta(days=1):
                m[-1] = (m[-1][0], max(m[-1][1], b))
            else:
                m.append((a, b))
        out[cik] = m
    return out


def stage_outcome(client: edgar.Client, events: List[Dict[str, Any]], out: Path, workers: int = 4) -> Dict[str, Any]:
    counter: Counter = Counter()
    wins = merged_windows(events)
    hits: Dict[str, Dict[str, Any]] = {}
    for cik, ws in sorted(wins.items()):
        for a, b in ws:
            cutoff.assert_window(a, b, "outcome window")
            start = 0
            while True:
                rows, total = parse.parse_efts(
                    client.efts_ciks(OUTCOME_Q, ",".join(rules.OUTCOME_FORMS), cik, a.isoformat(), b.isoformat(), start),
                    counter)
                for r in rows:
                    if r["cik"] != cik:
                        continue
                    hits.setdefault(f"{r['adsh']}:{r['filename']}", r)
                start += 100
                if start >= total:
                    break
    hl = sorted(hits.values(), key=lambda r: (r["file_date"], r["adsh"], r["filename"]))
    print(f"  outcome documents: {len(hl)}", file=sys.stderr)
    with ThreadPoolExecutor(workers) as ex:
        docs = list(ex.map(lambda h: _fetch_doc(client, h, text.OUTCOME_KEYWORDS), hl))
    for h, d in zip(hl, docs):
        d["cik"] = h["cik"]
        d["file_date"] = h["file_date"]
    n = _write_jsonl(out, docs)
    return {"windows": sum(len(v) for v in wins.values()), "documents": n, "dropped": dict(counter)}
