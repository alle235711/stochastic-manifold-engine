"""etf_scanner.signals: trend and sharp-drop signals (pure, synthetic data)."""

import math

import numpy as np
import pandas as pd
import pytest

from agent.sniper.levels import ewma_forecast
from etf_scanner import signals as S


def _series(values, start="2024-01-02"):
    idx = pd.bdate_range(start, periods=len(values), name="session")
    return pd.Series(np.asarray(values, dtype=float), index=idx)


# ── trend ─────────────────────────────────────────────────────────────────
def test_trend_of_an_exact_exponential():
    idx = pd.bdate_range("2024-01-02", periods=300, name="session")
    years = (idx - idx[0]).days / 365.25
    p = pd.Series(100 * np.exp(0.12 * years), index=idx)
    m = S.trend_metrics(p, 252)
    assert m.slope_ann == pytest.approx(0.12, rel=1e-9)
    assert m.growth_ann == pytest.approx(math.expm1(0.12), rel=1e-9)
    assert m.r2 == pytest.approx(1.0, abs=1e-12)
    assert m.pct_pos_months == 1.0 and m.n_months >= 11
    assert m.max_drawdown == pytest.approx(0.0, abs=1e-12)
    assert S.is_regular_trend(m)
    t6 = S.trend_metrics(p, 126)
    assert t6.window == 126 and t6.slope_ann == pytest.approx(0.12, rel=1e-9)


def test_trend_drawdown_and_negative_months():
    up = np.linspace(100, 120, 150)
    down = np.linspace(120, 96, 102)                       # -20 % from the peak
    m = S.trend_metrics(_series(np.r_[up, down]), 252)
    assert m.max_drawdown == pytest.approx(0.2, rel=1e-9)
    assert 0 < m.pct_pos_months < 1
    assert not S.is_regular_trend(m)


def test_trend_needs_coverage():
    v = np.linspace(100, 110, 252)
    v[:40] = np.nan                                        # 84 % valid < 90 %
    assert S.trend_metrics(_series(v), 252) is None
    assert S.trend_metrics(_series(np.linspace(100, 110, 200)), 252) is None


def test_monthly_returns_use_month_end_closes():
    idx = pd.to_datetime(["2024-01-30", "2024-01-31", "2024-02-28", "2024-02-29", "2024-03-29"])
    r = S.monthly_returns(pd.Series([10, 11, 12, 10, 12.5], index=idx))
    np.testing.assert_allclose(r.to_numpy(), [10 / 11 - 1, 12.5 / 10 - 1])


# ── sharp drop ────────────────────────────────────────────────────────────
def test_drawdown_k_and_window_validity():
    c = _series([100, 102, 101, 99, 97, 96.9, 100])
    dd2 = S.drawdown_k(c, 2)
    assert dd2.iloc[4] == pytest.approx(1 - 97 / 101)       # max(101, 99)
    dd3 = S.drawdown_k(c, 3)
    assert dd3.iloc[4] == pytest.approx(1 - 97 / 102)
    assert dd3.iloc[:3].isna().all()                         # window not full
    c2 = c.copy()
    c2.iloc[2] = np.nan
    assert np.isnan(S.drawdown_k(c2, 3).iloc[4])             # a missing close in the window: not evaluable


def test_dividend_alone_is_not_a_drop_on_raw_prices():
    # DIST ETF: 3 % ex-dividend on day 5 plus a -1.5 % market day
    close = _series([100, 100.2, 100.1, 100.3, 100.0, 100.0 * 0.985 - 3.0, 95.6])
    div = pd.Series(0.0, index=close.index)
    div.iloc[5] = 3.0
    naive = S.drawdown_k(close, 3)
    fixed = S.drawdown_k(close, 3, div)
    assert naive.iloc[5] >= 0.04                             # the naive raw rule would fire
    assert fixed.iloc[5] == pytest.approx(1 - close.iloc[5] / (100.3 - 3.0))
    assert fixed.iloc[5] < 0.02
    # the window after the ex-date still subtracts the dividend from pre-ex closes
    assert fixed.iloc[6] == pytest.approx(1 - 95.6 / (100.3 - 3.0))


def test_raw_with_dividend_equals_adjusted_when_the_peak_is_the_day_before():
    close = _series([100.0, 101.0, 102.0, 96.0])            # ex-date on the last day, peak the day before
    d = 1.5
    div = pd.Series([0, 0, 0, d], index=close.index, dtype=float)
    adj = close.copy()
    adj.iloc[:3] = close.iloc[:3] * (1 - d / close.iloc[2])   # Yahoo-style multiplicative back-adjustment
    raw_dd = S.drawdown_k(close, 3, div).iloc[3]
    adj_dd = S.drawdown_k(adj, 3).iloc[3]
    assert raw_dd == pytest.approx(adj_dd, rel=1e-12)
    # the dividend-inclusive return is the holder's total return (C_t + D) / C_{t-1}; Yahoo's
    # multiplicative ratio C_t / (C_{t-1} - D) differs only at second order (D/C x r)
    r_raw = S.daily_log_returns(close, div).iloc[3]
    assert r_raw == pytest.approx(np.log((96.0 + d) / 102.0), rel=1e-12)
    r_adj = np.log(adj.iloc[3] / adj.iloc[2])
    assert abs(r_raw - r_adj) < 1e-3


