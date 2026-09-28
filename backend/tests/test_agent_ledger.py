"""
Phase 1.4 / 1.5 — agent ledger: NAV identities, round trips, idempotency,
determinism, random-sequence invariants, execution rules (sells first,
cash scaling, long-only, expiry) and structural guards. Relative tolerance
1e-9 unless stated. All databases live in tmp_path.
"""

import ast
import math
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from agent.ledger import (
    ALL_STATE_TABLES, EXPIRED, FILLED, PAPER_BROKER_DEFAULT, REJECTED,
    CostInputs, Ledger, LedgerConflict, LedgerError, OrderSpec,
)

REL = 1e-9
BACKEND = Path(__file__).resolve().parents[1]
FX = 1.17
ZERO = {"spread": 0.0, "sigma_d": 0.0, "adv_usd": 1.0}


def _new(tmp_path, name="l.db", nav=50_000.0, books=("A",)):
    led = Ledger(tmp_path / name)
    for b in books:
        led.create_book(b, nav, "2026-01-01")
    return led


def _nav_identity_terms(led, book):
    """(sum realized, sum commissions, unrealized at last marks)."""
    fills = led.fills(book)
    realized = sum(f["realized_usd"] for f in fills)
    comm = sum(f["commission_usd"] for f in fills)
    unreal = sum(p["qty"] * (p["last_mark"] - p["avg_cost"])
                 for p in led.positions(book).values())
    return realized, comm, unreal


def _step(led, book, as_of, nxt, orders, opens, closes, fx=FX, cost=None):
    led.place_orders(book, as_of, nxt, orders)
    inputs = {t: CostInputs(open=o, **(cost or ZERO))
              for t, o in opens.items()}
    fills = led.settle_session(book, nxt, inputs, fx)
    snap = led.mark_to_market(book, nxt, closes)
    return fills, snap


# -- 1. / 2. NAV identities ---------------------------------------------------
def test_nav_equals_cash_plus_positions_and_pnl_identity(tmp_path):
    led = _new(tmp_path)
    cost = {"spread": 0.003, "sigma_d": 0.02, "adv_usd": 5e7}
    seq = [
        ([OrderSpec("SPY", 30), OrderSpec("QQQ", 20)],
         {"SPY": 400.0, "QQQ": 500.0}, {"SPY": 404.0, "QQQ": 497.0}),
        ([OrderSpec("SPY", -10), OrderSpec("NVDA", 15)],
         {"SPY": 405.0, "NVDA": 120.0}, {"SPY": 399.0, "NVDA": 125.0,
                                         "QQQ": 501.0}),
        ([OrderSpec("QQQ", -20), OrderSpec("NVDA", 5)],
         {"QQQ": 502.0, "NVDA": 126.0}, {"SPY": 402.0, "NVDA": 124.0}),
    ]
    nav0 = 50_000.0
    for i, (orders, opens, closes) in enumerate(seq):
        _fills, snap = _step(led, "A", f"2026-01-0{i + 1}",
                             f"2026-01-0{i + 2}", orders, opens, closes,
                             cost=cost)
        pos = led.positions("A")
        value = sum(p["qty"] * closes.get(t, p["last_mark"])
                    for t, p in pos.items())
        assert snap["nav"] == pytest.approx(led.cash("A") + value, rel=REL)
        realized, comm, unreal = _nav_identity_terms(led, "A")
        assert snap["nav"] - nav0 == pytest.approx(
            realized + unreal - comm, rel=REL, abs=1e-9 * nav0)


