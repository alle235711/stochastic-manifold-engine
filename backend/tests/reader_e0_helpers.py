"""A synthetic world for the E0 tests: news DB, filtered universe snapshot, price DB, fake Gemini call.

Hidden truth: every (ticker, session) has a sentiment s in {-1, 0, +1}; the news is published at 08:00 New
York (-> OPEN auction of that session) and the stock moves 1% * s between the open and the close of the same
session (+ noise), then drifts at random. A scorer that reads the news therefore has a large positive IC."""
# flake8: noqa: E501
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd

from reader.archiver.alpaca_news import parse_alpaca_item
from reader.archiver.store import NewsStore
from reader.config import GeminiScorerConfig, ReaderConfig, ScorerConfig
from reader.history import prices as P
from reader.history import universe as U
from research import nyse_calendar as nyse
from reader_helpers import rest_item

TICKERS = [f"T{i:02d}" for i in range(24)]
FIRST, LAST = date(2025, 7, 1), date(2025, 7, 31)


def sessions(a=date(2025, 3, 3), b=date(2025, 8, 20)) -> List[date]:
    return nyse.sessions_between(a, b)


def sentiment(ticker_idx: int, d: date) -> int:
    return int(np.random.default_rng(ticker_idx * 1000 + d.toordinal()).choice([-1, 0, 1]))


def headline(t: str, s: int, d: date) -> str:
    tag = f"[{d:%m%d}-{t}]"
    return {1: f"{t} beats estimates and raises outlook {tag}", -1: f"{t} misses estimates and cuts outlook {tag}",
            0: f"{t} schedules conference call to discuss strategy {tag}"}[s]


def utc_8am_ny(d: date) -> str:
    ny = datetime(d.year, d.month, d.day, 8, 0, tzinfo=nyse.NY)
    return ny.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_news(path: Path, extra=()):
    store = NewsStore(path)
    n = 0
    for s in nyse.sessions_between(FIRST, LAST):
        for k, t in enumerate(TICKERS):
            n += 1
            item = rest_item(n, headline=headline(t, sentiment(k, s), s), symbols=[t], created=utc_8am_ny(s))
            item["summary"] = ""
            store.insert_news(parse_alpaca_item(item, receive_ts="2026-11-10T00:00:00.000000Z", origin="historical_rest"))
    for item in extra:
        n += 1
        item = {**rest_item(n), **item}
        store.insert_news(parse_alpaca_item(item, receive_ts="2026-11-10T00:00:00.000000Z", origin="historical_rest"))
    return store


def build_universe(hist_dir: Path, tickers=TICKERS):
    lists = {"sp500": [(t, f"Company {t}") for t in tickers], "ndx": [], "sp400": [], "sp600": []}
    snap = U.build_snapshot(U.CurrentListsSource(lists, "synthetic"), "2025-07", FIRST)
    U.save_snapshot(hist_dir / "universe", snap, filtered=True)
    return snap


def build_prices(path: Path, tickers=TICKERS, dividends: Dict[str, Dict[str, float]] = None):
    store = P.PriceStore(path)
    store.bind_source("yfinance")
    days = sessions()
    for k, t in enumerate(tickers):
        rng = np.random.default_rng(k)
        px = 50.0
        rows = []
        for d in days:
            s = sentiment(k, d)
            o = px
            c = o * (1 + 0.01 * s + rng.normal(0, 0.002))
            rows.append((pd.Timestamp(d), o, max(o, c) * 1.002, min(o, c) * 0.998, c, 1_000_000.0))
            px = c * (1 + rng.normal(0, 0.003))          # small overnight drift, independent of the news
        df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"]).set_index("date")
        store.write_symbol(t, P.SymbolData(bars=df, dividends=(dividends or {}).get(t, {})), "2025-03-03", "2025-08-20")
    return store


def lm_csv(path: Path):
    path.write_text("Word,Negative,Positive\nBEATS,0,2009\nRAISES,0,2009\nMISSES,2009,0\nCUTS,2009,0\n", encoding="utf-8")
    return path


class FakeGemini:
    """Replaces QuantAgentService.score_headlines: YES on 'beats', NO on 'misses', else UNKNOWN."""

    def __init__(self, noise=0.0):
        self.calls, self.noise = [], noise

    async def __call__(self, user_prompt, **kw):
        self.calls.append(user_prompt)
        payload = json.loads(user_prompt.split("Items:\n", 1)[1])
        res = []
        for p in payload:
            h = p["headline"]
            res.append({"id": p["id"], "answer": "YES" if " beats " in h else "NO" if " misses " in h else "UNKNOWN"})
        return {"text": json.dumps({"results": res}), "finish_reason": "STOP",
                "usage": {"promptTokenCount": 40 * len(payload), "candidatesTokenCount": 6 * len(payload)},
                "model_version": "fake-001", "block_reason": None, "model_requested": kw["model"], "latency_s": 0.1,
                "http_status": 200, "attempts": 1, "request_body": {"n": len(payload)}, "response_json": {}}


def cfg_for(tmp: Path, **gem) -> ReaderConfig:
    base = dict(batch_size=5, requests_per_minute=10_000, requests_per_day=10_000)
    base.update(gem)
    return ReaderConfig(scorer=ScorerConfig(gemini=GeminiScorerConfig(**base), scores_db_path=str(tmp / "scores.db")))
