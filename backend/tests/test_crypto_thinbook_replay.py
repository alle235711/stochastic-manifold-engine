# flake8: noqa: E501
"""
Thin-book replay engine: accounting to the cent, fill rule, no look-ahead, portfolio, statistics, universe.

Synthetic panels only (no network, no backend/data). Every expected number is computed BY HAND in the test body
(plain arithmetic from the pre-registered rules in crypto/thinbook/rules.py), independently of the engine's code path.

Constants used by hand: hedge cost c = 0.00045 + 0.0005 = 0.00095 per fill, Kraken maker fee 0.0002, taker 0.0005,
latency L = 5 s, phantom threshold 0.001, tick 0.01. Index 100 flat unless a test says otherwise.
"""

import math

import numpy as np
import pytest

from crypto.thinbook import analysis as AN
from crypto.thinbook import carry as CA
from crypto.thinbook import fills as FI
from crypto.thinbook import panel as P
from crypto.thinbook import replay as RP
from crypto.thinbook import rules as R
from crypto.thinbook import stats as ST
from crypto.thinbook import universe as UN

H, M = P.HOUR_MS, P.MIN_MS
START = 1762819200000  # 2025-11-11 00:00 UTC
C_H = 0.00045 + 0.0005
FEE_M, FEE_T = 0.0002, 0.0005

ASK_100 = 10010 * 0.01  # ceil_tick(100 × 1.001) on the 0.01 grid (same float as the engine's product)
BID_100 = 9990 * 0.01  # floor_tick(100 × 0.999)


# ── builders ──────────────────────────────────────────────────────────────────────────────────────────────────
def _arr(x, n):
    a = np.asarray(x, float)
    return np.full(n, float(a)) if a.ndim == 0 else a.astype(float)


def mk_panel(nh=96, *, fk=0.0002, fh=0.0, pih=0.0, ak=None, ic=100.0, ih=None, il=None, mc=None, mh=None, ml=None,
             prints=(), tick=0.01, im=0.05, mm=0.025, hl_lev=5.0, symbol="PF_TESTUSD", start=START):
    nm = nh * 60
    fk = _arr(fk, nh)
    ak = fk * 100.0 if ak is None else _arr(ak, nh)
    hours = start + np.arange(nh, dtype=np.int64) * H
    kf = {"ts_ms": hours, "relative_funding_rate": fk, "funding_rate_abs": ak}
    hf = {"ts_ms": hours + 13, "funding_rate": _arr(fh, nh), "premium": _arr(pih, nh)}
    ic = _arr(ic, nm)
    ih = ic if ih is None else _arr(ih, nm)
    il = ic if il is None else _arr(il, nm)
    mc = ic if mc is None else _arr(mc, nm)
    mh = mc if mh is None else _arr(mh, nm)
    ml = mc if ml is None else _arr(ml, nm)
    mins = start + np.arange(nm, dtype=np.int64) * M
    spot = {"ts_ms": mins, "open": ic, "high": ih, "low": il, "close": ic}
    mark = {"ts_ms": mins, "open": mc, "high": mh, "low": ml, "close": mc}
    pr = None
    if len(prints):
        t, p, q, s, mk = zip(*prints)
        pr = {"ts_ms": np.array(t, np.int64), "price": np.array(p, float), "quantity": np.array(q, float),
              "taker_side": np.array(s, np.int8), "mark_price": np.array(mk, float)}
    return P.build_panel(symbol=symbol, hl_coin="TEST", start_ms=start, end_ms=start + nh * H, tick=tick,
                         initial_margin=im, maintenance_margin=mm, hl_max_leverage=hl_lev, k_funding=kf,
                         h_funding=hf, spot_1m=spot, mark_1m=mark, prints=pr)


def run1(pan, **kw):
    return RP.run([RP.SymbolSim(pan, RP.ReplayConfig(**kw))])


def tt(hour, minute=0, ms=0):
    """Absolute ms of hour:minute of the window plus ms."""
    return START + hour * H + minute * M + ms


def buy(ts, price, qty=5.0, mark=None):
    return (ts, price, qty, 1, price if mark is None else mark)


def sell(ts, price, qty=5.0, mark=None):
    return (ts, price, qty, -1, price if mark is None else mark)


def q75_by_hand(vals):
    v = sorted(vals)
    pos = 0.75 * (len(v) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(v) - 1)
    return max(v[lo] + (pos - lo) * (v[hi] - v[lo]), 0.0)


def approx(x, tol=1e-9):
    return pytest.approx(x, abs=tol, rel=0)


SHORT_KEYS = RP.TERMS


# ══ A. accounting ════════════════════════════════════════════════════════════════════════════════════════════
def _example_panel():
    nh = 96
    fk = np.where(np.arange(nh) < 50, 0.0002, 0.0)
    return mk_panel(nh, fk=fk, prints=[buy(tt(30, 10, 7000), 100.5, 5.0, 100.3), sell(tt(80, 5, 9000), 99.5, 5.0, 99.9)])


def test_A1_round_trip_short_every_term():
    res = run1(_example_panel(), delta=0.001, size_usd=100.0)
    assert len(res["round_trips"]) == 1
    rt = res["round_trips"][0]
    q = 100.0 / 100.1  # coins sold at the ask 100.1
    # entry: short at 100.1, index 100 → quoted margin q × 0.1; fee 0.02
    assert rt["margin_in"] == approx(q * 0.1)
    assert rt["adverse_in"] == approx(0.0)
    # exit: buy-to-close the same coins at the bid 99.9
    assert rt["margin_out"] == approx(q * 0.1)
    assert rt["adverse_out"] == approx(0.0)
    assert rt["basis"] == approx(0.0)
    # hedge: buy at 100 (1+c) on entry, sell at 100 (1−c) on exit: each fill loses q × 100 × c
    assert rt["hedge_cost"] == approx(-2 * q * 100.0 * C_H)
    assert rt["fee_k"] == approx(-(100.0 * FEE_M + q * 99.9 * FEE_M))
    # Kraken funding: rate 0.02 USD/coin/h until hour 50; the entry counts from the END of its fill minute
    minutes = 50 * 60 - (30 * 60 + 11)
    assert rt["fund_k"] == approx(q * 0.02 * minutes / 60.0)
    assert rt["fund_h"] == approx(0.0)
    net = q * 0.1 + q * 0.1 - 2 * q * 100.0 * C_H - (100.0 * FEE_M + q * 99.9 * FEE_M) + q * 0.02 * minutes / 60.0
    assert rt["net"] == approx(net)
    assert rt["entry_usd"] == approx(100.0)
    assert rt["exit_usd"] == approx(q * 99.9)
    assert rt["residual"] == approx(0.0)
    assert rt["exit_reason"] == "carry"
    assert rt["dir"] == -1 and rt["n_entry"] == 1 and rt["n_exit"] == 1
    assert rt["t_first"] == tt(30, 10, 7000) and rt["t_flat"] == tt(80, 5, 9000)
    assert rt["hours"] == approx((tt(80, 5, 9000) - tt(30, 10, 7000)) / H)
    assert rt["phantom_in_usd"] == 0 and rt["phantom_out_usd"] == 0 and rt["taker_out_usd"] == 0
    # one entry episode: quoting from hour 19 (first hour with 20 valid stamps) + L, fully filled by the print
    (ep,) = res["episodes"]
    assert ep["t_start"] == tt(19, 0, 5000) and ep["t_end"] == tt(30, 10, 7000) and ep["t_any"] == ep["t_end"]
    assert ep["full"] is True
    # totals mirror the single round trip
    for k in SHORT_KEYS:
        assert res["totals"][k] == approx(rt[k])


def test_A2_mirror_round_trip_long_via_bid():
    nh = 96
    fk = np.where(np.arange(nh) < 50, -0.0002, 0.0)
    pan = mk_panel(nh, fk=fk, prints=[sell(tt(30, 10, 7000), 99.5, 5.0, 99.7), buy(tt(80, 5, 9000), 100.5, 5.0, 100.2)])
    res = run1(pan, delta=0.001, size_usd=100.0)
    (rt,) = res["round_trips"]
    q = 100.0 / 99.9  # coins bought at the bid 99.9
    assert rt["dir"] == 1
    assert rt["margin_in"] == approx(q * 0.1)  # qk (F0 − p) = q (100 − 99.9)
    assert rt["margin_out"] == approx(q * 0.1)  # sell at the ask 100.1: −q (100 − 100.1)
    assert rt["adverse_in"] == approx(0.0) and rt["adverse_out"] == approx(0.0) and rt["basis"] == approx(0.0)
    assert rt["hedge_cost"] == approx(-2 * q * 100.0 * C_H)  # hedge sells at 100 (1−c), buys at 100 (1+c)
    assert rt["fee_k"] == approx(-(100.0 * FEE_M + q * 100.1 * FEE_M))
    minutes = 50 * 60 - (30 * 60 + 11)
    assert rt["fund_k"] == approx(q * 0.02 * minutes / 60.0)  # rate −0.02, long receives: −q × (−0.02) per hour
    assert rt["entry_usd"] == approx(100.0) and rt["exit_usd"] == approx(q * 100.1)
    net = (2 * q * 0.1 - 2 * q * 100.0 * C_H - (100.0 * FEE_M + q * 100.1 * FEE_M) + q * 0.02 * minutes / 60.0)
    assert rt["net"] == approx(net)
    assert rt["residual"] == approx(0.0)
    assert rt["exit_reason"] == "carry"


def test_A3_hyperliquid_funding_premium_and_hedge_price():
    nh = 96
    hour_of_minute = np.arange(nh * 60) // 60
    ic = 100.0 + 0.1 * hour_of_minute  # steps by 0.1 each hour
    fh = 0.00002 * (1 + np.arange(nh) % 3)
    pih = 0.0003 + 0.0001 * (np.arange(nh) % 4)
    pan = mk_panel(nh, fk=0.0003, fh=fh, pih=pih, ic=ic, prints=[
        buy(tt(30, 10, 7000), 104.0, 5.0, 103.0), sell(tt(80, 5, 9000), 107.0, 5.0, 108.0)])
    res = run1(pan, delta=0.001, size_usd=100.0, max_days=2.0)
    (rt,) = res["round_trips"]
    # entry: F0 = close of hour 30 minute 9 = 103.0; ask = ceil(103.103) = 103.11
    p_in, f0_in = 103.11, 103.0
    q = 100.0 / p_in
    # exit: decided at hour 79 (age 48 h 49 m ≥ 48 h), quoted from there; F0 = 108.0, bid = floor(107.892) = 107.89
    p_out, f0_out = 107.89, 108.0
    assert rt["exit_reason"] == "max_days"
    # hedge: premium of the Hyperliquid row stamped at the END of the hour containing the fill
    pi_in, pi_out = 0.0003 + 0.0001 * (31 % 4), 0.0003 + 0.0001 * (81 % 4)
    h_in = f0_in * (1 + pi_in) * (1 + C_H)  # Kraken sell → hedge buys at the worst index (high = close here)
    h_out = f0_out * (1 + pi_out) * (1 - C_H)  # Kraken buy → hedge sells
    assert rt["basis"] == approx(-q * f0_in * pi_in + q * f0_out * pi_out)
    assert rt["hedge_cost"] == approx(-q * f0_in * (1 + pi_in) * C_H - q * f0_out * (1 + pi_out) * C_H)
    cash = -q * (h_in - p_in) + q * (h_out - p_out) - (100.0 * FEE_M + q * p_out * FEE_M)
    assert rt["cash"] == approx(cash)  # pins the hedge prices h_i
    # Hyperliquid funding: (−q) × index close of the minute before each stamp × rate, stamps 31..80 inclusive
    fund_h = sum(q * (100.0 + 0.1 * (j - 1)) * (0.00002 * (1 + j % 3)) for j in range(31, 81))
    assert rt["fund_h"] == approx(fund_h)  # the hedge is long q coins: it PAYS a positive rate
    minutes = (80 * 60 + 5) - (30 * 60 + 11)  # exit fill minute: counted until its START
    assert rt["fund_k"] == approx(q * 0.03 * minutes / 60.0)  # short receives a positive rate: −(−q) × a
    margins = -q * (f0_in - p_in) + q * (f0_out - p_out)
    assert rt["margin_in"] + rt["margin_out"] == approx(margins)
    assert rt["residual"] == approx(0.0)


