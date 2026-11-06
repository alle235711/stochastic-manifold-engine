"""EDGAR poller: user agent on every request, rate limit, pagination, refusals, disabled while unset."""
# flake8: noqa: E501

import asyncio
import json

import httpx
import pytest
from reader_helpers import ATOM_FEED, COMPANY_TICKERS, UA, FakeClock, FakeSleep, run_until

from reader.archiver.common import MinIntervalLimiter
from reader.archiver.edgar import EdgarSource
from reader.archiver.store import NewsStore
from reader.config import EdgarConfig

EMPTY_FEED = '<feed xmlns="http://www.w3.org/2005/Atom"></feed>'


def make(tmp_path, handler, cfg=None):
    store = NewsStore(tmp_path / "e.db")
    seen = []

    def respond(request):
        seen.append(request)
        return handler(request)

    box = {}
    sleep = FakeSleep(lambda: box.get("stop"), block_over=30.0)
    src = EdgarSource(cfg or EdgarConfig(user_agent=UA), UA, store, clock=FakeClock(),
                      http_client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(respond)),
                      sleep=sleep, limiter=MinIntervalLimiter(0.25, now=lambda: 0.0, sleep=lambda s: asyncio.sleep(0)))
    return src, store, seen, sleep, box


def ok_handler(request):
    if request.url.path.endswith("company_tickers.json"):
        return httpx.Response(200, json=COMPANY_TICKERS)
    start = int(request.url.params.get("start", "0"))
    return httpx.Response(200, text=ATOM_FEED if start == 0 else EMPTY_FEED)


def run(src, box, cond):
    async def go():
        box["stop"] = asyncio.Event()
        await run_until(src.run, box["stop"], cond)
    asyncio.run(go())


def test_poll_stores_8k_with_acceptance_time_and_ticker(tmp_path):
    src, store, seen, sleep, box = make(tmp_path, ok_handler)
    run(src, box, lambda: store.count() == 2)
    row = store.get_item("sec_edgar_8k", "0001234567-26-000123:0001234567")
    assert row["source_timestamp"] == "2026-11-05T21:05:33.000000Z" and json.loads(row["symbols"]) == ["ACME"]
    assert row["origin"] == "edgar_poll"
    assert sleep.calls and sleep.calls[0] == 60.0                    # polls once a minute


def test_every_request_carries_the_user_agent_and_only_reads(tmp_path):
    src, store, seen, sleep, box = make(tmp_path, ok_handler)
    run(src, box, lambda: store.count() == 2)
    assert seen and all(r.headers["User-Agent"] == UA for r in seen)
    assert all(r.method == "GET" and r.url.host == "www.sec.gov" for r in seen)


def test_pagination_stops_at_the_first_page_without_new_items(tmp_path):
    src, store, seen, sleep, box = make(tmp_path, ok_handler)
    run(src, box, lambda: store.count() == 2)
    feed_calls = [r for r in seen if "browse-edgar" in str(r.url)]
    assert [r.url.params["start"] for r in feed_calls] == ["0", "100"]   # page 2 empty -> stop; no page 3


def test_second_poll_with_nothing_new_is_one_request(tmp_path):
    src, store, seen, sleep, box = make(tmp_path, ok_handler)
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: (seen.append(r), ok_handler(r))[1])) as c:
            src.stop = asyncio.Event()
            first = await src.poll_once(c)
            before = len(seen)
            second = await src.poll_once(c)
            return first, second, len(seen) - before
    first, second, extra = asyncio.run(go())
    assert first["new"] == 2 and second["new"] == 0 and extra == 1


@pytest.mark.parametrize("status", [403, 429, 503])
def test_refusals_back_off_and_do_not_crash(tmp_path, status):
    def handler(request):
        if request.url.path.endswith("company_tickers.json"):
            return httpx.Response(200, json=COMPANY_TICKERS)
        return httpx.Response(status, text="denied")
    src, store, seen, sleep, box = make(tmp_path, handler)
    run(src, box, lambda: len([e for e in store.recent_events("sec_edgar_8k", 50) if e["event"] == "poll_failed"]) >= 1)
    assert store.count() == 0
    assert sleep.calls[0] >= 30.0                                   # backed off at least the poll interval


def test_malformed_feed_is_a_failed_poll_not_a_crash(tmp_path):
    src, store, seen, sleep, box = make(tmp_path, lambda r: httpx.Response(200, json=COMPANY_TICKERS)
                                        if r.url.path.endswith("json") else httpx.Response(200, text="<html>oops"))
    run(src, box, lambda: [e for e in store.recent_events("sec_edgar_8k", 50) if e["event"] == "poll_failed"])
    assert store.count() == 0


def test_ticker_map_failure_degrades_to_empty_symbols(tmp_path):
    def handler(request):
        if request.url.path.endswith("company_tickers.json"):
            return httpx.Response(500, text="boom")
        return httpx.Response(200, text=ATOM_FEED if request.url.params.get("start") == "0" else EMPTY_FEED)
    src, store, seen, sleep, box = make(tmp_path, handler)
    run(src, box, lambda: store.count() == 2)
    assert json.loads(store.get_item("sec_edgar_8k", "0001234567-26-000123:0001234567")["symbols"]) == []


def test_limiter_never_exceeds_the_configured_rate():
    t = {"now": 0.0}
    waits = []

    async def fake_sleep(s):
        waits.append(s)
        t["now"] += s

    async def go():
        lim = MinIntervalLimiter(0.25, now=lambda: t["now"], sleep=fake_sleep)
        stamps = []
        for _ in range(10):
            await lim.wait()
            stamps.append(t["now"])
        return stamps
    stamps = asyncio.run(go())
    assert all(b - a >= 0.25 - 1e-9 for a, b in zip(stamps, stamps[1:]))      # <= 4 requests/second, well under SEC's 10


def test_config_floor_keeps_below_the_sec_limit():
    with pytest.raises(Exception):
        EdgarConfig(min_request_interval_s=0.05)                              # would allow > 10 req/s
    with pytest.raises(Exception):
        EdgarConfig(poll_interval_s=5.0)
