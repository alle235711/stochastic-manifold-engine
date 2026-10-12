"""
Elfo DSS v2, Phase 2 — exits (§3.1), risk gate v2 and decision waterfall
(§3.3). Pure-model tests:
  ratchet: l_s never decreases (10,000 random trajectories);
  unit cases: protective trigger, cooldown length, one target trigger per 21
  sessions with the step-up, signal-decay condition, exit on position close;
  exits beat an ADD stance (target 0);
  gate admissibility with exits (10,000 cases): output in K within 1e-10;
  F1: w_core + sum(delta) = w_final within 1e-12 (every record);
  first passage vs a Brownian Monte Carlo (20,000 paths, dt = 1/390):
  P and E[tau] within 3 SE of the barrier-corrected formula, and the
  discretisation bias of the continuous formula documented;
  opening gap below the level: fill at the Open, slippage recorded;
  recomputing the levels is exactly idempotent.
"""

import math

import numpy as np
import pytest

from agent.ledger import CostInputs, Ledger, OrderSpec
from models.allocation import waterfall as wf
from models.allocation.exits import (
    COOLDOWN, OPEN, PROTECTIVE, TARGET, ExitInputs, ExitParams, ExitState,
    exit_slippage, first_passage, sigma_tau, signal_decayed, step,
    target_level,
)
from models.allocation.risk_gate import (
    GateLimits, in_k, liquidity_caps, project, project_steps, run_gate,
    run_gate_v2,
)

P = ExitParams()


def _x(i, close, held=True, sigma1=0.02, h=0.5, entry=None, s_h=None,
       s_c=None):
    return ExitInputs(f"s{i:04d}", i, held, close, sigma1, h, entry, s_h, s_c)


def test_ratchet_never_widens_on_random_trajectories():
    rng = np.random.default_rng(20260929)
    n_traj, n_days = 10_000, 40
    for _ in range(n_traj):
        st = ExitState()
        price = 100.0
        sig = rng.uniform(0.005, 0.05)
        prev = -math.inf
        for i in range(n_days):
            price *= math.exp(rng.normal(0.0, sig))
            s1 = sig * rng.uniform(0.5, 2.0)          # sigma moves daily
            h = rng.uniform(0.3, 0.7) if rng.random() < 0.8 else None
            st, dec = step(st, _x(i, price, sigma1=s1, h=h,
                                  entry=100.0 if i == 0 else None))
            if st.status != OPEN:
                break
            assert st.level_s >= prev
            prev = st.level_s
            assert all(a[1] <= b[1] for a, b in zip(st.ratchet,
                                                    st.ratchet[1:]))


def test_protective_trigger_and_cooldown_length():
    st, dec = step(ExitState(), _x(0, 100.0, entry=100.0))
    assert st.status == OPEN and dec.kind is None
    s5 = sigma_tau(0.02, 0.5, 5)
    assert st.level_s == pytest.approx(math.log(100.0) - 2.5 * s5)
    st, dec = step(st, _x(1, 110.0))                 # new max: ratchet up
    assert st.level_s == pytest.approx(math.log(110.0) - 2.5 * s5)
    lvl = st.level_s
    st, dec = step(st, _x(2, math.exp(lvl) * 0.999))   # close below
    assert dec.kind == PROTECTIVE and dec.cap_factor == 0.0
    assert dec.excluded_from_elfo and st.status == COOLDOWN
    kinds = []
    for i in range(3, 12):
        st, dec = step(st, _x(i, 120.0, held=False))
        kinds.append(dec.kind)
    assert kinds == ["cooldown"] * P.cooldown + [None] * (9 - P.cooldown)
    st, dec = step(st, _x(12, 118.0, entry=118.0))   # re-entry
    assert st.status == OPEN and st.p_entry == pytest.approx(
        math.log(118.0))


