"""reader.history.news: paginated, resumable, rate-limited, idempotent historical load (no network)."""
# flake8: noqa: E501
import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from reader.archiver.common import MinIntervalLimiter
from reader.archiver.store import NewsStore
from reader.config import HistoryConfig, ReaderConfig
from reader.history import news as hn
from reader_helpers import FakeRest, KEY, SECRET, alpaca_cfg, rest_item

UTC = timezone.utc
D = lambda s: datetime.fromisoformat(s).replace(tzinfo=UTC)   # noqa: E731


def cfg(**hist):
    base = dict(requests_per_minute=190.0, chunk_hours=24.0, min_chunk_minutes=30.0)
    base.update(hist)
    return ReaderConfig(alpaca=alpaca_cfg(rest_page_limit=2, rest_max_pages=50), history=HistoryConfig(**base))


async def nosleep(_s):
    return None


def loader(store, rest, c=None, **kw):
    c = c or cfg()
    return hn.HistoryNewsLoader(c, KEY, SECRET, store, http_client_factory=rest.factory(), sleep=nosleep,
                                limiter=MinIntervalLimiter(0.0), **kw)


def day_pages_handler(per_day):
    """Serve ``per_day[date] -> list of items`` in pages of 2 (the configured limit), honouring start/end/page_token."""
    seen = []

    def handler(request: httpx.Request):
        q = request.url.params
        seen.append(dict(q))
        start, end = q["start"], q["end"]
        items = [i for d, its in sorted(per_day.items()) for i in its if start <= i["created_at"] < end]
        offset = int(q.get("page_token", "0"))
        page = items[offset:offset + 2]
        nxt = str(offset + 2) if offset + 2 < len(items) else None
        return httpx.Response(200, json={"news": page, "next_page_token": nxt})
    return handler, seen


def mk(i, day, **kw):
    return rest_item(i, created=f"{day}T15:00:{i % 60:02d}Z", **kw)


# ------------------------------------------------------------------------------ planning
def test_chunks_are_aligned_to_utc_days_and_cover_the_range_exactly():
    ch = hn.plan_chunks(D("2025-07-01T00:00:00"), D("2025-07-04T00:00:00"), 24)
    assert [(a.day, b.day) for a, b in ch] == [(1, 2), (2, 3), (3, 4)]
    ch = hn.plan_chunks(D("2025-07-01T05:00:00"), D("2025-07-02T03:00:00"), 24)
    assert ch[0][1] == D("2025-07-02T00:00:00") and ch[-1][1] == D("2025-07-02T03:00:00")
    assert hn.plan_chunks(D("2025-07-02T00:00:00"), D("2025-07-01T00:00:00"), 24) == []
    sub = hn.plan_chunks(D("2025-07-01T00:00:00"), D("2025-07-01T12:00:00"), 5)
    assert sub[0][0] == D("2025-07-01T00:00:00") and sub[-1][1] == D("2025-07-01T12:00:00")
    assert all(a[1] == b[0] for a, b in zip(sub, sub[1:]))


def test_interval_merge_and_coverage():
    a, b, c = D("2025-07-01T00:00:00"), D("2025-07-02T00:00:00"), D("2025-07-03T00:00:00")
    assert hn.merge_intervals([(b, c), (a, b)]) == [(a, c)]
    assert hn.covered((a, b), [(a, c)]) and not hn.covered((a, c), [(a, b)])


def test_utc_range_end_day_is_inclusive():
    s, e = hn.utc_range("2025-07-01", "2025-07-31")
    assert s == D("2025-07-01T00:00:00") and e == D("2025-08-01T00:00:00")


# ------------------------------------------------------------------------------ pagination + origin
def test_pagination_follows_next_page_token_and_marks_the_origin(tmp_path):
    store = NewsStore(tmp_path / "n.db")
    handler, seen = day_pages_handler({"2025-07-01": [mk(i, "2025-07-01") for i in range(1, 6)]})
    rep = asyncio.run(loader(store, FakeRest(handler=handler)).load(D("2025-07-01T00:00:00"), D("2025-07-02T00:00:00")))
    assert rep.complete and rep.fetched == 5 and rep.new_items == 5 and rep.requests == 3      # 2+2+1 in pages of 2
    assert [q.get("page_token") for q in seen] == [None, "2", "4"]
    rows = store.raw_connection().execute("SELECT DISTINCT origin FROM news_raw").fetchall()
    assert [r["origin"] for r in rows] == ["historical_rest"]
    assert seen[0]["sort"] == "asc" and seen[0]["limit"] == "2"


