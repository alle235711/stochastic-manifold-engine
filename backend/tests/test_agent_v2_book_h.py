"""
Elfo DSS v2 — book H identity and overrides (ADR-07, closure task step 2):
  T-H1  >= 60 simulated cycles (synthetic data, mock Elfo), no analyst
        action, a no-op cycle (missing bar) and a volatile EURUSD: every
        record of H is byte-identical to B's (book id excluded) and the
        returns are equal with ==;
  T-H2  non-override actions (acknowledge, note, accept, late reject) keep
        the identity;
  T-H3  a valid reject on asset j at cycle t: H's target before the gate is
        w_A for j and B's for every other asset; H equals B up to the fills
        of session t and differs from B's fills from t+1 on;
  T-H4  N3: C, A, B, A0 (and X) byte-identical with and without actions.
"""

import json
from datetime import datetime

import pandas as pd
import pytest

from agent.cycle_v2 import run_cycle_v2
from agent.diagnostics.v2.final_metrics import compare_books
from agent.eval.mock_backend import RuleBasedBackendV2
from agent.governor import elfo_v2
from agent.nyse import NY, next_session
from agent.review import open_review
from agent_v2_helpers import LETTERS, make_deps_v2

N_CYCLES = 62
STALE = 30                                   # index of the no-op session


def _ny(day, hh, mm=0):
    d = pd.Timestamp(day)
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=NY)


def _env(tmp, actions=None):
    """Synthetic market, mock Elfo, review queue; `actions` is a callable
    (review, day, index) applied after each EOD."""
    deps, sessions, cache = make_deps_v2(tmp, symbols=LETTERS, n_days=1000)
    days = sessions[-(N_CYCLES + 1):-1]
    # volatile EURUSD: the commission changes every day (borderline trades)
    fx = cache.daily("EURUSD=X")
    fx.loc[:, ["Open", "High", "Low", "Close"]] = [
        [v, v, v, v] for v in (1.0 + 0.3 * (pd.Series(range(len(fx))) % 2))]
    cache.put_daily("EURUSD=X", fx, replace=True)
    # a missing bar: the cycle of days[STALE] is a recorded no-op
    cache._conn.execute("DELETE FROM daily WHERE ticker = ? AND date = ?",
                        (LETTERS[0], days[STALE]))
    cache._conn.commit()
    from agent.data.market_cache import CacheProvider
    deps.provider = CacheProvider(cache, LETTERS)
    review = open_review(deps.cfg, path=tmp / "review.db")
    deps.review = review
    deps.elfo = elfo_v2(RuleBasedBackendV2(), deps.cfg)
    outs = []
    for i, d in enumerate(days):
        outs.append(run_cycle_v2(deps, d))
        if actions is not None:
            actions(review, d, i)
    return deps, days, outs, review


def _divergences(review, day):
    return [x for x in review.items(now=_ny(day, 18))
            if x["session"] == day and x["type"] == "elfo_divergence"]


def _returns(led, book):
    nav = led.nav_history(book)
    return [b["nav"] / a["nav"] - 1.0 for a, b in zip(nav, nav[1:])]


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    return _env(tmp_path_factory.mktemp("h_plain"))


def test_h1_identity_without_actions(plain):
    deps, days, outs, _r = plain
    assert outs[STALE]["status"] == "noop_stale"
    assert sum(o["status"] == "done" for o in outs) == N_CYCLES - 1
    res = compare_books(deps.ledger._conn, "B", "H")
    assert res["identical"], res.get("first")
    assert res["records"]["target_before_gate"] >= 60 * len(LETTERS)
    assert res["records"]["orders"] > 0 and res["records"]["fills"] > 0
    # borderline trades (minimum-trade rule, EURUSD-dependent) are exercised
    assert any("min_trade" in (r["binding"] or "") for r in
               deps.ledger._conn.execute(
                   "SELECT binding FROM decisions WHERE book = 'H'"))
    rb, rh = _returns(deps.ledger, "B"), _returns(deps.ledger, "H")
    assert len(rb) >= 59 and rh == rb                       # exact equality
    assert deps.ledger.cash("H") == deps.ledger.cash("B")
    assert deps.ledger.positions("H") == deps.ledger.positions("B")


