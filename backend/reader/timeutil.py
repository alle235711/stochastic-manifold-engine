"""UTC timestamp handling for the archiver.

Rules (one place, so the store and the parsers agree):
* every stored instant is an aware UTC datetime rendered as
  ``YYYY-MM-DDTHH:MM:SS.ffffffZ`` (fixed width, so the strings sort
  chronologically as text);
* a source timestamp with an explicit offset (``Z``, ``-05:00``, ...) is
  converted to UTC; a *naive* one is rejected (``ValueError``) instead of being
  silently interpreted: the caller records ``ts_status = "naive"``;
* New York time is used only for display and day bucketing
  (``zoneinfo``: DST is handled by the tz database, never by a fixed offset).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Callable
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
UTC = timezone.utc
Clock = Callable[[], datetime]
_FRACTION = re.compile(r"\.(\d+)")


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso_utc(dt: datetime) -> str:
    """Aware datetime -> fixed-width UTC ISO string with microseconds."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("naive datetime: refusing to guess a time zone")
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_utc(value: str) -> datetime:
    """Parse an ISO 8601 string carrying an offset into an aware UTC datetime.

    Raises ValueError for non-strings, unparseable text and naive timestamps.
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError("empty timestamp")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    # Python < 3.11 accepts only 3 or 6 fractional digits: normalise to 6 (truncate, never round)
    text = _FRACTION.sub(lambda m: "." + (m.group(1) + "000000")[:6], text, count=1)
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"naive timestamp {value!r}")
    return dt.astimezone(UTC)


def to_new_york(value: str) -> datetime:
    """Stored UTC string -> America/New_York aware datetime (display, bucketing)."""
    return parse_utc(value).astimezone(NY)


def ny_session_date(value: str) -> str:
    """Calendar date in New York of a stored instant (YYYY-MM-DD)."""
    return to_new_york(value).strftime("%Y-%m-%d")
