"""Clock / time-zone handling: source vs receive timestamps, DST."""

from datetime import datetime, timezone

import pytest

from reader.timeutil import iso_utc, ny_session_date, parse_utc, to_new_york


def test_z_and_offsets_become_utc():
    assert iso_utc(parse_utc("2026-11-09T14:00:00Z")) == "2026-11-09T14:00:00.000000Z"
    assert iso_utc(parse_utc("2026-11-09T09:00:00-05:00")) == "2026-11-09T14:00:00.000000Z"
    assert iso_utc(parse_utc("2026-11-09T15:00:00+01:00")) == "2026-11-09T14:00:00.000000Z"
    assert iso_utc(parse_utc("2026-11-09T14:00:00.123456Z")) == "2026-11-09T14:00:00.123456Z"


@pytest.mark.parametrize("text,expected", [("2026-11-09T14:00:00.5Z", "2026-11-09T14:00:00.500000Z"),
                                           ("2026-11-09T14:00:00.45Z", "2026-11-09T14:00:00.450000Z"),
                                           ("2026-11-09T14:00:00.123456789Z", "2026-11-09T14:00:00.123456Z"),
                                           ("2026-11-09T09:00:00.1-05:00", "2026-11-09T14:00:00.100000Z")])
def test_any_number_of_fractional_digits_is_accepted(text, expected):
    assert iso_utc(parse_utc(text)) == expected


@pytest.mark.parametrize("bad", ["2026-11-09T14:00:00", "", None, "not a date", 5])
def test_naive_or_garbage_is_rejected_not_guessed(bad):
    with pytest.raises((ValueError, TypeError)):
        parse_utc(bad)
    with pytest.raises(ValueError):
        iso_utc(datetime(2026, 11, 9, 14, 0))


def test_dst_spring_forward_2026_03_08():
    # 02:00 EST jumps to 03:00 EDT: the same wall clock hour has different offsets
    assert iso_utc(parse_utc("2026-03-08T01:59:59-05:00")) == "2026-03-08T06:59:59.000000Z"
    assert iso_utc(parse_utc("2026-03-08T03:00:00-04:00")) == "2026-03-08T07:00:00.000000Z"   # one second later in UTC
    assert to_new_york("2026-03-08T07:00:00.000000Z").strftime("%H:%M %Z") == "03:00 EDT"


def test_dst_fall_back_2026_11_01_ambiguous_hour_is_resolved_by_the_offset():
    first = parse_utc("2026-11-01T01:30:00-04:00")     # EDT, first 01:30
    second = parse_utc("2026-11-01T01:30:00-05:00")    # EST, second 01:30
    assert iso_utc(first) == "2026-11-01T05:30:00.000000Z" and iso_utc(second) == "2026-11-01T06:30:00.000000Z"
    assert (second - first).total_seconds() == 3600
    assert to_new_york(iso_utc(first)).strftime("%H:%M %Z") == "01:30 EDT"
    assert to_new_york(iso_utc(second)).strftime("%H:%M %Z") == "01:30 EST"


def test_stored_strings_sort_chronologically_across_dst():
    stamps = ["2026-11-01T06:30:00-05:00", "2026-11-01T01:30:00-04:00", "2026-03-08T03:00:00-04:00"]
    stored = sorted(iso_utc(parse_utc(s)) for s in stamps)
    assert stored == [iso_utc(x) for x in sorted(parse_utc(s) for s in stamps)]


def test_new_york_session_date_near_midnight_and_across_the_fall_back():
    assert ny_session_date("2026-11-02T04:30:00.000000Z") == "2026-11-01"    # 23:30 EST on the 1st
    assert ny_session_date("2026-11-02T05:30:00.000000Z") == "2026-11-02"    # 00:30 EST on the 2nd
    assert ny_session_date("2026-07-01T03:30:00.000000Z") == "2026-06-30"    # 23:30 EDT


def test_source_and_receive_timestamps_are_kept_separately():
    from reader.archiver.alpaca_news import parse_alpaca_item
    from reader_helpers import news_msg
    rec = parse_alpaca_item(news_msg(1, created="2026-11-09T13:55:00Z"), receive_ts="2026-11-09T14:00:03.250000Z",
                            origin="stream")
    lag = (parse_utc(rec.receive_timestamp) - parse_utc(rec.source_timestamp)).total_seconds()
    assert lag == 303.25 and rec.source_timestamp != rec.receive_timestamp
    assert datetime.fromisoformat(rec.receive_timestamp.replace("Z", "+00:00")).tzinfo == timezone.utc