def test_A4_adverse_selection_sell_uses_high_buy_uses_low():
    nh, nm = 96, 96 * 60
    m_fill = 30 * 60 + 10
    fade = np.where(np.arange(nh) < 50, 1.0, 0.0)
    # sell: the index high of the fill minute is above the previous close but below the phantom threshold
    ih = np.full(nm, 100.0)
    ih[m_fill] = 100.15
    pan = mk_panel(nh, fk=0.0002 * fade, ih=ih, prints=[buy(tt(30, 10, 7000), 100.5), sell(tt(80, 5, 9000), 99.5)])
    (rt,) = run1(pan, delta=0.001, size_usd=100.0)["round_trips"]
    q = 100.0 / 100.1
    assert rt["adverse_in"] == approx(-q * (100.15 - 100.0))  # qk (F* − F0), qk < 0
    assert rt["margin_in"] == approx(q * 0.1)
    assert rt["adverse_out"] == approx(0.0)
    # the hedge BUY of the entry is priced at the high: h = 100.15 (1+c); the exit hedge SELLS at 100 (1−c)
    h_in, h_out = 100.15 * (1 + C_H), 100.0 * (1 - C_H)
    assert rt["cash"] == approx(-q * (h_in - 100.1) + q * (h_out - 99.9) - 100.0 * FEE_M - q * 99.9 * FEE_M)
    assert rt["hedge_cost"] == approx(-q * 100.15 * C_H - q * 100.0 * C_H)
    # buy: the low of the fill minute is below the previous close; hedge SELL at the low
    il = np.full(nm, 100.0)
    il[m_fill] = 99.85  # bid 99.9, phantom threshold 99.9 × 0.999 = 99.8001
    pan = mk_panel(nh, fk=-0.0002 * fade, il=il, prints=[sell(tt(30, 10, 7000), 99.5), buy(tt(80, 5, 9000), 100.5)])
    (rt,) = run1(pan, delta=0.001, size_usd=100.0)["round_trips"]
    q = 100.0 / 99.9
    assert rt["adverse_in"] == approx(q * (99.85 - 100.0))
    assert rt["margin_in"] == approx(q * 0.1)
    h_in, h_out = 99.85 * (1 - C_H), 100.0 * (1 + C_H)
    assert rt["cash"] == approx(q * (h_in - 99.9) - q * (h_out - 100.1) - 100.0 * FEE_M - q * 100.1 * FEE_M)
    assert rt["hedge_cost"] == approx(-q * 99.85 * C_H - q * 100.0 * C_H)


def test_A5_phantom_arbitrageur_both_sides_and_threshold():
    nm = 96 * 60
    m_ph = 30 * 60 + 10
    # ── ask side: high above ask × 1.001 fills the whole order at the ask, hedge at that high ──────────────────
    ih = np.full(nm, 100.0)
    ih[m_ph] = 100.3
    res = run1(mk_panel(96, ih=ih), delta=0.001, size_usd=100.0)
    rt = res["round_trips"][0]
    q = 100.0 / 100.1
    assert rt["phantom_in_usd"] == approx(100.0) and rt["n_entry"] == 1 and rt["entry_usd"] == approx(100.0)
    assert rt["t_first"] == START + (m_ph + 1) * M - 1  # last millisecond of the minute
    assert rt["margin_in"] == approx(q * 0.1)
    assert rt["adverse_in"] == approx(-q * 0.3)
    # the fill loses at least the threshold: margin + adverse + hedge cost of the entry leg
    entry_pnl = q * 0.1 - q * 0.3 - q * 100.3 * C_H - 100.0 * FEE_M
    assert entry_pnl < -q * 100.0 * 0.001
    # funding counts from the end of the fill minute
    assert res["episodes"][0]["full"] is True and res["episodes"][0]["t_any"] == rt["t_first"]
    # ── threshold exactly reached or not reached: no fill ───────────────────────────────────────────────────────
    ask = FI.quotes(np.full(nm, 100.0), 0.001, 0.01)[1][m_ph]
    for hi in (ask * (1.0 + 0.001), ask * (1.0 + 0.001) - 1e-6, 100.1):
        ih = np.full(nm, 100.0)
        ih[m_ph] = hi
        assert run1(mk_panel(96, ih=ih), delta=0.001, size_usd=100.0)["round_trips"] == []
    ih = np.full(nm, 100.0)
    ih[m_ph] = ask * (1.0 + 0.001) + 1e-6
    assert len(run1(mk_panel(96, ih=ih), delta=0.001, size_usd=100.0)["round_trips"]) == 1
    # a lower phantom threshold (sensitivity φ = 0.05 %) fills the same high
    ih = np.full(nm, 100.0)
    ih[m_ph] = 100.17
    assert run1(mk_panel(96, ih=ih), delta=0.001, size_usd=100.0)["round_trips"] == []
    assert len(run1(mk_panel(96, ih=ih), delta=0.001, size_usd=100.0, phantom=0.0005)["round_trips"]) == 1
    # ── bid side ────────────────────────────────────────────────────────────────────────────────────────────
    il = np.full(nm, 100.0)
    il[m_ph] = 99.7
    res = run1(mk_panel(96, fk=-0.0002, il=il), delta=0.001, size_usd=100.0)
    rt = res["round_trips"][0]
    q = 100.0 / 99.9
    assert rt["phantom_in_usd"] == approx(100.0) and rt["dir"] == 1
    assert rt["margin_in"] == approx(q * 0.1) and rt["adverse_in"] == approx(q * (99.7 - 100.0))
    bid = FI.quotes(np.full(nm, 100.0), 0.001, 0.01)[2][m_ph]
    for lo in (bid * (1.0 - 0.001), bid * (1.0 - 0.001) + 1e-6, 99.9):
        il = np.full(nm, 100.0)
        il[m_ph] = lo
        assert run1(mk_panel(96, fk=-0.0002, il=il), delta=0.001, size_usd=100.0)["round_trips"] == []


def ceil_tick(x, tick=0.01):
    return math.ceil(x / tick - 1e-9) * tick


def floor_tick(x, tick=0.01):
    return math.floor(x / tick + 1e-9) * tick


# ── A6. taker exit at the 12 h deadline ──────────────────────────────────────────────────────────────────────
def _deadline_prints_short():
    return [
        buy(tt(30, 10, 7000), 100.5, 5.0, 100.3),  # the entry fill
        sell(tt(70), 100.0, 1.0, 100.0),
        sell(tt(71), 99.0, 1.0, 100.0),  # below the bid but the symbol is not exiting yet: never consumed
        sell(tt(82), 100.2, 1.0, 100.0),  # while exiting: above the bid 99.9, no fill
        buy(tt(85), 101.0, 1.0, 100.0),  # the last taker-Buy before the deadline
        buy(tt(91), 101.5, 1.0, 100.0),  # exactly at the deadline minute: not before it
        buy(tt(92), 100.9, 1.0, 100.0),
    ]


D_SHORT = [100.5 / 100.3 - 1.0, 0.0, 0.01, -0.002, 0.01, 0.015, 0.009]  # side × (price/mark − 1) of the prints above


@pytest.mark.parametrize("mark_close, base", [(100.7, 101.0), (101.4, 101.4)])
def test_A6_taker_exit_short_max_of_last_buy_and_mark_times_q75(mark_close, base):
    nm = 96 * 60
    mc = np.full(nm, 100.0)
    mc[91 * 60 - 1] = mark_close
    il = np.full(nm, 100.0)
    il[91 * 60] = 99.85
    pan = mk_panel(96, pih=0.0005, mc=mc, il=il, prints=_deadline_prints_short())
    assert pan.taker_mark_q75() == approx(q75_by_hand(D_SHORT))
    res = run1(pan, delta=0.001, size_usd=100.0, max_days=2.0)
    rt = res["round_trips"][0]
    q = 100.0 / 100.1
    q75 = q75_by_hand(D_SHORT)
    p = base * (1.0 + q75)
    pi = 0.0005
    assert rt["exit_reason"] == "max_days"
    assert rt["t_flat"] == tt(91)  # the deadline slot: decided at hour 79, 79 + 12
    assert rt["taker_out_usd"] == approx(q * p) and rt["exit_usd"] == approx(q * p)
    assert rt["margin_out"] == approx(q * (100.0 - p))
    assert rt["adverse_out"] == approx(q * (99.85 - 100.0))  # hedge sells at the LOW of the deadline minute
    assert rt["fee_k"] == approx(-(100.0 * FEE_M + q * p * FEE_T))  # taker fee on the exit
    assert rt["basis"] == approx(-q * 100.0 * pi + q * 99.85 * pi)
    assert rt["hedge_cost"] == approx(-q * (1 + pi) * C_H * (100.0 + 99.85))
    assert rt["fund_k"] == approx(q * 0.02 * (91 * 60 - (30 * 60 + 11)) / 60.0)
    assert rt["residual"] == approx(0.0)
    # the later prints (the one AT the deadline minute and the one after it) did not enter the last-buy reference
    assert rt["exit_usd"] != approx(q * 101.5 * (1 + q75))


def test_A6_taker_exit_long_min_of_last_sell_and_mark_over_one_minus_q75():
    nm = 96 * 60
    mc = np.full(nm, 100.0)
    mc[91 * 60 - 1] = 98.6
    ih = np.full(nm, 100.0)
    ih[91 * 60] = 100.12
    prints = [
        sell(tt(30, 10, 7000), 99.5, 5.0, 99.7),  # entry fill (bid 99.9)
        buy(tt(70), 100.0, 1.0, 100.2),
        buy(tt(82), 100.05, 1.0, 100.0),  # while exiting: below the ask 100.1, no fill
        sell(tt(85), 99.0, 1.0, 100.0),  # last taker-Sell before the deadline
        sell(tt(91), 98.5, 1.0, 100.0),  # at the deadline minute: not before it
        sell(tt(92), 99.1, 1.0, 100.0),
    ]
    d = [-(99.5 / 99.7 - 1.0), 100.0 / 100.2 - 1.0, 0.05 / 100.0, 0.01, 0.015, 0.009]
    pan = mk_panel(96, fk=-0.0002, pih=-0.0004, mc=mc, ih=ih, prints=prints)
    assert pan.taker_mark_q75() == approx(q75_by_hand(d))
    rt = run1(pan, delta=0.001, size_usd=100.0, max_days=2.0)["round_trips"][0]
    q = 100.0 / 99.9
    q75 = q75_by_hand(d)
    p = min(99.0, 98.6) * (1.0 - q75)
    pi = -0.0004
    assert rt["exit_reason"] == "max_days" and rt["t_flat"] == tt(91)
    assert rt["taker_out_usd"] == approx(q * p)
    assert rt["margin_out"] == approx(-q * (100.0 - p))  # sell: qk = −q
    assert rt["adverse_out"] == approx(-q * (100.12 - 100.0))  # hedge buys at the HIGH of the deadline minute
    assert rt["fee_k"] == approx(-(100.0 * FEE_M + q * p * FEE_T))
    assert rt["hedge_cost"] == approx(-q * (1 + pi) * C_H * (100.0 + 100.12))
    assert rt["residual"] == approx(0.0)


def test_A6_q75_is_floored_at_zero():
    prints = [buy(tt(30, 10, 7000), 100.5, 5.0, 101.0), buy(tt(85), 101.0, 1.0, 102.0)]  # both below their mark
    pan = mk_panel(96, prints=prints)
    assert pan.taker_mark_q75() == 0.0
    nm = 96 * 60
    mc = np.full(nm, 100.0)
    mc[91 * 60 - 1] = 100.7
    rt = run1(mk_panel(96, mc=mc, prints=prints), delta=0.001, size_usd=100.0, max_days=2.0)["round_trips"][0]
    assert rt["exit_usd"] == approx(100.0 / 100.1 * 101.0)  # base 101.0 × (1 + 0)


# ── A7. backstops ────────────────────────────────────────────────────────────────────────────────────────────
def test_A7_max_days_backstop_exit_reason_and_timing():
    # carry never falls; with max_days = 1 the age 24 h is reached at the first hour ≥ t_first + 24 h = hour 55
    prints = [buy(tt(30, 10, 7000), 100.5), sell(tt(58, 0, 20000), 99.5)]
    res = run1(mk_panel(96, prints=prints), delta=0.001, size_usd=100.0, max_days=1.0)
    rt = res["round_trips"][0]
    assert rt["exit_reason"] == "max_days"
    assert rt["t_flat"] == tt(58, 0, 20000)
    # a sell print at hour 54 (before the backstop hour 55) must NOT have closed anything
    res = run1(mk_panel(96, prints=[buy(tt(30, 10, 7000), 100.5), sell(tt(54, 0, 20000), 99.5)]),
               delta=0.001, size_usd=100.0, max_days=1.0)
    assert all(rt["t_flat"] >= tt(55) for rt in res["round_trips"] if rt["t_first"] == tt(30, 10, 7000))


