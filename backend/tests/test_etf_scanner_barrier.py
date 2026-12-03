"""Double barrier of the ETF scanner (hitting.double_barrier): P_tp = P_peak (1 - tp_gap) against P_sl =
P_entry (1 - sl_pct) on daily bars; conservative / optimistic resolution of a bar touching both, stop on the
close, gaps, censoring, dividends, MAE, no look-ahead. Synthetic arrays only."""

import numpy as np
import pandas as pd
import pytest

from etf_scanner import hitting as HT

E, TP, SL = 96.0, 99.5, 95.04          # peak 100, entry 96


def _one(rows, mode="intrabar", div=None, entry=E, tp=TP, sl=SL):
    a = np.asarray(rows, dtype=float)
    d = None if div is None else np.asarray([div], dtype=float)
    r = HT.double_barrier([entry], [tp], [sl], a[None, :, 0], a[None, :, 1], a[None, :, 2], a[None, :, 3], d,
                          stop_mode=mode)
    return {k: v[0] for k, v in r.items()}


def test_levels_of_the_brief():
    lv = HT.barrier_levels(100.0, 96.0)
    assert lv["tp"] == pytest.approx(99.5) and lv["sl"] == pytest.approx(95.04)
    assert lv["expected_gain"] == pytest.approx(99.5 / 96 - 1)          # +3.65 %
    lv = HT.barrier_levels(np.array([100.0, 50.0]), np.array([96.0, 47.0]), tp_gap=0.01, sl_pct=0.02)
    assert lv["tp"].tolist() == pytest.approx([99.0, 49.5]) and lv["sl"].tolist() == pytest.approx([94.08, 46.06])
    with pytest.raises(ValueError):
        HT.barrier_levels(100, 96, sl_pct=0)


def test_take_profit_touch_and_stop_touch():
    r = _one([[96.5, 97.0, 95.5, 96.8], [97.0, 99.6, 96.5, 99.2]])
    assert (r["status"], r["days"], r["exit_price"], r["gap"]) == ("tp", 2.0, 99.5, False)
    assert r["ret"] == pytest.approx(99.5 / 96 - 1) and r["mae"] == pytest.approx(95.5 / 96 - 1)
    r = _one([[96.5, 97.0, 95.5, 96.8], [96.0, 96.4, 95.0, 95.3]])
    assert (r["status"], r["days"], r["exit_price"]) == ("sl", 2.0, SL)
    assert r["ret"] == pytest.approx(-0.01) and r["mae"] == pytest.approx(-0.01)     # stopped at P_sl
    assert r["status_opt"] == "sl" and not r["ambiguous"]


def test_a_bar_touching_both_levels_is_sl_conservative_and_tp_optimistic():
    r = _one([[96.5, 99.9, 94.9, 98.0]])
    assert r["ambiguous"] and (r["status"], r["status_opt"]) == ("sl", "tp")
    assert r["exit_price"] == SL and r["exit_price_opt"] == TP
    assert r["ret"] == pytest.approx(-0.01) and r["ret_opt"] == pytest.approx(99.5 / 96 - 1)


def test_gaps_decide_the_bar_at_the_open():
    r = _one([[100.2, 101.0, 94.0, 100.5]])                  # opens above P_tp: TP at the open, the low is later
    assert (r["status"], r["status_opt"], r["gap"], r["exit_price"]) == ("tp", "tp", True, 100.2)
    assert not r["ambiguous"] and r["mae"] == 0.0
    r = _one([[94.5, 99.9, 94.0, 99.0]])                     # opens below P_sl: SL at the open, the high is later
    assert (r["status"], r["status_opt"], r["gap"], r["exit_price"]) == ("sl", "sl", True, 94.5)
    assert r["ret"] == pytest.approx(94.5 / 96 - 1) and r["mae"] == pytest.approx(94.5 / 96 - 1)
    r = _one([[np.nan, 99.9, 94.9, 98.0]])                   # no valid open: touches only, ambiguous
    assert r["ambiguous"] and r["status"] == "sl"
    r = _one([[93.0, 99.9, 94.9, 98.0]])                     # open outside [low, high]: not a valid open
    assert r["ambiguous"] and r["status"] == "sl" and r["exit_price"] == SL


def test_stop_on_the_close():
    r = _one([[96.5, 99.9, 94.9, 98.0]], mode="close")       # TP rests during the session: no ambiguity
    assert (r["status"], r["status_opt"], r["ambiguous"]) == ("tp", "tp", False)
    assert r["mae"] == pytest.approx(94.9 / 96 - 1)
    r = _one([[94.5, 95.6, 94.0, 95.4], [95.4, 95.5, 94.6, 94.8]], mode="close")   # gap down waits for the close
    assert (r["status"], r["days"], r["exit_price"], r["gap"]) == ("sl", 2.0, 94.8, False)
    assert r["ret"] == pytest.approx(94.8 / 96 - 1) and r["mae"] == pytest.approx(94.0 / 96 - 1)
    r = _one([[96.0, 96.3, 95.0, 95.04]], mode="close")      # Close == P_sl counts
    assert r["status"] == "sl"
    with pytest.raises(ValueError):
        _one([[96.0, 96.3, 95.0, 95.5]], mode="trailing")


