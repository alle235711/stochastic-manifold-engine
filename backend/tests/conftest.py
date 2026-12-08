"""Shared pytest hooks: tests marked `ollama` need a real local model and
are skipped unless RUN_OLLAMA=1; tests marked `slow` are benchmarks on real
data, skipped unless RUN_SLOW=1 (neither ever runs in CI)."""

import os

import pytest

_GATES = {"ollama": ("RUN_OLLAMA", "needs a real Ollama model "
                                   "(set RUN_OLLAMA=1)"),
          "slow": ("RUN_SLOW", "benchmark on real data (set RUN_SLOW=1)")}


def pytest_collection_modifyitems(config, items):
    for mark, (env, reason) in _GATES.items():
        if os.environ.get(env) == "1":
            continue
        skip = pytest.mark.skip(reason=reason)
        for item in items:
            if mark in item.keywords:
                item.add_marker(skip)


_OFFLINE_FX = {"EURUSD=X": 1.16, "EURGBP=X": 0.87, "EURCHF=X": 0.93}


@pytest.fixture(autouse=True)
def _etf_scanner_offline_fx(request, tmp_path_factory, monkeypatch):
    """ETF scanner tests never reach Yahoo for FX rates or listing currencies: the default fetchers of
    etf_scanner.fx are replaced by a fixed table / None and the persistent caches live in a temporary directory."""
    if not request.module.__name__.startswith("test_etf_scanner"):
        yield
        return
    from etf_scanner import fx as FXM

    d = tmp_path_factory.mktemp("etf_fx")
    monkeypatch.setenv(FXM.FX_CACHE_ENV, str(d / "fx.json"))
    monkeypatch.setenv(FXM.CCY_CACHE_ENV, str(d / "currency.json"))
    monkeypatch.setattr(FXM, "yahoo_last_price", lambda symbol, timeout=0: _OFFLINE_FX[symbol])
    monkeypatch.setattr(FXM, "yahoo_currency", lambda ticker, timeout=0: None)
    try:
        from routes import etf_scanner as route
    except Exception:                                    # noqa: BLE001 — the route needs optional dependencies
        route = None
    if route is not None:
        monkeypatch.setattr(route, "_FX", None)
        monkeypatch.setattr(route, "_RESOLVER", None)
    yield
