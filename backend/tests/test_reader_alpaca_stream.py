"""Alpaca stream + REST with fakes: handshake, reconnect -> backfill -> gap event, auth failure, backoff."""
# flake8: noqa: E501

import asyncio
import json
import logging

import httpx
from reader_helpers import (HANDSHAKE, KEY, SECRET, FakeClock, FakeRest, FakeSleep, ScriptedConnect, alpaca_cfg,
                            news_msg, rest_item, run_until)
from websockets.exceptions import ConnectionClosedError

from reader.archiver.alpaca_news import AlpacaNewsSource, StreamAuthFailed
from reader.archiver.store import NewsStore
from reader.timeutil import parse_utc


def make(tmp_path, sessions, rest=None, cfg=None, clock=None, rng=lambda: 1.0):
    store = NewsStore(tmp_path / "n.db")
    stop_box = {}
    sleep = FakeSleep(lambda: stop_box.get("stop"))
    conn = ScriptedConnect(sessions)
    rest = rest or FakeRest()
    src = AlpacaNewsSource(cfg or alpaca_cfg(), KEY, SECRET, store, clock=clock or FakeClock(), connect=conn,
                           http_client_factory=rest.factory(), sleep=sleep, rng=rng)
    return src, store, conn, rest, sleep, stop_box


def run(src, stop_box, cond, timeout=5.0):
    async def go():
        stop = asyncio.Event()
        stop_box["stop"] = stop
        await run_until(src.run, stop, cond, timeout)
    asyncio.run(go())


def events(store, kind=None):
    ev = store.recent_events("alpaca_news", 200)[::-1]
    return [e for e in ev if kind is None or e["event"] == kind]


def test_handshake_then_news_is_stored_with_the_receive_clock(tmp_path):
    msg = news_msg(1, created="2026-11-09T13:59:00Z")
    src, store, conn, _, _, box = make(tmp_path, [HANDSHAKE + [[msg]]])
    run(src, box, lambda: store.count() == 1)
    row = store.get_item("alpaca_news", "1")
    assert row["origin"] == "stream" and row["source_timestamp"] == "2026-11-09T13:59:00.000000Z"
    assert parse_utc(row["receive_timestamp"]) > parse_utc(row["source_timestamp"])   # our clock, not the source's
    sent = [json.loads(s) for s in conn.sent]
    assert sent[0] == {"action": "auth", "key": KEY, "secret": SECRET}
    assert sent[1] == {"action": "subscribe", "news": ["*"]}
    assert [e["event"] for e in events(store)][:4] == ["start", "connect", "connected", "authenticated"]
    assert conn.urls == ["wss://stream.data.alpaca.markets/v1beta1/news"]


def test_reconnect_backfills_the_gap_and_records_a_gap_event(tmp_path):
    session1 = HANDSHAKE + [[news_msg(1, created="2026-11-09T14:00:00Z")], ConnectionClosedError(None, None)]
    session2 = HANDSHAKE + [[news_msg(3, created="2026-11-09T14:09:00Z")]]
    rest = FakeRest(pages=[{"news": [rest_item(1, created="2026-11-09T14:00:00Z"),
                                     rest_item(2, created="2026-11-09T14:05:00Z")], "next_page_token": None}])
    src, store, conn, rest, sleep, box = make(tmp_path, [session1, session2], rest=rest)
    run(src, box, lambda: store.count() == 3 and store.recent_gaps())
    ids = sorted(r["source_id"] for r in store.iter_raw())
    assert ids == ["1", "2", "3"]                                   # item 2 was missed by the stream
    assert store.get_item("alpaca_news", "2")["origin"] == "rest_backfill"
    assert store.get_item("alpaca_news", "1")["origin"] == "stream"  # first receipt kept
    gap = store.recent_gaps()[0]
    assert gap["reason"] == "reconnect" and gap["status"] == "filled"
    assert (gap["fetched"], gap["new_items"]) == (2, 1)             # 1 duplicate, 1 genuinely recovered
    assert parse_utc(gap["gap_start_utc"]) < parse_utc(gap["gap_end_utc"])
    kinds = [e["event"] for e in events(store)]
    for k in ("disconnect", "backoff", "backfill_start", "backfill_done"):
        assert k in kinds
    # the REST request is a plain read of the news endpoint
    assert all(r.method == "GET" and r.url.path == "/v1beta1/news" for r in rest.requests)
    q = rest.requests[0].url.params
    assert q["sort"] == "asc" and q["limit"] == "50" and q["start"] < q["end"]
    assert rest.requests[0].headers["APCA-API-KEY-ID"] == KEY


