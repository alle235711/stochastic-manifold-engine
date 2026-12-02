"""Guards of crypto/hlb/study.py: only registered specs are evaluated; validation needs the frozen line and runs once.

Offline: the registry is a temporary file, load_inputs and the book are never reached on refusal paths.
"""

import json

import pytest

from crypto.hlb import study
from research import registry


@pytest.fixture()
def reg(tmp_path, monkeypatch):
    path = tmp_path / "registry.jsonl"
    monkeypatch.setattr(study, "REGISTRY", path)
    monkeypatch.setattr(study, "RESULTS", tmp_path)
    return path


def _spec(tmp_path, name="s1"):
    f = tmp_path / f"{name}.json"
    f.write_text(json.dumps({"name": name, "cumulative_trials": 70,
                             "cells": [{"hyp": "H1", "k": 3, "h": 1, "side": 1, "tiers": [0]}]}, sort_keys=True))
    return f


def test_unregistered_spec_is_refused(reg, tmp_path):
    registry.append_trial("t", label="exploratory", config={"x": 1}, metrics={}, path=reg)
    with pytest.raises(SystemExit, match="not registered"):
        study._registered_spec(_spec(tmp_path))


def test_registered_spec_is_accepted_and_carries_its_line(reg, tmp_path):
    f = _spec(tmp_path)
    sha = study.hashlib.sha256(f.read_bytes()).hexdigest()
    e = registry.append_trial("t", label="exploratory", config={"spec_sha256": sha}, metrics={}, path=reg)
    s = study._registered_spec(f)
    assert s["_line"] == e["entry_hash"] and s["_frozen"] is False