def test_target_exit_once_per_21_sessions_and_steps_up():
    st, _d = step(ExitState(), _x(0, 100.0, entry=100.0))
    s21 = sigma_tau(0.02, 0.5, 21)
    lvl1 = target_level(math.log(100.0), 0, s21, P)
    up = math.exp(lvl1) * 1.001
    st, dec = step(st, _x(1, up, s_h=0.08))          # signal still strong
    assert dec.kind is None
    st, dec = step(st, _x(2, up, s_h=0.03))          # decayed: trigger
    assert dec.kind == TARGET and dec.cap_factor == P.f_t
    assert dec.level_t == pytest.approx(lvl1)
    assert st.target_steps == 1 and st.last_target_index == 2
    lvl2 = target_level(math.log(100.0), 1, s21, P)
    assert dec.provenance["level_t_next"] == pytest.approx(lvl2)
    far = math.exp(lvl2) * 1.01
    fired = []
    for i in range(3, 30):
        st, dec = step(st, _x(i, far, s_h=-0.01))
        if dec.kind:
            fired.append((i, dec.kind))
    assert fired == [(23, TARGET)]                   # 2 + 21


def test_signal_decay_rule():
    assert signal_decayed(None, None)
    assert signal_decayed(0.049, -0.2)
    assert not signal_decayed(0.05, None)
    assert not signal_decayed(-0.3, 0.07)


def test_closing_the_position_resets_the_state():
    st, _d = step(ExitState(), _x(0, 100.0, entry=100.0))
    st, dec = step(st, _x(1, 101.0, held=False))
    assert st == ExitState() and dec.kind is None


def test_exits_override_an_add_stance():
    n = 4
    prices = np.full(n, 50.0)
    nav = 1_000_000.0
    held = np.array([1000.0, 1000.0, 0.0, 0.0])
    w_cur = held * prices / nav
    w_a = np.array([0.05, 0.05, 0.05, 0.05])
    w_b = 1.5 * w_a                                   # ADD everywhere
    sigma = np.diag(np.full(n, 1e-4))
    res = run_gate_v2(w_b, w_cur, held, prices, nav, sigma, None,
                      np.full(n, 5e-4), np.full(n, 1e10), 3.4, GateLimits(),
                      exit_caps=[0.0, None, None, None],
                      exit_kinds=[PROTECTIVE, None, None, None])
    assert res["shares"][0] == 0.0 and res["w_final"][0] == 0.0
    assert "protective_exit" in res["binding"][0]
    assert res["w_final"][1] > w_cur[1]


def _random_case(rng):
    n = int(rng.integers(3, 12))
    a = rng.normal(size=(n, n)) * rng.uniform(0.005, 0.03)
    sigma = a @ a.T / n + np.diag(rng.uniform(1e-5, 4e-4, n))
    prices = rng.uniform(5, 800, n)
    nav = float(rng.choice([5e4, 1e6]))
    w_cur = rng.dirichlet(np.ones(n)) * rng.uniform(0, 1.1)
    held = np.floor(w_cur * nav / prices)
    w_cur = held * prices / nav
    w_prop = rng.dirichlet(np.ones(n)) * rng.uniform(0, 1.5) + \
        rng.normal(0, 0.02, n)
    clusters = [f"C{int(x)}" for x in rng.integers(0, 3, n)] \
        if rng.random() < 0.7 else None
    spreads = rng.uniform(1e-4, 5e-3, n)
    adv = rng.uniform(1e5, 1e10, n)
    caps, kinds = [], []
    for i in range(n):
        u = rng.random()
        if u < 0.15:
            caps.append(0.0)
            kinds.append(PROTECTIVE)
        elif u < 0.25:
            caps.append(0.5 * w_cur[i])
            kinds.append(TARGET)
        else:
            caps.append(None)
            kinds.append(None)
    return (w_prop, w_cur, held, prices, nav, sigma, clusters, spreads, adv,
            caps, kinds)