def test_ewma_path_equals_sniper_levels_forecast():
    rng = np.random.default_rng(7)
    r2 = pd.Series(rng.normal(0, 0.01, 200) ** 2, index=pd.bdate_range("2024-01-02", periods=200))
    r2.iloc[[30, 31, 90]] = np.nan                            # missing sessions: no update
    path = S.ewma_variance_path(r2, 0.94, 20)
    assert path.iloc[:19].isna().all() and np.isfinite(path.iloc[19])   # defined at the 20th value
    valid = r2.dropna()
    for i in (19, 20, 33, 89, 90, 150, 199):
        pos = r2.index[i]
        hist = valid.loc[:pos].tolist()
        if len(hist) < 20:
            assert np.isnan(path.iloc[i])
        else:
            assert path.iloc[i] == pytest.approx(ewma_forecast(hist, 0.94, 20), rel=1e-12)


def test_sigma_z_uses_volatility_known_before_the_window():
    rng = np.random.default_rng(3)
    r = rng.normal(0, 0.01, 120)
    close = _series(100 * np.exp(np.cumsum(r)))
    k = 3
    sz = S.sigma_z(close, k)
    t = 100
    rets = np.log(close / close.shift(1)).iloc[1:t - k + 1]  # returns up to and including t-k
    expected_var = ewma_forecast((rets ** 2).tolist(), 0.94, 20)
    assert sz["sigma2"].iloc[t] == pytest.approx(expected_var, rel=1e-12)
    ref = close.iloc[t - k:t].max()
    assert sz["z"].iloc[t] == pytest.approx(np.log(close.iloc[t] / ref) / math.sqrt(k * expected_var))
    # a crash inside the window does not change sigma2 at t
    shocked = close.copy()
    shocked.iloc[t - 1] *= 0.9
    assert S.sigma_z(shocked, k)["sigma2"].iloc[t] == pytest.approx(sz["sigma2"].iloc[t], rel=1e-12)


def test_signals_are_causal_truncation_invariant():
    rng = np.random.default_rng(11)
    close = _series(100 * np.exp(np.cumsum(rng.normal(0, 0.012, 260))))
    div = pd.Series(0.0, index=close.index)
    div.iloc[[60, 180]] = 0.4
    full = S.flex_frame(close, 5, div, z_star=2.5)
    for t in (80, 150, 259):
        part = S.flex_frame(close.iloc[:t + 1], 5, div.iloc[:t + 1], z_star=2.5)
        pd.testing.assert_series_equal(part["dd"], full["dd"].iloc[:t + 1])
        pd.testing.assert_series_equal(part["z"], full["z"].iloc[:t + 1])
    changed = close.copy()
    changed.iloc[201:] *= 0.5
    pd.testing.assert_series_equal(S.flex_frame(changed, 5, div, z_star=2.5)["dd"].iloc[:201],
                                   full["dd"].iloc[:201])


def test_flex_triggers_and_decluster():
    close = _series([100, 100, 100, 99, 97, 95.5, 95, 94, 100, 100, 100, 100, 95])
    f = S.flex_frame(close, 3, pct=0.04)
    fire = f["fire_pct"]
    # t=5: 1-95.5/100; t=6: 1-95/99 = 4.04 %; t=7: 1-94/97 = 3.1 % (no); t=12: 1-95/100
    assert fire.tolist() == [False] * 5 + [True, True] + [False] * 5 + [True]
    ev = S.decluster(fire, 5)
    assert ev.tolist() == [False] * 5 + [True] + [False] * 6 + [True]
    assert S.decluster(fire, 7).tolist() == [False] * 5 + [True] + [False] * 7
    assert not f["fire_sig"].any()                           # no z_star given


def test_provisional_drawdown_matches_the_closing_rule():
    close = _series([100, 101, 103, 102, 99.5])
    div = pd.Series([0, 0, 0, 0.5, 0.2], index=close.index)
    full = S.drawdown_k(close, 3, div).iloc[4]
    live = S.provisional_drawdown(99.5, close.iloc[:4], 3, dividend_today=0.2, dividends=div.iloc[:4])
    assert live == pytest.approx(full, rel=1e-12)
    assert S.provisional_drawdown(99.5, close.iloc[:2], 3) is None
