"""Offline tests of the Track B HL 01 engine (crypto/hlb: cutoff, grid, features, trades, book, stats).

Synthetic data only; nothing is read from backend/data/.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from crypto.hlb import book, cutoff, features, grid, stats, trades
from crypto.hlb.book import Costs
from crypto.hlb.grid import HOUR_MS, Panel, price_tick, round_limit
from crypto.hlb.trades import Trades
from crypto.holdout import HoldoutViolation

DT = 14_400_000
T0 = (1_700_000_000_000 // DT) * DT
SLIP = {0: 0.003, 1: 0.0015, 2: 0.0005}
COSTS = Costs(maker=0.00015, taker=0.00045, slip=SLIP)


# ---------------------------------------------------------------- helpers
def candle_frame(closes: dict, interval_ms: int = DT, t0: int = T0) -> pd.DataFrame:
    rows = []
    for coin, cl in closes.items():
        prev = cl[0]
        for j, c in enumerate(cl):
            rows.append(dict(coin=coin, t=t0 + j * interval_ms, o=prev, h=max(prev, c) * 1.01,
                             l=min(prev, c) * 0.99, c=c, v=1000.0, n=10))
            prev = c
    return pd.DataFrame(rows)


def meta_frame(coins):
    return pd.DataFrame(dict(coin=list(coins), szDecimals=[2] * len(coins), maxLeverage=[10] * len(coins)))


def mk_trades(rows) -> Trades:
    """rows: (coin, dec, fill, exit, side, entry, maker, tier, sigma, mae)."""
    a = list(zip(*rows))
    return Trades(np.array(a[0], dtype=np.int64), np.array(a[1], dtype=np.int64), np.array(a[2], dtype=np.int64),
                  np.array(a[3], dtype=np.int64), np.array(a[4], dtype=np.int64), np.array(a[5], dtype=float),
                  np.array(a[6], dtype=bool), np.array(a[7], dtype=np.int64), np.array(a[8], dtype=float),
                  np.array(a[9], dtype=float))


# ---------------------------------------------------------------- 1. accounting to the cent
def _accounting_setup():
    nb = 40
    j = np.arange(nb)
    closes = {"AAA": 100.0 + 2.0 * np.sin(0.7 * j) + 0.1 * j, "BBB": 50.0 + 1.5 * np.cos(0.5 * j) - 0.05 * j}
    p = grid.build_panel(candle_frame(closes), "4h", meta_frame(closes))
    assert p.coins == ["AAA", "BBB"]
    h0 = int(p.t_open[0])
    nh = nb * 4
    rates = np.zeros((2, nh))
    rng = np.random.default_rng(5)
    rates[:] = rng.normal(0.0, 1e-4, size=(2, nh))
    # coin AAA, maker long fill bar 10 (hours 40..43), exit bar 13 (hours 52..55)
    rates[0, 40] = 5e-3            # fill-bar open payment: never charged to a maker
    rates[0, 41], rates[0, 42], rates[0, 43] = 1e-4, -2e-4, 5e-5   # both signs inside the fill bar
    rates[0, 56] = 7e-3            # first hour after the exit-bar close: never counted
    # coin BBB, taker short fill bar 20 (hours 80..83), exit bar 22 (hours 88..91)
    rates[1, 80] = 3e-4
    rates[1, 91] = -4e-4
    rates[1, 92] = 9e-3
    rows = [dict(coin=c, time=h0 + hh * HOUR_MS + 7, rate=rates[i, hh]) for i, c in enumerate(p.coins)
            for hh in range(nh)]
    fg = grid.funding_grid(pd.DataFrame(rows), p.coins, h0, h0 + (nh - 1) * HOUR_MS)
    np.testing.assert_array_equal(fg, rates)
    return p, closes, rates, fg, h0


def _hand_pnl(close_path, E, e_close, side, maker_entry, tier, rate_by_hour_open_ms, open_fill, open_exit):
    """Independent hand computation per unit notional. rate_by_hour_open_ms: dict hour_open_ms -> rate."""
    slip = SLIP[tier]
    X = e_close * (1.0 - side * slip)
    pnl = side * (X - E) / E
    pnl -= (COSTS.maker if maker_entry else COSTS.taker)
    pnl -= COSTS.taker * X / E
    fund = 0.0
    end_excl = open_exit + DT
    for ht, r in rate_by_hour_open_ms.items():
        pay = -side * r
        if maker_entry:
            if ht <= open_fill:
                continue
            if ht < open_fill + DT:
                fund += min(pay, 0.0)
                continue
        else:
            if ht < open_fill:
                continue
        if ht < end_excl:
            fund += pay
    return pnl + fund, X, fund


def test_accounting_to_the_cent_maker_long_and_taker_short():
    p, closes, rates, fg, h0 = _accounting_setup()
    L = 98.7654
    EB = closes["BBB"][19]
    t = mk_trades([(0, 9, 10, 13, +1, L, True, 0, 0.01, 0.02),
                   (1, 19, 20, 22, -1, EB, False, 1, 0.01, 0.0)])
    res = book.run_book(p, t, costs=COSTS, funding=fg, funding_h0=h0, K=20)
    tr = res.trades.set_index("coin")
    assert len(tr) == 2
    w = 1.0 / 20
    total = 0.0
    for coin, ci, E, f, e, s, maker, tier in (("AAA", 0, L, 10, 13, 1, True, 0),
                                              ("BBB", 1, EB, 20, 22, -1, False, 1)):
        hours = {h0 + hh * HOUR_MS: rates[ci, hh] for hh in range(rates.shape[1])}
        hand, X, fund = _hand_pnl(closes[coin], E, closes[coin][e], s, maker, tier, hours, int(p.t_open[f]),
                                  int(p.t_open[e]))
        row = tr.loc[coin]
        usd_hand = 1000.0 * w * hand
        assert abs(row["net"] * row["w"] * 1000.0 - usd_hand) < 0.01
        assert row["w"] == pytest.approx(w)
        assert row["exit_px"] == pytest.approx(X)
        assert row["funding"] == pytest.approx(fund, abs=1e-15)
        # identity
        ident = row["gross"] - row["slip_cost"] - row["fee_in"] - row["fee_out"] + row["funding"]
        assert row["net"] == pytest.approx(ident, abs=1e-14)
        total += usd_hand
    # the funding of the two trades is nonzero and exercises both signs
    assert abs(tr["funding"]).min() > 1e-6
    daily_usd = res.daily["net"].sum() * 1000.0
    assert abs(daily_usd - total) < 0.01
    assert abs(res.daily["net"].sum() - (res.trades["net"] * res.trades["w"]).sum()) < 1e-12


def test_funding_edges_are_exact():
    """Changing only the excluded hours (fill-bar open of a maker, hour after the exit close) changes nothing;
    changing an included hour changes the net by exactly w-free rate."""
    p, closes, rates, fg, h0 = _accounting_setup()
    t = mk_trades([(0, 9, 10, 13, +1, 98.7654, True, 0, 0.01, 0.02)])
    base = book.run_book(p, t, costs=COSTS, funding=fg, funding_h0=h0, K=20).trades["net"].iloc[0]
    f2 = fg.copy()
    f2[0, 40] = 0.5
    f2[0, 56] = -0.5
    f2[0, 39] = 0.5
    assert book.run_book(p, t, costs=COSTS, funding=f2, funding_h0=h0, K=20).trades["net"].iloc[0] == base
    f3 = fg.copy()
    f3[0, 55] += 1e-3   # the last included hour: a long pays it
    assert book.run_book(p, t, costs=COSTS, funding=f3, funding_h0=h0, K=20).trades["net"].iloc[0] == \
        pytest.approx(base - 1e-3, abs=1e-15)
    f4 = fg.copy()
    f4[0, 42] = -1e-3   # a receipt for a long inside the fill bar is not counted: net unchanged vs. 0 there
    f5 = fg.copy()
    f5[0, 42] = 0.0
    n4 = book.run_book(p, t, costs=COSTS, funding=f4, funding_h0=h0, K=20).trades["net"].iloc[0]
    n5 = book.run_book(p, t, costs=COSTS, funding=f5, funding_h0=h0, K=20).trades["net"].iloc[0]
    assert n4 == n5


# ---------------------------------------------------------------- 2. fill rule and ticks
def _inert_features(n_c, n_b, sigma=0.01):
    z = np.zeros((n_c, n_b))
    return features.Features(z, np.full((n_c, n_b), sigma), z + 1e6, z + 1e6, np.full((n_c, n_b), 999),
                             np.ones((n_c, n_b), dtype=bool), np.zeros((n_c, n_b), dtype=np.int64), {})


def _scenario_panel(scenarios, base=100.0):
    """scenarios: list of (o1, h1, l1). Bar 0 and 2 are flat at `base`."""
    n_c = len(scenarios)
    o = np.full((n_c, 3), base)
    h, l, c = o.copy(), o.copy(), o.copy()  # noqa: E741
    for i, (o1, h1, l1) in enumerate(scenarios):
        o[i, 1], h[i, 1], l[i, 1] = o1, h1, l1
    t_open = T0 + np.arange(3) * DT
    return Panel("4h", [f"C{i}" for i in range(n_c)], t_open, o, h, l, c, np.ones((n_c, 3)), np.ones((n_c, 3)),
                 dict(szDecimals=np.full(n_c, 2.0), maxLeverage=np.full(n_c, 10.0)))


def _decision0(t: Trades):
    return sorted(int(c) for c, d in zip(t.coin, t.dec) if d == 0)


def test_fill_rule_buy_side():
    k, sig, delta = 2.0, 0.01, 0.5
    raw = np.array([100.0 * math.exp(-k * sig)])
    tick = price_tick(raw, np.array([2.0]))
    L = float(round_limit(raw, tick, +1)[0])
    tk = float(tick[0])
    assert L <= raw[0] and raw[0] - L < tk
    thr_d = L * math.exp(-delta * sig) - tk
    scen = [
        (100.0, 100.0, L),                 # 0 touch: no fill
        (100.0, 100.0, L - tk),            # 1 through by one tick: fill
        (L - 5 * tk, 100.0, L - 100 * tk),  # 2 opens below the buy limit: ALO reject, even with a deep low
        (L, 100.0, L - 100 * tk),          # 3 opens exactly at the limit: reject
        (100.0, 100.0, thr_d),             # 4 deep enough for delta
        (100.0, 100.0, thr_d + 1e-9),      # 5 through the limit but not deep enough for delta
    ]
    p = _scenario_panel(scen)
    f = _inert_features(len(scen), 3)
    t0 = trades.drm_trades(p, f, k=k, h=1, side=+1, delta=0.0)
    assert _decision0(t0) == [1, 4, 5]
    assert t0.entry[t0.dec == 0] == pytest.approx(L)
    t1 = trades.drm_trades(p, f, k=k, h=1, side=+1, delta=delta)
    assert _decision0(t1) == [4]


def test_fill_rule_sell_side():
    k, sig, delta = 2.0, 0.01, 0.5
    raw = np.array([100.0 * math.exp(k * sig)])
    tick = price_tick(raw, np.array([2.0]))
    U = float(round_limit(raw, tick, -1)[0])
    tk = float(tick[0])
    assert U >= raw[0] and U - raw[0] < tk
    thr_d = U * math.exp(delta * sig) + tk
    scen = [
        (100.0, U, 100.0),
        (100.0, U + tk, 100.0),
        (U + 5 * tk, U + 100 * tk, 100.0),  # opens above the sell limit
        (U, U + 100 * tk, 100.0),           # opens exactly at it
        (100.0, thr_d, 100.0),
        (100.0, thr_d - 1e-9, 100.0),
    ]
    p = _scenario_panel(scen)
    f = _inert_features(len(scen), 3)
    t0 = trades.drm_trades(p, f, k=k, h=1, side=-1, delta=0.0)
    assert _decision0(t0) == [1, 4, 5]
    assert t0.entry[t0.dec == 0] == pytest.approx(U)
    t1 = trades.drm_trades(p, f, k=k, h=1, side=-1, delta=delta)
    assert _decision0(t1) == [4]


@pytest.mark.parametrize("px,szd,tick", [(0.012345, 0, 1e-6), (123.456, 2, 0.01), (65000.0, 5, 1.0),
                                         (1.2345, 5, 0.1), (0.5, 0, 1e-5), (9.8765, 2, 1e-4)])
def test_price_tick_matches_hyperliquid_rule(px, szd, tick):
    got = float(price_tick(np.array([px]), np.array([float(szd)]))[0])
    assert got == pytest.approx(tick, rel=1e-9)
    for side in (+1, -1):
        r = float(round_limit(np.array([px]), np.array([got]), side)[0])
        assert (r <= px + 1e-12) if side > 0 else (r >= px - 1e-12)
        assert abs(r - px) < got * (1 + 1e-9)
        # the rounded price obeys: <= 5 significant figures (or an integer) and <= 6 - szd decimals
        dec = 6 - szd
        assert abs(round(r, dec) - r) < 1e-9 * max(1.0, r)
        if r != round(r):
            assert float(f"{r:.5g}") == pytest.approx(r, rel=1e-9)


# ---------------------------------------------------------------- 3. admission
def test_gross_cap_and_busy_coin():
    n_c, nb = 10, 20
    rng = np.random.default_rng(1)
    closes = {f"C{i:02d}": 100 + np.cumsum(rng.normal(0, 0.3, nb)) for i in range(n_c)}
    p = grid.build_panel(candle_frame(closes), "4h", meta_frame(closes))
    rows = [(i, 4, 5, 8, +1, p.c[i, 4], False, 0, 0.01, 0.0) for i in range(n_c)]
    t = mk_trades(rows)
    res = book.run_book(p, t, costs=COSTS, K=10, gross_cap=0.5, seed=11)
    assert res.info["n_accepted"] == math.floor(0.5 * 10)
    assert res.info["dropped_cap"] == 5
    assert res.bars["exposure"].max() == pytest.approx(0.5)
    again = book.run_book(p, t, costs=COSTS, K=10, gross_cap=0.5, seed=11)
    assert list(res.trades["coin_idx"]) == list(again.trades["coin_idx"])
    sets = {tuple(sorted(book.run_book(p, t, costs=COSTS, K=10, gross_cap=0.5, seed=s).trades["coin_idx"]))
            for s in range(20)}
    assert len(sets) > 1 and all(len(s) == 5 for s in sets)
    # a later fill while the book is full (exposure counted through the exit bar) is dropped, one after is taken
    t2 = mk_trades(rows[:5] + [(5, 5, 6, 9, +1, p.c[5, 5], False, 0, 0.01, 0.0),
                               (6, 8, 9, 11, +1, p.c[6, 8], False, 0, 0.01, 0.0)])
    r2 = book.run_book(p, t2, costs=COSTS, K=10, gross_cap=0.5)
    assert sorted(r2.trades["coin_idx"]) == [0, 1, 2, 3, 4, 6]

    busy = mk_trades([(0, 2, 3, 6, +1, 100.0, False, 0, 0.01, 0.0),
                      (0, 4, 5, 8, +1, 100.0, False, 0, 0.01, 0.0),    # fill inside the open position
                      (0, 5, 6, 9, +1, 100.0, False, 0, 0.01, 0.0),    # fill on the exit bar itself
                      (0, 6, 7, 9, +1, 100.0, False, 0, 0.01, 0.0)])   # first fill after the exit bar
    rb = book.run_book(p, busy, costs=COSTS, K=20)
    assert list(rb.trades["fill"]) == [3, 7]
    assert rb.info["dropped_busy"] == 2


# ---------------------------------------------------------------- synthetic panels
def gen_panel(n_c=11, n_b=2500, seed=0, S=4, df_t=4.0, sig_step=0.004, rev=False, rev_thr=1.5, lead=False,
              lead_beta=1.0, regimes=False):
    rng = np.random.default_rng(seed)
    names = ["BTC"] + [f"C{i:02d}" for i in range(n_c - 1)]
    sig_bar = sig_step * math.sqrt(S)
    lp = np.zeros((n_c, n_b + 1))
    o = np.zeros((n_c, n_b))
    h, l, c = o.copy(), o.copy(), o.copy()  # noqa: E741
    prev_dd = np.zeros(n_c)
    prev_ret = np.zeros(n_c)
    prev_sc = np.ones(n_c)
    blk = 60
    nblk = -(-n_b // blk)
    reg = np.exp(0.7 * rng.standard_normal((n_c, nblk))) if regimes else np.ones((n_c, nblk))
    norm = math.sqrt(df_t / (df_t - 2.0))
    for j in range(n_b):
        sc = reg[:, j // blk]
        steps = rng.standard_t(df_t, size=(n_c, S)) * sig_step / norm * sc[:, None]
        drift = np.zeros(n_c)
        if rev:
            drift = 0.5 * np.where(prev_dd >= rev_thr * sig_bar * prev_sc, prev_dd, 0.0)
        if lead:
            drift[1:] = lead_beta * prev_ret[0]
        steps += drift[:, None] / S
        path = lp[:, j][:, None] + np.cumsum(steps, axis=1)
        lp[:, j + 1] = path[:, -1]
        o[:, j] = lp[:, j]
        h[:, j] = np.maximum(lp[:, j], path.max(axis=1))
        l[:, j] = np.minimum(lp[:, j], path.min(axis=1))
        c[:, j] = path[:, -1]
        prev_dd = lp[:, j] - l[:, j]
        prev_ret = c[:, j] - o[:, j]
        prev_sc = sc
    px = lambda a: 100.0 * np.exp(a)  # noqa: E731
    vol = (3000.0 * (1.0 + 0.5 * np.arange(n_c)))[:, None] * np.exp(0.2 * rng.standard_normal((n_c, n_b)))
    t_open = T0 + np.arange(n_b) * DT
    return Panel("4h", names, t_open, px(o), px(h), px(l), px(c), vol, np.full((n_c, n_b), 10.0),
                 dict(szDecimals=np.full(n_c, 2.0), maxLeverage=np.full(n_c, 10.0)))


def panel_to_df(p: Panel, upto: int | None = None) -> pd.DataFrame:
    nb = p.shape[1] if upto is None else upto
    rows = []
    for i, name in enumerate(p.coins):
        rows.append(pd.DataFrame(dict(coin=name, t=p.t_open[:nb], o=p.o[i, :nb], h=p.h[i, :nb], l=p.l[i, :nb],
                                      c=p.c[i, :nb], v=p.v[i, :nb], n=p.n[i, :nb])))
    return pd.concat(rows, ignore_index=True)


def truncate(p: Panel, B: int) -> Panel:
    q = grid.build_panel(panel_to_df(p, B), "4h", meta_frame(p.coins), coins=p.coins)
    q.meta = {k: v.copy() for k, v in p.meta.items()}
    return q


def subpanel_gross(res: book.BookResult) -> np.ndarray:
    """per-trade return from the fill-bar close to the exit bar close (log), zero costs."""
    tr = res.trades
    return (tr["mk3"] - tr["mk0"]).to_numpy()


def tstat(x):
    x = np.asarray(x, float)
    return float(x.mean() / (x.std(ddof=1) / math.sqrt(x.size)))


@pytest.fixture(scope="module")
def panel_rand():
    return gen_panel(seed=101)


@pytest.fixture(scope="module")
def panel_null():
    return gen_panel(seed=202)


@pytest.fixture(scope="module")
def panel_rev():
    return gen_panel(seed=303, rev=True, regimes=True)


@pytest.fixture(scope="module")
def panel_lead():
    return gen_panel(seed=404, lead=True)


FREE = dict(costs=Costs(0.0, 0.0, {0: 0.0, 1: 0.0, 2: 0.0}), K=20, gross_cap=1e9)


# ---------------------------------------------------------------- 4. no look-ahead
def _all_trades(p: Panel, f: features.Features):
    out = {}
    out["H1L"] = trades.drm_trades(p, f, k=1.5, h=3, side=+1)
    out["H1S"] = trades.drm_trades(p, f, k=1.5, h=3, side=-1, delta=0.2)
    out["H1T"] = trades.taker_reversal_trades(p, f, k=2.0, h=2, side=+1)
    out["H1TS"] = trades.taker_reversal_trades(p, f, k=2.0, h=2, side=-1)
    out["H2"] = trades.leadlag_trades(p, f, ref="BTC", z0=1.5, h=2, tiers=[0, 1, 2])
    return out


def _key(t: Trades, e_max: int):
    sel = t.exit < e_max
    cols = np.column_stack([t.coin[sel], t.dec[sel], t.fill[sel], t.exit[sel], t.side[sel]])
    order = np.lexsort((cols[:, 4], cols[:, 1], cols[:, 0]))
    return cols[order], t.entry[sel][order], t.tier[sel][order]


def test_truncation_invariance_features_and_trades(panel_rand):
    p = panel_rand
    B = 1500
    f_full = features.compute(p)
    q = truncate(p, B)
    f_cut = features.compute(q)
    for name in ("logret", "sigma", "notional", "adv", "age", "eligible", "tier"):
        a, b = getattr(f_full, name)[:, :B], getattr(f_cut, name)
        np.testing.assert_array_equal(np.asarray(a, float), np.asarray(b, float), err_msg=name)
    assert f_full.eligible[:, :B].any()
    full, cut = _all_trades(p, f_full), _all_trades(q, f_cut)
    for name in full:
        ka, ea, ta = _key(full[name], B - 1)
        kb, eb, tb = _key(cut[name], B - 1)
        assert ka.shape[0] > 5, name
        np.testing.assert_array_equal(ka, kb, err_msg=name)
        np.testing.assert_array_equal(ea, eb, err_msg=name)
        np.testing.assert_array_equal(ta, tb, err_msg=name)
    # altering every bar >= B must not move any earlier feature
    p2 = Panel(p.interval, p.coins, p.t_open, p.o.copy(), p.h.copy(), p.l.copy(), p.c.copy(), p.v, p.n, p.meta)
    for a in (p2.o, p2.h, p2.l, p2.c):
        a[:, B:] *= 10.0
    f_alt = features.compute(p2)
    for name in ("logret", "sigma", "notional", "adv", "age", "eligible", "tier"):
        np.testing.assert_array_equal(np.asarray(getattr(f_full, name)[:, :B], float),
                                      np.asarray(getattr(f_alt, name)[:, :B], float), err_msg=name)
    # and the trades whose whole life is before B are unchanged
    alt = _all_trades(p2, f_alt)
    for name in full:
        ka, ea, _ = _key(full[name], B - 1)
        kb, eb, _ = _key(alt[name], B - 1)
        np.testing.assert_array_equal(ka, kb, err_msg=name)
        np.testing.assert_array_equal(ea, eb, err_msg=name)


# ---------------------------------------------------------------- 5. null and planted signals
def _h1_long(p, f, **kw):
    t = trades.drm_trades(p, f, k=kw.pop("k", 2.0), h=3, side=+1, **kw)
    return book.run_book(p, t, **FREE)


def test_h1_null_martingale(panel_null):
    p = panel_null
    f = features.compute(p)
    for side in (+1, -1):
        t = trades.drm_trades(p, f, k=1.5, h=3, side=side)
        res = book.run_book(p, t, **FREE)
        x = subpanel_gross(res)
        assert x.size > 500
        z = tstat(x)
        print(f"null H1 side={side}: n={x.size} mean={x.mean():.3e} t={z:.2f}")
        assert abs(z) < 3.0


def test_h1_planted_mean_reversion_and_its_destruction(panel_rev):
    p = panel_rev
    f = features.compute(p)
    base = _h1_long(p, f, k=2.0)
    xb = subpanel_gross(base)
    tb = tstat(xb)
    print(f"planted H1 long: n={xb.size} mean={xb.mean():.3e} t={tb:.2f}")
    assert tb > 3.0 and xb.mean() > 0
    # delayed signal: limits from the close and sigma of the previous bar
    xd = subpanel_gross(_h1_long(p, f, k=2.0, signal_delay=1))
    td = tstat(xd)
    print(f"planted H1 long, signal_delay=1: n={xd.size} mean={xd.mean():.3e} t={td:.2f}")
    assert xd.mean() < 0.75 * xb.mean()
    assert td < tb
    # sigma permuted across time
    rng = np.random.default_rng(7)
    perm = rng.permutation(p.shape[1])
    xp = subpanel_gross(_h1_long(p, f, k=2.0, sigma_override=f.sigma[:, perm]))
    tp = tstat(xp)
    print(f"planted H1 long, sigma permuted: n={xp.size} mean={xp.mean():.3e} t={tp:.2f}")
    assert xp.mean() < 0.85 * xb.mean()
    assert tp < tb


def test_h2_planted_lead_lag_and_its_destruction(panel_lead):
    p = panel_lead
    f = features.compute(p)

    def run(panel, feat, **kw):
        t = trades.leadlag_trades(panel, feat, ref="BTC", z0=1.5, h=1, tiers=[0, 1, 2], **kw)
        res = book.run_book(panel, t, **FREE)
        return res.trades["gross"].to_numpy()

    xb = run(p, f)
    tb = tstat(xb)
    print(f"planted H2: n={xb.size} mean={xb.mean():.3e} t={tb:.2f}")
    assert tb > 3.0 and xb.mean() > 0
    xd = run(p, f, signal_delay=1)
    td = tstat(xd)
    print(f"planted H2, signal_delay=1: n={xd.size} mean={xd.mean():.3e} t={td:.2f}")
    assert abs(td) < 3.0
    # permuted BTC series: same followers, the reference sees its own returns in a shuffled order
    rng = np.random.default_rng(9)
    iB = p.coins.index("BTC")
    r = np.diff(np.log(np.concatenate([[p.o[iB, 0]], p.c[iB]])))
    rp = rng.permutation(r)
    cp = p.o[iB, 0] * np.exp(np.cumsum(rp))
    op = np.concatenate([[p.o[iB, 0]], cp[:-1]])
    p2 = Panel(p.interval, p.coins, p.t_open, p.o.copy(), p.h.copy(), p.l.copy(), p.c.copy(), p.v, p.n, p.meta)
    p2.o[iB], p2.c[iB] = op, cp
    p2.h[iB], p2.l[iB] = np.maximum(op, cp), np.minimum(op, cp)
    f2 = features.compute(p2)
    xp = run(p2, f2)
    tp = tstat(xp)
    print(f"planted H2, permuted BTC: n={xp.size} mean={xp.mean():.3e} t={tp:.2f}")
    assert abs(tp) < 3.0


# ---------------------------------------------------------------- 6. stats
def test_hac_summary_iid():
    rng = np.random.default_rng(3)
    x = 0.1 + rng.standard_normal(2000)
    s = stats.hac_summary(x)
    naive = x.mean() / (x.std(ddof=1) / math.sqrt(x.size))
    assert s["t_hac"] == pytest.approx(naive, rel=0.2)
    assert s["T"] == 2000 and s["lag"] == int(np.floor(4 * (2000 / 100) ** (2 / 9)))
    assert s["mean"] == pytest.approx(x.mean())


def test_deflated_sharpe_decreases_with_trials():
    rng = np.random.default_rng(4)
    x = 0.05 + rng.standard_normal(250)
    d = [stats.deflated_sharpe(x, n)["dsr"] for n in (1, 5, 20, 100, 1000)]
    assert all(a > b for a, b in zip(d, d[1:])), d
    assert 0.0 <= min(d) and max(d) <= 1.0


def test_kelly_m_close_to_mu_over_var():
    rng = np.random.default_rng(5)
    z = rng.standard_normal(4000)
    z = (z - z.mean()) / z.std()
    mu, sd = 0.002, 0.01
    r = mu + sd * z
    mm = np.full(r.size, 1e-6)
    m = stats.kelly_m(r, r, mm, m_cap=60.0)
    target = mu / sd ** 2
    assert 0 < m < 60.0
    assert m == pytest.approx(target, rel=0.15)


def test_growth_paths_extremes_and_ruin():
    T = 50
    zeros = np.zeros(T)
    mm = np.full(T, 0.01)
    g0 = stats.growth_paths(zeros, zeros, mm, 1.0, paths=300)
    assert g0["p_x2"] == 0.0 and g0["p_ruin"] == 0.0
    r = np.full(T, 0.01)
    assert 365 * math.log(1 + 0.01 * 1.0) > math.log(2)
    g1 = stats.growth_paths(r, r, mm, 1.0, paths=300)
    assert g1["p_x2"] == 1.0 and g1["p_ruin"] == 0.0
    # one day whose worst mark crosses maintenance at leverage 10: 1 - 10*0.1 = 0 <= 10*0.01
    worst = r.copy()
    worst[10] = -0.1
    ruin = stats.growth_paths(r, worst, mm, 10.0, paths=300)
    assert ruin["p_ruin"] > 0.99 and ruin["p_x2"] < 0.01
    safe = stats.growth_paths(r, worst, mm, 1.0, paths=300)
    assert safe["p_ruin"] == 0.0
    # kelly_m stops right below the liquidation leverage 1/(0.1+0.01) = 9.09
    r2 = np.full(T, 0.002)
    w2 = r2.copy()
    w2[10] = -0.1
    ms = stats.kelly_m(r2, w2, mm, m_cap=50.0)
    assert 8.0 <= ms < 9.09


# ---------------------------------------------------------------- 7. cutoff
def test_build_panel_refuses_close_time_at_or_after_cut():
    last_ok = cutoff.CUTOFF_MS - DT
    assert last_ok % DT == 0
    ok = pd.DataFrame([dict(coin="A", t=last_ok, o=1, h=1, l=1, c=1, v=1, n=1)])
    grid.build_panel(ok, "4h")  # close = CUTOFF_MS - 1: allowed
    bad = pd.DataFrame([dict(coin="A", t=cutoff.CUTOFF_MS, o=1, h=1, l=1, c=1, v=1, n=1)])
    with pytest.raises(HoldoutViolation):
        grid.build_panel(bad, "4h")
    # open before the cut but close (t + dt - 1) after it
    straddle = pd.DataFrame([dict(coin="A", t=cutoff.CUTOFF_MS - HOUR_MS, o=1, h=1, l=1, c=1, v=1, n=1)])
    with pytest.raises(HoldoutViolation):
        grid.build_panel(straddle, "4h")
    one_h = pd.DataFrame([dict(coin="A", t=cutoff.CUTOFF_MS - HOUR_MS, o=1, h=1, l=1, c=1, v=1, n=1)])
    grid.build_panel(one_h, "1h")


def test_funding_grid_refuses_time_at_or_after_cut():
    h = cutoff.CUTOFF_MS - 2 * HOUR_MS
    ok = pd.DataFrame([dict(coin="A", time=cutoff.CUTOFF_MS - 1, rate=1e-5)])
    grid.funding_grid(ok, ["A"], h, h + HOUR_MS)
    bad = pd.DataFrame([dict(coin="A", time=cutoff.CUTOFF_MS, rate=1e-5)])
    with pytest.raises(HoldoutViolation):
        grid.funding_grid(bad, ["A"], h, h + HOUR_MS)
