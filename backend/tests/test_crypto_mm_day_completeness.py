"""
Day completeness of the replay (crypto/mm/simulator.py::Simulator.day_completeness).

Bug found on a real run (SKLUSDT 2023-09-07..09, bulk): the last day was excluded as "partial" because its last
event was at 23:59:58 UTC (legacy rule: more than 1 s before midnight), although the daily archive file had been read
in full — an illiquid symbol simply prints nothing in the last seconds. New rule: bulk = complete when the daily file
was read in full; rec = partial only with a recorded gap or a silence > N min at the start/end of the day.
Synthetic events only.
"""

import pytest

from crypto.mm import report as rep
from crypto.mm.events import Book, Gap, Trade
from crypto.mm.policies import NullPolicy
from crypto.mm.simulator import DEFAULT_PARTIAL_SILENCE_NS, Agent, SimConfig, Simulator
from crypto.mm.sources import day_start_ns

S = 1_000_000_000
MIN = 60 * S
D0 = day_start_ns(__import__("datetime").date(2023, 9, 7))
DAY = 86_400 * S


def _book(t):
    return Book(t, 100.0, 100.1, 1.0, 1.0)


def _run(events, rule, *, silence_min=15.0):
    cfg = SimConfig(
        tick=0.1,
        order_qty=1.0,
        max_units=2,
        capital=1000.0,
        maker_fee=None,
        participation_cap=None,
        horizons_ns=(5 * S,),
        decomp_horizon_ns=5 * S,
        day_completeness=rule,
        partial_silence_ns=int(silence_min * MIN),
    )
    a = Agent("null", NullPolicy(), 0, cfg)
    sim = Simulator([a], cfg)
    sim.run(events)
    return a.days


def _skl_like():
    """3 UTC days, sparse books; the last event of the last day at 23:59:58 (the real case)."""
    ev = []
    for d in range(3):
        base = D0 + d * DAY
        ev += [_book(base + 5 * S), _book(base + 12 * 3600 * S)]
    ev[-1] = _book(D0 + 3 * DAY - 2 * S)  # 23:59:58
    return ev


def test_default_rule_is_the_legacy_one_and_flags_the_skl_case():
    days = _run(_skl_like(), "tail_1s")
    assert [d.day for d in days] == ["2023-09-07", "2023-09-08", "2023-09-09 (partial)"]
    assert "legacy rule" in days[-1].reason


def test_bulk_day_read_in_full_is_complete_even_if_the_last_event_is_at_235958():
    days = _run(_skl_like(), "bulk")
    assert all("(partial)" not in d.day for d in days)
    assert days[-1].covered_s == 86400.0
    assert "read in full" in days[-1].reason and "23:59:58" in days[-1].reason


def test_bulk_never_flags_a_day_partial_even_with_an_early_last_event():
    ev = [_book(D0 + 5 * S), _book(D0 + 3600 * S)]  # a single day, last event at 01:00
    assert not _run(ev, "bulk")[0].day.endswith("(partial)")


def test_rec_complete_day_when_both_ends_are_within_n_minutes():
    ev = [_book(D0 + 10 * MIN), _book(D0 + 12 * 3600 * S), _book(D0 + DAY - 14 * MIN)]
    d = _run(ev, "rec")[0]
    assert "(partial)" not in d.day and d.reason.startswith("complete: recorder coverage")


def test_rec_silence_at_the_start_makes_the_day_partial_with_the_reason():
    ev = [_book(D0 + 3 * 3600 * S), _book(D0 + DAY - 5 * S)]
    d = _run(ev, "rec")[0]
    assert d.day.endswith("(partial)")
    assert "start of the day" in d.reason and "03:00:00" in d.reason
    assert d.covered_s == pytest.approx(DAY / S - 3 * 3600 - 5)


def test_rec_silence_at_the_end_makes_the_day_partial():
    ev = [_book(D0 + 5 * S), _book(D0 + 20 * 3600 * S)]
    d = _run(ev, "rec")[0]
    assert d.day.endswith("(partial)") and "end of the day" in d.reason and "20:00:00" in d.reason


