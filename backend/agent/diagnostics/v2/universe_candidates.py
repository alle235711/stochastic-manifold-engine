"""
agent/diagnostics/v2/universe_candidates.py — Phase 0.3: candidate universe
of the v2 epoch (S&P 100 + DEFAULT_BASKET) and the ADR-09 filters on real
data (network: Wikipedia + yfinance).

Source of the S&P 100 list: the "constituents" table of the English
Wikipedia page "S&P 100", parsed from the HTML (no lxml needed); the page
revision id and last-edit date are recorded. Filters (ADR-09), on
auto-adjusted daily bars since 2019-01-02:
    history   >= 756 sessions with a Close
    ADV_21    =  mean(Close * Volume) over the last 21 sessions >= 50e6 USD
    price     =  last Close >= 5 USD

    cd backend && ../venv/bin/python -m \
        agent.diagnostics.v2.universe_candidates
Outputs: docs/agent_v2/phase0/universe_candidates.{json,md}; the daily
frames are cached in backend/data/v2_phase0/daily.csv for the profiling.
"""

from __future__ import annotations

import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

from agent.diagnostics.v2._fetch import CACHE_DIR, fetch_batched, save_long
from services.screener.basket import DEFAULT_BASKET

DOCS = Path(__file__).resolve().parents[4] / "docs" / "agent_v2" / "phase0"
WIKI_URL = "https://en.wikipedia.org/wiki/S%26P_100"
START = "2019-01-02"
MIN_HISTORY = 756
MIN_ADV = 50e6
MIN_PRICE = 5.0
ADV_WINDOW = 21


def fetch_sp100() -> Dict[str, Any]:
    import requests
    r = requests.get(WIKI_URL, timeout=30,
                     headers={"User-Agent": "elfo-dss-research/2.0"})
    r.raise_for_status()
    text = r.text
    seg = text[text.index('id="constituents"'):]
    seg = seg[:seg.index("</table>")]
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", seg, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        if len(cells) >= 3:
            c = [html.unescape(re.sub("<[^>]+>", "", x)).strip()
                 for x in cells[:3]]
            rows.append({"symbol": c[0], "name": c[1], "sector": c[2]})
    rev = re.search(r'"wgRevisionId":(\d+)', text)
    edit = re.search(r"last edited on ([^<]+?)(?:, at|<)", text)
    return {"source": WIKI_URL, "revision_id": rev.group(1) if rev else None,
            "last_edited": edit.group(1) if edit else None,
            "retrieved_utc": datetime.now(timezone.utc).isoformat(),
            "constituents": rows}


def evaluate(frames, candidates: List[str]) -> List[Dict[str, Any]]:
    out = []
    for t in candidates:
        f = frames.get(t)
        row: Dict[str, Any] = {"ticker": t, "history": 0, "adv21_usd": None,
                               "last_close": None, "first_bar": None,
                               "last_bar": None}
        if f is None or f.empty:
            row.update(included=False, reason="data_missing")
            out.append(row)
            continue
        c = f["Close"].to_numpy(dtype=float)
        v = f["Volume"].to_numpy(dtype=float)
        adv = float(np.mean(c[-ADV_WINDOW:] * v[-ADV_WINDOW:])) \
            if c.size >= ADV_WINDOW else None
        row.update(history=int(c.size), adv21_usd=adv,
                   last_close=float(c[-1]),
                   first_bar=str(f.index[0].date()),
                   last_bar=str(f.index[-1].date()))
        reasons = []
        if c.size < MIN_HISTORY:
            reasons.append(f"history {c.size} < {MIN_HISTORY}")
        if adv is None or adv < MIN_ADV:
            reasons.append("ADV21 < 50M USD")
        if c[-1] < MIN_PRICE:
            reasons.append("price < 5 USD")
        row.update(included=not reasons, reason="; ".join(reasons) or None)
        out.append(row)
    return out


def markdown(src: Dict[str, Any], rows: List[Dict[str, Any]],
             elapsed: float) -> str:
    inc = [r for r in rows if r["included"]]
    exc = [r for r in rows if not r["included"]]
    lines = [
        "# Universo candidato v2 (Fase 0.3)", "",
        f"- Fonte S&P 100: {src['source']} (revisione "
        f"{src['revision_id']}, ultima modifica {src['last_edited']}, "
        f"scaricata {src['retrieved_utc'][:19]} UTC); "
        f"{len(src['constituents'])} righe (GOOG e GOOGL entrambe presenti).",
        "- DEFAULT_BASKET: `services/screener/basket.py` (16 ticker).",
        f"- Dati: yfinance, barre giornaliere auto-adjusted dal {START}, "
        f"batch da 50, download in {elapsed:.1f} s.",
        f"- Filtri ADR-09: storia ≥ {MIN_HISTORY} sedute, ADV a 21 giorni "
        "≥ 50 milioni USD, prezzo ≥ 5 USD.", "",
        f"**Candidati {len(rows)}, inclusi {len(inc)}, esclusi {len(exc)}.**",
        "", "## Esclusi", "", "| Ticker | Motivo | Storia | ADV21 (M USD) "
        "| Prezzo | Prima barra |", "|---|---|---|---|---|---|"]
    for r in exc:
        adv = "—" if r["adv21_usd"] is None else f"{r['adv21_usd'] / 1e6:.0f}"
        px = "—" if r["last_close"] is None else f"{r['last_close']:.2f}"
        lines.append(f"| {r['ticker']} | {r['reason']} | {r['history']} | "
                     f"{adv} | {px} | {r['first_bar'] or '—'} |")
    lines += ["", "## Inclusi", "", "| Ticker | Storia | ADV21 (M USD) | "
              "Prezzo |", "|---|---|---|---|"]
    for r in inc:
        lines.append(f"| {r['ticker']} | {r['history']} | "
                     f"{r['adv21_usd'] / 1e6:.0f} | {r['last_close']:.2f} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    src = fetch_sp100()
    sp = [r["symbol"] for r in src["constituents"]]
    candidates = sorted(set(sp) | set(DEFAULT_BASKET))
    frames, missing, elapsed = fetch_batched(candidates, start=START,
                                             interval="1d")
    fx, _m, _e = fetch_batched(["EURUSD=X"], start=START, interval="1d")
    frames.update(fx)
    save_long(frames, CACHE_DIR / "daily.csv")
    rows = evaluate(frames, candidates)
    DOCS.mkdir(parents=True, exist_ok=True)
    doc = {"sp100": src, "default_basket": list(DEFAULT_BASKET),
           "candidates": candidates, "filters": {
               "min_history_sessions": MIN_HISTORY, "min_adv21_usd": MIN_ADV,
               "min_price_usd": MIN_PRICE, "start": START},
           "download_seconds": elapsed, "missing": missing, "rows": rows,
           "included": [r["ticker"] for r in rows if r["included"]]}
    (DOCS / "universe_candidates.json").write_text(
        json.dumps(doc, indent=2) + "\n")
    (DOCS / "universe_candidates.md").write_text(
        markdown(src, rows, elapsed))
    print(f"candidates {len(candidates)}, included {len(doc['included'])}, "
          f"missing {missing}, {elapsed:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
