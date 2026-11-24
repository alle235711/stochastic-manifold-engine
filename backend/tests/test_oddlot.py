"""Tests of research.oddlot (synthetic data only, no network)."""

from __future__ import annotations

import json
from collections import Counter
from datetime import date, datetime, timezone

import pytest

from crypto.holdout import HoldoutViolation
from research.oddlot import prices, rules, study, terms


def _ts(d: date, hour: int = 14) -> int:
    return int(datetime(d.year, d.month, d.day, hour, 30, tzinfo=timezone.utc).timestamp())


def _chart(days, splits=None):
    q = {"open": [], "high": [], "low": [], "close": []}
    for i, _ in enumerate(days):
        for k, v in (("open", 10.0), ("high", 11.0), ("low", 9.0), ("close", 10.5)):
            q[k].append(v + i)
    r = {"meta": {"exchangeTimezoneName": "America/New_York"}, "timestamp": [_ts(d) for d in days],
         "indicators": {"quote": [q]}}
    if splits:
        r["events"] = {"splits": {str(i): {"date": _ts(d, 13), "numerator": n, "denominator": m}
                                  for i, (d, n, m) in enumerate(splits)}}
    return json.dumps({"chart": {"result": [r]}}).encode()


# ----------------------------------------------------------------------------- terms
def test_dutch_range_and_expiration():
    t = ("We are offering to purchase up to $50 million of shares of our common stock at a price not greater than "
         "$21.00 nor less than $19.00 per share. THE TENDER OFFER, PRORATION PERIOD AND WITHDRAWAL RIGHTS WILL "
         "EXPIRE AT 5:00 P.M., NEW YORK CITY TIME, ON MARCH 5, 2015, UNLESS EXTENDED. Odd Lots. We will accept ...")
    p = terms.offer_prices(t)
    assert p["low"] == [19.0] and p["high"] == [21.0]
    assert terms.expiration(t, date(2015, 2, 4)) == date(2015, 3, 5)
    assert terms.t_pess([p]) == 19.0


def test_reverse_range_fixed_and_min_over_amendments():
    a = terms.offer_prices("at a price not less than $8.50 and not more than $9.25 per share")
    b = terms.offer_prices("accepted for purchase 1,000 shares at a purchase price of $9.10 per share")
    assert a["low"] == [8.5] and a["high"] == [9.25]
    assert set(b["fixed"]) == {9.1}
    assert terms.t_pess([a, b]) == 8.5
    assert terms.t_pess([{"low": [], "fixed": []}]) is None


def test_expiration_skips_dates_outside_the_offer_window():
    t = ("The warrants expire at 5:00 p.m. on January 1, 2020. The offer will expire at 12:00 midnight, New York "
         "City time, at the end of the day on April 9, 2015.")
    assert terms.expiration(t, date(2015, 3, 10)) == date(2015, 4, 9)
    assert terms.expiration("nothing here", date(2015, 3, 10)) is None


def test_eligibility():
    head = "OFFER TO PURCHASE FOR CASH up to 1,000,000 shares of its common stock"
    c = terms.classify_offer(head + " odd lots ... modified Dutch auction", head)
    assert terms.eligible(c) and c["dutch"]
    c2 = terms.classify_offer("OFFER TO EXCHANGE warrants for common stock; odd lot; offer to purchase",
                              "OFFER TO EXCHANGE warrants")
    assert not terms.eligible(c2)
    assert not terms.eligible(terms.classify_offer(head, head))  # no odd-lot clause


def test_outcome_needs_completion_on_or_after_e0():
    e0 = date(2015, 3, 13)
    am = [
        {"filing_date": date(2015, 3, 3), **terms.amendment_flags("shares accepted for purchase will be ...")},
        {"filing_date": date(2015, 3, 16), **terms.amendment_flags("announced the final results of its tender")},
    ]
    assert terms.outcome(am, e0) == {"status": "completed", "date": date(2015, 3, 16)}
    ext = [{"filing_date": date(2015, 3, 14),
            **terms.amendment_flags("has extended the expiration date; shares accepted for purchase")}]
    assert terms.outcome(ext, e0)["status"] == "unknown"
    term = [{"filing_date": date(2015, 3, 1), **terms.amendment_flags("the Company terminated the tender offer")}]
    assert terms.outcome(term, e0) == {"status": "terminated", "date": date(2015, 3, 1)}


def test_ticker_from_display():
    assert terms.ticker_from_display("Xenia Hotels & Resorts, Inc.  (XHR)  (CIK 0001616000)") == "XHR"
    assert terms.ticker_from_display("Global Net Lease, Inc.  (GNL, GNL-PA)  (CIK 0001526113)") == "GNL"
    assert terms.ticker_from_display("ITEX CORP  (CIK 0000860518)") is None


# ----------------------------------------------------------------------------- prices and the cut-off
def test_sentinel_bar_after_cutoff_is_dropped_and_counted():
    days = [date(2026, 7, 30), date(2026, 7, 31), date(2026, 8, 3)]
    c = Counter()
    bars = prices.parse_bars(_chart(days), c)
    assert [b["date"] for b in bars] == days[:2]
    assert c["bar:after_cutoff"] == 1