def test_rec_parameter_n_moves_the_threshold():
    ev = [_book(D0 + 20 * MIN), _book(D0 + DAY - 5 * S)]
    assert _run(ev, "rec", silence_min=15)[0].day.endswith("(partial)")
    assert not _run(ev, "rec", silence_min=30)[0].day.endswith("(partial)")
    assert DEFAULT_PARTIAL_SILENCE_NS == 15 * MIN


def test_rec_recorded_gap_in_the_first_minutes_makes_the_day_partial():
    ev = [_book(D0 + 1 * S), Gap(D0 + 5 * MIN, D0 + 2 * MIN), _book(D0 + 5 * MIN + S), _book(D0 + DAY - S)]
    d = _run(ev, "rec")[0]
    assert d.day.endswith("(partial)") and "recorded gap in the first 15 min" in d.reason


def test_rec_gap_in_the_middle_of_the_day_does_not_make_it_partial():
    ev = [
        _book(D0 + S),
        Gap(D0 + 13 * 3600 * S, D0 + 12 * 3600 * S),
        _book(D0 + 13 * 3600 * S + S),
        _book(D0 + DAY - S),
    ]
    assert not _run(ev, "rec")[0].day.endswith("(partial)")


def test_rec_gap_straddling_midnight_flags_the_tail_of_the_previous_day_and_the_head_of_the_next():
    ev = [
        _book(D0 + S),
        _book(D0 + DAY - 10 * MIN),
        Gap(D0 + DAY + 4 * MIN, D0 + DAY - 9 * MIN),
        _book(D0 + DAY + 5 * MIN),
        _book(D0 + 2 * DAY - S),
    ]
    d0, d1 = _run(ev, "rec")
    assert d0.day.endswith("(partial)") and "recorded gap in the last 15 min" in d0.reason
    assert d1.day.endswith("(partial)") and "recorded gap in the first 15 min" in d1.reason


def test_rec_silence_across_midnight_hits_both_days():
    ev = [_book(D0 + S), _book(D0 + DAY - 2 * 3600 * S), _book(D0 + DAY + 2 * 3600 * S), _book(D0 + 2 * DAY - S)]
    d0, d1 = _run(ev, "rec")
    assert d0.day.endswith("(partial)") and "end of the day" in d0.reason
    assert d1.day.endswith("(partial)") and "start of the day" in d1.reason


def test_trade_events_count_as_coverage_and_gap_events_do_not():
    ev = [Trade(D0 + 2 * S, 100.0, 1.0, 1), _book(D0 + 3 * S), Trade(D0 + DAY - 3 * S, 100.0, 1.0, -1)]
    assert not _run(ev, "rec")[0].day.endswith("(partial)")


def test_invalid_rule_and_threshold_are_rejected():
    with pytest.raises(ValueError):
        SimConfig(tick=0.1, order_qty=1.0, max_units=1, capital=1.0, maker_fee=None, day_completeness="x")
    with pytest.raises(ValueError):
        SimConfig(tick=0.1, order_qty=1.0, max_units=1, capital=1.0, maker_fee=None, partial_silence_ns=0)


def test_report_days_table_shows_the_reason_for_used_and_excluded_days():
    meta = {"first_day": "2023-09-07", "last_day": "2023-09-09"}
    for rule, status in (("bulk", "used"), ("tail_1s", "excluded_partial")):
        a = _run(_skl_like(), rule)
        rows = {"null": [dict(r) for r in _rows(a)]}
        det = {d["day"]: d for d in rep.days_detail(rows, meta)}
        assert det["2023-09-09"]["status"] == status and det["2023-09-09"]["reason"]
        assert det["2023-09-07"]["status"] == "used" and det["2023-09-07"]["reason"]


def _rows(days):
    class P:
        name = "null"

    class A:
        policy = P()
        L = 0
        cfg = type("C", (), {"fill_mode": "through"})()

    a = A()
    a.days = days
    return rep.agent_rows(a)
