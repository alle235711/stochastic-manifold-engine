"""Pure event construction from announcement titles and release times (no price, no I/O).

`classify_delisting` and `tickers_delisting` are copied verbatim from docs/research/direction_3/announcements.py (the
module that froze the catalog); tests/test_crypto_delistreact.py checks that they agree on every title of catalog 161.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

import pandas as pd

from crypto.delistreact import rules

STOP = {"USDT", "USDC", "FDUSD", "BUSD", "TUSD", "BTC", "ETH", "BNB", "EUR", "TRY", "USD", "COIN", "UM", "CM"}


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


def day_str(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


def delist_rows(catalog: pd.DataFrame) -> pd.DataFrame:
    """Every (announcement, ticker) of family DELIST_SPOT, with `first` = first DELIST_SPOT announcement of the ticker."""
    rows = []
    for r in catalog.sort_values(["release_ms", "id"]).itertuples():
        title = str(r.title)
        if classify_delisting(title) != "DELIST_SPOT":
            continue
        for tk in tickers_delisting(title):
            rows.append({"ann_id": int(r.id), "t0": int(r.release_ms), "ticker": tk})
    df = pd.DataFrame(rows, columns=["ann_id", "t0", "ticker"])
    df["first"] = ~df.duplicated("ticker", keep="first")
    return df


def confirmation_candidates(catalog: pd.DataFrame) -> pd.DataFrame:
    """First-per-ticker DELIST_SPOT rows with CONFIRM_START <= t0 < CONFIRM_END, sorted by (t0, ticker)."""
    d = delist_rows(catalog)
    d = d[d["first"] & (d["t0"] >= rules.CONFIRM_START_MS) & (d["t0"] < rules.CONFIRM_END_MS)]
    d = d.sort_values(["t0", "ticker"]).reset_index(drop=True)
    d["day"] = d["t0"] // rules.DAY_MS
    d["date"] = [day_str(t) for t in d["t0"]]
    d["year"] = [int(s[:4]) for s in d["date"]]
    return d.drop(columns=["first"])


def choose_pair(ticker: str, available: dict) -> tuple:
    """(symbol, quote) of the first quote in rules.QUOTES whose 1m file existed the day before; (None, None) if none.

    `available` maps quote -> bool (HEAD result on the 1m kline file of the UTC day before t0)."""
    for q in rules.QUOTES:
        if available.get(q):
            return f"{ticker}{q}", q
    return None, None