def test_gate_with_exits_is_admissible_and_the_waterfall_adds_up():
    rng = np.random.default_rng(7)
    lim = GateLimits()
    worst = 0.0
    for _ in range(10_000):
        (w_prop, w_cur, held, prices, nav, sigma, clusters, spreads, adv,
         caps, kinds) = _random_case(rng)
        dd = float(rng.choice([0.0, 0.05, 0.2]))
        day = float(rng.choice([0.0, -0.05]))
        res = run_gate_v2(w_prop, w_cur, held, prices, nav, sigma, clusters,
                          spreads, adv, 3.4, lim, dd, day, caps, kinds)
        ub = res["upper_bounds"]
        assert in_k(res["w_final"], ub, clusters, lim, sigma,
                    res["gross_max"], tol=1e-10)
        assert np.all(res["shares"] >= 0)
        for i, c in enumerate(caps):
            if c == 0.0 and not res["kill_switch"]:
                assert res["w_final"][i] <= w_cur[i] + 1e-12
        for i in range(w_prop.size):
            pre = {"tilt": w_prop[i], "haircut": w_prop[i],
                   "g": w_prop[i], "stance": w_prop[i]}
            rec = wf.record(f"X{i}", w_prop[i], pre,
                            wf.gate_values(res["steps"], i),
                            wf.gate_causes(res["binding"][i], res["theta"],
                                           kinds[i]), w_cur[i])
            assert rec["w_final"] == res["w_final"][i]
            worst = max(worst, abs(wf.check(rec)))
    assert worst <= 1e-12


def test_gate_v2_without_exits_equals_v1():
    rng = np.random.default_rng(11)
    for _ in range(500):
        (w_prop, w_cur, held, prices, nav, sigma, clusters, spreads, adv,
         _c, _k) = _random_case(rng)
        a = run_gate(w_prop, w_cur, held, prices, nav, sigma, clusters,
                     spreads, adv, 3.4)
        b = run_gate_v2(w_prop, w_cur, held, prices, nav, sigma, clusters,
                        spreads, adv, 3.4)
        assert np.array_equal(a["shares"], b["shares"])
        assert a["binding"] == b["binding"]
        ub = np.minimum(0.1, liquidity_caps(spreads, 0.1, 30.0))
        w1, _b1 = project(w_prop, ub, clusters, GateLimits(), sigma)
        w2, _b2, st = project_steps(w_prop, ub, clusters, GateLimits(),
                                    sigma)
        assert np.array_equal(w1, w2) and np.array_equal(st["vol"], w1)


def test_waterfall_f1_on_book_stages():
    rec = wf.record("AAA", 0.0123, wf.pre_values("B", 0.0123, 0.0140, 0.5,
                                                 0.0053, 0.00795),
                    {k: v for k, v in zip(wf.GATE_STEPS,
                                          [0.00795, 0.00795, 0.0071, 0.0071,
                                           0.0066, 0.0050, 0.0, 0.0, 0.0,
                                           0.0])},
                    {"stance": "ADD", "exits": PROTECTIVE}, 0.004)
    assert [s["step"] for s in rec["steps"]] == list(wf.STEPS)
    assert rec["action"] == "sell" and abs(rec["residual"]) <= 1e-12
    c = wf.pre_values("C", 0.02, None, None, None, 0.02)
    assert set(c.values()) == {0.02}
    bad = dict(rec, w_final=rec["w_final"] + 1e-9)
    with pytest.raises(wf.WaterfallError):
        wf.check(bad)


def _mc_first_passage(d_s, d_t, sigma, n_paths, dt, seed):
    rng = np.random.default_rng(seed)
    x = np.zeros(n_paths)
    t = np.zeros(n_paths)
    alive = np.ones(n_paths, dtype=bool)
    hit_low = np.zeros(n_paths, dtype=bool)
    sd = sigma * math.sqrt(dt)
    while alive.any():
        k = np.flatnonzero(alive)
        x[k] += rng.normal(0.0, sd, k.size)
        t[k] += dt
        low = x[k] <= -d_s
        high = x[k] >= d_t
        hit_low[k[low]] = True
        alive[k[low | high]] = False
    return hit_low, t


