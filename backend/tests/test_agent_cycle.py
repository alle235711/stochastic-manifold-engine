"""
Phase 4.5 — daily cycle simulated with synthetic data, fake models and the
rule-based LLM: Phase-1 invariants at every cycle, idempotent re-runs,
expiry when a cycle is skipped, halt from the route, --rearm, kill switch,
stale data, LLM fallback, structural guards.
"""

import ast
from pathlib import Path

import pytest

from agent import readonly
from agent.cycle import BOOKS, run_cycle
from agent.eval.mock_backend import RuleBasedBackend
from agent.ledger import ALL_STATE_TABLES, EXPIRED
from agent_helpers import check_invariants, make_deps, test_config
from services.local_llm import LLMUnavailable

BACKEND = Path(__file__).resolve().parents[1]


def test_thirty_cycles_keep_the_invariants(tmp_path):
    deps, sess = make_deps(tmp_path)
    led = deps.ledger
    for as_of in sess[-30:]:
        res = run_cycle(deps, as_of)
        assert res["status"] == "done", res
        for b in BOOKS:
            check_invariants(led, b)
    for b in BOOKS:
        assert len(led.fills(b)) > 0, b                 # books did trade
        assert len(led.nav_history(b)) == 30
    ep = led.epochs()
    assert len(ep) == 1
    calls = led._all("SELECT COUNT(*) AS n FROM llm_calls")[0]["n"]
    assert calls == 30
    dec = led._all("SELECT stance FROM decisions WHERE book = 'B'")
    assert all(r["stance"] is not None for r in dec)


def test_rerunning_a_cycle_is_idempotent(tmp_path):
    deps, sess = make_deps(tmp_path)
    for as_of in sess[-6:-1]:
        run_cycle(deps, as_of)
    h = deps.ledger.state_hash(ALL_STATE_TABLES)
    again = run_cycle(deps, sess[-2])
    assert again["status"] == "already_done"
    assert deps.ledger.state_hash(ALL_STATE_TABLES) == h
    run_cycle(deps, sess[-1])
    assert deps.ledger.state_hash(ALL_STATE_TABLES) != h


def test_orders_expire_when_a_cycle_is_skipped(tmp_path):
    deps, sess = make_deps(tmp_path)
    d1, d2, d3 = sess[-3], sess[-2], sess[-1]
    run_cycle(deps, d1)
    pending = deps.ledger.orders("A", status="PENDING")
    assert pending and all(o["valid_for_session"] == d2 for o in pending)
    run_cycle(deps, d3)                                 # d2 skipped
    for o in deps.ledger.orders("A"):
        if o["as_of"] == d1:
            assert o["status"] == EXPIRED and o["filled_qty"] == 0
    assert all(f["session"] != d2 for f in deps.ledger.fills("A"))


def test_route_halt_stops_trading_and_rearm_restores(tmp_path, monkeypatch):
    deps, sess = make_deps(tmp_path)
    for as_of in sess[-8:-5]:
        run_cycle(deps, as_of)
    readonly.halt("A", deps.ledger.path)                # the route's action
    fills_before = len(deps.ledger.fills("A"))
    res = run_cycle(deps, sess[-5])
    assert res["books"]["A"] == "halted"
    assert len(deps.ledger.fills("A")) == fills_before
    assert not deps.ledger.orders("A", status="PENDING")
    assert all(o["reason"] == "halted" for o in deps.ledger.orders("A")
               if o["as_of"] == sess[-6] and o["status"] == EXPIRED)
    run_cycle(deps, sess[-4])
    assert deps.ledger.cycle(sess[-4], "A")["status"] == "halted"
    monkeypatch.setenv("AGENT_LEDGER_DB", str(deps.ledger.path))
    monkeypatch.setenv("AGENT_FEATURES_DB", str(tmp_path / "f2.db"))
    from agent.daemon import rearm
    rearm("A", deps.cfg)
    assert not deps.ledger.is_halted("A")
    run_cycle(deps, sess[-3])
    run_cycle(deps, sess[-2])
    assert deps.ledger.cycle(sess[-3], "A")["status"] == "done"
    assert len(deps.ledger.fills("A")) > fills_before


def test_kill_switch_liquidates_and_halts(tmp_path):
    deps, sess = make_deps(tmp_path, crash_at=552, crash_size=0.6)
    for as_of in sess[-20:]:
        run_cycle(deps, as_of)
        for b in BOOKS:
            check_invariants(deps.ledger, b)
    events = [e for e in deps.ledger.risk_events()
              if e["kind"] == "kill_switch"]
    assert events, "the crash must trigger the kill switch"
    b = events[0]["book"]
    assert deps.ledger.halt_reason(b) == "kill_switch"
    assert deps.ledger.positions(b) == {}               # liquidated
    last = deps.ledger.cycle(sess[-1], b)
    assert last["status"] == "halted"


def test_stale_data_is_a_recorded_noop(tmp_path):
    deps, sess = make_deps(tmp_path)
    res = run_cycle(deps, "2030-01-02")                 # no bar that day
    assert res["status"] == "noop_stale"
    assert all(deps.ledger.cycle("2030-01-02", b)["status"] == "noop_stale"
               for b in BOOKS)


class _Down(RuleBasedBackend):
    def generate_structured(self, *a, **k):
        raise LLMUnavailable("timeout")


def test_llm_failure_holds_book_b(tmp_path):
    deps, sess = make_deps(tmp_path, backend=_Down())
    for as_of in sess[-4:]:
        assert run_cycle(deps, as_of)["status"] == "done"
    assert deps.ledger.fills("B") == []                 # B held (was empty)
    assert len(deps.ledger.fills("A")) > 0
    ev = [e for e in deps.ledger.risk_events("B")
          if e["kind"] == "llm_fallback"]
    assert len(ev) == 4 and ev[0]["subject"] == "LLMUnavailable"


def test_approved_config_loads_and_test_config_differs_only_in_min_trade():
    from agent.config import load_config
    a = load_config().model_dump()
    b = test_config().model_dump()
    assert a["costs"].pop("min_trade_bps") == 100.0
    assert b["costs"].pop("min_trade_bps") == 500.0
    assert a == b


def _imports(path: Path):
    tree = ast.parse(path.read_text())
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
    return out


@pytest.mark.parametrize("path", sorted(
    list((BACKEND / "agent").rglob("*.py"))
    + [BACKEND / "routes" / "agent.py", BACKEND / "services" /
       "local_llm.py"]), ids=lambda p: p.name)
def test_structural_paper_trading_only(path):
    imp = _imports(path)
    assert not any(m.startswith("ib_insync") for m in imp)
    assert not any(m.startswith("execution.PaperBroker") for m in imp)
    assert "placeOrder" not in path.read_text()
