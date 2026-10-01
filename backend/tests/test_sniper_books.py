"""Intraday Sniper: books BH, S0, S, the causal fill, accounting and hard
limits (scripted features, no network, no Ollama)."""

from datetime import timedelta

import pandas as pd
import pytest

from agent.ledger import Ledger
from agent.sniper.books import SniperDeps, run_step
from agent.sniper.clock import SessionClock, fmt, utc
from agent.sniper.data import FrozenBarProvider
from agent.sniper.store import SniperStore
from sniper_helpers import (
    PEERS, SESSIONS, TARGET, FakeBackend, populate, put_calibration,
    scripted_features, sniper_cfg,
)

CFG = sniper_cfg()
GRACE = pd.Timedelta(minutes=3)
SP = 2e-4                                     # frozen spread of the tests
FX = 1.10
COMM = 2.95 * FX
DAY = SESSIONS[7]                             # 2025-11-25, regular


def ny(s):
    return utc(pd.Timestamp(s).tz_localize("America/New_York"))


def neutral(k, s):
    return {}


def make(tmp_path, script=neutral, backend=None, drift=None, name="s.db"):
    st = SniperStore(tmp_path / name)
    b5 = populate(st, SESSIONS, drift=drift, fx=FX)
    put_calibration(st, CFG, SESSIONS[5], shock=0.9, gap=0.1, spread=SP)
    led = Ledger(st.path)
    keys = [(t, "15m") for t in [TARGET, *PEERS]] + [(TARGET, "5m")]
    prov = FrozenBarProvider(st, timedelta(minutes=3), keys,
                             ny(f"{SESSIONS[-1]} 23:00"))
    deps = SniperDeps(CFG, TARGET, st, led, prov, backend=backend,
                      peers=list(PEERS), features=scripted_features(script))
    return deps, b5


def run_session(deps, day, until=None):
    out = []
    for tm in SessionClock.of(day, CFG).step_times(GRACE):
        if until is not None and tm > until:
            break
        out.append(run_step(deps, tm))
    return out


def open5(b5, when):
    return float(b5[TARGET].loc[ny(when), "Open"])


def book(kind):
    return f"{kind}:{TARGET}"


# ── accounting and the causal fill ───────────────────────────────────────
def test_session_fills_costs_and_flat_at_the_end(tmp_path):
    deps, b5 = make(tmp_path)
    res = run_session(deps, DAY)
    assert res[-1]["status"] == "closed"
    led = deps.ledger
    bh = led.fills(book("BH"))
    assert [f["qty"] > 0 for f in bh] == [True, False]
    assert bh[0]["fill_price"] == pytest.approx(
        open5(b5, f"{DAY} 09:30") * (1 + SP / 2))
    assert bh[1]["fill_price"] == pytest.approx(
        open5(b5, f"{DAY} 15:45") * (1 - SP / 2))
    s0 = led.fills(book("S0"))
    # decided at 09:48 -> first 5m bar starting after it: 09:50
    assert s0[0]["fill_price"] == pytest.approx(
        open5(b5, f"{DAY} 09:50") * (1 + SP / 2))
    assert s0[-1]["fill_price"] == pytest.approx(
        open5(b5, f"{DAY} 15:45") * (1 - SP / 2))
    opt = led.fills(book("S0_opt"))
    b15 = deps.store.bars(TARGET, "15m")
    assert opt[0]["fill_price"] == pytest.approx(
        float(b15.loc[ny(f"{DAY} 09:45"), "Open"]) * (1 + SP / 2))
    for b in (book("BH"), book("S0"), book("S0_opt")):
        fills = led.fills(b)
        assert all(f["commission_usd"] == pytest.approx(COMM) for f in fills)
        assert all(f["eurusd"] == FX for f in fills)
        assert led.positions(b) == {}
        spent = sum(f["qty"] * f["fill_price"] + f["commission_usd"]
                    for f in fills)
        assert led.cash(b) == pytest.approx(CFG.book.nav_usd - spent)
        assert led.last_snapshot(b)["nav"] == pytest.approx(led.cash(b))
    assert deps.store.session(DAY, TARGET)["status"] == "closed"


