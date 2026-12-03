"""
etf_scanner/venues.py — the exchanges the ETF scanner reads, with their calendars.
================================================================================
One `Venue` per exchange: Yahoo suffix(es), IANA timezone, exchange_calendars
code, default listing currency and the regular hours (documentation only: the
calendar is the source of truth for every session, holiday and early close).

| code   | Yahoo suffix | calendar | timezone          | default ccy | regular hours (local) |
|--------|--------------|----------|-------------------|-------------|-----------------------|
| XETRA  | .DE          | XETR     | Europe/Berlin     | EUR         | 09:00-17:30           |
| MIL    | .MI          | XMIL     | Europe/Rome       | EUR         | 09:00-17:30           |
| LSE    | .L           | XLON     | Europe/London     | GBP (GBX)   | 08:00-16:30           |
| EPA    | .PA          | XPAR     | Europe/Paris      | EUR         | 09:00-17:30           |
| EAM    | .AS          | XAMS     | Europe/Amsterdam  | EUR         | 09:00-17:30           |
| NYSE   | (none)       | XNYS     | America/New_York  | USD         | 09:30-16:00           |
| NASDAQ | (none)       | XNAS     | America/New_York  | USD         | 09:30-16:00           |

Facts of exchange_calendars 4.13.4 the tests pin (not assumptions): XETRA and
Borsa Italiana are CLOSED on 24 and 31 December (no half day), Borsa Italiana
is also closed on 15 August; LSE closes at 12:30 and Euronext at 14:05 on 24
and 31 December; NYSE closes at 13:00 on 24 December and on the day after
Thanksgiving.

Currency units. On LSE a listing can trade in GBP pence (Yahoo currency
"GBp"), in GBP or in USD: the unit is a property of the LISTING, not of the
venue. The catalogue writes pence as "GBX"; `price_scale` turns it into the
factor 0.01 that converts the quotes into GBP and `iso_currency` into "GBP".

Symbols. A known venue suffix is kept exactly as written (SWDA.MI stays
SWDA.MI): `agent.data.market_cache.yahoo_symbol` replaces every "." with "-"
(BRK.B -> BRK-B), which would turn SWDA.MI into SWDA-MI, so it is never used
for suffixed tickers. Only a US ticker without a venue suffix gets the class-
share dash.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Dict, Optional, Tuple

import pandas as pd

CALENDAR_START = "2005-01-01"       # exchange_calendars defaults to ~20 years back


@dataclass(frozen=True)
class Venue:
    code: str
    name: str
    suffixes: Tuple[str, ...]
    xcal: str
    tz: str
    currency: str
    open_local: time
    close_local: time
    yahoo_exchanges: Tuple[str, ...]      # Yahoo chart meta "exchangeName"


VENUES: Dict[str, Venue] = {
    "XETRA": Venue("XETRA", "Deutsche Boerse Xetra", (".DE",), "XETR", "Europe/Berlin", "EUR",
                   time(9, 0), time(17, 30), ("GER",)),
    "MIL": Venue("MIL", "Borsa Italiana (ETFplus)", (".MI",), "XMIL", "Europe/Rome", "EUR",
                 time(9, 0), time(17, 30), ("MIL",)),
    "LSE": Venue("LSE", "London Stock Exchange", (".L",), "XLON", "Europe/London", "GBP",
                 time(8, 0), time(16, 30), ("LSE",)),
    "EPA": Venue("EPA", "Euronext Paris", (".PA",), "XPAR", "Europe/Paris", "EUR",
                 time(9, 0), time(17, 30), ("PAR",)),
    "EAM": Venue("EAM", "Euronext Amsterdam", (".AS",), "XAMS", "Europe/Amsterdam", "EUR",
                 time(9, 0), time(17, 30), ("AMS",)),
    "NYSE": Venue("NYSE", "NYSE / NYSE Arca", (), "XNYS", "America/New_York", "USD",
                  time(9, 30), time(16, 0), ("PCX", "NYQ", "ASE", "BTS")),
    "NASDAQ": Venue("NASDAQ", "NASDAQ", (), "XNAS", "America/New_York", "USD",
                    time(9, 30), time(16, 0), ("NGM", "NMS", "NCM")),
}
SUFFIX_TO_VENUE: Dict[str, str] = {s: v.code for v in VENUES.values() for s in v.suffixes}
DEFAULT_US_VENUE = "NYSE"

# listing currencies quoted in a sub-unit: factor to the ISO unit
_SUBUNITS = {"GBX": ("GBP", 0.01), "GBp": ("GBP", 0.01)}
CURRENCIES = ("EUR", "USD", "GBP", "GBX", "CHF")


class VenueError(ValueError):
    pass


def split_symbol(ticker: str) -> Tuple[str, str]:
    """(root, venue suffix) — the suffix is "" when the ticker has none of the known ones."""
    t = (ticker or "").strip()
    if not t:
        raise VenueError("empty ticker")
    if "." in t:
        root, suf = t.rsplit(".", 1)
        if "." + suf.upper() in SUFFIX_TO_VENUE and root:
            return root.upper(), "." + suf.upper()
    return t.upper(), ""


def venue_for(ticker: str, hint: Optional[str] = None) -> Venue:
    """The venue of a ticker: its suffix decides; a ticker without a suffix is US (`hint`
    picks NYSE or NASDAQ, default NYSE). A hint that contradicts the suffix raises."""
    _, suf = split_symbol(ticker)
    if suf:
        v = VENUES[SUFFIX_TO_VENUE[suf]]
        if hint and hint != v.code:
            raise VenueError(f"{ticker}: suffix {suf} is {v.code}, not {hint}")
        return v
    code = hint or DEFAULT_US_VENUE
    if code not in VENUES or VENUES[code].suffixes:
        raise VenueError(f"{ticker}: no venue suffix, so the venue must be NYSE or NASDAQ (got {code})")
    return VENUES[code]


def yahoo_ticker(ticker: str) -> str:
    """Yahoo symbol: a suffixed ticker unchanged (upper case), a US class share with a dash."""
    root, suf = split_symbol(ticker)
    if suf:
        return root + suf
    return root.replace(".", "-")


def iso_currency(currency: str) -> str:
    c = (currency or "").strip()
    if c in _SUBUNITS:
        return _SUBUNITS[c][0]
    return c.upper()


def price_scale(currency: str) -> float:
    """Factor that turns quotes in `currency` into its ISO unit (GBX/GBp -> 0.01)."""
    c = (currency or "").strip()
    return _SUBUNITS[c][1] if c in _SUBUNITS else 1.0


def yahoo_currency_matches(catalogue_currency: str, yahoo_currency: Optional[str]) -> bool:
    """Catalogue "GBX" == Yahoo "GBp"; otherwise equal ISO codes (Yahoo "GBP" is pounds)."""
    if not yahoo_currency:
        return False
    if catalogue_currency == "GBX":
        return yahoo_currency in ("GBp", "GBX")
    if yahoo_currency in ("GBp", "GBX"):
        return False
    return catalogue_currency.upper() == yahoo_currency.upper()


# ── calendars ─────────────────────────────────────────────────────────────
@functools.lru_cache(maxsize=None)
def _calendar(xcal: str, start: str, end: str):
    import exchange_calendars as xc
    return xc.get_calendar(xcal, start=start, end=end)


def calendar(venue: Venue, start: str = CALENDAR_START, end: Optional[str] = None):
    """exchange_calendars object of the venue (cached); `end` defaults to next 31 December."""
    if end is None:
        end = f"{date.today().year + 1}-12-31"
    return _calendar(venue.xcal, start, end)


def _day(d) -> pd.Timestamp:
    return pd.Timestamp(d).tz_localize(None).normalize() if pd.Timestamp(d).tzinfo else pd.Timestamp(d).normalize()


def sessions(venue: Venue, start, end) -> pd.DatetimeIndex:
    """Sessions of the venue in [start, end] (naive dates, name "session")."""
    cal = calendar(venue)
    s, e = _day(start), _day(end)
    s = max(s, cal.first_session)
    e = min(e, cal.last_session)
    if e < s:
        return pd.DatetimeIndex([], name="session")
    out = cal.sessions_in_range(s, e)
    return pd.DatetimeIndex(out.tz_localize(None) if out.tz is not None else out, name="session")


def is_session(venue: Venue, day) -> bool:
    return bool(calendar(venue).is_session(_day(day)))


def session_bounds(venue: Venue, day) -> Tuple[pd.Timestamp, pd.Timestamp]:
    """(open, close) of a session, UTC (early closes included)."""
    cal = calendar(venue)
    d = _day(day)
    if not cal.is_session(d):
        raise VenueError(f"{d.date()} is not a {venue.code} session")
    return cal.session_open(d).tz_convert("UTC"), cal.session_close(d).tz_convert("UTC")


def regular_close_utc(venue: Venue, day) -> pd.Timestamp:
    d = _day(day)
    local = pd.Timestamp(datetime.combine(d.date(), venue.close_local), tz=venue.tz)
    return local.tz_convert("UTC")


def is_early_close(venue: Venue, day) -> bool:
    """True when the session closes before the venue's regular close (half day)."""
    _, close = session_bounds(venue, day)
    return close < regular_close_utc(venue, day)