def test_A7_window_end_taker_exit_and_funding_to_the_start_of_the_last_minute():
    """RULE: a decrease takes effect at the START of its fill minute (rules.ReplayRule.funding)."""
    nh = 40
    nm = nh * 60
    mc = np.full(nm, 100.0)
    mc[nm - 2] = 100.4
    pan = mk_panel(nh, mc=mc, prints=[buy(tt(30, 10, 7000), 100.5, 5.0, 100.3)])
    rt = run1(pan, delta=0.001, size_usd=100.0)["round_trips"][0]
    q = 100.0 / 100.1
    q75 = 100.5 / 100.3 - 1.0
    p = 100.5 * (1.0 + q75)  # last taker-Buy 100.5 vs mark 100.4
    assert rt["exit_reason"] == "window_end"
    assert rt["t_flat"] == START + (nm - 1) * M  # the last minute of the window
    assert rt["exit_usd"] == approx(q * p) and rt["taker_out_usd"] == approx(q * p)
    assert rt["margin_out"] == approx(q * (100.0 - p))
    assert rt["fee_k"] == approx(-(100.0 * FEE_M + q * p * FEE_T))
    assert rt["residual"] == approx(0.0)
    minutes = (nm - 1) - (30 * 60 + 11)
    assert rt["fund_k"] == approx(q * 0.02 * minutes / 60.0)


# ── A8. partial fills ────────────────────────────────────────────────────────────────────────────────────────
def _drift_panel(prints):
    nm = 96 * 60
    return mk_panel(96, ic=100.0 + 0.001 * np.arange(nm), prints=prints)


def test_A8_volume_variant_partial_fills_accumulate_at_each_minutes_quote():
    prints = [buy(tt(30, 10, 7000), 105.0, 0.3), buy(tt(30, 12, 7000), 105.0, 0.3), buy(tt(31, 0, 7000), 105.0, 5.0)]
    res = run1(_drift_panel(prints), delta=0.001, size_usd=100.0)
    rt = res["round_trips"][0]
    mins = [30 * 60 + 10, 30 * 60 + 12, 31 * 60]
    asks = [ceil_tick((100.0 + 0.001 * (m - 1)) * 1.001) for m in mins]  # quote of the print's order minute
    c1, c2 = 0.3, 0.3
    usd1, usd2 = c1 * asks[0], c2 * asks[1]
    c3 = (100.0 - usd1 - usd2) / asks[2]
    assert rt["n_entry"] == 3
    assert rt["entry_usd"] == approx(100.0)
    assert rt["entry_usd"] <= 100.0 + 1e-9
    coins = [c1, c2, c3]
    f0s = [100.0 + 0.001 * (m - 1) for m in mins]
    assert rt["margin_in"] == approx(sum(c * (f0 - p) * -1.0 for c, f0, p in zip(coins, f0s, asks)))
    assert rt["adverse_in"] == approx(-sum(coins) * 0.001)  # F* = high of the fill minute = F0 + 0.001
    (ep,) = [e for e in res["episodes"] if e["t_any"] is not None][:1]
    assert ep["t_any"] == prints[0][0] and ep["t_end"] == prints[2][0] and ep["full"] is True
    # later qualifying prints do not add to a completed entry
    more = prints + [buy(tt(31, 5, 7000), 105.0, 5.0)]
    rt2 = run1(_drift_panel(more), delta=0.001, size_usd=100.0)["round_trips"][0]
    assert rt2["n_entry"] == 3 and rt2["entry_usd"] == approx(100.0)


def test_A8_whole_order_variant_first_qualifying_print_fills_everything():
    prints = [buy(tt(30, 10, 7000), 105.0, 0.3), buy(tt(30, 12, 7000), 105.0, 0.3), buy(tt(31, 0, 7000), 105.0, 5.0)]
    rt = run1(_drift_panel(prints), delta=0.001, size_usd=100.0, whole_order=True)["round_trips"][0]
    m = 30 * 60 + 10
    p1 = ceil_tick((100.0 + 0.001 * (m - 1)) * 1.001)
    c = 100.0 / p1
    assert rt["n_entry"] == 1 and rt["entry_usd"] == approx(100.0)
    assert rt["margin_in"] == approx(-c * ((100.0 + 0.001 * (m - 1)) - p1))
    assert rt["t_first"] == prints[0][0]
    # the volume variant with a print smaller than the order fills only the print
    rt_v = run1(_drift_panel(prints[:1]), delta=0.001, size_usd=100.0)["round_trips"][0]
    assert rt_v["entry_usd"] == approx(0.3 * p1)