def test_the_article_body_is_not_requested_by_default(tmp_path):
    store = NewsStore(tmp_path / "n.db")
    handler, seen = day_pages_handler({})
    asyncio.run(loader(store, FakeRest(handler=handler)).load(D("2025-07-01T00:00:00"), D("2025-07-02T00:00:00")))
    assert seen[0]["include_content"] == "false"
    handler, seen = day_pages_handler({})
    c = cfg(news_include_content=True)
    asyncio.run(loader(store, FakeRest(handler=handler), c).load(D("2025-07-02T00:00:00"), D("2025-07-03T00:00:00")))
    assert seen[0]["include_content"] == "true"


# ------------------------------------------------------------------------------ resume + idempotence
def test_a_finished_load_is_skipped_on_rerun_and_adds_nothing(tmp_path):
    store = NewsStore(tmp_path / "n.db")
    per_day = {f"2025-07-0{d}": [mk(d * 10 + i, f"2025-07-0{d}") for i in range(3)] for d in (1, 2, 3)}
    handler, seen = day_pages_handler(per_day)
    a, b = D("2025-07-01T00:00:00"), D("2025-07-04T00:00:00")
    rep1 = asyncio.run(loader(store, FakeRest(handler=handler)).load(a, b))
    n_req = len(seen)
    assert rep1.chunks_loaded == 3 and rep1.new_items == 9
    rep2 = asyncio.run(loader(store, FakeRest(handler=handler)).load(a, b))
    assert rep2.chunks_loaded == 0 and rep2.chunks_skipped_done == 3 and rep2.requests == 0 and len(seen) == n_req
    assert store.count("news_raw") == 9


def test_an_interrupted_load_resumes_at_the_first_missing_chunk(tmp_path):
    store = NewsStore(tmp_path / "n.db")
    per_day = {f"2025-07-0{d}": [mk(d * 10 + i, f"2025-07-0{d}") for i in range(2)] for d in (1, 2, 3)}
    inner, seen = day_pages_handler(per_day)
    boom = {"on": True}

    def handler(request):
        if boom["on"] and request.url.params["start"].startswith("2025-07-02"):
            return httpx.Response(500, json={})
        return inner(request)
    c = cfg()
    c = c.model_copy(update={"alpaca": alpaca_cfg(rest_page_limit=2, rest_max_pages=50, rest_max_attempts=1)})
    a, b = D("2025-07-01T00:00:00"), D("2025-07-04T00:00:00")
    rep = asyncio.run(loader(store, FakeRest(handler=handler), c).load(a, b, max_consecutive_failures=1))
    assert rep.chunks_loaded == 1 and rep.chunks_failed == 1 and rep.aborted and not rep.complete
    assert store.count("news_raw") == 2                       # day 1 only
    boom["on"] = False
    n_before = len(seen)
    rep = asyncio.run(loader(store, FakeRest(handler=handler), c).load(a, b))
    assert rep.complete and rep.chunks_skipped_done == 1 and rep.chunks_loaded == 2
    assert store.count("news_raw") == 6
    assert all(not q["start"].startswith("2025-07-01") for q in seen[n_before:])      # day 1 not refetched


def test_loading_the_same_items_by_other_means_is_idempotent_and_keeps_the_first_origin(tmp_path):
    from reader.archiver.alpaca_news import parse_alpaca_item
    store = NewsStore(tmp_path / "n.db")
    live = parse_alpaca_item(rest_item(7, created="2025-07-01T15:00:07Z"), receive_ts="2025-07-01T15:00:08.000000Z",
                             origin="stream")
    assert store.insert_news(live) == "inserted"
    handler, _ = day_pages_handler({"2025-07-01": [mk(7, "2025-07-01"), mk(8, "2025-07-01")]})
    rep = asyncio.run(loader(store, FakeRest(handler=handler)).load(D("2025-07-01T00:00:00"), D("2025-07-02T00:00:00")))
    assert rep.fetched == 2 and rep.new_items == 1            # item 7 is a duplicate even though no body was fetched
    r = store.get_item("alpaca_news", "7")
    assert r["origin"] == "stream" and r["receive_timestamp"] == "2025-07-01T15:00:08.000000Z"
    assert store.get_item("alpaca_news", "8")["origin"] == "historical_rest"
    assert store.count("news_revisions") == 0