def test_first_passage_against_brownian_monte_carlo():
    sigma = 0.02
    level_s, level_t = math.log(100) - 1.0 * sigma, math.log(100) + \
        1.5 * sigma
    fp = first_passage(math.log(100), level_s, level_t, sigma)
    assert fp["p_protective_first"] == pytest.approx(0.6)
    assert fp["expected_sessions"] == pytest.approx(1.5)
    assert fp["buffer_sigma"] == pytest.approx(1.0)
    n, dt = 20_000, 1.0 / 390
    hit_low, tau = _mc_first_passage(fp["d_s"], fp["d_t"], sigma, n, dt, 3)
    p_mc, t_mc = hit_low.mean(), tau.mean()
    se_p = math.sqrt(p_mc * (1 - p_mc) / n)
    se_t = tau.std(ddof=1) / math.sqrt(n)
    # discrete monitoring detects crossings late: the barriers are
    # effectively shifted outwards by beta sigma sqrt(dt), beta = 0.5826
    # (Broadie-Glasserman-Kou); the continuous formula is the dt -> 0 limit
    shift = 0.5826 * sigma * math.sqrt(dt)
    ds, dT = fp["d_s"] + shift, fp["d_t"] + shift
    p_bgk, t_bgk = dT / (ds + dT), ds * dT / sigma ** 2
    assert abs(p_mc - p_bgk) <= 3 * se_p
    assert abs(t_mc - t_bgk) <= 3 * se_t
    assert abs(p_mc - fp["p_protective_first"]) <= 3 * se_p
    bias_t = t_bgk - fp["expected_sessions"]
    assert 0.03 < bias_t / fp["expected_sessions"] < 0.08   # ~5%, documented
    assert first_passage(math.log(100), level_s, level_s - 1e-3,
                         sigma) is None


def test_opening_gap_below_the_level_fills_at_the_open(tmp_path):
    st, _d = step(ExitState(), _x(0, 100.0, entry=100.0))
    st, dec = step(st, _x(1, 88.0))                  # level ~ 88.8
    assert dec.kind == PROTECTIVE
    led = Ledger(tmp_path / "l.db")
    led.create_book("A", 100_000.0, "s0000")
    led.place_orders("A", "s0000", "s0000", [OrderSpec("AAA", 100)])
    led.settle_session("A", "s0000", {"AAA": CostInputs(100.0)}, 1.1)
    led.place_orders("A", "s0001", "s0002", [OrderSpec("AAA", -100,
                                                       target_weight=0.0)])
    gap_open = 84.0                                  # opens below the level
    fills = led.settle_session("A", "s0002", {"AAA": CostInputs(
        gap_open, spread=0.001)}, 1.1)
    assert len(fills) == 1 and fills[0]["open_price"] == gap_open
    slip = exit_slippage(dec.level_s, fills[0]["fill_price"])
    assert slip["level_price"] == pytest.approx(math.exp(dec.level_s))
    assert slip["slippage_rel"] < 0
    assert fills[0]["fill_price"] == pytest.approx(gap_open * (1 - 0.0005))
    led.close()


def test_recomputing_the_levels_is_idempotent():
    rng = np.random.default_rng(5)
    st = ExitState()
    price = 100.0
    for i in range(60):
        price *= math.exp(rng.normal(0, 0.015))
        x = _x(i, price, sigma1=0.015, h=0.55, entry=100.0 if i == 0
               else None, s_h=float(rng.normal(0, 0.05)))
        a = step(st, x)
        b = step(ExitState.from_dict(st.to_dict()), x)
        assert a == b
        st = a[0]
