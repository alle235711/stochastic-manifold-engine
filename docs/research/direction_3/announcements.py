"""Binance public announcements (CMS) -> a frozen table of titles and release times. Metadata only (no prices).

Run from `backend/`:
    python ../docs/research/direction_3/announcements.py fetch OUT_DIR     # GET only; rows >= 2026-08-01 dropped at parse
    python ../docs/research/direction_3/announcements.py count OUT_DIR     # events by type and half-year (no prices)

Endpoint (public, no key): https://www.binance.com/bapi/composite/v1/public/cms/article/list/query
  ?type=1&catalogId=<48 listing | 161 delisting>&pageNo=N&pageSize=50  -> data.catalogs[0].articles[{id, code, title,
  releaseDate (ms)}]. The endpoint has no date filter: every row with releaseDate >= 2026-08-01 is dropped inside the
  parser, before it enters the table, and only counted.
"""
from __future__ import annotations

import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

CUTOFF_MS = int(datetime(2026, 8, 1, tzinfo=timezone.utc).timestamp() * 1000)
URL = "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"
CATALOGS = {48: "listing", 161: "delisting"}
TICKER = re.compile(r"\(([A-Z0-9]{2,12})\)")
STOP = {"USDT", "USDC", "FDUSD", "BUSD", "TUSD", "BTC", "ETH", "BNB", "EUR", "TRY", "USD", "COIN", "UM", "CM"}


def parse_page(payload: dict):
    """-> (rows, dropped_after_cutoff, total). Rows on/after the cut-off never enter the output."""
    cats = (payload.get("data") or {}).get("catalogs") or []
    rows, dropped, total = [], 0, 0
    for c in cats:
        total = int(c.get("total") or 0)
        for a in c.get("articles") or []:
            t = int(a.get("releaseDate") or 0)
            if t <= 0 or t >= CUTOFF_MS:
                dropped += 1
                continue
            rows.append({"id": a.get("id"), "code": a.get("code"), "title": a.get("title"), "release_ms": t})
    return rows, dropped, total


def fetch(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(timeout=30, headers={"User-Agent": "Mozilla/5.0 (research; public data)"})
    for cat, name in CATALOGS.items():
        rows, dropped, page = [], 0, 1
        while True:
            for attempt in range(6):
                r = client.get(URL, params={"type": 1, "catalogId": cat, "pageNo": page, "pageSize": 50})
                if r.status_code == 200:
                    break
                time.sleep(2 + 2 * attempt)
            else:
                raise RuntimeError(f"catalog {cat} page {page}: HTTP {r.status_code}")
            got, d, total = parse_page(r.json())
            dropped += d
            rows += got
            if page * 50 >= total or (not got and d == 0):
                break
            page += 1
            time.sleep(0.4)
        df = pd.DataFrame(rows).drop_duplicates("id").sort_values("release_ms")
        assert df["release_ms"].max() < CUTOFF_MS
        df.to_csv(out / f"binance_announcements_{name}.csv", index=False)
        print(f"{name}: {len(df)} rows kept, {dropped} dropped at parse (on/after 2026-08-01), {page} pages", flush=True)


def classify_listing(title: str) -> str:
    t = title
    if re.search(r"Futures Will Launch|Will Launch .*Perpetual|Pre-Market", t, re.I):
        return "FUT"
    if re.search(r"HODLer Airdrop|Launchpool|Megadrop|Launchpad", t, re.I):
        return "AIRDROP"
    if re.search(r"Will List|Will Add .*\(", t) and not re.search(r"Margin|Earn|Convert|Trading Pairs|Options|Loan", t, re.I):
        return "SPOT"
    return "OTHER"


def tickers_listing(title: str) -> list:
    return [x for x in dict.fromkeys(TICKER.findall(title)) if x not in STOP]


def classify_delisting(title: str) -> str:
    if re.search(r"Futures Will Delist|Delist .*Perpetual|USDⓈ-M|COIN-M", title, re.I):
        return "DELIST_FUT"
    if re.search(r"^Binance Will Delist ", title) and not re.search(r"Margin|Trading Pairs|Pairs|Earn|Loan|Convert", title, re.I):
        return "DELIST_SPOT"
    return "OTHER"


def tickers_delisting(title: str) -> list:
    m = re.search(r"Will Delist (.+?)(?: on \d{4}-\d{2}-\d{2}| on [A-Z][a-z]+ \d|$)", title)
    if not m:
        return []
    toks = re.split(r",|\band\b|&", m.group(1))
    out = []
    for x in toks:
        x = x.strip().upper()
        if re.fullmatch(r"[A-Z0-9]{2,12}", x) and x not in STOP:
            out.append(x)
    return list(dict.fromkeys(out))


def load_events(out: Path) -> pd.DataFrame:
    rows = []
    a = pd.read_csv(out / "binance_announcements_listing.csv")
    for r in a.itertuples():
        typ = classify_listing(str(r.title))
        for tk in tickers_listing(str(r.title)):
            rows.append({"id": r.id, "release_ms": int(r.release_ms), "type": typ, "ticker": tk, "title": r.title})
    d = pd.read_csv(out / "binance_announcements_delisting.csv")
    for r in d.itertuples():
        typ = classify_delisting(str(r.title))
        for tk in tickers_delisting(str(r.title)):
            rows.append({"id": r.id, "release_ms": int(r.release_ms), "type": typ, "ticker": tk, "title": r.title})
    ev = pd.DataFrame(rows)
    assert ev["release_ms"].max() < CUTOFF_MS
    return ev.sort_values("release_ms").reset_index(drop=True)


def count(out: Path) -> None:
    ev = load_events(out)
    t = pd.to_datetime(ev["release_ms"], unit="ms")
    ev["half"] = t.dt.year.astype(str) + "H" + ((t.dt.month - 1) // 6 + 1).astype(str)
    print(ev.groupby(["half", "type"]).size().unstack(fill_value=0).to_string())
    print("announcements:", ev["id"].nunique(), "events (announcement x ticker):", len(ev))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fetch":
        fetch(Path(sys.argv[2]))
    elif cmd == "count":
        count(Path(sys.argv[2]))
    else:
        raise SystemExit(__doc__)