def test_backfill_window_starts_before_the_last_sign_of_life(tmp_path):
    src, store, *_ = make(tmp_path, [])
    now = parse_utc("2026-11-09T15:00:00Z")
    assert src.gap_window(now) == (None, "first_run", False)                       # lookback 0 on a fresh DB
    src2, store2, *_ = make(tmp_path, [], cfg=alpaca_cfg(first_run_lookback_minutes=60))
    assert src2.gap_window(now)[0] == parse_utc("2026-11-09T14:00:00Z")
    store.record_event("2026-11-09T14:30:00.000000Z", "alpaca_news", "alive")
    start, reason, truncated = src.gap_window(now)
    assert reason == "reconnect" and not truncated and start == parse_utc("2026-11-09T14:25:00Z")   # minus 300 s overlap
    store.record_event("2026-11-01T00:00:00.000000Z", "alpaca_news", "alive")
    far = parse_utc("2026-11-20T00:00:00Z")
    start, _, truncated = src.gap_window(far)
    assert truncated is True and start == far - __import__("datetime").timedelta(hours=72)


def test_rest_pagination_and_429_retry_after(tmp_path):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "7"}, json={})
        token = request.url.params.get("page_token")
        if token is None:
            return httpx.Response(200, json={"news": [rest_item(1), rest_item(2)], "next_page_token": "p2"})
        return httpx.Response(200, json={"news": [rest_item(3)], "next_page_token": None})

    src, store, conn, rest, sleep, box = make(tmp_path, [], rest=FakeRest(handler=handler))
    box["stop"] = asyncio.Event()
    src.stop = box["stop"]
    res = asyncio.run(src.backfill_range(parse_utc("2026-11-09T00:00:00Z"), parse_utc("2026-11-09T23:59:59Z")))
    assert (res.fetched, res.new_items, res.pages, res.complete) == (3, 3, 2, True)
    assert 7.0 in sleep.calls                                       # Retry-After honoured
    assert rest.requests[2].url.params["page_token"] == "p2"


def test_rest_failure_is_reported_not_raised_and_keeps_stored_items(tmp_path):
    state = {"n": 0}

    def handler(request):
        state["n"] += 1
        if state["n"] == 1:
            return httpx.Response(200, json={"news": [rest_item(1)], "next_page_token": "p2"})
        return httpx.Response(503, json={})

    src, store, *_ , box = make(tmp_path, [], rest=FakeRest(handler=handler))
    src.stop = box["stop"] = asyncio.Event()
    res = asyncio.run(src.backfill_range(parse_utc("2026-11-09T00:00:00Z"), parse_utc("2026-11-09T01:00:00Z")))
    assert res.complete is False and res.status == "partial" and "REST failed" in res.error
    assert store.count() == 1                                       # page 1 survived


def test_rest_401_is_an_auth_failure_without_retries(tmp_path):
    rest = FakeRest(handler=lambda r: httpx.Response(401, json={"message": "forbidden"}))
    src, store, conn, rest, sleep, box = make(tmp_path, [], rest=rest)
    src.stop = box["stop"] = asyncio.Event()
    res = asyncio.run(src.backfill_range(parse_utc("2026-11-09T00:00:00Z"), parse_utc("2026-11-09T01:00:00Z")))
    assert res.complete is False and res.error.startswith("auth") and len(rest.requests) == 1


