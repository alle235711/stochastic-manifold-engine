"""Append-only store: dedup idempotence, revisions, triggers, WAL."""

import sqlite3

import pytest
from reader_helpers import news_msg, rest_item

from reader.archiver.alpaca_news import parse_alpaca_item
from reader.archiver.store import NewsStore

RX = "2026-11-09T14:00:05.000000Z"


def rec(msg, origin="stream", rx=RX):
    return parse_alpaca_item(msg, receive_ts=rx, origin=origin)


@pytest.fixture
def store(tmp_path):
    s = NewsStore(tmp_path / "n.db")
    yield s
    s.close()


def test_insert_is_idempotent_and_keeps_the_first_receive_time(store):
    assert store.insert_news(rec(news_msg(1), rx="2026-11-09T14:00:05.000000Z")) == "inserted"
    assert store.insert_news(rec(news_msg(1), rx="2026-11-09T14:09:00.000000Z", origin="rest_poll")) == "duplicate"
    assert store.count() == 1
    row = store.get_item("alpaca_news", "1")
    assert row["receive_timestamp"] == "2026-11-09T14:00:05.000000Z" and row["origin"] == "stream"


def test_rest_copy_of_a_stream_item_is_a_duplicate_not_a_revision(store):
    store.insert_news(rec(news_msg(1)))
    assert store.insert_news(rec(rest_item(1), origin="rest_backfill")) == "duplicate"
    assert store.count("news_revisions") == 0


def test_edited_item_goes_to_revisions_and_the_original_is_untouched(store):
    store.insert_news(rec(news_msg(1, headline="first")))
    assert store.insert_news(rec(news_msg(1, headline="second", updated_at="2026-11-09T15:00:00Z"))) == "revision"
    assert store.insert_news(rec(news_msg(1, headline="second", updated_at="2026-11-09T15:00:00Z"))) == "revision_seen"
    assert store.count() == 1 and store.count("news_revisions") == 1
    assert store.get_item("alpaca_news", "1")["headline"] == "first"


def test_same_id_in_different_sources_is_two_items(store):
    a = rec(news_msg(1))
    b = a.__class__(**{**a.__dict__, "source": "sec_edgar_8k"})
    assert store.insert_news(a) == "inserted" and store.insert_news(b) == "inserted"


@pytest.mark.parametrize("table", ["news_raw", "news_revisions", "connection_events", "gaps"])
def test_update_and_delete_are_aborted_by_triggers(store, table):
    store.insert_news(rec(news_msg(1)))
    store.insert_news(rec(news_msg(1, headline="x", updated_at="2026-11-09T15:00:00Z")))
    store.record_event(RX, "alpaca_news", "start")
    store.record_gap(source="alpaca_news", gap_start_utc=RX, gap_end_utc=RX, detected_utc=RX, reason="r",
                     status="filled", fetched=0, new_items=0)
    con = store.raw_connection()
    col = {"news_raw": "headline", "news_revisions": "headline", "connection_events": "event", "gaps": "reason"}[table]
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        con.execute(f"UPDATE {table} SET {col}='tampered'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        con.execute(f"DELETE FROM {table}")
    assert all(store.triggers_present().values())


def test_wal_and_persistence_across_reopen(tmp_path):
    path = tmp_path / "x.db"
    s = NewsStore(path)
    assert s.raw_connection().execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    s.insert_news(rec(news_msg(1)))
    s.close()
    s2 = NewsStore(path)
    assert s2.count() == 1 and s2.has_item("alpaca_news", "1")
    s2.close()


def test_readonly_open_cannot_write_and_does_not_create(tmp_path):
    path = tmp_path / "ro.db"
    NewsStore(path).close()
    ro = NewsStore(path, readonly=True)
    with pytest.raises(sqlite3.OperationalError):
        ro.insert_news(rec(news_msg(1)))
    with pytest.raises(sqlite3.OperationalError):
        NewsStore(tmp_path / "missing.db", readonly=True)
    assert not (tmp_path / "missing.db").exists()


def test_insert_many_counts_outcomes(store):
    c = store.insert_many([rec(news_msg(1)), rec(news_msg(2)), rec(news_msg(1))])
    assert (c.inserted, c.duplicate, c.revision, c.errors) == (2, 1, 0, 0)


def test_last_activity_is_the_latest_sign_of_life(store):
    assert store.last_activity("alpaca_news") is None
    store.record_event("2026-11-09T10:00:00.000000Z", "alpaca_news", "alive")
    assert store.last_activity("alpaca_news") == "2026-11-09T10:00:00.000000Z"
    store.insert_news(rec(news_msg(1), rx="2026-11-09T11:00:00.000000Z"))
    assert store.last_activity("alpaca_news") == "2026-11-09T11:00:00.000000Z"
    # a REST-recovered item is not proof that the STREAM was alive
    store.insert_news(rec(news_msg(2), origin="rest_poll", rx="2026-11-09T12:00:00.000000Z"))
    assert store.last_activity("alpaca_news") == "2026-11-09T11:00:00.000000Z"


def test_event_and_gap_details_round_trip(store):
    store.record_event(RX, "alpaca_news", "backoff", {"seconds": 2.0})
    assert store.recent_events("alpaca_news")[0]["detail"] == {"seconds": 2.0}
    store.record_gap(source="alpaca_news", gap_start_utc=RX, gap_end_utc=RX, detected_utc=RX, reason="reconnect",
                     status="filled", fetched=3, new_items=1, detail={"pages": 1})
    g = store.recent_gaps()[0]
    assert (g["fetched"], g["new_items"], g["status"]) == (3, 1, "filled")
