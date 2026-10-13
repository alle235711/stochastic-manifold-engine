"""MarketDataRouter quotes with and without an IBKR real-time subscription:
with delayed capability Yahoo is the primary source and IBKR delayed only
the reserve; a run-time 10089 switches to delayed mode without raising;
every quote and tick carries `source` and `delayed`. Zero network. Test 6
of the IBKR data layer."""

import asyncio
import json

import pytest

import services.market_data as md          # imports ib_insync first
from ibkr_fakes import FakeIB, block_network
from services.ibkr_capabilities import Capabilities


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    block_network(monkeypatch)


def caps(tmp_path, mode=None, env=None):
    path = tmp_path / "caps.json"
    if mode is not None:
        path.write_text(json.dumps({"quotes": {"mode": mode},
                                    "intraday": {"mode": mode}}))
    return Capabilities(path=path, env=env or {})


def install(monkeypatch, capabilities, ib=None):
    mgr = md.IBKRConnectionManager(ib_factory=lambda: ib or FakeIB(),
                                   capabilities=capabilities)
    monkeypatch.setattr(md, "ibkr_manager", mgr)
    monkeypatch.setattr(md, "IBKR_ENABLED", True)
    return mgr


def router(monkeypatch, yahoo=187.0):
    r = md.MarketDataRouter()

    async def yahoo_price(symbol):
        return yahoo
    monkeypatch.setattr(r, "_yahoo_price", yahoo_price)
    return r


def snapshot(monkeypatch, mgr, price, calls=None):
    async def snap(symbol, wait=0):
        if calls is not None:
            calls.append(symbol)
        return price, None, None
    monkeypatch.setattr(mgr, "snapshot_price", snap)


def test_delayed_capability_uses_yahoo_first(monkeypatch, tmp_path):
    mgr = install(monkeypatch, caps(tmp_path, "delayed"))
    calls = []
    snapshot(monkeypatch, mgr, 150.0, calls)
    q = asyncio.run(router(monkeypatch).get_quote("aapl"))
    assert q["source"] == "yahoo-delayed" and q["delayed"] is True
    assert q["price"] == 187.0 and calls == []      # IBKR not even asked


def test_no_probe_file_counts_as_delayed(monkeypatch, tmp_path):
    mgr = install(monkeypatch, caps(tmp_path, None))
    calls = []
    snapshot(monkeypatch, mgr, 150.0, calls)
    q = asyncio.run(router(monkeypatch).get_quote("AAPL"))
    assert q["source"] == "yahoo-delayed" and calls == []


def test_ibkr_delayed_is_the_reserve_when_yahoo_fails(monkeypatch, tmp_path):
    mgr = install(monkeypatch, caps(tmp_path, "delayed"))
    snapshot(monkeypatch, mgr, 150.0)
    q = asyncio.run(router(monkeypatch, yahoo=None).get_quote("AAPL"))
    assert q["source"] == "IBKR-delayed" and q["delayed"] is True
    assert q["price"] == 150.0


def test_static_fallback_is_labelled(monkeypatch, tmp_path):
    mgr = install(monkeypatch, caps(tmp_path, "delayed"))
    snapshot(monkeypatch, mgr, None)
    q = asyncio.run(router(monkeypatch, yahoo=None).get_quote("AAPL"))
    assert q["source"] == "static-fallback" and q["delayed"] is True


def test_realtime_capability_keeps_ibkr_first(monkeypatch, tmp_path):
    mgr = install(monkeypatch, caps(tmp_path, "realtime"))
    snapshot(monkeypatch, mgr, 150.0)
    q = asyncio.run(router(monkeypatch).get_quote("AAPL"))
    assert q["source"] == "IBKR" and q["delayed"] is False
    assert q["price"] == 150.0


def test_override_env_forces_the_mode(monkeypatch, tmp_path):
    mgr = install(monkeypatch, caps(tmp_path, "realtime",
                                    env={"IBKR_REALTIME": "false"}))
    calls = []
    snapshot(monkeypatch, mgr, 150.0, calls)
    q = asyncio.run(router(monkeypatch).get_quote("AAPL"))
    assert q["source"] == "yahoo-delayed" and calls == []


def test_runtime_10089_switches_to_delayed_without_raising(monkeypatch,
                                                          tmp_path):
    c = caps(tmp_path, "realtime")
    ib = FakeIB(rt_error=10089, delayed_price=None)
    mgr = install(monkeypatch, c, ib)
    assert mgr.caps.quotes_mode() == "realtime"
    q = asyncio.run(router(monkeypatch).get_quote("AAPL"))
    assert q["source"] == "yahoo-delayed" and q["delayed"] is True
    assert c.quotes_mode() == "delayed"
    assert ib.md_types == [1, 3]                    # switched on the fly
    assert "10089" in (mgr.last_error or "")
    assert mgr.market_data_type == 3


def test_every_quote_has_source_and_delayed(monkeypatch, tmp_path):
    for mode, yahoo, ibkr in [("delayed", 187.0, None),
                              ("delayed", None, 150.0),
                              ("delayed", None, None),
                              ("realtime", 187.0, 150.0),
                              ("realtime", 187.0, None)]:
        mgr = install(monkeypatch, caps(tmp_path, mode))
        snapshot(monkeypatch, mgr, ibkr)
        q = asyncio.run(router(monkeypatch, yahoo=yahoo).get_quote("AAPL"))
        assert {"source", "delayed", "price"} <= set(q)
        assert isinstance(q["delayed"], bool)
        assert q["delayed"] is (q["source"] != "IBKR")


def test_stream_ticks_carry_delayed_and_skip_ibkr_when_delayed(monkeypatch,
                                                               tmp_path):
    install(monkeypatch, caps(tmp_path, "delayed"))
    stream = md.IBKRPaperStream("AAPL")

    async def seed():
        return 187.0
    monkeypatch.setattr(stream, "_fetch_yahoo_seed", seed)
    called = []

    async def connect_ibkr():
        called.append(1)
    monkeypatch.setattr(stream, "_connect_ibkr", connect_ibkr)
    asyncio.run(stream.connect())
    assert called == [] and stream.ibkr_connected is False
    tick = stream._build_tick(187.0, source="yahoo-delayed")
    assert tick["source"] == "yahoo-delayed" and tick["delayed"] is True
    live = stream._build_tick(187.0, source="IBKR")
    assert live["delayed"] is False


def test_market_data_type_auto_and_explicit(tmp_path):
    assert caps(tmp_path, "realtime").market_data_type("auto") == 1
    assert caps(tmp_path, "delayed").market_data_type("auto") == 3
    assert caps(tmp_path, None).market_data_type(None) == 3
    assert caps(tmp_path, "delayed").market_data_type("4") == 4
    with pytest.raises(ValueError):
        caps(tmp_path, None).market_data_type("7")
