"""Fixture messages -> parsed rows (Alpaca stream/REST, EDGAR Atom)."""
# flake8: noqa: E501

import json

import pytest
from reader_helpers import ATOM_FEED, COMPANY_TICKERS, news_msg, rest_item

from reader.archiver.alpaca_news import ParseError, classify_frame, parse_alpaca_item, rehash_raw
from reader.archiver.edgar import FeedParseError, parse_company_tickers, parse_edgar_feed, rehash_raw as edgar_rehash

RX = "2026-11-09T14:00:05.000000Z"


def parse(item, origin="stream"):
    return parse_alpaca_item(item, receive_ts=RX, origin=origin)


def test_stream_message_is_parsed_into_a_row():
    msg = news_msg(24918784, headline="ACME beats estimates", symbols=["ACME", "BETA"],
                   created="2026-11-09T13:59:58Z")
    rec = parse(msg)
    assert rec.source == "alpaca_news" and rec.source_id == "24918784"
    assert rec.source_timestamp == "2026-11-09T13:59:58.000000Z"
    assert rec.receive_timestamp == RX and rec.origin == "stream" and rec.ts_status == "ok"
    assert list(rec.symbols) == ["ACME", "BETA"]
    assert rec.headline == "ACME beats estimates" and rec.url.endswith("/24918784")
    assert json.loads(rec.raw_json)["T"] == "n"            # raw kept exactly as received
    assert json.loads(rec.raw_json)["content"] == "<p>body 24918784</p>"


def test_same_item_by_stream_and_rest_has_the_same_hash():
    assert parse(news_msg(5)).content_hash == parse(rest_item(5), "rest_backfill").content_hash


def test_hash_ignores_symbol_order_and_content_but_not_edits():
    base = parse(news_msg(5, symbols=["A", "B"])).content_hash
    assert parse(news_msg(5, symbols=["B", "A"])).content_hash == base
    assert parse(news_msg(5, symbols=["A", "B"], content="<p>other</p>")).content_hash == base
    assert parse(news_msg(5, symbols=["A", "B"], headline="edited")).content_hash != base
    assert parse(news_msg(5, symbols=["A", "B"], updated_at="2026-11-09T15:00:00Z")).content_hash != base


def test_rehash_from_raw_json_matches_stored_hash():
    rec = parse(news_msg(7, headline="héllo — ünïcode"))
    assert rehash_raw(rec.raw_json) == rec.content_hash
    assert "héllo — ünïcode" in rec.raw_json                # not escaped away


@pytest.mark.parametrize("bad_id", [None, "", "  ", True])
def test_missing_or_bad_id_is_rejected(bad_id):
    with pytest.raises(ParseError):
        parse({"T": "n", "id": bad_id, "headline": "x", "created_at": "2026-11-09T14:00:00Z"})


def test_non_object_is_rejected():
    with pytest.raises(ParseError):
        parse(["not", "an", "object"])


@pytest.mark.parametrize("created,status", [(None, "missing"), ("", "missing"), ("2026-11-09T14:00:00", "naive"),
                                            ("yesterday", "invalid"), (12345, "invalid")])
def test_bad_timestamps_are_stored_not_dropped(created, status):
    rec = parse(news_msg(9, created=created))
    assert rec.ts_status == status and rec.source_timestamp is None   # row kept, flagged


def test_offset_timestamp_converted_to_utc():
    assert parse(news_msg(9, created="2026-11-09T09:00:00-05:00")).source_timestamp == "2026-11-09T14:00:00.000000Z"


def test_missing_optional_fields_become_null_or_empty():
    rec = parse({"T": "n", "id": 1, "created_at": "2026-11-09T14:00:00Z"})
    assert rec.headline is None and rec.summary is None and rec.url is None and list(rec.symbols) == []


def test_classify_frame():
    kinds = [k for k, _ in classify_frame([{"T": "success", "msg": "connected"}, {"T": "success", "msg": "authenticated"},
                                           {"T": "subscription"}, news_msg(1), {"T": "error", "code": 406},
                                           {"T": "zzz"}, 5])]
    assert kinds == ["connected", "authenticated", "subscription", "news", "error", "other", "other"]
    assert classify_frame(news_msg(1))[0][0] == "news"       # a bare object is accepted too


def test_edgar_feed_parsed_with_acceptance_offsets_and_tickers():
    cik = parse_company_tickers(COMPANY_TICKERS)
    assert cik == {"1234567": "ACME", "987654": "BETA"}
    recs = parse_edgar_feed(ATOM_FEED, receive_ts=RX, cik_to_ticker=cik)
    assert [r.source_id for r in recs] == ["0001234567-26-000123:0001234567", "0000987654-26-000009:0000987654"]
    est, edt = recs
    assert est.source_timestamp == "2026-11-05T21:05:33.000000Z"       # -05:00 (EST) -> +5 h
    assert edt.source_timestamp == "2026-07-01T13:15:00.000000Z"       # -04:00 (EDT) -> +4 h
    assert list(est.symbols) == ["ACME"] and est.origin == "edgar_poll" and est.ts_status == "ok"
    assert est.headline.startswith("8-K - ACME CORP") and "AccNo: 0001234567-26-000123" in est.summary
    assert edgar_rehash(est.raw_json) == est.content_hash


def test_edgar_without_ticker_map_keeps_the_cik_and_empty_symbols():
    rec = parse_edgar_feed(ATOM_FEED, receive_ts=RX)[0]
    assert list(rec.symbols) == [] and json.loads(rec.raw_json)["cik"] == "0001234567"


def test_edgar_malformed_xml_raises_feed_error():
    with pytest.raises(FeedParseError):
        parse_edgar_feed("<feed><entry>", receive_ts=RX)
