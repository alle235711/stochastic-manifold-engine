"""reader.timing: timestamp -> first executable auction (design A.3, invariant I2)."""
# flake8: noqa: E501
from datetime import date, datetime, timedelta, timezone

import pytest

from reader import timing as T

UTC = timezone.utc


def a(iso_utc: str, delta=5):
    return T.assign_auction(datetime.fromisoformat(iso_utc.replace("Z", "+00:00")), delta)


# (UTC instant, expected auction) - New York in July is UTC-4 (EDT), in winter UTC-5 (EST)
CASES = [
    ("2025-07-01T12:50:00Z", "OPEN(2025-07-01)"),     # 08:50 EDT, 08:55 is the last minute for the open
    ("2025-07-01T12:55:00Z", "OPEN(2025-07-01)"),     # 08:55 + 5 = 09:00 exactly: deadline inclusive
    ("2025-07-01T12:55:01Z", "CLOSE(2025-07-01)"),    # one second later
    ("2025-07-01T13:29:00Z", "CLOSE(2025-07-01)"),    # 09:29, before the bell
    ("2025-07-01T15:00:00Z", "CLOSE(2025-07-01)"),    # intraday
    ("2025-07-01T19:25:00Z", "CLOSE(2025-07-01)"),    # 15:25 + 5 = 15:30 inclusive
    ("2025-07-01T19:25:01Z", "OPEN(2025-07-02)"),
    ("2025-07-01T21:00:00Z", "OPEN(2025-07-02)"),     # after the close
    ("2025-07-01T03:00:00Z", "OPEN(2025-07-01)"),     # 23:00 the evening before (Jun 30 NY) -> next open
    ("2025-07-03T16:26:00Z", "OPEN(2025-07-07)"),     # early close (13:00): deadline 12:30; 12:26+5 > 12:30; Jul 4 closed
    ("2025-07-03T16:25:00Z", "CLOSE(2025-07-03)"),    # 12:25 + 5 = 12:30
    ("2025-07-04T15:00:00Z", "OPEN(2025-07-07)"),     # holiday
    ("2025-07-05T15:00:00Z", "OPEN(2025-07-07)"),     # Saturday
    ("2025-07-06T23:59:00Z", "OPEN(2025-07-07)"),     # Sunday
    ("2025-09-01T14:00:00Z", "OPEN(2025-09-02)"),     # Labor Day
]


@pytest.mark.parametrize("iso,expected", CASES)
def test_assignment_table(iso, expected):
    assert str(a(iso)) == expected


def test_daylight_saving_changes_are_handled_by_the_tz_database():
    # 2025-11-02 (Sunday): clocks go back. Monday 2025-11-03 is EST (UTC-5): 08:50 EST = 13:50Z
    assert str(a("2025-11-03T13:50:00Z")) == "OPEN(2025-11-03)"
    assert str(a("2025-11-03T13:56:00Z")) == "CLOSE(2025-11-03)"
    # the Friday before is still EDT: 08:50 EDT = 12:50Z
    assert str(a("2025-10-31T12:50:00Z")) == "OPEN(2025-10-31)"
    assert str(a("2025-10-31T13:50:00Z")) == "CLOSE(2025-10-31)"          # = 09:50 EDT, intraday
    # 2026-03-08 (Sunday): clocks go forward. Monday 03-09 is EDT: 08:50 EDT = 12:50Z
    assert str(a("2026-03-09T12:50:00Z")) == "OPEN(2026-03-09)"
    assert str(a("2026-03-09T13:50:00Z")) == "CLOSE(2026-03-09)"
    # Sunday itself -> Monday open, whatever the offset
    assert str(a("2025-11-02T14:00:00Z")) == "OPEN(2025-11-03)"
    assert str(a("2026-03-08T14:00:00Z")) == "OPEN(2026-03-09)"


def test_day_after_thanksgiving_is_an_early_close():
    # 2025-11-28 closes at 13:00 -> CLOSE deadline 12:30 (EST: 17:30Z)
    assert str(a("2025-11-28T17:25:00Z")) == "CLOSE(2025-11-28)"
    assert str(a("2025-11-28T17:26:00Z")) == "OPEN(2025-12-01)"


def test_assignment_is_monotone_in_time():
    t0 = datetime(2025, 7, 1, 0, 0, tzinfo=UTC)
    prev = None
    for k in range(0, 24 * 60 * 20, 7):           # every 7 minutes for 20 days, across weekends and a holiday
        cur = T.assign_auction(t0 + timedelta(minutes=k))
        if prev is not None:
            assert not (cur < prev), f"auction went backwards at +{k} min"
        prev = cur


def test_a_larger_latency_never_moves_an_item_earlier():
    t = datetime(2025, 7, 1, 12, 50, tzinfo=UTC)
    assert T.assign_auction(t, 5) <= T.assign_auction(t, 15)
    assert str(T.assign_auction(t, 15)) == "CLOSE(2025-07-01)"


def test_naive_datetime_is_refused():
    with pytest.raises(ValueError):
        T.assign_auction(datetime(2025, 7, 1, 12, 0))


def test_auction_order_and_deadlines():
    o, c = T.Auction(date(2025, 7, 1), "OPEN"), T.Auction(date(2025, 7, 1), "CLOSE")
    assert o < c < T.Auction(date(2025, 7, 2), "OPEN")
    assert o.deadline().hour == 9 and c.deadline().hour == 15 and c.deadline().minute == 30
    assert T.Auction(date(2025, 7, 3), "CLOSE").deadline().hour == 12      # early close
    assert (o.price_field, c.price_field) == ("open", "close")
    with pytest.raises(ValueError):
        T.Auction(date(2025, 7, 1), "MIDDAY")


def test_exit_sessions_follow_the_holding_rule():
    # OPEN(d) -> CLOSE(d+h-1); CLOSE(d) -> CLOSE(d+h)
    o, c = T.Auction(date(2025, 7, 2), "OPEN"), T.Auction(date(2025, 7, 2), "CLOSE")
    assert T.exit_session(o, 1) == date(2025, 7, 2)
    assert T.exit_session(c, 1) == date(2025, 7, 3)
    assert T.exit_session(o, 5) == date(2025, 7, 9)       # Jul 3, [4 holiday], 7, 8, 9
    assert T.exit_session(c, 5) == date(2025, 7, 10)
    with pytest.raises(ValueError):
        T.exit_session(o, 0)


def test_safe_start_is_midnight_new_york():
    t = T.safe_start_instant(date(2025, 7, 1))
    assert t.astimezone(UTC) == datetime(2025, 7, 1, 4, 0, tzinfo=UTC)