def test_request_after_cutoff_raises():
    with pytest.raises(HoldoutViolation):
        prices._check(date(2026, 8, 1), date(2027, 1, 1))
    with pytest.raises(HoldoutViolation):
        prices._check(date(2024, 1, 2), rules.PRICE_LAST_DAY["discovery"])
    prices._check(date(2023, 12, 29), rules.PRICE_LAST_DAY["discovery"])


def test_split_after_cutoff_is_dropped_and_unadjust():
    sp = prices.parse_splits(_chart([date(2016, 1, 4)], splits=[(date(2018, 6, 1), 2, 1), (date(2026, 9, 1), 3, 1)]))
    assert sp == [(date(2018, 6, 1), 2.0)]
    bars = [{"date": date(2016, 1, 4), "open": 5.0, "high": 6.0, "low": 4.0, "close": 5.5},
            {"date": date(2019, 1, 4), "open": 5.0, "high": 6.0, "low": 4.0, "close": 5.5}]
    out = prices.unadjust(bars, sp)
    assert out[0]["high"] == 12.0 and out[1]["high"] == 6.0


def test_chart_url_window():
    u = prices.chart_url("ABC", date(2016, 1, 4), date(2016, 2, 1))
    assert "period1=1451865600" in u and "interval=1d" in u


# ----------------------------------------------------------------------------- round trip
def _bars(days, high=10.0, low=9.0):
    return [{"date": d, "open": 9.5, "high": high, "low": low, "close": 9.6, "split_factor": 1.0} for d in days]


def test_round_trip_completed_by_hand():
    from research import nyse_calendar as cal
    e0 = date(2016, 3, 10)  # Thursday
    D = study.entry_session(e0)
    assert D == cal.add_sessions(e0, -3) == date(2016, 3, 7)
    ev = {"e0": "2016-03-10", "t_pess": 10.5, "outcome": "completed", "outcome_date": "2016-03-11"}
    r = study.round_trip(ev, _bars([D]), rules.COSTS)
    assert r["status"] == "outcome"
    assert r["shares"] == 99 and r["notional"] == pytest.approx(990.0)
    assert r["gross"] == pytest.approx(0.05)
    assert r["net"]["primary"] == pytest.approx(0.05 - 0.002 - 10.0 / 990.0)
    assert r["exit_date"] == cal.add_sessions(date(2016, 3, 11), 3).isoformat()


def test_round_trip_terminated_exits_at_next_low_and_capital_cap():
    e0 = date(2016, 3, 10)
    D = study.entry_session(e0)
    ev = {"e0": "2016-03-10", "t_pess": 30.0, "outcome": "terminated", "outcome_date": "2016-03-08"}
    bars = _bars([D], high=20.0) + _bars([date(2016, 3, 9)], high=19.0, low=15.0)
    r = study.round_trip(ev, bars, rules.COSTS)
    assert r["shares"] == 54  # floor(1080 / 20)
    assert r["gross"] == pytest.approx(15.0 / 20.0 - 1)
    ev2 = {**ev, "t_pess": 1500.0}
    assert study.round_trip(ev2, _bars([D], high=1200.0), rules.COSTS)["status"] == "excluded:price_above_capital"
    assert study.round_trip(ev, [], rules.COSTS)["status"] == "excluded:no_entry_bar"


def test_round_trip_unknown_and_integrity_flag():
    e0 = date(2016, 3, 10)
    D = study.entry_session(e0)
    ev = {"e0": "2016-03-10", "t_pess": 40.0, "outcome": "unknown", "outcome_date": None}
    from research import nyse_calendar as cal
    r = study.round_trip(ev, _bars([D, cal.add_sessions(e0, 2)]), rules.COSTS)
    assert r["status"] == "unknown" and r["integrity_ok"] is False and r["gross_unk"] == pytest.approx(-0.1)


# ----------------------------------------------------------------------------- statistics, gate, book
def test_bootstrap_and_gate():
    vals = [0.02] * 20 + [0.01] * 20
    cl = [f"2016-{i % 12 + 1:02d}" for i in range(40)]
    s = study.summarize(vals, cl)
    assert s["mean"] == pytest.approx(0.015) and s["lb95_one_sided"] > 0
    assert study.gate(s, 50, 10)["verdict"] == "PASS"
    assert study.gate(s, 50, 30)["verdict"] == "INDETERMINATE"
    s_neg = study.summarize([-0.01] * 40, cl)
    assert study.gate(s_neg, 50, 10)["verdict"] == "FAIL"
    a = study.summarize(vals, cl)
    assert a == s  # deterministic seed


def test_book_sequential_compounding():
    tr = [{"entry_date": "2016-01-04", "entry": 10.0, "exit": 11.0, "exit_date": "2016-01-20", "adsh": "a"},
          {"entry_date": "2016-02-01", "entry": 10.0, "exit": 11.0, "exit_date": "2016-02-20", "adsh": "b"}]
    b = study.book(tr, date(2016, 1, 1), date(2016, 3, 1), "gross")
    # 99 shares each time (cash 1080 then 1179): +99 USD per trade
    assert b["taken"] == 2 and b["final_usd"] == pytest.approx(1080.0 + 2 * 99.0)


def test_prereg_is_json_and_mentions_the_gate():
    p = rules.prereg()
    json.dumps(p)
    assert p["gate"]["name"] == "QO1" and p["windows"]["discovery"] == ["2016-01-01", "2022-12-31"]
    assert "confirmation" not in p["windows"]