# -- 3. round trips -----------------------------------------------------------
def test_round_trip_zero_costs_keeps_nav(tmp_path):
    led = _new(tmp_path)
    _step(led, "A", "2026-01-01", "2026-01-02", [OrderSpec("SPY", 50)],
          {"SPY": 400.0}, {"SPY": 400.0})
    _f, snap = _step(led, "A", "2026-01-02", "2026-01-05",
                     [OrderSpec("SPY", -50)], {"SPY": 400.0},
                     {"SPY": 400.0}, fx=FX)
    # commission_eur = 0 is exercised below through settle_session
    led2 = _new(tmp_path, "zero.db")
    for as_of, nxt, q in (("2026-01-01", "2026-01-02", 50),
                          ("2026-01-02", "2026-01-05", -50)):
        led2.place_orders("A", as_of, nxt, [OrderSpec("SPY", q)])
        led2.settle_session("A", nxt, {"SPY": CostInputs(400.0, **ZERO)},
                            FX, commission_eur=0.0)
        s2 = led2.mark_to_market("A", nxt, {"SPY": 400.0})
    assert s2["nav"] == pytest.approx(50_000.0, rel=REL)
    assert led2.positions("A") == {}
    # with commission only: the NAV drops by exactly two commissions
    assert snap["nav"] == pytest.approx(50_000.0 - 2 * 2.95 * FX, rel=REL)


def test_round_trip_with_costs_loses_exactly_costs(tmp_path):
    led = _new(tmp_path)
    cost = {"spread": 0.004, "sigma_d": 0.018, "adv_usd": 2e7}
    _step(led, "A", "2026-01-01", "2026-01-02", [OrderSpec("TSLA", 40)],
          {"TSLA": 250.0}, {"TSLA": 250.0}, cost=cost)
    _f, snap = _step(led, "A", "2026-01-02", "2026-01-05",
                     [OrderSpec("TSLA", -40)], {"TSLA": 250.0},
                     {"TSLA": 250.0}, cost=cost)
    fills = led.fills("A")
    lost = sum(f["commission_usd"] + f["slippage_usd"] for f in fills)
    assert lost > 0
    assert 50_000.0 - snap["nav"] == pytest.approx(lost, rel=REL)


# -- 4. idempotency / 5. determinism ------------------------------------------
def _script(led):
    cost = {"spread": 0.002, "sigma_d": 0.015, "adv_usd": 1e8}
    _step(led, "A", "2026-01-01", "2026-01-02",
          [OrderSpec("SPY", 25), OrderSpec("AAPL", 40)],
          {"SPY": 401.3, "AAPL": 190.2}, {"SPY": 402.0, "AAPL": 189.0},
          cost=cost)
    _step(led, "A", "2026-01-02", "2026-01-05",
          [OrderSpec("SPY", -5), OrderSpec("MSFT", 12)],
          {"SPY": 403.1, "MSFT": 410.7}, {"SPY": 399.0, "MSFT": 412.0,
                                          "AAPL": 191.0}, cost=cost)
    led.halt("A", "test", "2026-01-05")
    led.rearm("A")


def test_reapplying_a_batch_is_a_noop(tmp_path):
    led = _new(tmp_path)
    _script(led)
    h = led.state_hash()
    h_all = led.state_hash(ALL_STATE_TABLES)
    led.place_orders("A", "2026-01-02", "2026-01-05",
                     [OrderSpec("SPY", -5), OrderSpec("MSFT", 12)])
    cost = CostInputs(403.1, 0.002, 0.015, 1e8)
    assert led.settle_session("A", "2026-01-05", {"SPY": cost,
                                                  "MSFT": cost}, FX) == []
    led.mark_to_market("A", "2026-01-05", {"SPY": 399.0, "MSFT": 412.0,
                                           "AAPL": 191.0})
    assert led.state_hash() == h
    assert led.state_hash(ALL_STATE_TABLES) == h_all
    with pytest.raises(LedgerConflict):
        led.place_orders("A", "2026-01-02", "2026-01-05",
                         [OrderSpec("SPY", -6)])


def test_two_ledgers_are_bit_identical(tmp_path):
    a = _new(tmp_path, "a.db")
    b = _new(tmp_path, "b.db")
    _script(a)
    _script(b)
    assert a.state_hash(ALL_STATE_TABLES) == b.state_hash(ALL_STATE_TABLES)
    for t in ("positions", "fills", "nav_snapshots"):
        ra = sqlite3.connect(a.path).execute(f"SELECT * FROM {t} "
                                             "ORDER BY 1, 2").fetchall()
        rb = sqlite3.connect(b.path).execute(f"SELECT * FROM {t} "
                                             "ORDER BY 1, 2").fetchall()
        assert ra == rb