# ------------------------------------------------------------------------------ latency semantics
def test_historical_rows_are_never_a_latency_sample(tmp_path):
    from reader.archiver.alpaca_news import parse_alpaca_item
    store = NewsStore(tmp_path / "n.db")
    store.insert_news(parse_alpaca_item(rest_item(1, created="2026-11-09T15:00:00Z"),
                                        receive_ts="2026-11-09T15:00:02.000000Z", origin="stream"))
    handler, _ = day_pages_handler({"2025-07-01": [mk(2, "2025-07-01")]})
    asyncio.run(loader(store, FakeRest(handler=handler)).load(D("2025-07-01T00:00:00"), D("2025-07-02T00:00:00")))
    assert store.count("news_raw") == 2
    samples = store.latency_samples("alpaca_news")
    assert len(samples) == 1 and samples[0][0].startswith("2026-11-09")
    assert "historical_rest" not in hn.__dict__.get("RECEIVE_IS_LATENCY", ())
    from reader.archiver.store import RECEIVE_IS_LATENCY
    assert "historical_rest" not in RECEIVE_IS_LATENCY and "rest_backfill" not in RECEIVE_IS_LATENCY


# ------------------------------------------------------------------------------ rate limit
def test_requests_are_spaced_by_the_limiter_and_counted(tmp_path):
    store = NewsStore(tmp_path / "n.db")
    handler, _ = day_pages_handler({"2025-07-01": [mk(i, "2025-07-01") for i in range(1, 6)]})
    clock = {"t": 0.0}
    waits = []

    async def sleep(s):
        waits.append(s)
        clock["t"] += s
    lim = MinIntervalLimiter(0.5, now=lambda: clock["t"], sleep=sleep)
    ld = hn.HistoryNewsLoader(cfg(), KEY, SECRET, store, http_client_factory=FakeRest(handler=handler).factory(),
                              sleep=nosleep, limiter=lim)
    rep = asyncio.run(ld.load(D("2025-07-01T00:00:00"), D("2025-07-02T00:00:00")))
    assert rep.requests == 3 and waits == [0.5, 0.5]           # three requests, two enforced gaps of 0.5 s


def test_default_rate_is_well_under_the_quoted_limit_and_bounded_by_config():
    assert HistoryConfig().requests_per_minute <= 100 < 200
    with pytest.raises(Exception):
        HistoryConfig(requests_per_minute=250.0)


# ------------------------------------------------------------------------------ splitting + failures
def test_a_chunk_that_hits_the_page_cap_is_split_until_it_fits(tmp_path):
    store = NewsStore(tmp_path / "n.db")
    items = [rest_item(i, created=f"2025-07-01T{h:02d}:30:00Z") for i, h in enumerate(range(0, 24), start=1)]
    per_day = {"2025-07-01": items}
    inner, seen = day_pages_handler(per_day)
    c = ReaderConfig(alpaca=alpaca_cfg(rest_page_limit=2, rest_max_pages=2),
                     history=HistoryConfig(requests_per_minute=190.0, chunk_hours=24.0, min_chunk_minutes=30.0))
    rep = asyncio.run(loader(store, FakeRest(handler=inner), c).load(D("2025-07-01T00:00:00"), D("2025-07-02T00:00:00")))
    assert rep.chunks_split >= 1 and rep.complete and store.count("news_raw") == 24
    leaves = store.history_done_ranges("alpaca_news")
    assert len(leaves) > 1 and leaves[0][0].startswith("2025-07-01T00:00:00")


def test_a_chunk_that_cannot_be_split_further_is_recorded_truncated(tmp_path):
    store = NewsStore(tmp_path / "n.db")
    items = [rest_item(i, created="2025-07-01T10:00:00Z") for i in range(1, 30)]
    inner, _ = day_pages_handler({"2025-07-01": items})
    c = ReaderConfig(alpaca=alpaca_cfg(rest_page_limit=2, rest_max_pages=1),
                     history=HistoryConfig(requests_per_minute=190.0, chunk_hours=1.0, min_chunk_minutes=30.0))
    rep = asyncio.run(loader(store, FakeRest(handler=inner), c).load(D("2025-07-01T10:00:00"), D("2025-07-01T11:00:00")))
    assert rep.chunks_truncated >= 1 and not rep.complete
    st = [r["status"] for r in store.raw_connection().execute("SELECT status FROM history_progress")]
    assert "truncated" in st and "done" not in st
    assert store.history_done_ranges("alpaca_news") == []         # a truncated chunk is NOT resumable-as-done


