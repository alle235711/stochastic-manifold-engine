"""
Elfo DSS v2, Phase 2.3 — the v2 EOD cycle on a synthetic market: the
decision waterfall is persisted for every (cycle, book, asset) and satisfies
F1; the exit levels ratchet and protective exits sell to zero then cool
down; A0 never applies an exit; books start from cash at 1,000,000 USD.
"""

import math

import pytest

from agent.cycle_v2 import run_cycle_v2
from models.allocation import waterfall as wf
from agent_v2_helpers import MemoryReview, make_deps_v2

N = 1000
CRASH = N - 12


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("cycle_v2")
    review = MemoryReview()
    deps, sessions, _c = make_deps_v2(tmp, review=review, n_days=N,
                                      crash_at=CRASH, crash_size=0.07,
                                      crash_len=4)
    days = sessions[-30:-1]
    outs = [run_cycle_v2(deps, d) for d in days]
    return deps, days, outs, review


def test_all_books_start_from_cash_and_complete(ran):
    deps, days, outs, _r = ran
    books = {b["book"]: b for b in deps.ledger.books()}
    assert sorted(books) == ["A", "A0", "B", "C", "H", "X"]
    assert all(b["initial_nav"] == 1_000_000.0 for b in books.values())
    assert all(o["status"] == "done" for o in outs)
    assert outs[1]["h_finalized"]["as_of"] == days[0]


def test_waterfall_is_persisted_and_adds_up(ran):
    deps, days, _o, _r = ran
    led = deps.ledger
    syms = list(deps.cfg.symbols)
    n = 0
    for d in days:
        books = ["C", "A", "B", "A0", "X"]
        if d != days[-1]:                    # H is finalised one cycle later
            books.append("H")
        for b in books:
            recs = led.waterfall(d, b)
            assert [r["ticker"] for r in recs] == sorted(syms)
            for r in recs:
                assert [s["step"] for s in r["steps"]] == list(wf.STEPS)
                assert abs(wf.check(r)) <= 1e-12
                n += 1
    assert n > 1000


def test_book_c_has_no_signal_steps_and_a0_no_exit_steps(ran):
    deps, days, _o, _r = ran
    for d in days:
        for r in deps.ledger.waterfall(d, "C"):
            pre = {s["step"]: s["delta"] for s in r["steps"]}
            assert pre["tilt"] == pre["haircut"] == pre["g"] == \
                pre["stance"] == 0.0
        for r in deps.ledger.waterfall(d, "A0"):
            ex = [s for s in r["steps"] if s["step"] == "exits"][0]
            assert ex["delta"] == 0.0 and ex["cause"] is None


def test_protective_exits_after_the_crash_then_cooldown(ran):
    deps, days, _o, review = ran
    led = deps.ledger
    hits = []
    for d in days:
        for lv in led.exit_levels(d, "A"):
            if lv["kind"] == "protective_exit":
                hits.append((d, lv["ticker"]))
    assert hits, "the synthetic crash must trigger protective exits"
    d0, t0 = hits[0]
    i0 = days.index(d0)
    wf0 = led.waterfall(d0, "A", t0)[0]
    assert wf0["w_final"] == 0.0
    assert [s for s in wf0["steps"] if s["step"] == "exits"][0]["cause"] \
        == "protective_exit"
    cool = [led.exit_levels(d, "A") for d in days[i0 + 1:i0 + 6]]
    kinds = [[r["kind"] for r in lv if r["ticker"] == t0] for lv in cool]
    assert all(k == ["cooldown"] for k in kinds[:len(cool)])
    assert any(it["type"] == "protective_exit" for it in review.items[d0])


def test_ratchet_levels_never_widen_in_the_ledger(ran):
    deps, days, _o, _r = ran
    led = deps.ledger
    for b in ("A", "B", "X"):
        last = {}
        for d in days:
            for lv in led.exit_levels(d, b):
                st = lv["state"]
                t = lv["ticker"]
                if st["status"] != "open":
                    last.pop(t, None)
                    continue
                key = (t, st["entry_session"])
                if key in last:
                    assert st["level_s"] >= last[key] - 1e-15
                last[key] = st["level_s"]


def test_cycle_is_idempotent(ran):
    deps, days, _o, _r = ran
    h = deps.ledger.book_state_hash(["C", "A", "B", "A0", "X"])
    assert run_cycle_v2(deps, days[-1])["status"] == "already_done"
    assert deps.ledger.book_state_hash(["C", "A", "B", "A0", "X"]) == h
    assert math.isfinite(deps.ledger.last_snapshot("B")["nav"])