def _non_override_actions(review, day, i):
    div = _divergences(review, day)
    if len(div) < 4 or i % 7:
        return
    nxt = str(next_session(day))
    review.act(div[0]["id"], "acknowledge", now=_ny(day, 18, 1))
    review.act(div[0]["id"], "accept", "ok", now=_ny(day, 18, 2))
    review.act(div[1]["id"], "note", "visto", now=_ny(day, 18, 3))
    review.act(div[2]["id"], "accept", now=_ny(day, 18, 4))
    review.act(div[3]["id"], "reject", "tardi", now=_ny(nxt, 9, 1))


def test_h2_non_override_actions_keep_the_identity(tmp_path):
    deps, days, _o, review = _env(tmp_path, _non_override_actions)
    acts = [a["action"] for a in review.actions()]
    assert {"acknowledge", "accept", "note", "reject"} <= set(acts)
    assert not any(a["in_h_window"] for a in review.actions()
                   if a["action"] == "reject")
    res = compare_books(deps.ledger._conn, "B", "H")
    assert res["identical"], res.get("first")
    assert _returns(deps.ledger, "H") == _returns(deps.ledger, "B")


REJECT_AT = 40


@pytest.fixture(scope="module")
def rejected(tmp_path_factory):
    state = {}

    def act(review, day, i):
        if i != REJECT_AT:
            return
        # the divergence with the lowest B weight: its override is not
        # absorbed by the per-name cap, so the fills must change
        it = min(_divergences(review, day),
                 key=lambda x: (x["detail"]["w_b"], x["ticker"]))
        review.act(it["id"], "reject", "no", now=_ny(day, 20))
        state.update(day=day, ticker=it["ticker"])
    deps, days, outs, review = _env(tmp_path_factory.mktemp("h_rej"), act)
    return deps, days, outs, state


def test_h3_a_valid_reject_changes_only_h_from_the_next_fill(rejected):
    deps, days, outs, st = rejected
    led, t, j = deps.ledger, st["day"], st["ticker"]
    t1 = days[days.index(t) + 1]
    hb = {r["ticker"]: r for r in led.waterfall(t, "H")}
    bb = {r["ticker"]: r for r in led.waterfall(t, "B")}

    def step(rec, name):
        return next(s for s in rec["steps"] if s["step"] == name)
    assert step(hb[j], "stance")["value"] == step(bb[j], "g")["value"]
    assert step(hb[j], "stance")["cause"]["analyst"] == "reject"
    for k in LETTERS:
        if k != j:
            assert step(hb[k], "stance") == step(bb[k], "stance")
    # identical up to (and including) the fills of session t
    for book_rows in (led.fills("H"), led.fills("B")):
        assert book_rows
    fh = [f for f in led.fills("H") if f["session"] <= t]
    fb = [f for f in led.fills("B") if f["session"] <= t]
    strip = [{k: v for k, v in f.items() if k not in ("book", "order_key")}
             for f in fh]
    assert strip == [{k: v for k, v in f.items()
                      if k not in ("book", "order_key")} for f in fb]
    nav_h = {s["as_of"]: s["nav"] for s in led.nav_history("H")}
    nav_b = {s["as_of"]: s["nav"] for s in led.nav_history("B")}
    assert all(nav_h[d] == nav_b[d] for d in days if d <= t and d in nav_b)
    # different from session t+1 on
    fj_h = [f for f in led.fills("H") if f["session"] == t1
            and f["ticker"] == j]
    fj_b = [f for f in led.fills("B") if f["session"] == t1
            and f["ticker"] == j]
    assert fj_h != fj_b
    assert outs[days.index(t1)]["h_finalized"]["rejected"] == [j]


def test_h4_n3_protocol_books_are_unchanged_by_actions(plain, rejected):
    da, db = plain[0], rejected[0]
    for books in (["C", "A", "B", "A0"], ["X"]):
        assert da.ledger.book_state_hash(books) == \
            db.ledger.book_state_hash(books)
    assert da.ledger.book_state_hash(["H"]) != \
        db.ledger.book_state_hash(["H"])
    # H's fields never reach the cycle records of the other books
    for r in da.ledger._conn.execute("SELECT detail FROM cycles WHERE "
                                     "book != 'H' AND status = 'done'"):
        assert "divergent" not in json.loads(r["detail"])
