"""READ ONLY everywhere: every IB.connect / connectAsync call of the backend
passes readonly=True (the only ones left are in the shared helper), the
helpers refuse readonly=False, and the consumers go through them. Test 2 of
the IBKR data layer."""

import ast
import asyncio
from pathlib import Path

import pytest

import services.market_data as md          # imports ib_insync (event loop)
from ibkr_fakes import FakeIB, block_network
from services.ibkr_capabilities import Capabilities
from integrations.ibkr import connection
from integrations.ibkr.connection import (
    connect_ibkr, connect_ibkr_async, ibkr_settings,
)

BACKEND = Path(__file__).resolve().parents[1]
SKIP_DIRS = {"tests", "venv", "node_modules", "__pycache__", ".git"}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    block_network(monkeypatch)


def ib_connect_calls(tree):
    """IB-style connect calls: .connectAsync(...) always; .connect(...) when
    it passes a clientId (sqlite3.connect & co. never do)."""
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and
                isinstance(node.func, ast.Attribute)):
            continue
        kws = {k.arg for k in node.keywords}
        if node.func.attr == "connectAsync" or (
                node.func.attr == "connect" and
                ("clientId" in kws or len(node.args) >= 3)):
            yield node


def readonly_true(call) -> bool:
    return any(k.arg == "readonly" and isinstance(k.value, ast.Constant)
               and k.value.value is True for k in call.keywords)


def all_connect_calls():
    out = []
    for path in sorted(BACKEND.rglob("*.py")):
        rel = path.relative_to(BACKEND)
        if SKIP_DIRS & set(rel.parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        out += [(str(rel), c.lineno, readonly_true(c))
                for c in ib_connect_calls(tree)]
    return out


def test_every_ib_connect_call_is_readonly():
    calls = all_connect_calls()
    assert calls, "no IB connect call found: the scan is broken"
    assert [c for c in calls if not c[2]] == []


def test_only_the_shared_helper_connects():
    files = {c[0] for c in all_connect_calls()}
    assert files == {"integrations/ibkr/connection.py"}


def test_the_ast_rule_catches_a_writable_connection():
    bad = ast.parse("ib.connect('127.0.0.1', 7496, clientId=3)\n"
                    "await ib.connectAsync(h, p, clientId=1, readonly=False)")
    assert [readonly_true(c) for c in ib_connect_calls(bad)] == [False,
                                                                 False]
    ok = ast.parse("import sqlite3\nsqlite3.connect('x.db')")
    assert list(ib_connect_calls(ok)) == []


def test_connect_ibkr_refuses_readonly_false():
    made = []
    with pytest.raises(ValueError):
        with connect_ibkr(17, readonly=False,
                          ib_factory=lambda: made.append(1) or FakeIB()):
            pass
    assert made == []                         # refused before any IB


def test_connect_ibkr_async_refuses_readonly_false():
    ib = FakeIB()
    with pytest.raises(ValueError):
        asyncio.run(connect_ibkr_async(17, ib=ib, readonly=False))
    assert not ib.connected


def test_helpers_connect_readonly_with_the_settings(monkeypatch):
    monkeypatch.setenv("IBKR_HOST", "10.0.0.5")
    monkeypatch.setenv("IBKR_PORT", "7496")
    monkeypatch.setenv("IBKR_CONNECT_TIMEOUT", "7")
    ib = FakeIB()
    with connect_ibkr(55, ib_factory=lambda: ib) as got:
        assert got is ib and ib.connected
        assert ib.connect_kw == {"host": "10.0.0.5", "port": 7496,
                                 "clientId": 55, "timeout": 10.0,
                                 "readonly": True}
    assert not ib.connected                   # disconnected on exit
    ib2 = asyncio.run(connect_ibkr_async(17, ib=FakeIB()))
    assert ib2.connect_kw["readonly"] is True
    assert ib2.connect_kw["timeout"] == 7.0 and ib2.connect_kw["port"] == 7496


def test_settings_defaults_to_paper_port(monkeypatch):
    for k in ("IBKR_HOST", "IBKR_PORT", "IBKR_CONNECT_TIMEOUT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(connection, "_dotenv_settings", lambda: {})
    s = ibkr_settings()
    assert (s.host, s.port, s.timeout) == ("127.0.0.1", 7497, 4.0)


def test_settings_reads_only_its_keys_from_dotenv(monkeypatch, tmp_path):
    for k in ("IBKR_HOST", "IBKR_PORT", "IBKR_CONNECT_TIMEOUT"):
        monkeypatch.delenv(k, raising=False)
    env = tmp_path / ".env"
    env.write_text("GEMINI_API_KEY=secret\nIBKR_PORT=7496\n# c\n")
    monkeypatch.setattr(connection, "_ENV_PATH", env)
    assert connection._dotenv_settings() == {"IBKR_PORT": "7496"}
    assert ibkr_settings().port == 7496


def test_connection_failure_disconnects_and_propagates():
    class Down(FakeIB):
        async def connectAsync(self, *a, **k):
            raise ConnectionRefusedError("TWS not running")
    ib = Down()
    ib.connected = True                        # pretend half-open
    with pytest.raises(ConnectionRefusedError):
        asyncio.run(connect_ibkr_async(17, ib=ib))
    assert not ib.connected


def test_market_data_router_connects_readonly_with_the_app_id(monkeypatch):
    monkeypatch.delenv("IBKR_CLIENT_ID", raising=False)
    monkeypatch.setattr(md, "IBKR_ENABLED", True)
    ib = FakeIB()
    no_probe = Capabilities(path=Path("/nonexistent"), env={})
    mgr = md.IBKRConnectionManager(ib_factory=lambda: ib,
                                   capabilities=no_probe)
    assert asyncio.run(mgr.connect()) is True
    assert ib.connect_kw["readonly"] is True
    assert ib.connect_kw["clientId"] == 17     # registry, no longer "1"
    assert ib.md_types == [3]                  # auto + no probe -> delayed