def test_auth_failure_waits_long_and_never_crashes_and_never_leaks(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    from reader.config import install_redaction, uninstall_redaction
    from reader_helpers import full_secrets
    flt = install_redaction(full_secrets())
    try:
        err = [{"T": "error", "code": 402, "msg": f"auth failed for key {KEY} secret {SECRET}"}]
        src, store, conn, rest, sleep, box = make(tmp_path, [[[{"T": "success", "msg": "connected"}], err]])
        store.redact = flt.scrub
        run(src, box, lambda: 900.0 in sleep.calls)
        kinds = [e["event"] for e in events(store)]
        assert "auth_failed" in kinds and "backoff" in kinds
        dump = json.dumps(store.recent_events(None, 200)) + caplog.text
        assert KEY not in dump and SECRET not in dump
    finally:
        uninstall_redaction()


def test_connection_limit_backs_off_exponentially_up_to_the_cap(tmp_path):
    limit = [{"T": "error", "code": 406, "msg": "connection limit exceeded"}]
    sessions = [HANDSHAKE[:1] + [limit] for _ in range(9)]
    src, store, conn, rest, sleep, box = make(tmp_path, sessions, cfg=alpaca_cfg(backoff_max_s=60.0))
    run(src, box, lambda: len(conn.urls) >= 8)
    delays = [e["detail"]["seconds"] for e in events(store, "backoff")]
    assert delays[:6] == [2.0, 4.0, 8.0, 16.0, 32.0, 60.0] and max(delays) <= 60.0


def test_stable_connection_resets_the_backoff(tmp_path):
    cfg = alpaca_cfg(stable_after_s=0.0)
    sessions = [HANDSHAKE + [ConnectionClosedError(None, None)] for _ in range(3)]
    src, store, conn, rest, sleep, box = make(tmp_path, sessions, cfg=cfg)
    run(src, box, lambda: len(events(store, "backoff")) >= 3)
    assert {e["detail"]["attempt"] for e in events(store, "backoff")} == {0}


def test_bad_frames_and_unparseable_items_do_not_stop_the_stream(tmp_path):
    frames = HANDSHAKE + ["{not json", [{"T": "n", "headline": "no id"}], [news_msg(7)], "[1, 2]"]
    src, store, *_ , box = make(tmp_path, [frames])
    run(src, box, lambda: store.count() == 1 and events(store, "unparseable_item") and events(store, "bad_frame"))
    assert store.has_item("alpaca_news", "7")


def test_connect_errors_are_retried_not_fatal(tmp_path):
    src, store, conn, rest, sleep, box = make(tmp_path, [OSError("network down"), HANDSHAKE + [[news_msg(1)]]])
    run(src, box, lambda: store.count() == 1)
    assert any("OSError" in e["detail"].get("reason", "") for e in events(store, "disconnect"))


def test_safety_poll_runs_while_the_stream_is_down_and_flags_missed_items(tmp_path):
    rest = FakeRest(pages=[{"news": [rest_item(1), rest_item(2)], "next_page_token": None}])
    cfg = alpaca_cfg(degraded_poll_interval_s=5.0, auth_retry_s=900.0)
    err = [{"T": "error", "code": 409, "msg": "insufficient subscription"}]
    src, store, conn, rest, sleep, box = make(tmp_path, [HANDSHAKE[:1] + [err]], rest=rest, cfg=cfg)
    run(src, box, lambda: store.count() == 2 and any(g["reason"] == "safety_poll_found_missing"
                                                     for g in store.recent_gaps()))
    assert {r["origin"] for r in store.iter_raw()} == {"rest_poll"}
    assert "no_access" in [e["event"] for e in events(store)]
    assert "poll_ok" in [e["event"] for e in events(store)]


def test_stop_is_prompt_and_logs_a_stop_event(tmp_path):
    src, store, conn, rest, sleep, box = make(tmp_path, [HANDSHAKE])
    run(src, box, lambda: events(store, "subscribed"))
    kinds = [e["event"] for e in events(store)]
    assert kinds[-1] == "stop" and "stop_requested" in kinds


def test_streamauthfailed_is_importable():
    assert issubclass(StreamAuthFailed, Exception)