# -- 6. random sequences ------------------------------------------------------
def test_random_sequences_keep_long_only_and_cash(tmp_path):
    rng = np.random.default_rng(20260928)
    led = Ledger(tmp_path / "random.db")
    tickers = ["T0", "T1", "T2", "T3", "T4"]
    n_rej = n_scaled = 0
    for s in range(2000):
        book = f"R{s:04d}"
        led.create_book(book, 50_000.0, "2026-01-01")
        price = rng.uniform(5, 500, size=len(tickers))
        for step in range(4):
            as_of, nxt = f"2026-02-{step + 1:02d}", f"2026-02-{step + 2:02d}"
            nav = led.mark_to_market(book, as_of, dict(zip(
                tickers, price)))["nav"]
            target = rng.dirichlet(np.ones(len(tickers))) * \
                rng.uniform(0.2, 1.6)
            held = led.positions(book)
            orders = []
            for t, w, p in zip(tickers, target, price):
                cur = held.get(t, {"qty": 0.0})["qty"]
                want = math.floor(w * nav / p)
                if rng.random() < 0.05:             # try to oversell
                    want = -int(rng.integers(1, 5))
                d = int(want - cur)
                if d:
                    orders.append(OrderSpec(t, d))
            led.place_orders(book, as_of, nxt, orders)
            price = price * np.exp(rng.normal(0, 0.03, size=len(tickers)))
            inputs = {t: CostInputs(float(p), float(rng.uniform(0, 0.01)),
                                    float(rng.uniform(0, 0.05)),
                                    float(rng.uniform(1e5, 1e8)))
                      for t, p in zip(tickers, price)}
            led.settle_session(book, nxt, inputs,
                               float(rng.uniform(1.0, 1.3)))
            assert led.cash(book) >= -1e-9
            assert all(p["qty"] >= 0 for p in led.positions(book).values())
        orders_done = led.orders(book)
        n_rej += sum(o["reason"] == "exceeds_position" for o in orders_done)
        n_scaled += sum(o["reason"] == "scaled_to_cash" for o in orders_done)
    assert n_rej > 0 and n_scaled > 0          # both paths exercised


# -- 7. execution rules and expiry --------------------------------------------
def test_sells_fund_buys_in_the_same_batch(tmp_path):
    led = _new(tmp_path, nav=10_000.0)
    _step(led, "A", "2026-01-01", "2026-01-02", [OrderSpec("X", 90)],
          {"X": 100.0}, {"X": 100.0})
    cash_before = led.cash("A")
    assert cash_before < 1_000
    fills, _s = _step(led, "A", "2026-01-02", "2026-01-05",
                      [OrderSpec("X", -90), OrderSpec("Y", 45)],
                      {"X": 100.0, "Y": 200.0}, {"X": 100.0, "Y": 200.0})
    assert [f["ticker"] for f in fills] == ["X", "Y"]
    assert led.positions("A")["Y"]["qty"] == 45


def test_insufficient_cash_scales_buys_proportionally(tmp_path):
    led = _new(tmp_path, nav=10_000.0)
    fills, _s = _step(led, "A", "2026-01-01", "2026-01-02",
                      [OrderSpec("X", 100), OrderSpec("Y", 60)],
                      {"X": 100.0, "Y": 50.0}, {"X": 100.0, "Y": 50.0})
    q = {f["ticker"]: f["qty"] for f in fills}
    assert q["X"] == int(q["X"]) and q["Y"] == int(q["Y"])
    assert q["X"] < 100 and q["Y"] < 60
    assert abs(q["X"] / 100 - q["Y"] / 60) <= 0.02
    assert led.cash("A") >= 0
    assert all(o["reason"] == "scaled_to_cash" for o in led.orders("A"))