def test_nav_is_marked_at_every_bar_as_cash_plus_position(tmp_path):
    deps, b5 = make(tmp_path)
    clock = SessionClock.of(DAY, CFG)
    b15 = deps.store.bars(TARGET, "15m")
    led = deps.ledger
    for tm in clock.step_times(GRACE)[:10]:
        run_step(deps, tm)
        snap = led.last_snapshot(book("S0"))
        pos = led.positions(book("S0")).get(TARGET)
        close = float(b15.loc[b15.bar_end == tm - GRACE, "Close"].iloc[0])
        val = pos["qty"] * close if pos else 0.0
        assert snap["nav"] == pytest.approx(led.cash(book("S0")) + val)
    assert len(led.nav_history(book("S0"))) == 10


def test_no_trade_without_a_calibration(tmp_path):
    deps, _ = make(tmp_path)
    out = run_step(deps, ny(f"{SESSIONS[3]} 10:03"))
    assert out["status"] == "no_calibration"
    assert deps.ledger.books() == []


def test_replay_is_deterministic(tmp_path):
    a, _ = make(tmp_path, name="a.db")
    b, _ = make(tmp_path, name="b.db")
    run_session(a, DAY)
    run_session(b, DAY)
    assert a.ledger.state_hash() == b.ledger.state_hash()


def test_early_close_session_is_flat_at_12_45(tmp_path):
    deps, b5 = make(tmp_path)
    early = SESSIONS[9]                        # 2025-11-28
    res = run_session(deps, early)
    assert res[-1]["status"] == "closed"
    last = deps.ledger.fills(book("BH"))[-1]
    assert last["fill_price"] == pytest.approx(
        open5(b5, f"{early} 12:45") * (1 - SP / 2))
    assert all(deps.ledger.positions(book(k)) == {} for k in
               ("BH", "S0", "S0_opt"))


# ── S0 and the hard limits ───────────────────────────────────────────────
def test_s0_exits_on_shock_and_reenters_after_two_clear_bars(tmp_path):
    deps, _ = make(tmp_path, lambda k, s: {"wv_shock_pctile": 0.95}
                   if k in (4, 5) else {})
    run_session(deps, DAY)
    fills = deps.ledger.fills(book("S0"))
    sides = ["B" if f["qty"] > 0 else "S" for f in fills]
    assert sides == ["B", "S", "B", "S"]
    clock = SessionClock.of(DAY, CFG)
    e = clock.bar_ends()
    # sell decided at bar 4 (10:45) -> 10:50; re-entry after bars 6 and 7
    assert fills[1]["session"] == fmt(e[4] + pd.Timedelta(minutes=5))
    assert fills[2]["session"] == fmt(e[7] + pd.Timedelta(minutes=5))


def test_trade_budget_reserves_the_final_exit(tmp_path):
    def flip(k, s):
        return {"qd_gap_pctile": 0.05} if k % 3 == 1 else {}
    deps, _ = make(tmp_path, flip)
    run_session(deps, DAY)
    for k in ("S0", "S0_opt"):
        fills = deps.ledger.fills(book(k))
        assert len(fills) <= CFG.book.max_trades_per_session
        assert deps.ledger.positions(book(k)) == {}
    dec = deps.ledger._conn.execute(
        "SELECT binding FROM decisions WHERE book = ?",
        (book("S0"),)).fetchall()
    assert any('"blocked":true' in r[0] for r in dec)


def test_daily_stop_forces_flat_and_blocks_entries(tmp_path):
    deps, _ = make(tmp_path, drift={DAY: -0.0012})
    run_session(deps, DAY)
    ev = deps.store.events(TARGET, DAY, book("S0"), "daily_stop")
    assert ev
    stop_bar = ev[0]["bar_end"]
    fills = deps.ledger.fills(book("S0"))
    assert fills[-1]["qty"] < 0
    assert not [f for f in fills if f["qty"] > 0 and
                f["session"] > stop_bar]
    nav0 = CFG.book.nav_usd
    assert deps.ledger.last_snapshot(book("S0"))["nav"] < nav0 * 0.99
    # BH is a benchmark: no stop, it holds until flat_at
    assert not deps.store.events(TARGET, DAY, book("BH"), "daily_stop")
    assert len(deps.ledger.fills(book("BH"))) == 2


def test_late_step_does_not_decide(tmp_path):
    deps, _ = make(tmp_path)
    run_step(deps, ny(f"{DAY} 09:48"))
    out = run_step(deps, ny(f"{DAY} 10:12"))     # bar 10:00 + 12 min
    assert "late_step" in out["events"]
    assert out["decisions"] == {}