def test_expiry_marked_to_market_with_dividends():
    rows = [[96.0, 96.8, 95.3, 96.2], [96.2, 97.0, 95.8, 96.6], [96.6, 97.1, 96.0, 96.9]]
    r = _one(rows, div=[0.0, 0.3, 0.0])
    assert (r["status"], r["status_opt"]) == ("expired", "expired") and np.isnan(r["days"])
    assert r["ret"] == pytest.approx((96.9 + 0.3) / 96 - 1) and r["mae"] == pytest.approx(95.3 / 96 - 1)
    r = _one([[96.0, 96.8, 95.3, 96.2], [97.0, 99.6, 96.5, 99.2]], div=[0.2, 0.0])
    assert r["status"] == "tp" and r["ret"] == pytest.approx((99.5 + 0.2) / 96 - 1)


def test_censoring_and_invalid_entries():
    r = _one([[96.0, 96.8, 95.3, 96.2], [np.nan] * 4, [97.0, 99.6, 96.5, 99.2]])
    assert r["status"] == "censored" and r["censor_at"] == 2.0 and np.isnan(r["ret"])
    r = _one([[97.0, 99.6, 96.5, 99.2], [np.nan] * 4])            # a hole after the exit is irrelevant
    assert r["status"] == "tp"
    assert _one([[96.0, 96.8, 95.3, 96.2]], sl=96.0)["status"] == "invalid"     # stop not below the entry
    assert _one([[96.0, 96.8, 95.3, 96.2]], tp=95.9)["status"] == "invalid"     # target not above the entry


def test_vectorised_equals_the_path_wrapper_and_no_look_ahead():
    rng = np.random.default_rng(7)
    N, H = 300, 40
    ret = rng.normal(0, 0.012, (N, H))
    close = 96 * np.exp(np.cumsum(ret, axis=1))
    op = np.c_[np.full(N, 96.0), close[:, :-1]] * np.exp(rng.normal(0, 0.004, (N, H)))
    hi = np.maximum(op, close) * np.exp(np.abs(rng.normal(0, 0.006, (N, H))))
    lo = np.minimum(op, close) * np.exp(-np.abs(rng.normal(0, 0.006, (N, H))))
    lo[rng.random((N, H)) < 0.01] = np.nan
    entry = np.full(N, 96.0)
    peak = 96 / (1 - rng.uniform(0.04, 0.08, N))
    lv = HT.barrier_levels(peak, entry)
    for mode in HT.STOP_MODES:
        full = HT.double_barrier(entry, lv["tp"], lv["sl"], op, hi, lo, close, stop_mode=mode)
        for h in (10, 20):
            cut = HT.double_barrier(entry, lv["tp"], lv["sl"], op[:, :h], hi[:, :h], lo[:, :h], close[:, :h],
                                    stop_mode=mode)
            done = np.isin(cut["status"], ["tp", "sl"])
            assert (cut["status"][done] == full["status"][done]).all()       # an exit by h never changes later
            assert np.allclose(cut["ret"][done], full["ret"][done])
        for i in range(0, N, 37):
            bars = pd.DataFrame({"open": op[i], "high": hi[i], "low": lo[i], "close": close[i]})
            x = HT.double_barrier_path(96.0, float(lv["tp"][i]), float(lv["sl"][i]), bars, h_max=H, stop_mode=mode)
            assert x.status == full["status"][i] and x.status_opt == full["status_opt"][i]
            if x.ret is not None:
                assert x.ret == pytest.approx(full["ret"][i])
    counts = pd.Series(full["status"]).value_counts().to_dict()
    assert {"tp", "sl"} <= set(counts)


def test_path_wrapper_is_open_while_bars_are_missing():
    bars = pd.DataFrame([[96.0, 96.8, 95.3, 96.2]], columns=["open", "high", "low", "close"])
    x = HT.double_barrier_path(E, TP, SL, bars, h_max=20)
    assert (x.status, x.bars_seen, x.ret) == ("open", 1, None) and x.mae == pytest.approx(95.3 / 96 - 1)
    x = HT.double_barrier_path(E, TP, SL, bars.iloc[:0], h_max=20)
    assert x.status == "open" and x.bars_seen == 0
    x = HT.double_barrier_path(E, TP, SL, bars, h_max=1)
    assert x.status == "expired" and x.ret == pytest.approx(96.2 / 96 - 1)