def session_at(venue: Venue, now) -> Optional[pd.Timestamp]:
    """The session whose regular trading hours contain `now` (open <= now < close), else None."""
    t = pd.Timestamp(now)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    d = _day(t.tz_convert(venue.tz))
    if not is_session(venue, d):
        return None
    op, cl = session_bounds(venue, d)
    return d if op <= t < cl else None


def minutes_to_close(venue: Venue, now) -> Optional[float]:
    """Minutes from `now` to the close of the session in progress (early closes included);
    None outside the regular hours of a session."""
    d = session_at(venue, now)
    if d is None:
        return None
    t = pd.Timestamp(now)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    _, cl = session_bounds(venue, d)
    return (cl - t).total_seconds() / 60.0


def last_closed_session(venue: Venue, now, grace: timedelta = timedelta(minutes=0)) -> pd.Timestamp:
    """The latest session whose close + grace is <= now."""
    t = pd.Timestamp(now)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    d = _day(t.tz_convert(venue.tz))
    cal = calendar(venue)
    cand = d if cal.is_session(d) else cal.date_to_session(d, direction="previous")
    while True:
        _, cl = session_bounds(venue, cand)
        if cl + pd.Timedelta(grace) <= t:
            return _day(cand)
        cand = cal.previous_session(cand)


def offset_session(venue: Venue, day, n: int) -> Optional[pd.Timestamp]:
    """The n-th session after (n > 0) or before (n < 0) `day` (a session); None past the calendar."""
    cal = calendar(venue)
    d = _day(day)
    try:
        idx = cal.sessions.get_loc(d)
    except KeyError as exc:
        raise VenueError(f"{d.date()} is not a {venue.code} session") from exc
    j = idx + n
    if j < 0 or j >= len(cal.sessions):
        return None
    out = cal.sessions[j]
    return _day(out)
