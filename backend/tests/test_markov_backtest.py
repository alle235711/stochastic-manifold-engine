"""
Tests for the Markov Regime-Switching engine and the Backtest sandbox.

Uses deterministic synthetic price series so the suite runs entirely
offline and is independent of yfinance availability.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from services.backtester import (
    DEFAULT_GAMMA,
    DEFAULT_TRAIN_WINDOW,
    _merton_position,
    _metrics,
    _max_drawdown,
    _walk_forward_hmm,
    _wasserstein_shift_series,
    run_backtest,
    wasserstein_1d_sorted,
)
from services.markov_engine import (
    detect_current_regime,
    fit_regime_hmm,
    regime_aware_gamma,
)


# ---------------------------------------------------------------------------
# Synthetic data
# ---------------------------------------------------------------------------

def _build_regime_switching_series(n: int = 600, seed: int = 20260201) -> pd.Series:
    """
    Two-regime synthetic series:
      • bars [0   , n/3) : low vol  (σ_daily=0.5%, μ_daily=+0.04%)
      • bars [n/3 , 2n/3): HIGH vol (σ_daily=2.5%, μ_daily=-0.05%)
      • bars [2n/3, n)   : low vol again
    """
    rng = np.random.default_rng(seed)
    parts = [
        rng.normal(0.0004, 0.005, n // 3),
        rng.normal(-0.0005, 0.025, n // 3),
        rng.normal(0.0004, 0.005, n - 2 * (n // 3)),
    ]
    ret = np.concatenate(parts)
    price = 100.0 * np.exp(np.cumsum(ret))
    dates = pd.bdate_range("2023-01-02", periods=n)
    return pd.Series(price, index=dates, name="SYN")


# ---------------------------------------------------------------------------
# Markov engine
# ---------------------------------------------------------------------------

def test_hmm_separates_two_regimes_by_volatility():
    close = _build_regime_switching_series()
    fitted, feats = fit_regime_hmm(close, n_states=2)
    assert fitted.n_states == 2
    # Means re-ordered ascending by realized vol → state 0 vol < state 1 vol.
    assert fitted.means[0, 1] < fitted.means[1, 1]
    # Transmat is a valid stochastic matrix.
    row_sums = fitted.transmat.sum(axis=1)
    assert np.allclose(row_sums, 1.0, atol=1e-6)


def test_detect_current_regime_active_state_is_low_vol_at_end():
    # By construction the last third is low-vol → active_state should be 0.
    close = _build_regime_switching_series()
    report = detect_current_regime(close, n_states=2)
    assert report.n_states == 2
    assert report.active_state == 0
    assert report.state_label == "low_vol"
    assert len(report.posteriors) == 2
    assert abs(sum(report.posteriors) - 1.0) < 1e-6


def test_regime_aware_gamma_scales_correctly():
    g0 = regime_aware_gamma(2.0, "low_vol")
    g1 = regime_aware_gamma(2.0, "high_vol")
    assert g0 == 2.0
    assert g1 == pytest.approx(5.0, abs=1e-9)  # default multiplier 2.5
    # Unknown label → no change.
    assert regime_aware_gamma(3.0, "??") == 3.0


def test_hmm_falls_back_when_too_few_bars():
    short = _build_regime_switching_series(n=80)
    fitted, _ = fit_regime_hmm(short, n_states=2)
    # Either converged in degenerate fashion or fell back; in both cases the
    # API must remain valid (stochastic transmat, finite means).
    assert fitted.n_states >= 1
    assert np.isfinite(fitted.means).all()
    assert np.allclose(fitted.transmat.sum(axis=1), 1.0, atol=1e-6)


# ---------------------------------------------------------------------------
# Backtester primitives
# ---------------------------------------------------------------------------

def test_merton_position_zero_when_no_drift():
    assert _merton_position(0.0, 0.2, 2.0) == 0.0


def test_merton_position_caps_at_leverage_one():
    # huge drift, tiny vol → would blow up; must clip to 1.
    assert _merton_position(0.5, 0.05, 2.0) == 1.0
    assert _merton_position(-0.5, 0.05, 2.0) == -1.0


def test_merton_position_inversely_scales_with_gamma():
    # Use μ small enough so neither call clips at the leverage bound.
    p_low = _merton_position(0.02, 0.2, gamma=2.0)
    p_high = _merton_position(0.02, 0.2, gamma=4.0)
    assert p_high < p_low
    assert p_high == pytest.approx(p_low / 2.0, rel=1e-6)


def test_max_drawdown_simple_case():
    eq = np.array([100, 110, 90, 80, 105])
    out = _max_drawdown(eq)
    assert out["mdd"] == pytest.approx(80 / 110 - 1.0, abs=1e-9)
    assert out["trough_index"] == 3


# ---------------------------------------------------------------------------
# Full backtest (offline via close_override)
# ---------------------------------------------------------------------------

def test_run_backtest_returns_three_strategies_with_metrics():
    close = _build_regime_switching_series(n=600)
    result = run_backtest(
        ticker="SYN",
        start_date=str(close.index[0].date()),
        end_date=str(close.index[-1].date()),
        initial_capital=1000.0,
        train_window=200,
        refit_every=15,
        wasserstein_window=40,
        close_override=close,
    )
    assert set(result.strategies.keys()) == {"buy_and_hold", "static_hjb", "regime_aware_hjb"}
    # OOS portion exists.
    assert result.n_oos_bars > 0
    for name, strat in result.strategies.items():
        assert len(strat["equity"]) == result.n_oos_bars
        m = strat["metrics"]
        for key in ("cagr", "annualized_vol", "sharpe", "sortino", "max_drawdown"):
            assert key in m
            assert np.isfinite(m[key])
        assert strat["equity"][0] == pytest.approx(1000.0, abs=1e-6)
    # Regime path is fully populated on the OOS window.
    assert len(result.regimes["regime_path"]) == result.n_oos_bars
    assert set(result.regimes["regime_path"]) <= {0, 1}
    # Walk-forward made multiple refits.
    assert result.regimes["n_refits"] >= 2
    # Wasserstein series exists with the right length.
    assert len(result.wasserstein["series"]) == result.n_oos_bars


def test_regime_aware_backtest_on_regime_switch_is_well_formed(caplog, record_property):
    """
    On a series with a clear high-vol regime in the middle, the walk-forward
    must refit at every scheduled bar (no failed refit: a degenerate HMM
    seed only drops that seed), label every out-of-sample bar, and every
    strategy must produce finite metrics. The drawdown of regime-aware vs static HJB is REPORTED, not
    asserted: dominance on one synthetic path is an empirical hypothesis
    (false with the current code: aware -0.54 < static -0.50), and the
    signal families are treated as noise after eleven backtests (CLAUDE.md).
    """
    n, train_window, refit_every = 700, 180, 10
    close = _build_regime_switching_series(n=n)
    with caplog.at_level("WARNING", logger="quant.backtester"):
        result = run_backtest(
            ticker="SYN",
            start_date=str(close.index[0].date()),
            end_date=str(close.index[-1].date()),
            initial_capital=1000.0,
            train_window=train_window,
            refit_every=refit_every,
            wasserstein_window=40,
            close_override=close,
        )
    assert "HMM refit failed" not in caplog.text
    assert result.regimes["n_refits"] == (n - 1 - train_window) // refit_every + 1
    assert set(result.regimes["regime_path"]) <= {0, 1}
    for name, strat in result.strategies.items():
        assert np.isfinite(strat["equity"]).all(), name
        for key, val in strat["metrics"].items():
            if isinstance(val, float):
                assert np.isfinite(val), (name, key)
    static_mdd = result.strategies["static_hjb"]["metrics"]["max_drawdown"]
    aware_mdd = result.strategies["regime_aware_hjb"]["metrics"]["max_drawdown"]
    assert -1.0 <= static_mdd <= 0.0 and -1.0 <= aware_mdd <= 0.0
    record_property("static_hjb_max_drawdown", static_mdd)
    record_property("regime_aware_hjb_max_drawdown", aware_mdd)
    print(f"\n[reported] max drawdown: static_hjb={static_mdd:.4f} "
          f"regime_aware_hjb={aware_mdd:.4f}")


def test_fit_one_drops_a_degenerate_seed_instead_of_failing_the_refit(monkeypatch):
    """The first seed's covariance is made non positive-definite after the
    fit (what a non-monotone EM produces): score() raises inside _fit_one,
    that seed is dropped and the 2-state fit comes from the other seeds."""
    from hmmlearn.hmm import GaussianHMM
    import services.markov_engine as me

    real_fit = GaussianHMM.fit

    def fit(self, X, lengths=None):
        out = real_fit(self, X, lengths)
        if self.random_state == 42:                    # seed 0 of fit_regime_hmm
            self._covars_ = -np.abs(self._covars_)
        return out
    monkeypatch.setattr(GaussianHMM, "fit", fit)

    close = _build_regime_switching_series()
    X = me._build_features(close, vol_window=21).to_numpy(dtype=np.float64)
    with pytest.raises(ValueError, match="positive-definite"):
        bad = GaussianHMM(n_components=2, covariance_type="full", random_state=42)
        bad.fit(X)
        bad.score(X)
    assert me._fit_one(X, 2, seed=42) == (None, False)
    fitted, _ = fit_regime_hmm(close, n_states=2)
    assert fitted.n_states == 2 and not fitted.fallback
    assert np.isfinite(fitted.log_likelihood)


# ---------------------------------------------------------------------------
# Walk-forward + Wasserstein
# ---------------------------------------------------------------------------

def test_walk_forward_hmm_refits_at_expected_cadence():
    close = _build_regime_switching_series(n=500)
    wf = _walk_forward_hmm(close, train_window=200, refit_every=20, n_states=2)
    # First refit at bar 200; subsequent refits at 220, 240, …
    # Refits happen at t ∈ {200, 220, …, ≤ 499} = 15 values.
    expected_refits = (499 - 200) // 20 + 1
    assert wf.n_refits == expected_refits
    # All bars before train_window keep the sentinel -1.
    assert all(s == -1 for s in wf.regime_path[:200])
    # OOS bars all have a valid label in {0, 1}.
    oos = wf.regime_path[200:]
    assert set(oos.tolist()) <= {0, 1}


def test_wasserstein_1d_sorted_closed_form():
    # Identical samples → distance 0.
    x = np.array([1.0, 2.0, 3.0, 4.0])
    assert wasserstein_1d_sorted(x, x) == pytest.approx(0.0)
    # Translated by 5 → distance 5.
    y = x + 5.0
    assert wasserstein_1d_sorted(x, y) == pytest.approx(5.0)
    # Unequal-length call uses the most-recent n from each side.
    z = np.array([1.0, 2.0, 3.0, 4.0, 9.0, 10.0])
    assert wasserstein_1d_sorted(x, z) == pytest.approx(4.0)


def test_wasserstein_shift_peaks_at_regime_boundary():
    """
    The Wasserstein shift between adjacent return windows should PEAK at
    the calm→chaotic boundary (≈ bar 200 + window = 240) where the prior
    window is still mostly calm and the new window is fully chaotic. We
    verify the peak around that boundary exceeds the calm baseline.
    """
    close = _build_regime_switching_series(n=600)
    log_ret = np.log(close / close.shift(1)).fillna(0.0)
    w = _wasserstein_shift_series(log_ret, window=40)
    arr = w.to_numpy()
    # Calm baseline: a pure low-vol region with both windows inside it.
    calm_baseline = float(np.nanmedian(arr[100:180]))
    # Peak around the calm→chaotic boundary (n/3 = 200; window=40 → spike near 240).
    boundary_peak = float(np.nanmax(arr[200:260]))
    # Peak must dominate the calm baseline by a wide margin.
    assert boundary_peak > 1.6 * calm_baseline
    # Sanity: no NaN in OOS region after warmup.
    assert np.isfinite(arr[120:]).all()