def test_stale_target_bar_is_recorded_and_skipped(tmp_path):
    deps, _ = make(tmp_path)
    run_step(deps, ny(f"{DAY} 09:48"))
    t = ny(f"{DAY} 10:00")
    deps.provider.frames[(TARGET, "15m")] = deps.provider.frames[
        (TARGET, "15m")].loc[lambda d: d.bar_end != t]
    out = run_step(deps, ny(f"{DAY} 10:03"))
    assert "stale_bar" in out["events"] and out["decisions"] == {}
    assert deps.store.steps(TARGET, DAY)[-1]["status"] == "stale_bar"


def test_steps_are_idempotent(tmp_path):
    deps, _ = make(tmp_path)
    run_step(deps, ny(f"{DAY} 09:48"))
    h = deps.ledger.state_hash()
    assert run_step(deps, ny(f"{DAY} 09:50"))["status"] == "already_done"
    assert deps.ledger.state_hash() == h


def test_a_crash_never_leaves_an_overnight_position(tmp_path):
    deps, b5 = make(tmp_path)
    run_session(deps, DAY, until=ny(f"{DAY} 12:03"))
    assert deps.ledger.positions(book("S0"))
    nxt = SESSIONS[8]
    run_step(deps, ny(f"{nxt} 09:48"))
    sells = [f for f in deps.ledger.fills(book("S0")) if f["qty"] < 0]
    assert sells and sells[0]["fill_price"] == pytest.approx(
        open5(b5, f"{DAY} 15:45") * (1 - SP / 2))
    assert deps.store.session(DAY, TARGET)["status"] == "closed"


# ── book S (mock LLM) ────────────────────────────────────────────────────
def test_s_falls_back_to_hold_and_is_flat_at_the_end(tmp_path):
    be = FakeBackend("timeout")
    deps, _ = make(tmp_path, backend=be)
    run_session(deps, DAY)
    assert deps.ledger.fills(book("S")) == []
    assert deps.ledger.fills(book("S_opt")) == []
    ev = deps.store.events(TARGET, DAY, book("S"), "llm_fallback")
    assert len(ev) == 24 and ev[0]["detail"]["reason"] == "LLMUnavailable"
    assert len(be.calls) == 24                     # no retry
    calls = deps.ledger._conn.execute(
        "SELECT valid, telemetry FROM llm_calls WHERE book = ?",
        (book("S"),)).fetchall()
    assert len(calls) == 24 and not any(c[0] for c in calls)


def test_s_follows_the_model_and_records_telemetry(tmp_path):
    def policy(text):
        flat = "st_position: FLAT" in text
        left = int(text.split("st_bars_to_close: ")[1].split("\n")[0])
        return "BUY" if flat and left > 12 else ("SELL" if left <= 12
                                                 else "BUY")
    be = FakeBackend("valid", policy=policy)
    deps, b5 = make(tmp_path, backend=be)
    run_session(deps, DAY)
    fills = deps.ledger.fills(book("S"))
    assert [f["qty"] > 0 for f in fills] == [True, False]
    assert be.preloads == 1
    row = deps.ledger._conn.execute(
        "SELECT prompt_hash, raw_text, valid, telemetry FROM llm_calls "
        "WHERE book = ? ORDER BY as_of LIMIT 1", (book("S"),)).fetchone()
    import json
    tel = json.loads(row[3])
    assert row[0] and row[1] and row[2] == 1
    for k in ("latency_s", "prompt_tokens", "completion_tokens",
              "fingerprint", "prompt_file_hash", "payload_hash"):
        assert tel.get(k) is not None
    assert be.calls[0]["seed"] == CFG.llm.seed and \
        be.calls[0]["max_tokens"] == 150 and be.calls[0]["timeout_s"] == 120
    assert deps.ledger.positions(book("S")) == {}


def test_without_backend_book_s_does_not_exist(tmp_path):
    deps, _ = make(tmp_path)
    run_session(deps, DAY)
    books = {b["book"] for b in deps.ledger.books()}
    assert books == {book("BH"), book("S0"), book("S0_opt")}
    assert deps.store.session(DAY, TARGET)["mode"] == "no_llm"