def test_validation_refuses_non_frozen_or_wrong_token(reg, tmp_path, monkeypatch):
    f = _spec(tmp_path)
    sha = study.hashlib.sha256(f.read_bytes()).hexdigest()
    e = registry.append_trial("t", label="exploratory", config={"spec_sha256": sha}, metrics={}, path=reg)
    monkeypatch.setattr(study, "load_inputs", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no load")))
    with pytest.raises(SystemExit, match="frozen"):
        study.run_validation(f, e["entry_hash"])
    f2 = _spec(tmp_path, "s2")
    sha2 = study.hashlib.sha256(f2.read_bytes()).hexdigest()
    e2 = registry.append_trial("t", label="exploratory", config={"spec_sha256": sha2, "frozen": True}, metrics={},
                               path=reg)
    with pytest.raises(SystemExit, match="frozen"):
        study.run_validation(f2, e["entry_hash"])  # token of another line
    assert e2["entry_hash"] != e["entry_hash"]


def test_validation_is_one_shot(reg, tmp_path, monkeypatch):
    f = _spec(tmp_path)
    sha = study.hashlib.sha256(f.read_bytes()).hexdigest()
    e = registry.append_trial("t", label="exploratory", config={"spec_sha256": sha, "frozen": True}, metrics={},
                              path=reg)
    registry.append_trial("t", label="confirmatory", config={"validation_of": e["entry_hash"], "stage": "start"},
                          metrics={}, path=reg)
    monkeypatch.setattr(study, "load_inputs", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no load")))
    with pytest.raises(SystemExit, match="one shot"):
        study.run_validation(f, e["entry_hash"])


def test_btc_hedge_leg_accounting():
    """Long X (flat) hedged with beta=1 short BTC from the fill-bar close: BTC +10% => hedge loses 10% of w,
    plus two taker fees and two slips on the hedge notional; no funding."""
    import numpy as np

    from crypto.hlb.book import Costs, run_book
    from crypto.hlb.grid import Panel
    from crypto.hlb.trades import Trades

    nb = 8
    t_open = 1735689600000 + np.arange(nb) * 14_400_000
    cx = np.full(nb, 100.0)
    cb = np.array([50.0, 50.0, 50.0, 50.0, 52.0, 55.0, 55.0, 55.0])
    c = np.vstack([cx, cb])
    p = Panel("4h", ["X", "BTC"], t_open, c.copy(), c.copy(), c.copy(), c.copy(), np.ones((2, nb)),
              np.ones((2, nb)), dict(szDecimals=np.array([2.0, 5.0]), maxLeverage=np.array([5.0, 40.0])))
    t = Trades(np.array([0]), np.array([2]), np.array([3]), np.array([5]), np.array([1]), np.array([100.0]),
               np.array([True]), np.array([2]), np.array([0.01]), np.array([0.0]))
    beta = np.ones((2, nb))
    cs = Costs(maker=0.0, taker=0.00045, slip={0: 0.0, 1: 0.0, 2: 0.0})
    res = run_book(p, t, costs=cs, K=20, hedge=dict(ref=1, beta=beta, slip=0.0005))
    w = 1 / 20
    expected = w * (-(55.0 - 50.0) / 50.0 - 2 * (0.00045 + 0.0005)) + w * (-0.00045)  # hedge + X exit taker fee
    assert abs(res.daily["net"].sum() - expected) < 1e-12


def test_zero_trade_bar_with_synthetic_range_never_fills():
    import numpy as np

    from crypto.hlb import features, trades
    from crypto.hlb.grid import Panel

    t_open = 1735689600000 + np.arange(3) * 14_400_000
    o = np.array([[100.0, 100.0, 100.0]])
    h = np.array([[100.0, 100.0, 100.0]])
    lo = np.array([[100.0, 80.0, 100.0]])  # deep synthetic low in bar 1
    c = o.copy()
    n_tr = np.array([[5.0, 0.0, 5.0]])  # ... but no trade in bar 1
    p = Panel("4h", ["X"], t_open, o, h, lo, c, np.array([[1.0, 0.0, 1.0]]), n_tr,
              dict(szDecimals=np.array([2.0]), maxLeverage=np.array([5.0])))
    z = np.zeros((1, 3))
    f = features.Features(z, np.full((1, 3), 0.01), z + 1e6, z + 1e6, np.full((1, 3), 999),
                          np.ones((1, 3), dtype=bool), np.zeros((1, 3), dtype=np.int64), {})
    assert len(trades.drm_trades(p, f, k=3, h=0, side=1)) == 0
    n_tr[0, 1] = 1.0
    assert len(trades.drm_trades(p, f, k=3, h=0, side=1)) == 1


def test_worst_intraday_mark_of_a_long_is_bounded_by_its_notional():
    """A maker long filled at L whose bar then prints 1 % of L loses at most w (simple return), never ln(100) w."""
    import numpy as np

    from crypto.hlb.book import Costs, run_book
    from crypto.hlb.grid import Panel
    from crypto.hlb.trades import Trades

    nb = 4
    t_open = 1735689600000 + np.arange(nb) * 14_400_000
    c = np.array([[100.0, 100.0, 100.0, 100.0]])
    lo = np.array([[100.0, 1.0, 100.0, 100.0]])
    p = Panel("4h", ["X"], t_open, c.copy(), c.copy(), lo, c.copy(), np.ones((1, nb)), np.ones((1, nb)),
              dict(szDecimals=np.array([2.0]), maxLeverage=np.array([5.0])))
    t = Trades(np.array([0]), np.array([0]), np.array([1]), np.array([1]), np.array([1]), np.array([90.0]),
               np.array([True]), np.array([2]), np.array([0.01]), np.array([np.log(90.0)]))
    res = run_book(p, t, costs=Costs(maker=0.0, taker=0.0, slip={0: 0, 1: 0, 2: 0}), K=20)
    w = 1 / 20
    assert res.daily["worst_intraday"].min() >= -w - 1e-12
    assert abs(res.daily["worst_intraday"].min() - (-w * (90.0 - 1.0) / 90.0)) < 1e-12
