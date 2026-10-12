"""
Phase 2.7 / 2.8 — risk gate: 10,000 seeded random cases (Sigma with
negative correlations too) for K membership, idempotence, invariance on K,
turnover, de-risking and the rounding loop; unit tests for the kill switch,
the daily-loss rule, the minimum trade and the participation cap.
"""

import numpy as np
import pytest

from models.allocation.costs import min_trade_value
from models.allocation.risk_gate import (
    TOL, GateLimits, apply_turnover, finalize, in_k, liquidity_caps,
    project, run_gate, vol,
)

LIM = GateLimits()


def _sigma(rng, n):
    """Random daily covariance with mixed-sign correlations."""
    f = rng.normal(0, 1, (n, max(1, n // 3))) * rng.choice([-1, 1], (n, 1))
    c = f @ f.T + np.diag(rng.uniform(0.2, 1.0, n))
    d = np.sqrt(np.diag(c))
    corr = c / np.outer(d, d)
    sig = rng.uniform(0.005, 0.05, n)
    return np.outer(sig, sig) * corr


def _case(rng):
    n = int(rng.integers(2, 17))
    sigma = _sigma(rng, n)
    ub = np.minimum(LIM.w_max, rng.uniform(0.01, 0.15, n))
    clusters = None if rng.random() < 0.2 else [
        f"C{int(k)}" if rng.random() > 0.1 else None
        for k in rng.integers(1, 5, n)]
    w = rng.dirichlet(np.ones(n)) * rng.uniform(0.0, 2.0)
    w_cur = rng.dirichlet(np.ones(n)) * rng.uniform(0.0, 1.2)
    if rng.random() < 0.5:
        w_cur, _b = project(w_cur, ub, clusters, LIM, sigma)
    return n, sigma, ub, clusters, w, w_cur


def test_random_cases_projection_turnover_and_rounding():
    rng = np.random.default_rng(20260928)
    n_in = n_out = 0
    for _ in range(10_000):
        n, sigma, ub, cl, w, w_cur = _case(rng)
        w_k, _b = project(w, ub, cl, LIM, sigma)
        assert in_k(w_k, ub, cl, LIM, sigma, tol=TOL)
        again, _b = project(w_k, ub, cl, LIM, sigma)
        np.testing.assert_allclose(again, w_k, rtol=0, atol=1e-12)
        cur_ok = in_k(w_cur, ub, cl, LIM, sigma)
        if cur_ok:
            same, _b = project(w_cur, ub, cl, LIM, sigma)
            np.testing.assert_array_equal(same, w_cur)
        w_fin, theta = apply_turnover(w_cur, w_k, cur_ok, LIM.turnover_max)
        if cur_ok:
            n_in += 1
            assert np.abs(w_fin - w_cur).sum() <= LIM.turnover_max + 1e-12
            assert in_k(w_fin, ub, cl, LIM, sigma, tol=TOL)
        else:
            n_out += 1
            np.testing.assert_array_equal(w_fin, w_k)
            assert theta == 1.0
        prices = rng.uniform(5, 800, n)
        nav = float(rng.uniform(1e4, 2e5))
        held = np.floor(w_cur * nav / prices)
        adv = rng.uniform(1e5, 1e9, n)
        fin = finalize(w_fin, held * prices / nav, held, prices, nav, adv,
                       ub, cl, LIM, sigma, commission_usd=3.4)
        assert in_k(fin["weights"], ub, cl, LIM, sigma, tol=TOL)
        assert np.all(fin["shares"] >= 0)
        assert np.all(fin["shares"] == np.floor(fin["shares"]))
    assert n_in > 1000 and n_out > 1000                 # both branches


def test_projection_binding_labels():
    sigma = np.diag([0.02 ** 2] * 4)
    ub = np.array([0.10, 0.10, 0.05, 0.10])
    cl = ["A", "A", "B", "B"]
    w, b = project([0.5, 0.3, 0.2, 0.05], ub, cl, LIM, sigma)
    assert "w_max" in b[0] and "liquidity" in b[2]
    assert "cluster" not in b[3] and in_k(w, ub, cl, LIM, sigma)
    w2, b2 = project([0.1] * 4, np.full(4, 0.1), ["A"] * 4, LIM, sigma)
    assert all("cluster" in s for s in b2)
    assert w2.sum() == pytest.approx(0.35)
    big = np.full((4, 4), 0.03 ** 2)
    w3, b3 = project([0.1] * 4, np.full(4, 0.1), None, LIM, big)
    assert vol(w3, big) == pytest.approx(0.15)
    assert all("vol" in s for s in b3)


def test_liquidity_caps():
    caps = liquidity_caps([0.0005, 0.003, 0.006], 0.10, 30.0)
    np.testing.assert_allclose(caps, [0.10, 0.10, 0.05])


def _gate(**kw):
    n = 4
    base = dict(w_prop=np.full(n, 0.08), w_cur=np.full(n, 0.05),
                held=np.full(n, 25.0), prices=np.full(n, 100.0),
                nav=50_000.0, sigma=np.diag([0.01 ** 2] * n),
                clusters=["A", "A", "B", "B"], spreads=np.full(n, 0.001),
                adv_usd=np.full(n, 1e9), commission_usd=3.4)
    base.update(kw)
    return run_gate(**base)


def test_kill_switch_zeroes_the_book():
    out = _gate(drawdown=0.15, adv_usd=np.full(4, 1e4))
    assert out["kill_switch"] and not out["loss_day"]
    assert np.all(out["shares"] == 0)                   # participation waived
    assert all("kill_switch" in b for b in out["binding"])


def test_daily_loss_blocks_increases():
    out = _gate(day_return=-0.05, w_prop=np.array([0.1, 0.1, 0.0, 0.1]))
    w_cur = np.full(4, 0.05)
    assert out["loss_day"]
    assert np.all(out["w_final"] <= w_cur + 1e-12)
    assert out["w_final"].sum() <= w_cur.sum() + 1e-12
    assert all("loss_day" in b for b in out["binding"])
    assert out["shares"][2] == 0                        # exits still allowed


def test_minimum_trade_rule_in_gate():
    comm = 3.4
    tiny = min_trade_value(comm) / 50_000.0 * 0.5     # half the minimum
    out = _gate(w_prop=np.full(4, 0.05 + tiny))
    assert np.all(out["orders"] == 0)
    assert all("min_trade" in b for b in out["binding"])
    exit_all = _gate(w_prop=np.zeros(4))
    assert np.all(exit_all["shares"] == 0)              # target 0 allowed


def test_participation_cap():
    out = _gate(w_prop=np.full(4, 0.10), w_cur=np.zeros(4),
                held=np.zeros(4), adv_usd=np.full(4, 100_000.0))
    assert np.all(np.abs(out["orders"]) * 100.0 <= 0.01 * 100_000 + 1e-9)
    assert all("participation" in b for b in out["binding"])


def test_turnover_cap_and_derisk_labels():
    out = _gate(w_prop=np.full(4, 0.10), w_cur=np.zeros(4),
                held=np.zeros(4))
    assert out["theta"] == pytest.approx(0.30 / 0.40)      # ||w_K||_1 = 0.4
    assert all("turnover" in b for b in out["binding"])
    over = _gate(w_cur=np.full(4, 0.2), held=np.full(4, 100.0))
    assert not over["cur_in_K"] and over["theta"] == 1.0
    assert all("derisk" in b for b in over["binding"])
