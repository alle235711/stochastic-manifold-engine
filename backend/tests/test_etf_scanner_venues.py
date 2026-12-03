"""etf_scanner.venues: suffixes, currency units, non-NYSE calendars and half days."""

from datetime import timedelta

import pandas as pd
import pytest

pytest.importorskip("exchange_calendars")

from agent.data.market_cache import yahoo_symbol  # noqa: E402
from etf_scanner import venues as V  # noqa: E402


@pytest.mark.parametrize("ticker,root,suffix,venue", [
    ("SWDA.MI", "SWDA", ".MI", "MIL"), ("swda.mi", "SWDA", ".MI", "MIL"),
    ("SXR8.DE", "SXR8", ".DE", "XETRA"), ("ISF.L", "ISF", ".L", "LSE"),
    ("CAC.PA", "CAC", ".PA", "EPA"), ("IWDA.AS", "IWDA", ".AS", "EAM"),
    ("CSSX5E.MI", "CSSX5E", ".MI", "MIL"), ("IWM", "IWM", "", "NYSE"),
])
def test_split_symbol_and_venue(ticker, root, suffix, venue):
    assert V.split_symbol(ticker) == (root, suffix)
    assert V.venue_for(ticker).code == venue


@pytest.mark.parametrize("ticker", ["SWDA.MI", "SXR8.DE", "ISF.L", "CAC.PA", "IWDA.AS"])
def test_yahoo_ticker_keeps_the_venue_suffix(ticker):
    # the shared helper would break suffixed tickers; ours keeps them
    assert yahoo_symbol(ticker) == ticker.replace(".", "-")
    assert V.yahoo_ticker(ticker) == ticker


def test_us_class_share_still_gets_the_dash():
    assert V.yahoo_ticker("BRK.B") == "BRK-B"
    assert V.split_symbol("BRK.B") == ("BRK.B", "")


def test_venue_hint_must_match_the_suffix():
    with pytest.raises(V.VenueError):
        V.venue_for("SXR8.DE", "MIL")
    assert V.venue_for("SOXX", "NASDAQ").code == "NASDAQ"
    with pytest.raises(V.VenueError):
        V.venue_for("SOXX", "XETRA")


def test_currency_units():
    assert V.price_scale("GBX") == 0.01 and V.iso_currency("GBX") == "GBP"
    assert V.price_scale("GBp") == 0.01
    assert V.price_scale("GBP") == 1.0 and V.price_scale("EUR") == 1.0
    assert V.yahoo_currency_matches("GBX", "GBp")
    assert not V.yahoo_currency_matches("GBP", "GBp")       # pounds vs pence is a mismatch
    assert not V.yahoo_currency_matches("GBX", "GBP")
    assert V.yahoo_currency_matches("EUR", "EUR")


def test_venue_timezones_and_calendar_codes():
    assert V.VENUES["XETRA"].tz == "Europe/Berlin" and V.VENUES["XETRA"].xcal == "XETR"
    assert V.VENUES["MIL"].tz == "Europe/Rome" and V.VENUES["MIL"].xcal == "XMIL"
    assert V.VENUES["LSE"].tz == "Europe/London" and V.VENUES["LSE"].xcal == "XLON"
    assert V.VENUES["EPA"].xcal == "XPAR" and V.VENUES["EAM"].xcal == "XAMS"
    for code in V.VENUES:
        assert str(V.calendar(V.VENUES[code]).tz) == V.VENUES[code].tz


# ── 24 / 31 December and other non-NYSE days (facts of exchange_calendars) ──
@pytest.mark.parametrize("day", ["2024-12-24", "2025-12-24", "2025-12-31", "2026-12-24"])
def test_xetra_and_milan_are_closed_on_24_and_31_december(day):
    assert not V.is_session(V.VENUES["XETRA"], day)
    assert not V.is_session(V.VENUES["MIL"], day)


