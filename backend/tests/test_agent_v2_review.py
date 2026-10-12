"""
Elfo DSS v2, Phase 5.1 — review queue and book H:
  deterministic priority s_type (1 + 2 held) min(3, m) with its terms;
  idempotent emission; lifecycle new -> acknowledged -> accepted | rejected
  | noted; actions on expired items and invalid transitions are refused;
  every action is recorded with its timestamp and note;
  N3: the analyst's actions leave C, A, B, A0 (and X) byte-identical; only
  H changes, and only through divergences rejected before 09:00 New York of
  the next session (later actions are recorded but never reach H).
"""

import json
from datetime import datetime

import pandas as pd
import pytest

from agent.cycle_v2 import run_cycle_v2
from agent.eval.mock_backend import RuleBasedBackendV2
from agent.governor import elfo_v2
from agent.nyse import NY, next_session
from agent.review import ReviewError, open_review, priority
from agent_v2_helpers import LETTERS, make_deps_v2

W = {"protective_exit": 4.0, "protective_breach_intraday": 4.0,
     "systemic_pulse": 3.0, "shock_down": 3.0, "breakout_up": 3.0,
     "elfo_divergence": 2.0, "target_exit": 2.0,
     "target_reached_intraday": 2.0, "data_quality": 1.0,
     "model_failure": 1.0}
PROTO = ["C", "A", "B", "A0", "X"]


def _ny(day, hh, mm=0):
    d = pd.Timestamp(day)
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=NY)


def test_priority_formula_and_terms():
    p = priority(W, "protective_exit", True, 1.0)
    assert p["priority"] == 12.0 and p["held_term"] == 3.0
    assert priority(W, "shock_down", False, 5.2)["priority"] == 9.0
    assert priority(W, "elfo_divergence", True, 1.5)["priority"] == 9.0
    assert priority(W, "data_quality", False, 1.0)["priority"] == 1.0
    assert priority(W, "breakout_up", True, 0.4)["magnitude_term"] == 0.4


def test_lifecycle_expiry_and_audit(tmp_path):
    from agent.config import load_config_v2
    store = open_review(load_config_v2(), path=tmp_path / "r.db")
    t0 = _ny("2026-09-24", 18)
    ids = store.emit_eod("2026-09-24", [
        {"type": "elfo_divergence", "ticker": "AAPL", "held": True,
         "magnitude": 2.0, "reason": "x", "detail": {}},
        {"type": "protective_exit", "ticker": "MSFT", "held": True,
         "magnitude": 1.0, "reason": "y", "detail": {}}], now=t0)
    again = store.emit_eod("2026-09-24", [
        {"type": "elfo_divergence", "ticker": "AAPL", "held": True,
         "magnitude": 2.0, "reason": "x", "detail": {}}], now=t0)
    assert again[0] == ids[0] and len(store.items(now=t0)) == 2
    items = store.items(now=t0)
    # both priorities are 12 (2*3*2 and 4*3*1): ties are ordered by ticker
    assert [i["priority"] for i in items] == [12.0, 12.0]
    assert [i["ticker"] for i in items] == ["AAPL", "MSFT"]
    a = store.act(ids[0], "acknowledge", "visto", now=_ny("2026-09-24", 19))
    assert a["status"] == "acknowledged" and a["in_h_window"]
    b = store.act(ids[0], "reject", "non convinto", now=_ny("2026-09-25", 8))
    assert b["status"] == "rejected" and b["in_h_window"]
    with pytest.raises(ReviewError) as e:
        store.act(ids[0], "accept", now=_ny("2026-09-25", 8, 30))
    assert e.value.code == "invalid_transition"
    with pytest.raises(ReviewError) as e:            # expires at next EOD
        store.act(ids[1], "note", "tardi", now=_ny("2026-09-25", 17, 31))
    assert e.value.code == "expired"
    late = store.act(ids[1], "accept", now=_ny("2026-09-25", 9, 1))
    assert late["status"] == "accepted" and not late["in_h_window"]
    acts = store.actions(ids[0])
    assert [x["action"] for x in acts] == ["acknowledge", "reject"]
    assert acts[1]["note"] == "non convinto" and acts[1]["ts_utc"]
    assert store.rejected_divergences(
        "2026-09-24", _ny(str(next_session("2026-09-24")), 9)) == {"AAPL"}
    with pytest.raises(ReviewError) as e:
        store.act("nope", "accept")
    assert e.value.code == "not_found"


def _env(tmp, actions):
    deps, sessions, _c = make_deps_v2(tmp, symbols=LETTERS, n_days=1000)
    review = open_review(deps.cfg, path=tmp / "review.db")
    deps.review = review
    deps.elfo = elfo_v2(RuleBasedBackendV2(), deps.cfg)
    days = sessions[-7:-1]
    acted = {}
    for i, d in enumerate(days):
        run_cycle_v2(deps, d)
        if actions and i in (1, 3):
            div = [x for x in review.items(now=_ny(d, 18))
                   if x["session"] == d and x["type"] == "elfo_divergence"]
            nxt = str(next_session(d))
            review.act(div[0]["id"], "reject", "no", now=_ny(d, 18, 5))
            review.act(div[1]["id"], "reject", "tardi", now=_ny(nxt, 9, 30))
            acted[d] = (div[0]["ticker"], div[1]["ticker"])
    return deps, days, acted


@pytest.fixture(scope="module")
def n3(tmp_path_factory):
    a = _env(tmp_path_factory.mktemp("n3_none"), False)
    b = _env(tmp_path_factory.mktemp("n3_actions"), True)
    return a, b


def test_n3_analyst_actions_change_only_h(n3):
    (da, days, _x), (db, _d, acted) = n3
    assert acted, "the mock Elfo must produce divergences"
    assert da.ledger.book_state_hash(PROTO) == \
        db.ledger.book_state_hash(PROTO)
    assert da.ledger.book_state_hash(["H"]) != \
        db.ledger.book_state_hash(["H"])


def test_h_applies_only_in_window_rejections(n3):
    (da, days, _x), (db, _d, acted) = n3
    for d, (in_window, late) in acted.items():
        hb = {r["ticker"]: r for r in db.ledger.waterfall(d, "H")}
        ha = {r["ticker"]: r for r in da.ledger.waterfall(d, "H")}
        st = {s["step"]: s for s in hb[in_window]["steps"]}
        assert st["stance"]["cause"]["analyst"] == "reject"
        a_row = {r["ticker"]: r for r in db.ledger.waterfall(d, "A")}
        assert st["stance"]["value"] == pytest.approx(
            {s["step"]: s for s in a_row[in_window]["steps"]}["g"]["value"])
        # the late rejection never reaches H: same as without actions
        assert hb[late]["steps"][:4] == ha[late]["steps"][:4]
        det = json.loads(db.ledger.cycle(d, "H")["detail"])
        assert det["finalized"] and det["rejected"] == [in_window]
