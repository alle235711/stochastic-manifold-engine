"""
Block 3 test - services.wavelet_service (fetch_ohlcv mocked, offline).
"""

import numpy as np
import pandas as pd

import services.wavelet_service as svc


def _ohlcv(n_rows, seed=0, start="2021-01-01"):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=n_rows, freq="B")
    close = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n_rows)))
    half = close * 0.004
    return pd.DataFrame(
        {"Open": close, "High": close + half, "Low": close - half,
         "Close": close, "Volume": rng.uniform(1e6, 2e6, n_rows)},
        index=idx,
    )


def test_service_computes_log_returns_and_forwards_mode(monkeypatch):
    df = _ohlcv(504, seed=1)
    captured = {}

    def fake_fetch(sym, lookback_days=504, buffer_days=30, as_of_date=None):
        return df, len(df)

    real_run = svc.run_wavelet_analysis

    def spy_run(series, dt=1.0, params=None):
        captured["series"] = np.asarray(series)
        captured["params"] = params
        return real_run(series, dt=dt, params=params)

    monkeypatch.setattr(svc, "fetch_ohlcv", fake_fetch)
    monkeypatch.setattr(svc, "run_wavelet_analysis", spy_run)

    out = svc.run_wavelet_for_ticker(
        "AAPL", params={"series_mode": "abs_returns"})
    assert out["status"] == "ok"
    # the series handed to the model must be the log-returns of Close
    expected = np.diff(np.log(df["Close"].to_numpy(dtype=np.float64)))
    assert np.allclose(captured["series"], expected)
    assert captured["params"]["series_mode"] == "abs_returns"
    assert out["series_mode"] == "abs_returns"
    assert out["meta"]["ticker"] == "AAPL"
    assert out["meta"]["n_returns"] == len(df) - 1


def test_service_degrades_with_too_few_points(monkeypatch):
    df = _ohlcv(100, seed=2)                       # 99 returns < 128

    def fake_fetch(sym, lookback_days=504, buffer_days=30, as_of_date=None):
        return df, len(df)

    monkeypatch.setattr(svc, "fetch_ohlcv", fake_fetch)
    out = svc.run_wavelet_for_ticker("AAPL")
    assert out["status"] == "degraded"


def test_service_degrades_on_fetch_failure(monkeypatch):
    def fake_fetch(sym, lookback_days=504, buffer_days=30, as_of_date=None):
        raise ValueError("no data")

    monkeypatch.setattr(svc, "fetch_ohlcv", fake_fetch)
    out = svc.run_wavelet_for_ticker("NOPE")
    assert out["status"] == "degraded"