@pytest.mark.parametrize("day", ["2024-12-24", "2025-12-24", "2025-12-31"])
def test_lse_and_euronext_half_days(day):
    lse, epa, eam = V.VENUES["LSE"], V.VENUES["EPA"], V.VENUES["EAM"]
    for v, hhmm in ((lse, "12:30"), (epa, "14:05"), (eam, "14:05")):
        assert V.is_session(v, day) and V.is_early_close(v, day)
        _, close = V.session_bounds(v, day)
        assert close.tz_convert(v.tz).strftime("%H:%M") == hhmm


def test_nyse_half_day_differs_from_european_ones():
    nyse = V.VENUES["NYSE"]
    _, close = V.session_bounds(nyse, "2025-12-24")
    assert close.tz_convert(nyse.tz).strftime("%H:%M") == "13:00"
    assert not V.is_early_close(nyse, "2025-12-31")                # full day in New York
    assert V.is_session(nyse, "2025-08-15")


def test_ferragosto_closes_milan_only():
    assert not V.is_session(V.VENUES["MIL"], "2025-08-15")
    assert V.is_session(V.VENUES["XETRA"], "2025-08-15")
    assert V.is_session(V.VENUES["LSE"], "2025-08-15")


def test_regular_hours_in_local_time_across_dst():
    for day in ("2025-01-15", "2025-07-15"):
        op, cl = V.session_bounds(V.VENUES["XETRA"], day)
        assert op.tz_convert("Europe/Berlin").strftime("%H:%M") == "09:00"
        assert cl.tz_convert("Europe/Berlin").strftime("%H:%M") == "17:30"
        op, cl = V.session_bounds(V.VENUES["LSE"], day)
        assert (op.tz_convert("Europe/London").strftime("%H:%M"),
                cl.tz_convert("Europe/London").strftime("%H:%M")) == ("08:00", "16:30")


def test_minutes_to_close():
    lse, mil = V.VENUES["LSE"], V.VENUES["MIL"]
    assert V.minutes_to_close(lse, pd.Timestamp("2025-12-24 12:00", tz="Europe/London")) == 30.0
    assert V.minutes_to_close(mil, pd.Timestamp("2025-07-15 17:00", tz="Europe/Rome")) == 30.0
    assert V.minutes_to_close(mil, pd.Timestamp("2025-07-15 17:30", tz="Europe/Rome")) is None   # closed
    assert V.minutes_to_close(mil, pd.Timestamp("2025-12-24 11:00", tz="Europe/Rome")) is None   # holiday
    # naive timestamps are UTC: 15:00 UTC = 16:00 Rome in winter -> 90 minutes
    assert V.minutes_to_close(mil, pd.Timestamp("2025-01-15 15:00")) == 90.0


def test_last_closed_session_and_offsets():
    x = V.VENUES["XETRA"]
    # Friday 2025-12-26 is a Xetra holiday, 24 closed too: the last session before is the 23rd
    assert V.last_closed_session(x, pd.Timestamp("2025-12-27 10:00", tz="UTC")).date().isoformat() == "2025-12-23"
    t = pd.Timestamp("2025-07-15 15:35", tz="UTC")                   # 17:35 Berlin
    assert V.last_closed_session(x, t).date().isoformat() == "2025-07-15"
    assert V.last_closed_session(x, t, grace=timedelta(minutes=10)).date().isoformat() == "2025-07-14"
    assert V.offset_session(x, "2025-12-23", 1).date().isoformat() == "2025-12-29"
    assert V.offset_session(V.VENUES["LSE"], "2025-12-23", 1).date().isoformat() == "2025-12-24"
    with pytest.raises(V.VenueError):
        V.offset_session(x, "2025-12-24", 1)


def test_sessions_are_venue_specific():
    x = V.sessions(V.VENUES["XETRA"], "2025-12-20", "2026-01-05")
    l_ = V.sessions(V.VENUES["LSE"], "2025-12-20", "2026-01-05")
    assert pd.Timestamp("2025-12-24") not in x and pd.Timestamp("2025-12-24") in l_
    assert pd.Timestamp("2025-12-31") not in x and pd.Timestamp("2025-12-31") in l_
    assert x.tz is None and x.name == "session"