# ── random rich panels (property tests, truncation invariance) ───────────────────────────────────────────────
def rand_parts(seed, nh=120, symbol="PF_RNDUSD", start=START, base=100.0, regime=(20, 60)):
    """All the random inputs of one symbol as a dict of arrays (so a test can replace the tail)."""
    rng = np.random.default_rng(seed)
    nm = nh * 60
    steps = rng.normal(0.0, 0.0003, nm)
    ic = base * np.exp(np.cumsum(steps))
    gap = rng.random(nm) < 0.004  # missing candles
    ih = ic * (1.0 + np.abs(rng.normal(0.0, 0.0006, nm)))
    il = ic * (1.0 - np.abs(rng.normal(0.0, 0.0006, nm)))
    mc = ic * (1.0 + rng.normal(0.0, 0.0004, nm))
    mh, ml = np.maximum(mc, ic) * 1.0002, np.minimum(mc, ic) * 0.9998
    # funding: regimes of 20–60 hours with levels in {+, 0, −}, plus noise
    fk = np.zeros(nh)
    k = 0
    while k < nh:
        ln = int(rng.integers(regime[0], regime[1]))
        fk[k:k + ln] = rng.choice([0.0004, 0.0, -0.0004, 0.0003, -0.0003])
        k += ln
    fk = fk + rng.normal(0.0, 0.00003, nh)
    fh = rng.normal(0.0, 0.00004, nh)
    pih = rng.normal(0.0, 0.0006, nh)
    npr = int(40 * nh)
    pts = np.sort(rng.integers(0, nh * H, npr))
    pidx = np.minimum(pts // M, nm - 1)
    side = rng.choice([-1, 1], npr).astype(np.int8)
    price = ic[pidx] * (1.0 + rng.normal(0.0, 0.0015, npr))
    qty = rng.lognormal(-1.2, 1.0, npr)
    mark = ic[pidx] * (1.0 + rng.normal(0.0, 0.0003, npr))
    return {"symbol": symbol, "start": start, "nh": nh, "ic": ic, "ih": ih, "il": il, "mc": mc, "mh": mh, "ml": ml,
            "gap": gap, "fk": fk, "fh": fh, "pih": pih, "pts": pts + start, "side": side, "price": price,
            "qty": qty, "mark": mark}


def panel_from_parts(d):
    ic, ih, il = d["ic"].copy(), d["ih"].copy(), d["il"].copy()
    ic[d["gap"]] = np.nan
    ih[d["gap"]] = np.nan
    il[d["gap"]] = np.nan
    prints = list(zip(d["pts"], d["price"], d["qty"], d["side"], d["mark"]))
    pan = mk_panel(d["nh"], fk=d["fk"], fh=d["fh"], pih=d["pih"], ic=ic, ih=ih, il=il, mc=d["mc"], mh=d["mh"],
                   ml=d["ml"], prints=prints, symbol=d["symbol"], start=d["start"], ak=d["fk"] * 100.0)
    return pan


def splice_tail(a, b, k_hour, nh):
    """Parts `a` up to hour k_hour (exclusive: stamps < k, minutes < 60k, prints < T_k), parts `b` from there on."""
    out = {key: (v.copy() if isinstance(v, np.ndarray) else v) for key, v in a.items()}
    for key in ("ic", "ih", "il", "mc", "mh", "ml", "gap"):
        out[key][60 * k_hour:] = b[key][60 * k_hour:]
    for key in ("fk", "fh", "pih"):
        out[key][k_hour:] = b[key][k_hour:]
    t_k = a["start"] + k_hour * H
    ka, kb = a["pts"] < t_k, b["pts"] >= t_k
    for key in ("pts", "side", "price", "qty", "mark"):
        out[key] = np.concatenate((a[key][ka], b[key][kb]))
    return out


def test_A9_property_every_round_trip_closes_to_the_cent():
    n_rt = 0
    n_taker = n_phantom = n_partial = 0
    for seed in range(20):
        sims = []
        for j in range(3):
            d = rand_parts(1000 * seed + j, nh=96, symbol=f"PF_R{j}USD", base=50.0 + 25 * j)
            cfg = RP.ReplayConfig(delta=[0.0005, 0.001, 0.002][j % 3], size_usd=[100.0, 250.0][seed % 2],
                                  whole_order=bool(seed % 3 == 0))
            sims.append(RP.SymbolSim(panel_from_parts(d), cfg))
        res = RP.run(sims)
        for rt in res["round_trips"]:
            assert abs(rt["residual"]) < 1e-9, (seed, rt["symbol"], rt["residual"])
            net = sum(rt[t] for t in SHORT_KEYS if t not in ("fund_k", "fund_h")) + rt["fund_k"] - rt["fund_h"]
            assert rt["net"] == approx(net)
            n_rt += 1
            n_taker += rt["taker_out_usd"] > 0
            n_phantom += (rt["phantom_in_usd"] > 0) or (rt["phantom_out_usd"] > 0)
            n_partial += rt["n_entry"] > 1
    assert n_rt >= 40 and n_taker >= 5 and n_phantom >= 3 and n_partial >= 3, (n_rt, n_taker, n_phantom, n_partial)


def test_A9_property_portfolio_nav_equals_capital_plus_terms_minus_frictions():
    checked = 0
    for seed in range(20):
        sims = [RP.SymbolSim(panel_from_parts(rand_parts(7000 + 10 * seed + j, nh=96, symbol=f"PF_P{j}USD")),
                             RP.ReplayConfig(delta=0.001, size_usd=100.0)) for j in range(4)]
        port = RP.PortfolioConfig(capital=1000.0, leverage=[2.0, 3.0, 5.0][seed % 3])
        res = RP.run(sims, port)
        ps = res["portfolio"]
        tot = res["totals"]
        terms = sum(v for k, v in tot.items() if k != "fund_h") - tot["fund_h"]
        gap = (ps.nav[-1] - port.capital) - (terms - ps.conversion_paid - ps.transfer_paid - ps.penalty_paid)
        assert abs(gap) < 1e-6, (seed, gap)
        # the pre-registered decomposition closes too
        summ = AN.portfolio_summary(ps, tot)
        assert abs(summ["decomposition_residual_per_day"]) < 1e-9
        checked += len(res["round_trips"])
    assert checked >= 20


# ══ B. the fill rule ═════════════════════════════════════════════════════════════════════════════════════════
def test_B10_never_on_touch_strictly_through_and_no_price_improvement_ask():
    q = 100.0 / 100.1
    # a taker Buy exactly at the ask: no fill
    assert run1(mk_panel(96, prints=[buy(tt(30, 10, 7000), ASK_100)]), delta=0.001, size_usd=100.0)["round_trips"] == []
    # one tick above: fills, at OUR price 100.1 (not at the print price 100.11 or 101)
    for px in (ASK_100 + 0.01, 101.0):
        res = run1(mk_panel(96, prints=[buy(tt(30, 10, 7000), px)]), delta=0.001, size_usd=100.0)
        rt = res["round_trips"][0]
        assert rt["entry_usd"] == approx(100.0)  # q × 100.1 = 100 exactly: filled at the ask
        assert rt["margin_in"] == approx(q * 0.1)
    # taker Sell prints never fill an ask, however high
    for px in (99.0, 100.1, 105.0, 200.0):
        assert run1(mk_panel(96, prints=[sell(tt(30, 10, 7000), px)]), delta=0.001, size_usd=100.0)["round_trips"] == []


def test_B10_never_on_touch_strictly_through_and_no_price_improvement_bid():
    q = 100.0 / 99.9
    fk = -0.0002
    assert run1(mk_panel(96, fk=fk, prints=[sell(tt(30, 10, 7000), BID_100)]), delta=0.001, size_usd=100.0)["round_trips"] == []
    for px in (BID_100 - 0.01, 99.0):
        rt = run1(mk_panel(96, fk=fk, prints=[sell(tt(30, 10, 7000), px)]), delta=0.001, size_usd=100.0)["round_trips"][0]
        assert rt["dir"] == 1 and rt["entry_usd"] == approx(100.0)  # q × 99.9
        assert rt["margin_in"] == approx(q * 0.1)
    for px in (101.0, 99.9, 90.0, 0.5):
        assert run1(mk_panel(96, fk=fk, prints=[buy(tt(30, 10, 7000), px)]), delta=0.001, size_usd=100.0)["round_trips"] == []


def test_B10_zero_quantity_print_never_fills():
    assert run1(mk_panel(96, prints=[buy(tt(30, 10, 7000), 105.0, 0.0)]), delta=0.001, size_usd=100.0)["round_trips"] == []


@pytest.mark.parametrize("latency, early_ms, on_ms", [(5.0, 4999, 5000), (30.0, 29000, 30000), (30.0, 29999, 30000)])
def test_B11_latency_boundary(latency, early_ms, on_ms):
    # the first quoting hour is 19 (20 valid stamps); the order is live from T + L
    res = run1(mk_panel(96, prints=[buy(tt(19, 0, early_ms), 100.5)]), delta=0.001, size_usd=100.0, latency_s=latency)
    assert res["round_trips"] == []
    res = run1(mk_panel(96, prints=[buy(tt(19, 0, on_ms), 100.5)]), delta=0.001, size_usd=100.0, latency_s=latency)
    assert len(res["round_trips"]) == 1 and res["round_trips"][0]["t_first"] == tt(19, 0, on_ms)
    assert res["episodes"][0]["t_start"] == tt(19, 0, on_ms)


def _jump_panel(print_ts, print_px):
    nm = 96 * 60
    ic = np.full(nm, 100.0)
    ic[30 * 60 + 10:] = 100.15  # the index moves up in minute 1810
    return mk_panel(96, ic=ic, prints=[buy(print_ts, print_px)])


def test_B11_stale_order_is_matched_for_L_seconds_after_the_repeg():
    q_old, q_new = 100.0 / 100.1, 100.0 / 100.26  # ask of minute 1810 = ceil(100 × 1.001), of 1811 = ceil(100.15 × 1.001)
    # print 2 s into minute 1811: still the order of minute 1810 (pegged to 100) → fill at 100.1
    rt = run1(_jump_panel(tt(30, 11, 2000), 100.2), delta=0.001, size_usd=100.0)["round_trips"][0]
    assert rt["entry_usd"] == approx(100.0)
    assert rt["margin_in"] == approx(q_old * (100.1 - 100.0))
    assert rt["adverse_in"] == approx(-q_old * (100.15 - 100.0))  # F* = high of the fill minute 1811, F0 = 100
    # the same print at +5 s meets the NEW order (ask 100.26): 100.2 does not cross it → no fill
    assert run1(_jump_panel(tt(30, 11, 5000), 100.2), delta=0.001, size_usd=100.0)["round_trips"] == []
    # a higher print crosses the new ask and fills at the NEW price 100.26 with F0 = 100.15, not at 100.1
    rt = run1(_jump_panel(tt(30, 11, 5000), 100.3), delta=0.001, size_usd=100.0)["round_trips"][0]
    assert rt["margin_in"] == approx(q_new * (100.26 - 100.15))
    assert rt["adverse_in"] == approx(0.0)
    # while at +4.999 s it still meets the old order: filled at 100.1
    rt = run1(_jump_panel(tt(30, 11, 4999), 100.3), delta=0.001, size_usd=100.0)["round_trips"][0]
    assert rt["margin_in"] == approx(q_old * (100.1 - 100.0))


def test_B12_missing_index_candle_means_no_order_in_the_next_minute():
    nm = 96 * 60
    ic = np.full(nm, 100.0)
    ic[30 * 60 + 9] = np.nan  # no candle for minute 1809 → no order in minute 1810
    assert run1(mk_panel(96, ic=ic, prints=[buy(tt(30, 10, 7000), 100.5)]), delta=0.001, size_usd=100.0)["round_trips"] == []
    # candles resume: minute 1811 is pegged to the close of minute 1810
    rt = run1(mk_panel(96, ic=ic, prints=[buy(tt(30, 11, 7000), 100.5)]), delta=0.001, size_usd=100.0)["round_trips"][0]
    assert rt["t_first"] == tt(30, 11, 7000) and rt["entry_usd"] == approx(100.0)
    # the first minute of the window has no previous candle either
    assert run1(mk_panel(96, prints=[buy(tt(0, 0, 7000), 100.5)]), delta=0.001, size_usd=100.0)["round_trips"] == []


def test_B12_missing_high_of_the_fill_minute_hedges_at_the_print_price_and_is_counted():
    nm = 96 * 60
    ih = np.full(nm, 100.0)
    ih[30 * 60 + 10] = np.nan
    res = run1(mk_panel(96, ih=ih, prints=[buy(tt(30, 10, 7000), 100.5)]), delta=0.001, size_usd=100.0)
    rt = res["round_trips"][0]
    q = 100.0 / 100.1
    assert res["fallbacks"]["fstar"] == 1
    assert rt["margin_in"] == approx(q * 0.1)
    # audit fix B11: without an index candle F* is the print's own price (100.5): the print went through our ask,
    # so the external price is at least there -- the fill LOSES (print − F0) − δ, it is not merely wiped out
    assert rt["adverse_in"] == approx(-q * 0.5)
    assert rt["margin_in"] + rt["adverse_in"] == approx(-q * 0.4)


def test_B13_tick_rounding_ask_up_bid_down():
    ic = np.array([100.0, 100.0, np.nan, 100.0, 100.0])
    f0, ask, bid = FI.quotes(ic, 0.0012, 0.05)
    assert np.isnan(f0[0]) and f0[1] == 100.0 and np.isnan(f0[3]) and f0[4] == 100.0  # shifted by one minute
    assert ask[1] == approx(100.15, 1e-9) and bid[1] == approx(99.85, 1e-9)  # 100.12 → up, 99.88 → down
    assert np.isnan(ask[0]) and np.isnan(ask[3]) and np.isnan(bid[3])
    # already on the grid: not bumped by float noise; just above the grid: bumped
    _, ask, bid = FI.quotes(np.full(3, 100.0), 0.001, 0.01)
    assert ask[1] == approx(100.10, 1e-9) and bid[1] == approx(99.90, 1e-9)
    _, ask, bid = FI.quotes(np.full(3, 100.0), 0.00100002, 0.01)
    assert ask[1] == approx(100.11, 1e-9) and bid[1] == approx(99.89, 1e-9)
    # through the engine: the fill price is the rounded one
    rt = run1(mk_panel(96, tick=0.05, prints=[buy(tt(30, 10, 7000), 101.0)]), delta=0.0012, size_usd=100.0)["round_trips"][0]
    assert rt["margin_in"] == approx((100.0 / 100.15) * (100.15 - 100.0))
    rt = run1(mk_panel(96, tick=0.05, fk=-0.0002, prints=[sell(tt(30, 10, 7000), 99.0)]), delta=0.0012,
              size_usd=100.0)["round_trips"][0]
    assert rt["margin_in"] == approx((100.0 / 99.85) * (100.0 - 99.85))


# ══ C. no look-ahead ═════════════════════════════════════════════════════════════════════════════════════════
def _signal_by_hand(fk, fh, k, lookback=24, min_valid=20):
    vals = []
    for i in range(max(k - lookback + 1, 0), k + 1):
        d = fk[i] - fh[i]
        if np.isfinite(d):
            vals.append(d)
    return 24.0 * sum(vals) / len(vals) if len(vals) >= min_valid else float("nan")


def test_C14_signal_matches_hand_mean_and_is_causal():
    rng = np.random.default_rng(3)
    n = 80
    fk, fh = rng.normal(0, 3e-4, n), rng.normal(0, 1e-4, n)
    fk[[5, 30, 31, 32, 33, 34, 60]] = np.nan  # a hole of 5 consecutive NaNs at 30..34 + isolated ones
    fh[[31, 70]] = np.inf  # non-finite is invalid, too
    s = P.signal(fk, fh)
    for k in range(n):
        e = _signal_by_hand(fk, fh, k)
        if math.isnan(e):
            assert math.isnan(s[k]), k
        else:
            assert s[k] == approx(e, 1e-12), k
    assert np.all(np.isnan(s[:19]))  # fewer than 20 stamps exist
    # exactly 20 valid hours is enough, 19 is not
    d = np.full(24, 0.001)
    d[:4] = np.nan
    assert P.signal(d, np.zeros(24))[23] == approx(24 * 0.001)
    d[4] = np.nan
    assert math.isnan(P.signal(d, np.zeros(24))[23])
    # causality: garbage after k leaves s[:k+1] untouched
    for k in (24, 40, 59):
        fk2, fh2 = fk.copy(), fh.copy()
        fk2[k + 1:] = rng.normal(0, 1.0, n - k - 1) * 100
        fh2[k + 1:] = rng.normal(0, 1.0, n - k - 1) * 100
        fk2[k + 1:k + 4] = np.nan
        s2 = P.signal(fk2, fh2)
        np.testing.assert_allclose(s2[:k + 1], s[:k + 1], atol=1e-12, rtol=0, equal_nan=True)
        assert not np.allclose(s2[k + 1:], s[k + 1:], equal_nan=True)


# the compared fields of a round trip that do not depend on the hedge-premium model (π of the row at the end of the
# fill hour, a price model and not a decision input: documented in rules.ReplayRule.hedge)
DECISION_FIELDS = ("symbol", "dir", "t_first", "t_flat", "n_entry", "n_exit", "entry_usd", "exit_usd", "exit_reason",
                   "margin_in", "margin_out", "adverse_in", "adverse_out", "fee_k", "fund_k", "fund_h",
                   "phantom_in_usd", "phantom_out_usd", "taker_out_usd")


def _same(x, y):
    if isinstance(x, float) or isinstance(y, float):
        return x == pytest.approx(y, abs=1e-12, rel=1e-12)
    return x == y


def _compare(a, b, fields):
    for f in fields:
        assert _same(a[f], b[f]), (f, a[f], b[f])


@pytest.fixture
def fixed_q75(monkeypatch):
    """q75 is a whole-window cost parameter by the rules (documented), so isolate the rest of the engine from it."""
    monkeypatch.setattr(P.SymbolPanel, "taker_mark_q75", lambda self: 0.0015)


@pytest.mark.parametrize("seed", [11, 12, 13, 14])
def test_C15_truncation_invariance_of_realised_quantities(seed, fixed_q75):
    nh = 150
    a = rand_parts(seed, nh, regime=(10, 30))
    cfg = dict(delta=0.001, size_usd=100.0, max_days=2.0)
    base = RP.run([RP.SymbolSim(panel_from_parts(a), RP.ReplayConfig(**cfg))])
    seen_rt = seen_ep = 0
    for K in (40, 60, 80, 100, 120):
        t_k = START + K * H
        b = rand_parts(seed + 500, nh, regime=(10, 30))
        # everything from hour K+1 on is different data: hedge prices (which read the row stamped at the END of the
        # fill hour) of everything flat before T_K are then fully determined by data <= T_K
        alt = RP.run([RP.SymbolSim(panel_from_parts(splice_tail(a, b, K + 1, nh)), RP.ReplayConfig(**cfg))])
        ra = sorted((r for r in base["round_trips"] if r["t_flat"] < t_k), key=lambda r: r["t_first"])
        rb = sorted((r for r in alt["round_trips"] if r["t_flat"] < t_k), key=lambda r: r["t_first"])
        assert len(ra) == len(rb)
        for x, y in zip(ra, rb):
            _compare(x, y, sorted(x))
        seen_rt += len(ra)
        ea = sorted((e for e in base["episodes"] if e["t_end"] < t_k), key=lambda e: e["t_start"])
        eb = sorted((e for e in alt["episodes"] if e["t_end"] < t_k), key=lambda e: e["t_start"])
        assert len(ea) == len(eb)
        for x, y in zip(ea, eb):
            _compare(x, y, ("symbol", "t_start", "t_any", "t_end", "full"))
        seen_ep += len(ea)
        # the open round trip at T_K: its first fill is unchanged
        fa = sorted(r["t_first"] for r in base["round_trips"] if r["t_first"] < t_k)
        fb = sorted(r["t_first"] for r in alt["round_trips"] if r["t_first"] < t_k)
        assert fa == fb
    assert seen_rt >= 3 and seen_ep >= 8


@pytest.mark.parametrize("seed", [21, 22, 23, 24])
def test_C15_decisions_do_not_depend_on_data_from_T_K_on(seed, fixed_q75):
    nh = 150
    a = rand_parts(seed, nh, regime=(10, 30))
    cfg = dict(delta=0.001, size_usd=100.0, max_days=2.0)
    base = RP.run([RP.SymbolSim(panel_from_parts(a), RP.ReplayConfig(**cfg))])
    seen = 0
    for K in (40, 60, 80, 100, 120):
        t_k = START + K * H
        b = rand_parts(seed + 900, nh, regime=(10, 30))
        alt = RP.run([RP.SymbolSim(panel_from_parts(splice_tail(a, b, K, nh)), RP.ReplayConfig(**cfg))])
        # which hours the symbol starts quoting (decided on the hour with stamps <= T)
        sa = sorted(e["t_start"] for e in base["episodes"] if e["t_start"] < t_k)
        sb = sorted(e["t_start"] for e in alt["episodes"] if e["t_start"] < t_k)
        assert sa == sb
        # round trips flat before T_K: fills, directions, exit reasons, funding, fees (everything but the premium model)
        ra = sorted((r for r in base["round_trips"] if r["t_flat"] < t_k), key=lambda r: r["t_first"])
        rb = sorted((r for r in alt["round_trips"] if r["t_flat"] < t_k), key=lambda r: r["t_first"])
        assert len(ra) == len(rb)
        for x, y in zip(ra, rb):
            _compare(x, y, DECISION_FIELDS)
        # entries begun before T_K are the same
        assert sorted(r["t_first"] for r in base["round_trips"] if r["t_first"] < t_k) == \
            sorted(r["t_first"] for r in alt["round_trips"] if r["t_first"] < t_k)
        seen += len(ra) + len(sa)
    assert seen >= 12


def test_C15_premium_model_is_the_only_documented_dependence_on_the_hour_end():
    """π of a fill is the Hyperliquid row stamped at the END of its hour (a price model): changing that stamp alone moves
    the hedge terms of that fill and nothing else."""
    nh = 96
    pih = np.full(nh, 0.0002)
    p1 = mk_panel(nh, pih=pih, prints=[buy(tt(30, 10, 7000), 100.5), sell(tt(80, 5, 9000), 99.5)])
    pih2 = pih.copy()
    pih2[31] = 0.0009
    p2 = mk_panel(nh, pih=pih2, prints=[buy(tt(30, 10, 7000), 100.5), sell(tt(80, 5, 9000), 99.5)])
    r1 = run1(p1, delta=0.001, size_usd=100.0)["round_trips"][0]
    r2 = run1(p2, delta=0.001, size_usd=100.0)["round_trips"][0]
    _compare(r1, r2, DECISION_FIELDS)
    q = 100.0 / 100.1
    assert r2["basis"] - r1["basis"] == approx(-q * 100.0 * (0.0009 - 0.0002))


def test_C16_kraken_funding_timing_A_vs_B_and_minute_edges():
    nh = 60
    ak = 0.02 + 0.001 * np.arange(nh)  # USD per coin per hour, a different value every hour
    prints = [buy(tt(30, 10, 7000), 100.5), sell(tt(33, 20, 7000), 99.5)]
    kw = dict(delta=0.001, size_usd=100.0, theta_out=0.01)  # exit decided at hour 31, fill in hour 33 minute 20
    q = 100.0 / 100.1
    rt = sorted(run1(mk_panel(nh, ak=ak, prints=prints), **kw)["round_trips"], key=lambda r: r["t_first"])[0]
    assert rt["t_flat"] == tt(33, 20, 7000)
    # A: hour k pays ak[k]; entry from the END of minute 10 (49 min of hour 30), exit up to the START of minute 20
    a_exp = q * (ak[30] * 49 / 60 + ak[31] + ak[32] + ak[33] * 20 / 60)
    assert rt["fund_k"] == approx(a_exp)
    rt = sorted(run1(mk_panel(nh, ak=ak, prints=prints), funding_timing="B", **kw)["round_trips"],
                key=lambda r: r["t_first"])[0]
    b_exp = q * (ak[31] * 49 / 60 + ak[32] + ak[33] + ak[34] * 20 / 60)  # hour k pays the rate stamped k+1
    assert rt["fund_k"] == approx(b_exp)
    assert rt["residual"] == approx(0.0)


def test_C16_entry_counts_from_the_end_of_its_fill_minute_pro_rata():
    nh = 31  # window ends inside the hour of the fill, so the position lives inside one hour
    ak = np.full(nh, 0.03)
    res = []
    for minute in (10, 20):
        pan = mk_panel(nh, ak=ak, prints=[buy(tt(30, minute, 7000), 100.5)])
        res.append(run1(pan, delta=0.001, size_usd=100.0)["round_trips"][0])
    q = 100.0 / 100.1
    # 10 more minutes of position = 10/60 of the hourly rate
    assert res[0]["fund_k"] - res[1]["fund_k"] == approx(q * 0.03 * 10 / 60.0)
    assert res[0]["fund_k"] > 0


def test_C17_carry_trades_by_hand():
    nh = 49
    pan = mk_panel(nh)
    pan.fk = np.arange(nh, dtype=float) * 1e-4 + 1e-4  # fk[i] = (i+1) × 1e-4
    pan.fh = np.arange(nh, dtype=float) * 1e-5 + 1e-5  # fh[i] = (i+1) × 1e-5
    pan.fh[12] = np.nan
    s = np.full(nh, 0.0)
    s[0] = np.nan
    s[1], s[2], s[3] = 0.004, 0.004, 0.0005  # short at 1, held at 2, carry 0.0005 < 0.001 → close at 3
    s[4], s[5], s[6] = 0.004, 0.004, -0.004  # short at 4; at 6 carry = −0.004 → close; NO re-entry at 6
    s[7], s[8] = -0.004, -0.0005  # long at 7 (next hour); carry 0.0005 → close at 8
    s[9] = np.nan
    s[10], s[11], s[12], s[13] = -0.004, -0.004, -0.004, -0.004  # long at 10; max_days (2 h) closes at 12; long again at 13
    s[14:] = np.nan  # NaN opens nothing and closes nothing: the backstop closes the long of hour 13 at 15
    pan.s = s
    rule = R.SignalRule(max_days=2.0 / 24.0)
    tr = CA.carry_trades(pan, rule)
    fk, fh = pan.fk, pan.fh
    exp = [
        # (entry_k, exit_k, dir, funding_k, funding_h, reason, missing)
        (1, 3, -1, fk[1] + fk[2], fh[2] + fh[3], "carry", 0),
        (4, 6, -1, fk[4] + fk[5], fh[5] + fh[6], "carry", 0),
        (7, 8, 1, -fk[7], -fh[8], "carry", 0),
        (10, 12, 1, -(fk[10] + fk[11]), -fh[11], "max_days", 1),  # fh[12] missing: counted, not accrued
        (13, 15, 1, -(fk[13] + fk[14]), -(fh[14] + fh[15]), "max_days", 0),  # NaN signal in between: held
    ]
    assert len(tr) == 5
    for t, (k0, k1, d, a, b, why, miss) in zip(tr, exp):
        assert (t["entry_k"], t["exit_k"], t["dir"], t["exit_reason"]) == (k0, k1, d, why)
        assert t["hours"] == k1 - k0
        assert t["funding_k"] == approx(a, 1e-15) and t["funding_h"] == approx(b, 1e-15)
        assert t["differential"] == approx(a - b, 1e-15)
        assert t["missing_hours"] == miss
        assert t["entry_ms"] == START + k0 * H and t["exit_ms"] == START + k1 * H
        assert t["price_leg"] == approx(0.0)  # flat index and mark, zero premium
    # an open position at the end of the grid is closed at the last stamp
    pan2 = mk_panel(30)
    pan2.s = np.full(30, 0.004)
    last = CA.carry_trades(pan2)[-1]
    assert last["exit_reason"] == "window_end" and last["exit_k"] == 29 and last["entry_k"] == 0


def test_C17_price_leg_at_marks_by_hand():
    nh = 30
    hour = np.arange(nh * 60) // 60
    pan = mk_panel(nh, ic=100.0 + hour, mc=200.0 + 2.0 * hour, pih=0.001 * np.arange(nh))
    s = np.full(nh, 0.0)
    s[5:8] = 0.004
    pan.s = s
    (t,) = CA.carry_trades(pan)
    assert (t["entry_k"], t["exit_k"], t["dir"]) == (5, 8, -1)
    # values known AT a stamp are the closes of the previous hour: mark 208 → 214, index 104 → 107, premium of the
    # hour ending at the stamp (rows 5 and 8)
    exp = -(214.0 / 208.0 - 1.0) + (107.0 * 1.008 / (104.0 * 1.005) - 1.0)
    assert t["price_leg"] == approx(exp)


def test_C17_max_days_reason_only_when_carry_still_holds_and_re_entry_next_hour():
    nh = 30
    pan = mk_panel(nh)
    pan.s = np.full(nh, 0.004)
    tr = CA.carry_trades(pan, R.SignalRule(max_days=3.0 / 24.0))
    # open at 0, close at 3 (age 3 h), flat at 3, open again at 4, close at 7, ...
    assert [(t["entry_k"], t["exit_k"]) for t in tr[:3]] == [(0, 3), (4, 7), (8, 11)]
    assert all(t["exit_reason"] == "max_days" for t in tr[:3])
    # at the exit hour the carry gives way first: the reason is "carry"
    s = np.full(nh, 0.004)
    s[3] = 0.0
    pan.s = s
    tr = CA.carry_trades(pan, R.SignalRule(max_days=3.0 / 24.0))
    assert tr[0]["exit_reason"] == "carry" and (tr[0]["entry_k"], tr[0]["exit_k"]) == (0, 3)
    assert tr[1]["entry_k"] == 4  # not 3


def test_C17_signal_days_counts_midnight_stamps_only():
    nh = 73
    pan = mk_panel(nh)
    s = np.full(nh, 0.0)
    s[0], s[24], s[48], s[72] = 0.003, -0.003, 0.00299, np.nan  # ≥ θ_in at 0 and 24 (boundary inclusive), not at 48/72
    s[10], s[30], s[50] = 0.01, 0.01, 0.01  # not midnight stamps
    pan.s = s
    assert CA.signal_days(pan) == 2


def _trades(n, diff, hours, start_ms, syms=3):
    return [{"symbol": f"S{i % syms}", "entry_ms": start_ms + i * 8 * ST.DAY_MS, "hours": hours, "differential": diff,
             "price_leg": 0.0} for i in range(n)]


def test_C17_g1_fail_flags_by_hand():
    t0, t1 = START, START + 100 * ST.DAY_MS
    sig = {f"S{i}": 25 for i in range(10)}
    ok = CA.g1(_trades(12, 0.004, 24.0, t0), sig, start_ms=t0, end_ms=t1, draws=200)
    assert ok["net_per_day_held"]["point"] == approx((0.004 - 0.0015) / 1.0)  # 0.25 % per day held
    assert ok["fail_net"] is False and ok["fail_symbols"] is False and ok["passed"] is True
    assert ok["trades"] == 12 and ok["days_held"] == approx(12.0) and ok["symbols_with_min_signal_days"] == 10
    low = CA.g1(_trades(12, 0.0020, 24.0, t0), sig, start_ms=t0, end_ms=t1, draws=200)
    assert low["net_per_day_held"]["point"] == approx(0.0005)  # < 0.10 %/day
    assert low["fail_net"] is True and low["passed"] is False
    edge = CA.g1(_trades(12, 0.0025, 24.0, t0), sig, start_ms=t0, end_ms=t1, draws=200)
    assert edge["net_per_day_held"]["point"] == approx(0.0010) and edge["fail_net"] is False  # exactly 0.10 % passes
    # 20 signal days counts, 19 does not; 9 symbols qualify → fail
    sig9 = {**{f"S{i}": 25 for i in range(9)}, "S9": 19, "S10": 20 - 1}
    few = CA.g1(_trades(12, 0.004, 24.0, t0), sig9, start_ms=t0, end_ms=t1, draws=200)
    assert few["symbols_with_min_signal_days"] == 9 and few["fail_symbols"] is True and few["passed"] is False
    sig10 = {**{f"S{i}": 25 for i in range(9)}, "S9": 20}
    assert CA.g1(_trades(12, 0.004, 24.0, t0), sig10, start_ms=t0, end_ms=t1, draws=200)["fail_symbols"] is False
    # a longer holding dilutes the per-day figure: 0.004 over 2 days → (0.004 − 0.0015)/2
    long = CA.g1(_trades(12, 0.004, 48.0, t0), sig, start_ms=t0, end_ms=t1, draws=200)
    assert long["net_per_day_held"]["point"] == approx(0.00125)


# ══ D. portfolio ═════════════════════════════════════════════════════════════════════════════════════════════
def test_D18_initial_conversion_cost_and_flat_nav():
    pan = mk_panel(60, fk=0.0)  # never a signal
    res = RP.run([RP.SymbolSim(pan, RP.ReplayConfig())], RP.PortfolioConfig(capital=1000.0, leverage=5.0))
    ps = res["portfolio"]
    assert ps.nav[0] == 1000.0
    assert ps.conversion_paid == approx(1000.0 * 0.001)
    assert ps.adj_k == approx(500.0 * (1.0 - 0.001)) and ps.adj_h == approx(500.0 * (1.0 - 0.001))
    assert ps.adj_k == approx(499.5)
    assert all(v == approx(999.0) for v in ps.nav[1:]) and len(ps.nav) == 4  # days 1, 2 and the end
    assert ps.transfers == [] and ps.liquidations == [] and ps.refused_entries == 0
    assert ps.eq_k[0] == approx(499.5) and ps.eq_h[0] == approx(499.5)


def _capacity_run(n, *, leverage, size, im=0.05, hl_lev=5.0, nh=30):
    sims = [RP.SymbolSim(mk_panel(nh, fk=0.0002 + 0.00003 * i, symbol=f"PF_C{i}USD", im=im, mm=im / 2, hl_lev=hl_lev),
                         RP.ReplayConfig(delta=0.001, size_usd=size)) for i in range(n)]
    res = RP.run(sims, RP.PortfolioConfig(capital=1000.0, leverage=leverage))
    return res, sorted({e["symbol"] for e in res["episodes"]})


def test_D19_capacity_leverage_rule_largest_signal_first():
    # equity per venue 499.5, leverage 2 → 999 of reserved notional per venue → three 250 USD targets fit, a fourth does not
    res, started = _capacity_run(6, leverage=2.0, size=250.0)
    assert started == ["PF_C3USD", "PF_C4USD", "PF_C5USD"]  # the three largest |s_T|
    # the three refused candidates are counted at each of the 11 quoting hours 19..29
    assert res["portfolio"].refused_entries == 3 * 11


def test_D19_capacity_initial_margin_rules_bind_separately():
    # Kraken initial margin 40 % of 250 = 100 each: four fit in 499.5, the fifth does not (leverage 5 alone would allow nine)
    _, started = _capacity_run(6, leverage=5.0, size=250.0, im=0.40)
    assert started == ["PF_C2USD", "PF_C3USD", "PF_C4USD", "PF_C5USD"]
    # Hyperliquid initial margin 1 / maxLeverage = 100 % of the target: only one 250 USD target fits in 499.5
    _, started = _capacity_run(6, leverage=5.0, size=250.0, hl_lev=1.0)
    assert started == ["PF_C5USD"]
    # without binding limits all start
    _, started = _capacity_run(4, leverage=5.0, size=100.0)
    assert len(started) == 4


def _move_panels(factor, *, size=450.0, symbols=1, mm=0.1, im=0.2, nh=60, ak0=False, at_hour=40):
    """Short on Kraken (positive differential) filled at hour 30 minute 10; the index and mark of the first symbol are
    multiplied by `factor` from `at_hour` on."""
    nm = nh * 60
    sims = []
    for j in range(symbols):
        ic = np.full(nm, 100.0)
        if j == 0:
            ic[at_hour * 60:] = 100.0 * factor
        pan = mk_panel(nh, ic=ic, im=im, mm=mm, symbol=f"PF_L{j}USD", ak=0.0 if ak0 else None,
                       prints=[buy(tt(30, 10, 7000), 100.5, 50.0, 100.5)])
        sims.append(RP.SymbolSim(pan, RP.ReplayConfig(delta=0.001, size_usd=size)))
    return sims


def test_D20_liquidation_closes_everything_and_forfeits_the_maintenance_requirement():
    sims = _move_panels(2.0, symbols=2, ak0=True)
    res = RP.run(sims, RP.PortfolioConfig(capital=1000.0, leverage=5.0))
    ps = res["portfolio"]
    assert len(ps.liquidations) == 1
    ev = ps.liquidations[0]
    assert ev["k"] == 41 and ev["kraken"] is True and ev["hedge"] is False  # checked with the worst prices of hour 40
    q = 450.0 / 100.1
    # Kraken equity: 499.5 + the two short proceeds (450 − fee) − q (200 + 100) at the worst marks (high of hour 40)
    ek = 499.5 + 2 * (450.0 - 450.0 * FEE_M) - q * 200.0 - q * 100.0
    mm_k = 0.1 * q * 200.0 + 0.1 * q * 100.0
    assert ek < mm_k
    assert ev["ek"] == approx(ek) and ev["mm_k"] == approx(mm_k)
    assert ps.penalty_paid == approx(mm_k)  # only the liquidated venue pays; the hedge venue was fine
    # every position of both symbols left at the taker rule at slot 41
    first = {rt["symbol"]: rt for rt in res["round_trips"] if rt["t_first"] == tt(30, 10, 7000)}
    assert set(first) == {"PF_L0USD", "PF_L1USD"}
    assert all(rt["exit_reason"] == "liquidation" and rt["t_flat"] == tt(41) for rt in first.values())
    assert all(abs(rt["residual"]) < 1e-9 for rt in res["round_trips"])
    # the forfeited requirement is a real loss of NAV (decomposition still closes)
    summ = AN.portfolio_summary(ps, res["totals"])
    assert abs(summ["decomposition_residual_per_day"]) < 1e-9
    assert summ["decomposition_per_day_of_capital"]["liquidation_penalty"] < 0


@pytest.mark.parametrize("factor", [1.05, 1.0])
def test_D20_mild_move_produces_no_liquidation(factor):
    res = RP.run(_move_panels(factor, symbols=2, ak0=True), RP.PortfolioConfig(capital=1000.0, leverage=5.0))
    assert res["portfolio"].liquidations == []
    assert res["portfolio"].penalty_paid == 0.0
    assert all(rt["exit_reason"] != "liquidation" for rt in res["round_trips"])


def test_D21_rebalancing_transfer_amount_delay_cost_and_nav():
    sims = _move_panels(1.3, ak0=True, nh=96)
    res = RP.run(sims, RP.PortfolioConfig(capital=1000.0, leverage=5.0))
    ps = res["portfolio"]
    q = 450.0 / 100.1
    ek = 499.5 + (450.0 - 450.0 * FEE_M) - q * 130.0
    eh = 499.5 - q * 100.0 * (1 + C_H) + q * 130.0
    assert min(ek, eh) / (ek + eh) < 0.40
    x = (eh - ek) / 2.0
    cost = x * 0.001 + 1.0
    assert ps.liquidations == []
    assert len(ps.transfers) == 1  # at 00:00 of day 2 (k = 48); balanced afterwards
    tr = ps.transfers[0]
    assert tr["k"] == 48 and tr["from"] == "hedge" and tr["amount"] == approx(x)
    assert ps.transfer_paid == approx(cost)
    # NAV at k = 48 is taken before the transfer; at k = 72 the amount has arrived (24 h later) net of 0.1 % + 1 USD
    assert ps.nav[2] == approx(ek + eh)
    assert ps.nav[3] == approx(ek + eh - cost)
    assert ps.transit == []
    assert ps.adj_k == approx(499.5 + x - cost) and ps.adj_h == approx(499.5 - x)


def test_D21_amount_in_transit_is_counted_in_nav_and_blocks_a_second_transfer():
    sims = _move_panels(1.3, ak0=True, nh=96)
    res = RP.run(sims, RP.PortfolioConfig(capital=1000.0, leverage=5.0, transfer_delay_hours=48))
    ps = res["portfolio"]
    q = 450.0 / 100.1
    ek = 499.5 + (450.0 - 450.0 * FEE_M) - q * 130.0
    eh = 499.5 - q * 100.0 * (1 + C_H) + q * 130.0
    x = (eh - ek) / 2.0
    cost = x * 0.001 + 1.0
    # k = 72: the first transfer is still travelling; counted, the venues are balanced → no second transfer
    assert len(ps.transfers) == 1
    assert ps.transit == [[96, 0, pytest.approx(x - cost, abs=1e-9)]]
    assert ps.adj_k == approx(499.5)  # nothing credited yet
    assert ps.nav[3] == approx(ek + eh - cost)  # the amount in transit is inside the NAV (net of its cost)
    assert ps.transit[0][0] == 96 and len(ps.nav) == 5  # k = 96 would be the arrival hour: never reached in the grid


def test_D21_second_transfer_only_when_the_trigger_still_holds_after_counting_the_first():
    # a trigger of 0.4995 still holds after the first transfer (venues 498.5 vs 499.5 once counted): a tiny second one
    res = RP.run(_move_panels(1.3, ak0=True, nh=96),
                 RP.PortfolioConfig(capital=1000.0, leverage=5.0, transfer_delay_hours=48, rebalance_trigger=0.4999,
                                    min_transfer=0.1))
    ps = res["portfolio"]
    q = 450.0 / 100.1
    ek = 499.5 + (450.0 - 450.0 * FEE_M) - q * 130.0
    eh = 499.5 - q * 100.0 * (1 + C_H) + q * 130.0
    x = (eh - ek) / 2.0
    cost = x * 0.001 + 1.0
    assert [t["k"] for t in ps.transfers] == [48, 72]
    # after counting the first, the hedge venue is richer by exactly the cost of the first transfer
    assert ps.transfers[1]["from"] == "hedge" and ps.transfers[1]["amount"] == approx(cost / 2.0)


def test_D22_benchmark_returns_equal_weight_buy_and_hold_by_hand():
    nh = 72
    nm = nh * 60
    day = np.arange(nm) // 1440
    a = 100.0 * 1.02 ** day  # value seen at slot 24 d is the close of day d−1
    b = 50.0 * 0.97 ** day
    c = np.where(np.arange(nm) < 1500, np.nan, 10.0 * 1.10 ** day)  # first candle at minute 1500 → first usable slot is 48
    sims = [RP.SymbolSim(mk_panel(nh, ic=x, symbol=f"PF_B{i}USD"), RP.ReplayConfig()) for i, x in enumerate((a, b, c))]
    out = AN.benchmark_returns(sims[:2])
    # slots 0, 24, 48 and the end (last minute's predecessor): A 100, 102, 104.04 | B 50, 48.5, 47.045; bought at slot 24
    nav = np.array([1.0, 1.0, (1.02 + 0.97) / 2, (1.02 ** 2 + 0.97 ** 2) / 2])
    assert out["coins"] == 2
    np.testing.assert_allclose(out["nav"], nav, atol=1e-12)
    np.testing.assert_allclose(out["returns"], [0.0, nav[2] / nav[1] - 1.0, nav[3] / nav[2] - 1.0], atol=1e-12)
    # a third coin whose first index is known at slot 48 stays at 1 until then and joins at its first usable value
    out3 = AN.benchmark_returns(sims)
    c_vals = [1.0, 1.0, 1.0, 1.10]  # base = value at slot 48 (day-1 close 11.0); end = close of minute nm−2 → day 2
    assert out3["coins"] == 3
    np.testing.assert_allclose(out3["nav"], [(1.0 + 1.0 + 1.0) / 3, (1.0 + 1.0 + 1.0) / 3,
                                             (1.02 + 0.97 + 1.0) / 3, (1.02 ** 2 + 0.97 ** 2 + c_vals[3]) / 3], atol=1e-12)


def _fake_rt(symbol, t_first, entry, net, hours=10.0, **terms):
    rt = dict.fromkeys(RP.TERMS, 0.0)
    rt.update(terms)
    rt.update(symbol=symbol, t_first=int(t_first), entry_usd=float(entry), exit_usd=float(entry), net=float(net),
              hours=float(hours), residual=0.0, taker_out_usd=0.0, phantom_in_usd=0.0, phantom_out_usd=0.0)
    return rt


def _fake_ep(t_start, dur_h, full, any_h=None):
    return {"symbol": "S", "t_start": t_start, "t_end": t_start + int(dur_h * H), "full": full,
            "t_any": None if any_h is None else t_start + int(any_h * H)}


def test_D22_g2_cell_ratio_bonferroni_level_and_pass_logic():
    t0, t1 = START, START + 60 * ST.DAY_MS
    cfg = RP.ReplayConfig(delta=0.001, size_usd=100.0)
    rts = [_fake_rt(f"S{i % 3}", t0 + i * 8 * ST.DAY_MS, 100.0, 0.5, margin_in=1.0, fund_k=0.3, fund_h=0.1)
           for i in range(6)]
    eps = [_fake_ep(t0, 2, True, 1), _fake_ep(t0, 3, False, None), _fake_ep(t0, 5, True, 1), _fake_ep(t0, 20, True, 1)]
    g = AN.g2_cell(rts, eps, cfg, start_ms=t0, end_ms=t1, draws=500)
    assert g["round_trips"] == 6 and g["symbols"] == 3
    assert g["lower_level"] == approx(1.0 - 0.10 / 6.0, 1e-15)
    assert g["net_per_round_trip"]["point"] == approx(3.0 / 600.0)  # Σ net / Σ entry notional
    # every block has the same ratio, so every bootstrap draw equals it: the lower bound is the point
    assert g["net_per_round_trip"]["lower"] == approx(3.0 / 600.0, 1e-12)
    assert g["entry_usd"] == 600.0 and g["net_usd"] == approx(3.0)
    assert g["terms_per_notional"]["margin_in"] == approx(6.0 / 600.0)
    assert g["funding_differential_per_notional"] == approx(6 * 0.3 / 600.0 - 6 * 0.1 / 600.0)
    assert g["total_net_per_target_usd"] == approx(3.0 / 100.0)
    # Kaplan–Meier by hand: durations 2 (event), 3 (censored), 5 (event), 20 (event beyond the 12 h horizon)
    #   S(2) = 1 − 1/4, S(5) = S(2) × (1 − 1/2) = 0.375 → P = 0.625
    assert g["km_full_fill_12h"] == approx(0.625) and g["episodes"] == 4
    assert g["raw_full_fill_12h"] == approx(0.5)
    assert g["km_any_fill_12h"] == approx(0.75)  # any fill: 1 h, 1 h, 1 h (events), one censored at 3 h
    assert g["passed"] is True
    # KM below one half fails the cell although the money is positive
    eps_low = [_fake_ep(t0, 2, True, 1), _fake_ep(t0, 3, False), _fake_ep(t0, 5, False), _fake_ep(t0, 20, False)]
    low = AN.g2_cell(rts, eps_low, cfg, start_ms=t0, end_ms=t1, draws=500)
    assert low["km_full_fill_12h"] == approx(0.25) and low["passed"] is False
    # a negative ratio fails
    neg = AN.g2_cell([_fake_rt("S0", t0 + i * 8 * ST.DAY_MS, 100.0, -0.1) for i in range(6)], eps, cfg,
                     start_ms=t0, end_ms=t1, draws=500)
    assert neg["net_per_round_trip"]["point"] == approx(-0.001) and neg["passed"] is False
    # positive point but the Bonferroni lower bound is not above zero: fails
    mixed = [_fake_rt("S0", t0 + i * 8 * ST.DAY_MS, 100.0, v) for i, v in enumerate([3.0, -2.0, 3.0, -2.0, 3.0, -1.0])]
    mx = AN.g2_cell(mixed, eps, cfg, start_ms=t0, end_ms=t1, draws=2000)
    assert mx["net_per_round_trip"]["point"] == approx(4.0 / 600.0)
    assert mx["net_per_round_trip"]["lower"] < 0 and mx["passed"] is False
    # no round trips at all: nothing passes, nothing crashes
    none = AN.g2_cell([], [], cfg, start_ms=t0, end_ms=t1, draws=100)
    assert none["round_trips"] == 0 and none["passed"] is False


def test_D22_select_cell_largest_total_net_per_target_among_passing():
    cells = [
        {"label": "a", "passed": True, "total_net_per_target_usd": 1.0},
        {"label": "b", "passed": False, "total_net_per_target_usd": 9.0},
        {"label": "c", "passed": True, "total_net_per_target_usd": 2.5},
    ]
    assert AN.select_cell(cells) == {"passed": True, "selected": "c", "passing": ["a", "c"]}
    assert AN.select_cell(cells[1:2]) == {"passed": False, "selected": None, "passing": []}
    assert AN.select_cell([]) == {"passed": False, "selected": None, "passing": []}


def test_D22_by_symbol_aggregation():
    rts = [_fake_rt("B", 1, 100.0, 1.0, hours=24.0, fund_k=0.5, fund_h=0.2), _fake_rt("A", 2, 50.0, -0.5, hours=12.0),
           _fake_rt("B", 3, 100.0, 3.0, hours=48.0, fund_k=0.1)]
    rows = AN.by_symbol(rts)
    assert [r["symbol"] for r in rows] == ["A", "B"]
    b = rows[1]
    assert b["round_trips"] == 2 and b["entry_usd"] == 200.0 and b["net_usd"] == 4.0
    assert b["net_per_notional"] == approx(0.02) and b["days"] == approx(3.0) and b["fund"] == approx(0.5 + 0.1 - 0.2)
    assert rows[0]["net_per_notional"] == approx(-0.01)


# ── statistics ───────────────────────────────────────────────────────────────────────────────────────────────
def test_D22_km_prob_within_hand_example_with_censoring_and_ties():
    # durations 1 (event), 1 (censored), 2 (event), 3 (event), 3 (event), 4 (censored); horizon 3.5
    #   t=1: 6 at risk, 1 death → 5/6; t=2: 4 at risk → ×3/4 = 5/8; t=3: 3 at risk, 2 deaths → ×1/3 = 5/24 → P = 19/24
    p, n = ST.km_prob_within([1, 1, 2, 3, 3, 4], [True, False, True, True, True, False], 3.5)
    assert n == 6 and p == approx(19.0 / 24.0)
    # horizon before the first event, and after censoring everything
    assert ST.km_prob_within([1, 2], [True, True], 0.5)[0] == 0.0
    assert ST.km_prob_within([1, 2], [False, False], 5.0)[0] == 0.0
    # an event at the horizon counts, in the order "events before censorings" at a tie
    assert ST.km_prob_within([2, 2], [False, True], 2.0)[0] == approx(0.5)
    assert math.isnan(ST.km_prob_within([], [], 1.0)[0])


def test_D22_bootstrap_ratio_is_deterministic_and_resamples_empty_blocks():
    num, den, blocks = [1.0, 3.0, 2.0], [2.0, 2.0, 4.0], [0, 0, 2]
    a = ST.bootstrap_ratio(num, den, blocks, n_blocks=4, draws=20000, seed=5)
    b = ST.bootstrap_ratio(num, den, blocks, n_blocks=4, draws=20000, seed=5)
    c = ST.bootstrap_ratio(num, den, blocks, n_blocks=4, draws=20000, seed=6)
    np.testing.assert_array_equal(a, b)
    assert not np.array_equal(a, c)
    # blocks 1 and 3 are empty and ARE resampled: a draw of four empty blocks has probability (1/2)^4 = 1/16 → NaN
    assert np.mean(np.isnan(a)) == pytest.approx(1 / 16, abs=0.01)
    # every finite draw is a ratio of sums over a multiset of blocks {0: (4, 4), 2: (2, 4)}: i.e. (4i + 2j)/(4i + 4j)
    fin = a[np.isfinite(a)]
    allowed = {(4 * i + 2 * j) / (4 * i + 4 * j) for i in range(5) for j in range(5) if i + j > 0 and i + j <= 4}
    assert all(any(abs(v - w) < 1e-12 for w in allowed) for v in np.unique(fin))
    # the point: Σnum/Σden
    s = ST.ratio_summary(num, den, blocks, n_blocks=4, draws=2000, seed=5)
    assert s["point"] == approx(6.0 / 8.0)
    assert s["lo90"] <= s["point"] <= s["hi90"] or s["lo90"] <= s["hi90"]
    # all-empty denominators → NaN summary, no crash
    z = ST.ratio_summary([0.0], [0.0], [0], n_blocks=2, draws=50, seed=1)
    assert math.isnan(z["point"]) and math.isnan(z["se"])


def test_D22_block_ids_and_max_drawdown_and_daily_summary():
    ts = [START, START + 7 * ST.DAY_MS - 1, START + 7 * ST.DAY_MS, START + 15 * ST.DAY_MS]
    assert ST.block_ids(ts, START).tolist() == [0, 0, 1, 2]
    assert ST.max_drawdown([100, 120, 90, 110, 80, 130]) == approx(1 - 80.0 / 120.0)  # peak 120 → trough 80
    assert ST.max_drawdown([1, 2, 3]) == 0.0
    assert math.isnan(ST.max_drawdown([]))
    d = ST.daily_summary([0.01, np.nan] + [0.01] * 13, draws=100, seed=1)
    assert d["n"] == 14 and d["mean"] == approx(0.01) and d["geo"] == approx(0.01)
    assert ST.daily_summary([0.01], draws=10, seed=1)["n"] == 1


# ══ E. universe ══════════════════════════════════════════════════════════════════════════════════════════════
def test_E23_base_of_and_exclusions():
    assert UN.base_of("PF_BOMEUSD") == "BOME" and UN.base_of("PF_XBTUSD") == "XBT"
    assert UN.base_of("PF_USD") is None and UN.base_of("PI_XBTUSD") is None and UN.base_of("PF_XBTUSDT") is None
    for b in ("AVAX", "TRX", "DYDX", "CFX", "SPX", "XRP", "BTC"):
        assert UN.base_exclusion(b) is None, b
    for b in ("AAPLX", "SPYX", "TSLAX", "NVDAX"):
        assert UN.base_exclusion(b) == "tokenised_stock_suffix_x", b
    for b in ("USDT", "USDC", "EUR", "PAXG", "XAUT", "GBP"):
        assert UN.base_exclusion(b) == "stable_fiat_commodity", b


def test_E23_hl_coin_for_plain_k_prefix_delisted_xbt():
    uni = [{"name": "BTC"}, {"name": "kPEPE"}, {"name": "OLD", "isDelisted": True}, {"name": "ETH"},
           {"name": "BONK"}, {"name": "kBONK"}, {"name": "FOO", "isDelisted": True}, {"name": "kFOO"}]
    assert UN.hl_coin_for("ETH", uni) == "ETH"
    assert UN.hl_coin_for("PEPE", uni) == "kPEPE"
    assert UN.hl_coin_for("OLD", uni) is None  # delisted
    assert UN.hl_coin_for("XBT", uni) == "BTC"
    assert UN.hl_coin_for("BONK", uni) == "BONK"  # the plain name wins
    assert UN.hl_coin_for("FOO", uni) == "kFOO"  # plain delisted, k-prefixed live
    assert UN.hl_coin_for("NOPE", uni) is None


def test_E23_first_margin_tier_list_mapping_and_missing():
    tiers = [{"numNonContractUnits": 50000, "initialMargin": 0.2, "maintenanceMargin": 0.1},
             {"numNonContractUnits": 0, "initialMargin": 0.05, "maintenanceMargin": 0.025},
             {"numNonContractUnits": None, "initialMargin": 0.99, "maintenanceMargin": 0.9}]
    first = UN.first_margin_tier({"retailMarginLevels": tiers})
    assert first["initialMargin"] == 0.05  # the zero-threshold tiers (0 and None) precede the 50000 one; stable sort
    assert UN.first_margin_tier({"retailMarginLevels": tiers[:2]})["initialMargin"] == 0.05
    legacy = {"initialMargin": 0.1, "maintenanceMargin": 0.05}
    assert UN.first_margin_tier({"retailMarginLevels": legacy}) is legacy
    assert UN.first_margin_tier({}) == {} and UN.first_margin_tier({"retailMarginLevels": []}) == {}
    assert UN.first_margin_tier({"retailMarginLevels": ["x", 3]}) == {}


def _ins(sym="PF_AAAUSD", **kw):
    d = {"symbol": sym, "platformsPermitted": ["europa"], "tradfi": False, "tickSize": 0.01,
         "retailMarginLevels": [{"numNonContractUnits": 0, "initialMargin": 0.1, "maintenanceMargin": 0.05}],
         "maxRelativeFundingRate": 0.0025, "openingDate": "2024-01-01"}
    d.update(kw)
    return d


HL = {"universe": [{"name": "AAA", "maxLeverage": 10}, {"name": "BBB", "maxLeverage": 3}, {"name": "kCCC", "maxLeverage": 5}]}


def test_E23_candidates_band_edges_and_status_order():
    def one(daily, hours=720, ins=None, sym="PF_AAAUSD"):
        ins = ins or _ins(sym)
        (row,) = UN.candidates([ins], HL, {ins["symbol"]: daily}, {ins["symbol"]: hours})
        return row

    r = one(1e4)
    assert r["status"] == "ok" and r["hl_coin"] == "AAA" and r["hl_max_leverage"] == 10.0  # 1e4 inclusive
    assert r["initial_margin"] == 0.1 and r["maintenance_margin"] == 0.05 and r["tick_size"] == 0.01
    assert one(9999.99)["status"] == "liquidity_band"
    assert one(999999.99)["status"] == "ok"
    assert one(1e6)["status"] == "liquidity_band"  # 1e6 exclusive
    assert one(float("nan"))["status"] == "no_daily_candles"
    assert one(1e5, hours=720)["status"] == "ok" and one(1e5, hours=719)["status"] == "short_funding_history"
    assert one(1e5, ins=_ins(platformsPermitted=["row"]))["status"] == "platform"
    assert one(1e5, ins=_ins(tradfi=True))["status"] == "tradfi"
    assert one(1e5, ins=_ins("PF_USDTUSD"))["status"] == "stable_fiat_commodity"
    assert one(1e5, ins=_ins("PF_AAPLXUSD"))["status"] == "tokenised_stock_suffix_x"
    assert one(1e5, ins=_ins("PF_ZZZUSD"))["status"] == "not_on_hyperliquid"
    assert one(1e5, ins=_ins("PF_CCCUSD"))["hl_coin"] == "kCCC"
    assert one(1e5, ins=_ins(tickSize=0))["status"] == "no_tick_size"
    assert one(1e5, ins=_ins(retailMarginLevels=[]))["status"] == "no_margin_levels"
    # non-PF symbols are skipped, the output is sorted by symbol
    rows = UN.candidates([_ins("PF_BBBUSD"), {"symbol": "PI_XBTUSD"}, _ins("PF_AAAUSD")], HL,
                         {"PF_AAAUSD": 5e4, "PF_BBBUSD": 5e4}, {"PF_AAAUSD": 800, "PF_BBBUSD": 800})
    assert [x["symbol"] for x in rows] == ["PF_AAAUSD", "PF_BBBUSD"]


def test_E23_finalise_overlap_identity_unchecked_and_passthrough():
    rows = [{"symbol": s, "status": "ok"} for s in "ABCDEF"] + [{"symbol": "X", "status": "liquidity_band"}]
    out = UN.finalise(rows, {"A": 0.90, "B": 0.8999, "C": 0.95, "D": 0.95, "E": 0.95, "X": 1.0},
                      {"A": 0.99, "C": 0.70, "D": 0.6999, "E": float("nan")})
    st = {r["symbol"]: r for r in out}
    assert st["A"]["status"] == "ok" and st["A"]["identity_unchecked"] is False  # 0.90 and 0.99 pass
    assert st["B"]["status"] == "hl_funding_overlap"  # 0.8999 < 0.90
    assert st["C"]["status"] == "ok"  # identity 0.70 inclusive
    assert st["D"]["status"] == "identity_mismatch"
    assert st["E"]["status"] == "ok" and st["E"]["identity_unchecked"] is True  # NaN: kept and flagged
    assert st["F"]["status"] == "hl_funding_overlap"  # no overlap figure at all
    assert st["X"] == {"symbol": "X", "status": "liquidity_band"}  # untouched
    assert [r["symbol"] for r in UN.members(out)] == ["A", "C", "E"]


def test_E23_prints_order_is_a_deterministic_permutation_of_the_sorted_symbols():
    syms = [f"PF_S{i:02d}USD" for i in range(12)]
    a = UN.prints_order(syms)
    assert a == UN.prints_order(list(reversed(syms)))  # independent of the input order
    assert a == UN.prints_order(syms)
    assert sorted(a) == sorted(syms) and len(set(a)) == 12
    assert a != sorted(syms)
    perm = np.random.default_rng(R.SEED).permutation(12)
    assert a == [sorted(syms)[i] for i in perm]  # the pre-registered recipe
    assert UN.prints_order(syms, seed=1) != a


def test_E23_identity_corr_scaled_copy_and_independent_walk():
    rng = np.random.default_rng(8)
    step = 4 * H
    n = 300
    ts = START + np.arange(n) * step
    px = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    assert UN.identity_corr(ts, px, ts, px * 1000.0, step) == approx(1.0, 1e-9)  # k-prefixed copy
    other = 50.0 * np.exp(np.cumsum(np.random.default_rng(99).normal(0, 0.01, n)))
    assert abs(UN.identity_corr(ts, px, ts, other, step)) < 0.2
    # an inverse copy anti-correlates
    assert UN.identity_corr(ts, px, ts, 1.0 / px, step) == approx(-1.0, 1e-9)
    # off-step stamps of the Kraken side are ignored; fewer than 51 common stamps → NaN
    ts2 = np.concatenate((ts, ts[:5] + 12345))
    px2 = np.concatenate((px, px[:5]))
    assert UN.identity_corr(ts2, px2, ts, px * 1000.0, step) == approx(1.0, 1e-9)
    assert math.isnan(UN.identity_corr(ts[:40], px[:40], ts[:40], px[:40], step))
    # a gap does not create a fake return across it
    keep = np.r_[0:100, 150:n]
    assert UN.identity_corr(ts[keep], px[keep], ts[keep], px[keep] * 7.0, step) == approx(1.0, 1e-9)


# ══ F. fixes after the adversarial audit (2026-11-14) ════════════════════════════════════════════════════════
def test_F1_a_wick_that_reverts_inside_the_hour_is_paid_at_the_wick():
    """Audit A1: a liquidation closes the Kraken leg at the worst mark of the hour that triggered it, not at the
    price the market came back to."""
    nh, nm = 60, 60 * 60
    mh = np.full(nm, 100.0)
    mh[40 * 60 + 30] = 200.0  # one-minute wick of the MARK high in hour 40; closes stay at 100
    pan = mk_panel(nh, mh=mh, im=0.2, mm=0.1, ak=0.0, prints=[buy(tt(30, 10, 7000), 100.5, 50.0, 100.5)])
    res = RP.run([RP.SymbolSim(pan, RP.ReplayConfig(delta=0.001, size_usd=450.0))],
                 RP.PortfolioConfig(capital=1000.0, leverage=5.0))
    ps = res["portfolio"]
    assert len(ps.liquidations) == 1 and ps.liquidations[0]["k"] == 41 and ps.liquidations[0]["kraken"] is True
    rt = res["round_trips"][0]
    q = 450.0 / 100.1
    q75 = 0.0  # the only print is at its own mark
    # bought back at the wick: max(last taker Buy 100.5, mark 100, hour high 200) × (1 + q75) = 200
    assert rt["exit_reason"] == "liquidation"
    assert rt["margin_out"] == approx(q * (100.0 - 200.0 * (1 + q75)))
    assert rt["net"] < -400.0  # ≈ −q × 100: the whole wick, where the end-of-hour price would have cost ≈ 0
    assert abs(rt["residual"]) < 1e-9
    assert ps.penalty_paid == approx(0.1 * q * 200.0)


def test_F2_no_new_entry_in_the_slot_of_a_liquidation_and_last_hour_is_checked():
    sims = _move_panels(2.0, symbols=2, ak0=True)
    RP.run(sims, RP.PortfolioConfig(capital=1000.0, leverage=5.0))
    assert all(s.no_entry_k == 41 or s.no_entry_k > 41 for s in sims)
    # a crash in the LAST hour of the window is still a liquidation event (audit B9)
    nh = 60
    sims = _move_panels(2.0, symbols=1, ak0=True, nh=nh, at_hour=nh - 1)
    res = RP.run(sims, RP.PortfolioConfig(capital=1000.0, leverage=5.0))
    assert len(res["portfolio"].liquidations) == 1 and res["portfolio"].liquidations[0]["k"] == nh


def test_F3_capacity_is_asked_again_for_a_symbol_that_keeps_quoting():
    """Audit A2: "may start (or continue) entry quoting": a partially filled symbol stops topping up when the
    account no longer has room, and its own reservation is not counted twice when it has."""
    pan = mk_panel(96, prints=[buy(tt(30, 10, 7000), 100.5, 1.0, 100.5)])  # 1 coin ≈ 100 USD of a 450 USD target
    sim = RP.SymbolSim(pan, RP.ReplayConfig(delta=0.001, size_usd=450.0))
    ps = RP.PortfolioState(RP.PortfolioConfig(capital=1000.0, leverage=1.0))
    ps.start()
    sim.start_entry(30)
    sim.refresh_entry(30)
    sim.run_hour(30)
    assert sim.q != 0.0 and sim.filled_usd < 450.0 and sim.wants_top_up(31)
    assert ps.room([sim], 31, sim, continuing=True) is True  # 450 <= 1 × 499.5 on both venues: own target once
    ps.adj_k -= 100.0  # the Kraken account shrinks: 450 > 1 × ~399.5
    assert ps.room([sim], 31, sim, continuing=True) is False
    sim.refresh_entry(31, allowed=False)
    assert sim.entry_on is False and sim.mode == RP.OPEN  # keeps what it has, stops quoting


def test_F4_assignment_prints_and_unknown_directions_fill_nothing():
    """Audit A6 / B14: only executions against a resting order (maker Post / Limit) with a known taker side count."""
    nh = 96
    hours = START + np.arange(nh, dtype=np.int64) * H
    fk = np.full(nh, 0.0002)
    kf = {"ts_ms": hours, "relative_funding_rate": fk, "funding_rate_abs": fk * 100.0}
    hf = {"ts_ms": hours, "funding_rate": np.zeros(nh), "premium": np.zeros(nh)}
    mins = START + np.arange(nh * 60, dtype=np.int64) * M
    flat = np.full(nh * 60, 100.0)
    c = {"ts_ms": mins, "open": flat, "high": flat, "low": flat, "close": flat}

    def panel(maker_types, sides):
        pr = {"ts_ms": np.array([tt(30, 10, 7000), tt(30, 20, 7000)], np.int64), "price": np.array([100.5, 100.5]),
              "quantity": np.array([5.0, 5.0]), "taker_side": np.array(sides, np.int8),
              "mark_price": np.array([100.5, 100.5]), "maker_order_type": np.array(maker_types, dtype=object)}
        return P.build_panel(symbol="PF_TESTUSD", hl_coin="TEST", start_ms=START, end_ms=START + nh * H, tick=0.01,
                             initial_margin=0.05, maintenance_margin=0.025, hl_max_leverage=5.0, k_funding=kf,
                             h_funding=hf, spot_1m=c, mark_1m=c, prints=pr)

    pan = panel(["Assignment", "Unwind"], [1, 1])
    assert pan.p_ts.size == 0 and pan.n_non_book_prints == 2
    assert run1(pan, delta=0.001, size_usd=100.0)["round_trips"] == []
    pan = panel(["Post", "Limit"], [0, 0])
    assert pan.p_ts.size == 0
    pan = panel(["Assignment", "Post"], [1, 1])
    assert pan.p_ts.size == 1 and pan.p_ts[0] == tt(30, 20, 7000)
    rts = run1(pan, delta=0.001, size_usd=100.0)["round_trips"]
    assert len(rts) == 1 and rts[0]["t_first"] == tt(30, 20, 7000)
