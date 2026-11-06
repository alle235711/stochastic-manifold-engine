"""Fakes shared by the Reader (R1) tests: no network, no real sleeping."""
# flake8: noqa: E501

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

import httpx

from reader.config import AlpacaConfig, EdgarConfig, ReaderConfig, Secrets

KEY = "PKTESTKEYID123456"
SECRET = "sEcReT-value-that-must-never-leak-0987"
UA = "Test Reader research@example.invalid"
T0 = datetime(2026, 11, 9, 14, 0, 0, tzinfo=timezone.utc)


class FakeClock:
    """Advances ``step`` seconds on every call: strictly increasing, deterministic."""

    def __init__(self, start: datetime = T0, step: float = 1.0):
        self.now, self.step = start, step

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=self.step)
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class FakeSleep:
    """Records requested sleeps. Short ones return at once; long ones (>= block_over) wait for ``stop``."""

    def __init__(self, stop_getter: Callable[[], Optional[asyncio.Event]], block_over: float = 100.0):
        self.calls: List[float] = []
        self._stop, self._block_over = stop_getter, block_over

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)
        if seconds >= self._block_over:
            stop = self._stop()
            if stop is not None:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=5)
                except asyncio.TimeoutError:
                    pass
                return
        await asyncio.sleep(0.001)


class FakeWS:
    def __init__(self, script: List[Any], sent: List[str]):
        self.script, self.sent = list(script), sent

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def send(self, data: str) -> None:
        self.sent.append(data)

    async def recv(self) -> str:
        if not self.script:
            await asyncio.Event().wait()  # idle forever (cancelled on stop)
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, (list, dict)):
            return json.dumps(item)
        return item


class ScriptedConnect:
    """``connect(url)`` -> next scripted session; raises scripted exceptions at connect time."""

    def __init__(self, sessions: List[Any]):
        self.sessions, self.urls, self.sent = list(sessions), [], []

    def __call__(self, url: str):
        self.urls.append(url)
        if not self.sessions:
            return FakeWS([], self.sent)
        s = self.sessions.pop(0)
        if isinstance(s, BaseException):
            raise s
        return FakeWS(s, self.sent)


HANDSHAKE = [[{"T": "success", "msg": "connected"}], [{"T": "success", "msg": "authenticated"}],
             [{"T": "subscription", "news": ["*"]}]]


def news_msg(i: int, headline: str = None, symbols=("AAPL",), created="2026-11-09T14:00:00Z", **extra) -> Dict[str, Any]:
    d = {"T": "n", "id": i, "headline": headline or f"Headline {i}", "summary": f"Summary {i}",
         "author": "Benzinga Newsdesk", "created_at": created, "updated_at": created,
         "url": f"https://example.invalid/n/{i}", "content": f"<p>body {i}</p>", "symbols": list(symbols),
         "source": "benzinga"}
    d.update(extra)
    return d


def rest_item(i: int, **kw) -> Dict[str, Any]:
    d = news_msg(i, **kw)
    d.pop("T")
    d["images"] = []
    return d


class FakeRest:
    """httpx MockTransport serving ``/v1beta1/news``; records requests."""

    def __init__(self, pages: Optional[List[Dict[str, Any]]] = None, handler: Optional[Callable] = None):
        self.pages, self.requests, self._handler = list(pages or []), [], handler

    def _respond(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self._handler:
            return self._handler(request)
        page = self.pages.pop(0) if self.pages else {"news": [], "next_page_token": None}
        return httpx.Response(200, json=page)

    def factory(self) -> Callable[[], httpx.AsyncClient]:
        return lambda: httpx.AsyncClient(transport=httpx.MockTransport(self._respond))


def alpaca_cfg(**over) -> AlpacaConfig:
    base = dict(safety_poll_interval_s=0.0, degraded_poll_interval_s=3600.0, first_run_lookback_minutes=0.0,
                backoff_base_s=1.0, backoff_max_s=60.0, auth_retry_s=900.0, rest_max_attempts=3)
    base.update(over)
    return AlpacaConfig(**base)


def reader_cfg(**over) -> ReaderConfig:
    return ReaderConfig(alpaca=over.pop("alpaca", alpaca_cfg()), edgar=over.pop("edgar", EdgarConfig()), **over)


def full_secrets(ua: Optional[str] = UA) -> Secrets:
    return Secrets(alpaca_key_id=KEY, alpaca_secret=SECRET, edgar_user_agent=ua)


async def run_until(run_coro_fn, stop: asyncio.Event, cond: Callable[[], bool], timeout: float = 5.0) -> None:
    """Run ``run_coro_fn(stop)`` until ``cond()`` holds (or timeout), then stop it cleanly."""
    task = asyncio.ensure_future(run_coro_fn(stop))
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end and not cond() and not task.done():
        await asyncio.sleep(0.005)
    stop.set()
    await asyncio.wait_for(task, timeout=5)
    assert cond(), "condition not reached before the timeout"


ATOM_FEED = """<?xml version="1.0" encoding="ISO-8859-1" ?>
<feed xmlns="http://www.w3.org/2005/Atom">
 <title>Latest Filings</title>
 <entry>
  <title>8-K - ACME CORP (0001234567) (Filer)</title>
  <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/1234567/000123456726000123/0001234567-26-000123-index.htm"/>
  <summary type="html">&lt;b&gt;Filed:&lt;/b&gt; 2026-11-05 &lt;b&gt;AccNo:&lt;/b&gt; 0001234567-26-000123 &lt;b&gt;Size:&lt;/b&gt; 12 KB</summary>
  <updated>2026-11-05T16:05:33-05:00</updated>
  <category scheme="https://www.sec.gov/" label="form type" term="8-K"/>
  <id>urn:tag:sec.gov,2008:accession-number=0001234567-26-000123</id>
 </entry>
 <entry>
  <title>8-K - BETA INC (0000987654) (Filer)</title>
  <link rel="alternate" type="text/html" href="https://www.sec.gov/Archives/edgar/data/987654/000098765426000009/0000987654-26-000009-index.htm"/>
  <summary type="html">&lt;b&gt;Filed:&lt;/b&gt; 2026-07-01 &lt;b&gt;AccNo:&lt;/b&gt; 0000987654-26-000009</summary>
  <updated>2026-07-01T09:15:00-04:00</updated>
  <category scheme="https://www.sec.gov/" label="form type" term="8-K"/>
  <id>urn:tag:sec.gov,2008:accession-number=0000987654-26-000009</id>
 </entry>
 <entry>
  <title>8-K - NO ID CO (0000000001) (Filer)</title>
  <updated>2026-07-01T09:15:00-04:00</updated>
  <id>urn:tag:sec.gov,2008:something-else</id>
 </entry>
</feed>"""

COMPANY_TICKERS = {"0": {"cik_str": 1234567, "ticker": "ACME", "title": "ACME CORP"},
                   "1": {"cik_str": 987654, "ticker": "BETA", "title": "BETA INC"}}