def test_authentication_failure_aborts_without_recording_the_chunk(tmp_path):
    store = NewsStore(tmp_path / "n.db")
    rep = asyncio.run(loader(store, FakeRest(handler=lambda r: httpx.Response(401, json={}))).load(
        D("2025-07-01T00:00:00"), D("2025-07-04T00:00:00")))
    assert rep.aborted and "authentication" in rep.aborted and rep.chunks_loaded == 0
    assert store.raw_connection().execute("SELECT COUNT(*) FROM history_progress").fetchone()[0] == 0


def test_the_key_never_reaches_the_store(tmp_path):
    store = NewsStore(tmp_path / "n.db")
    handler, _ = day_pages_handler({"2025-07-01": [mk(1, "2025-07-01")]})
    asyncio.run(loader(store, FakeRest(handler=handler)).load(D("2025-07-01T00:00:00"), D("2025-07-02T00:00:00")))
    blob = bytes(sqlite3.connect(str(tmp_path / "n.db")).serialize())
    assert KEY.encode() not in blob and SECRET.encode() not in blob


# ------------------------------------------------------------------------------ store schema v2
V1_NEWS_RAW = """
CREATE TABLE news_raw (
    id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, source_id TEXT NOT NULL,
    source_timestamp TEXT, source_updated_timestamp TEXT,
    ts_status TEXT NOT NULL CHECK (ts_status IN ('ok','missing','invalid','naive')),
    receive_timestamp TEXT NOT NULL,
    origin TEXT NOT NULL CHECK (origin IN ('stream','rest_backfill','rest_poll','edgar_poll')),
    symbols TEXT NOT NULL, headline TEXT, summary TEXT, url TEXT, raw_json TEXT NOT NULL, content_hash TEXT NOT NULL,
    UNIQUE (source, source_id));
CREATE INDEX ix_news_raw_src_ts ON news_raw (source, source_timestamp);
CREATE INDEX ix_news_raw_src_rx ON news_raw (source, receive_timestamp);
CREATE TRIGGER news_raw_no_update BEFORE UPDATE ON news_raw BEGIN SELECT RAISE(ABORT, 'news_raw is append-only'); END;
CREATE TRIGGER news_raw_no_delete BEFORE DELETE ON news_raw BEGIN SELECT RAISE(ABORT, 'news_raw is append-only'); END;
CREATE TABLE schema_info (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO schema_info VALUES ('schema_version', '1');
"""


def test_a_v1_database_is_migrated_in_place_keeping_rows_ids_and_triggers(tmp_path):
    p = tmp_path / "old.db"
    con = sqlite3.connect(p)
    con.executescript(V1_NEWS_RAW)
    for i in (1, 2, 3):
        con.execute("INSERT INTO news_raw (source, source_id, source_timestamp, ts_status, receive_timestamp, origin, "
                    "symbols, headline, raw_json, content_hash) VALUES ('alpaca_news', ?, '2026-11-09T15:00:00.000000Z', "
                    "'ok', '2026-11-09T15:00:01.000000Z', 'stream', '[\"AAPL\"]', 'h', '{}', 'x')", (str(i),))
    con.commit()
    con.close()
    store = NewsStore(p)
    assert store.count("news_raw") == 3
    assert [r["id"] for r in store.raw_connection().execute("SELECT id FROM news_raw ORDER BY id")] == [1, 2, 3]
    assert store.raw_connection().execute("SELECT value FROM schema_info WHERE key='schema_version'").fetchone()[0] == "2"
    assert all(store.triggers_present().values())
    from reader.archiver.alpaca_news import parse_alpaca_item
    assert store.insert_news(parse_alpaca_item(rest_item(9), receive_ts="2026-11-10T00:00:00.000000Z",
                                               origin="historical_rest")) == "inserted"
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.raw_connection().execute("DELETE FROM news_raw")
    NewsStore(p).close()                                       # second open: nothing to migrate, no error
    assert NewsStore(p).count("news_raw") == 4


def test_history_progress_is_append_only(tmp_path):
    store = NewsStore(tmp_path / "n.db")
    store.record_history_chunk(source="alpaca_news", range_start="a", range_end="b", status="done", fetched=1,
                              new_items=1, requests=1, started_utc="x", finished_utc="y")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.raw_connection().execute("UPDATE history_progress SET status='failed'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.raw_connection().execute("DELETE FROM history_progress")