def test_oversell_is_rejected_long_only(tmp_path):
    led = _new(tmp_path)
    _step(led, "A", "2026-01-01", "2026-01-02", [OrderSpec("X", 10)],
          {"X": 100.0}, {"X": 100.0})
    _step(led, "A", "2026-01-02", "2026-01-05", [OrderSpec("X", -11)],
          {"X": 100.0}, {"X": 100.0})
    o = led.orders("A")[-1]
    assert o["status"] == REJECTED and o["reason"] == "exceeds_position"
    assert led.positions("A")["X"]["qty"] == 10


def test_orders_expire_and_never_fill_late(tmp_path):
    led = _new(tmp_path)
    led.place_orders("A", "2026-01-01", "2026-01-02", [OrderSpec("X", 5)])
    # the 2026-01-02 settlement never happened (skipped cycle)
    fills = led.settle_session("A", "2026-01-05",
                               {"X": CostInputs(100.0, **ZERO)}, FX)
    assert fills == []
    o = led.orders("A")[0]
    assert o["status"] == EXPIRED and o["filled_qty"] == 0
    assert led.positions("A") == {}
    led.place_orders("A", "2026-01-05", "2026-01-06", [OrderSpec("X", 5)])
    assert led.expire_orders("A", "2026-01-07") == 1


def test_missing_bar_expires_and_missing_fx_rejects(tmp_path):
    led = _new(tmp_path)
    led.place_orders("A", "2026-01-01", "2026-01-02",
                     [OrderSpec("X", 5), OrderSpec("Y", 5)])
    led.settle_session("A", "2026-01-02", {"X": CostInputs(100.0, **ZERO)},
                       FX)
    st = {o["ticker"]: (o["status"], o["reason"]) for o in led.orders("A")}
    assert st["X"][0] == FILLED and st["Y"] == (EXPIRED, "no_bar")
    led.place_orders("A", "2026-01-02", "2026-01-05", [OrderSpec("X", -5)])
    led.settle_session("A", "2026-01-05", {"X": CostInputs(100.0, **ZERO)},
                       None)
    last = led.orders("A")[-1]
    assert (last["status"], last["reason"]) == (REJECTED, "no_fx_rate")


def test_halt_flag_and_wal(tmp_path):
    led = _new(tmp_path, books=("A", "B"))
    led.halt("B", "kill switch", "2026-01-02")
    assert led.is_halted("B") and not led.is_halted("A")
    led.rearm("B")
    assert not led.is_halted("B")
    mode = sqlite3.connect(led.path).execute(
        "PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"


# -- 8. structural guards -----------------------------------------------------
def test_refuses_paperbroker_database(tmp_path, monkeypatch):
    with pytest.raises(LedgerError):
        Ledger(PAPER_BROKER_DEFAULT)
    alt = tmp_path / "pb.db"
    monkeypatch.setenv("PAPER_BROKER_DB", str(alt))
    with pytest.raises(LedgerError):
        Ledger(alt)
    monkeypatch.setenv("AGENT_LEDGER_DB", str(alt))
    with pytest.raises(LedgerError):
        Ledger()


def test_env_override_for_ledger_path(tmp_path, monkeypatch):
    target = tmp_path / "env_ledger.db"
    monkeypatch.setenv("AGENT_LEDGER_DB", str(target))
    led = Ledger()
    assert led.path == target.resolve() and target.exists()


def _imports(path):
    tree = ast.parse(path.read_text())
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
            out |= {f"{node.module}.{a.name}" for a in node.names}
    return out


def test_agent_package_never_imports_paperbroker_or_ibkr():
    files = sorted((BACKEND / "agent").rglob("*.py"))
    assert files
    for f in files:
        imp = _imports(f)
        assert not any(m.startswith("execution.PaperBroker")
                       or m == "execution.PaperBroker" for m in imp), f
        assert not any(m.startswith("ib_insync") for m in imp), f
        assert "placeOrder" not in f.read_text(), f
