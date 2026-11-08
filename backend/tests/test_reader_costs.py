"""reader.history.costs: Abdi-Ranaldo and Corwin-Schultz half spreads on synthetic series."""
# flake8: noqa: E501
import numpy as np
import pandas as pd

from reader.history import costs as C


def synthetic(n=4000, half=0.003, vol=0.01, seed=0):
    """Mid-price random walk; close = mid * (1 + q*half) with q = +-1 (bid/ask bounce); high/low bracket the
    quoted prices so that the log mid-range equals the log mid. Then c_t - eta_t = ln(1 + q_t half)."""
    rng = np.random.default_rng(seed)
    mid = 100 * np.exp(np.cumsum(rng.normal(0, vol, n)))
    q = rng.choice([-1.0, 1.0], n)
    close = mid * (1 + q * half)
    high = mid * (1 + half) * (1 + 0.0)
    low = mid * (1 - half)
    idx = pd.bdate_range("2020-01-01", periods=n)
    return pd.DataFrame({"high": high, "low": low, "close": close}, index=idx)


def test_abdi_ranaldo_recovers_a_known_half_spread():
    half = 0.003
    df = synthetic(half=half)
    est = C.abdi_ranaldo_half_spread(df.high, df.low, df.close, window_pairs=3000).dropna()
    assert abs(est.iloc[-1] - half) / half < 0.12            # sampling error of a 3000-pair mean


def test_abdi_ranaldo_is_zero_when_close_equals_the_mid_range():
    idx = pd.bdate_range("2024-01-01", periods=60)
    mid = pd.Series(100 + np.sin(np.arange(60)), index=idx)
    h, l_, c = mid * np.exp(0.01), mid * np.exp(-0.01), mid.copy()     # log-symmetric range: c == eta exactly
    est = C.abdi_ranaldo_half_spread(h, l_, c, window_pairs=21).dropna()
    assert (est < 1e-8).all()          # floating-point noise only (sqrt of ~1e-18)


def test_abdi_ranaldo_uses_no_future_rows():
    df = synthetic(n=300, seed=3)
    full = C.abdi_ranaldo_half_spread(df.high, df.low, df.close)
    cut = C.abdi_ranaldo_half_spread(df.high.iloc[:200], df.low.iloc[:200], df.close.iloc[:200])
    pd.testing.assert_series_equal(full.iloc[:200], cut)       # the first 200 values do not move when the future is dropped
    assert full.iloc[:21].isna().all() and full.iloc[21:].notna().any()


def test_abdi_ranaldo_floors_negative_estimates_at_zero():
    idx = pd.bdate_range("2024-01-01", periods=80)
    rng = np.random.default_rng(1)
    c = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.02, 80))), index=idx)
    est = C.abdi_ranaldo_half_spread(c * 1.01, c * 0.99, c * (1 + rng.normal(0, 0.01, 80)))
    assert (est.dropna() >= 0).all()


def test_corwin_schultz_is_nonnegative_finite_and_larger_with_a_wider_range():
    n = 400
    idx = pd.bdate_range("2022-01-01", periods=n)
    rng = np.random.default_rng(2)
    base = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.005, n))), index=idx)
    narrow = C.corwin_schultz_half_spread(base * 1.002, base * 0.998)
    wide = C.corwin_schultz_half_spread(base * 1.02, base * 0.98)
    assert (narrow.dropna() >= 0).all() and np.isfinite(wide.dropna()).all()
    assert wide.dropna().mean() > narrow.dropna().mean()


def test_median_needs_a_full_window_and_floor_is_applied_only_when_costing():
    s = pd.Series([0.001] * 19)
    assert C.median_half_spread(s) is None
    assert C.median_half_spread(pd.Series([0.001] * 10 + [0.003] * 10)) == 0.002
    assert C.costed_half_spread(None) == C.HALF_SPREAD_FLOOR == 2e-4
    assert C.costed_half_spread(0.0) == 2e-4 and C.costed_half_spread(0.001) == 0.001
    assert C.costed_half_spread(float("nan")) == 2e-4
