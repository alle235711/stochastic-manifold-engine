"""
Phase 3 test for services.metric_graph_service: fetch_ohlcv is mocked (offline),
and the CLAUDE.md 90% coverage rule must drop a sparse symbol before alignment.
"""

import numpy as np
import pandas as pd

import services.metric_graph_service as svc


def _ohlcv(seed, n_rows, drift=0.0, spread=0.004, start="2023-01-01"):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=n_rows, freq="B")
    close = 100.0 * np.exp(np.cumsum(rng.normal(drift, 0.01, n_rows)))
    half = close * spread / 2
    return pd.DataFrame(
        {"Open": close, "High": close + half, "Low": close - half,
         "Close": close, "Volume": rng.uniform(1e6, 2e6, n_rows)},
        index=idx,
    )


def test_service_applies_coverage_rule(monkeypatch):
    full = {f"T{i}": _ohlcv(i, 180, spread=0.004) for i in range(8)}
    full["ILL"] = _ohlcv(99, 180, spread=0.05)          # illiquid but full history
    # SPARSE: only 20 rows → below 90% coverage → must be dropped
    full["SPARSE"] = _ohlcv(50, 20, start="2023-08-01")

    def fake_fetch(sym, lookback_days=252, buffer_days=30, as_of_date=None):
        if sym not in full:
            raise ValueError(f"no data for {sym}")
        df = full[sym]
        return df, len(df)

    monkeypatch.setattr(svc, "fetch_ohlcv", fake_fetch)

    symbols = list(full.keys()) + ["BADTICKER"]         # BADTICKER fetch raises → skipped
    out = svc.run_metric_graph_analysis(symbols, lookback_days=180, params={"k": 6})

    assert out["status"] == "ok"
    used = out["meta"]["symbols_used"]
    assert "SPARSE" not in used                          # coverage rule dropped it
    assert "BADTICKER" not in used                       # failed fetch skipped
    assert "ILL" in used and "T0" in used
    assert out["graph"]["N"] == len(used)
    assert out["meta"]["n_rows"] >= 60


def test_service_degrades_on_too_few_symbols(monkeypatch):
    def fake_fetch(sym, lookback_days=252, buffer_days=30, as_of_date=None):
        raise ValueError("no data")

    monkeypatch.setattr(svc, "fetch_ohlcv", fake_fetch)
    out = svc.run_metric_graph_analysis(["A", "B", "C"], params={"k": 6})
    assert out["status"] == "degraded"
