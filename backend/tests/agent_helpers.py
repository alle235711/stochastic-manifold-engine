"""
Shared helpers of the Phase-4 agent tests (not a test module).

TEST CONFIG: the Phase-4 simulations use min_trade_bps = 500 (trades >=
~64 USD) to exercise the order mechanics on many small orders; every other
parameter is the approved configuration. The approved minimum trade is
commission / 100 bps (~335 USD, GATE-4 decision after the deadlock reported
in docs/agent/phase4_report.md); the Phase-5 replay tests use it as is.
"""

import math
from pathlib import Path
from typing import Optional, Tuple

import pytest

from agent.config import AgentConfig, load_config
from agent.cycle import CycleDeps
from agent.eval.mock_backend import RuleBasedBackend
from agent.feature_store import FeatureStore
from agent.ledger import Ledger
from agent.nyse import next_session
from agent.sim import FakeModels, synthetic_provider

TEST_MIN_TRADE_BPS = 500.0


def test_config(min_trade_bps: float = TEST_MIN_TRADE_BPS) -> AgentConfig:
    cfg = load_config()
    return cfg.model_copy(update={"costs": cfg.costs.model_copy(
        update={"min_trade_bps": min_trade_bps})})


test_config.__test__ = False          # not a pytest test


def make_deps(tmp_path: Path, cfg: Optional[AgentConfig] = None,
              provider=None, backend=None, models=None,
              **market) -> Tuple[CycleDeps, list]:
    cfg = cfg or test_config()
    syms = list(cfg.universe.symbols)
    provider = provider or synthetic_provider(syms, **({"n_days": 560}
                                                       | market))
    sess = [str(d) for d in provider.sessions(syms)]

    def nxt(a: str) -> str:
        i = sess.index(a) if a in sess else -1
        return sess[i + 1] if 0 <= i < len(sess) - 1 else \
            str(next_session(a))
    deps = CycleDeps(cfg, Ledger(tmp_path / "ledger.db"),
                     FeatureStore(tmp_path / "features.db"), provider,
                     models or FakeModels(), backend or RuleBasedBackend(),
                     next_session=nxt)
    return deps, sess


def check_invariants(led: Ledger, book: str) -> None:
    """Phase-1 invariants on the latest snapshot of a book."""
    snap = led.last_snapshot(book)
    pos = led.positions(book)
    value = sum(p["qty"] * p["last_mark"] for p in pos.values())
    assert snap["nav"] == pytest.approx(led.cash(book) + value, rel=1e-9)
    assert all(p["qty"] >= 0 for p in pos.values())
    assert led.cash(book) >= -1e-9
    fills = led.fills(book)
    realized = sum(f["realized_usd"] for f in fills)
    comm = sum(f["commission_usd"] for f in fills)
    unreal = sum(p["qty"] * (p["last_mark"] - p["avg_cost"])
                 for p in pos.values())
    init = led.books()[[b["book"] for b in led.books()].index(book)][
        "initial_nav"]
    assert snap["nav"] - init == pytest.approx(
        realized + unreal - comm, rel=1e-9, abs=1e-9 * init)
    assert math.isfinite(snap["drawdown"])
