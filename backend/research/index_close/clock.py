"""
research/index_close/clock.py — the clock of the HistData stamps (pure).
================================================================================
The HistData FAQ states "Eastern Standard Time (EST) WITHOUT Day Light Savings",
i.e. UTC-5 all year (convention ``fixed``). The metadata check of this study
(``clock_check`` in ``study.py``: positions of the CME daily break 17:00–18:00 New
York and of the pre-2021 halt 16:15–16:30 New York, from row presence only) decides
between three conventions:

    fixed : UTC = file + 5 h                                  (the FAQ)
    eu    : UTC = file + 4 h while EUROPE is on summer time, + 5 h otherwise
            (= New York time except in the 2–3 weeks a year when the US and
            the EU are on different DST: then file = New York - 1 h)
    ny    : file = New York local time (US DST)

EU summer time: from the last Sunday of March to the last Sunday of October. The date
rule is exact for every Monday–Friday session minute. It is NOT exact on the Sunday
evening of the October EU switch (2019–2025): the vendor moves its clock during that
evening (stamps step back 58–59 minutes around 19:58 file time), so about one hour of
Sunday-evening bars is mislabelled and collapses in UTC (first row wins). No instant
of the study (Monday–Friday 09:55–16:15 New York) is affected (audit F4). Stamps are int64 minutes since the epoch.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

CONVENTIONS = ("fixed", "eu", "ny")

# Registered rule (metadata check of 2026-11-24, docs/research/INDEX_CLOSE.md §1.3): the stamps of the
# HistData SPXUSD files follow New York local time up to 2018-12-31 and the "eu" convention from
# 2019-01-01 (the two agree everywhere except the US/EU DST mismatch weeks; the switch lies between
# 2018-11-05 and 2019-03-09, where they coincide, so the date below is exact for every traded minute).
SWITCH_TO_EU = date(2019, 1, 1)
NY_TZ = "America/New_York"


def _last_sunday(y: int, m: int) -> date:
    d = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def eu_summer(d: date) -> bool:
    return _last_sunday(d.year, 3) <= d < _last_sunday(d.year, 10)


def us_summer(d: date) -> bool:
    """US DST by date (2007 rules): second Sunday of March to first Sunday of November."""
    mar1 = date(d.year, 3, 1)
    second_sun = mar1 + timedelta(days=(6 - mar1.weekday()) % 7 + 7)
    nov1 = date(d.year, 11, 1)
    first_sun = nov1 + timedelta(days=(6 - nov1.weekday()) % 7)
    return second_sun <= d < first_sun


def _dates(minutes: np.ndarray) -> np.ndarray:
    return (np.asarray(minutes, np.int64) // 1440).astype("datetime64[D]")


def _eu_offset_minutes(file_min: np.ndarray) -> np.ndarray:
    days = _dates(file_min)
    uniq, inv = np.unique(days, return_inverse=True)
    summer = np.array([eu_summer(pd.Timestamp(u).date()) for u in uniq], bool)
    return np.where(summer[inv], 240, 300).astype(np.int64)


def file_to_utc(file_min: np.ndarray, convention: str) -> np.ndarray:
    f = np.asarray(file_min, np.int64)
    if convention == "fixed":
        return f + 300
    if convention == "eu":
        return f + _eu_offset_minutes(f)
    if convention == "ny":
        idx = pd.to_datetime(f, unit="m").tz_localize(NY_TZ, ambiguous="NaT", nonexistent="NaT")
        out = idx.tz_convert("UTC").tz_localize(None).values.astype("datetime64[m]").astype(np.int64)
        return np.where(pd.isna(idx), np.iinfo(np.int64).min, out)
    raise ValueError(convention)


def utc_to_ny(utc_min: np.ndarray) -> np.ndarray:
    """UTC minutes -> New York local wall-clock minutes (both int64 since the epoch)."""
    u = np.asarray(utc_min, np.int64)
    if u.size == 0:
        return u
    idx = pd.to_datetime(u, unit="m").tz_localize("UTC").tz_convert(NY_TZ)
    return idx.tz_localize(None).values.astype("datetime64[m]").astype(np.int64)


def file_to_ny(file_min: np.ndarray, convention: str) -> np.ndarray:
    return utc_to_ny(file_to_utc(file_min, convention))


def file_to_utc_registered(file_min: np.ndarray) -> np.ndarray:
    """UTC minutes of the file stamps under the registered rule (ny before 2019-01-01, eu after)."""
    f = np.asarray(file_min, np.int64)
    days = f // 1440
    uniq, inv = np.unique(days, return_inverse=True)
    epoch = date(1970, 1, 1).toordinal()
    ds = [date.fromordinal(epoch + int(u)) for u in uniq]
    off = np.array([(240 if us_summer(d) else 300) if d < SWITCH_TO_EU else (240 if eu_summer(d) else 300)
                    for d in ds], np.int64)
    return f + off[inv]


def utc_to_ny_fast(utc_min: np.ndarray) -> np.ndarray:
    """UTC -> New York wall clock by the US DST date rule (exact while the market is closed at the switch)."""
    u = np.asarray(utc_min, np.int64)
    days = (u - 300) // 1440
    uniq, inv = np.unique(days, return_inverse=True)
    epoch = date(1970, 1, 1).toordinal()
    off = np.array([240 if us_summer(date.fromordinal(epoch + int(x))) else 300 for x in uniq], np.int64)
    return u - off[inv]


def file_to_ny_registered(file_min: np.ndarray) -> np.ndarray:
    return utc_to_ny_fast(file_to_utc_registered(file_min))
