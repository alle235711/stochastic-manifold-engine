"""
Phase 4.3 / 4.5 — /api/agent routes: read-only GET endpoints on a populated
temporary ledger, the single HALT mutation, no re-arm endpoint, router
registered in server.py without touching its schedulers.
"""

import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent import readonly
from agent.cycle import run_cycle
from agent.ledger import ALL_STATE_TABLES, Ledger
from agent_helpers import make_deps

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def populated(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("route")
    deps, sess = make_deps(tmp)
    for as_of in sess[-4:]:
        run_cycle(deps, as_of)
    deps.ledger.heartbeat(123, sess[-1], "alive")
    path = deps.ledger.path
    deps.ledger.close()
    return path, sess


@pytest.fixture
def client(populated, monkeypatch):
    monkeypatch.setenv("AGENT_LEDGER_DB", str(populated[0]))
    from routes.agent import router
    app = FastAPI()
    app.include_router(router, prefix="/api")
    return TestClient(app)


def test_status_books_nav(client, populated):
    st = client.get("/api/agent/status").json()
    assert st["initialized"] and st["enabled"] is False
    assert st["heartbeat"]["pid"] == 123 and st["heartbeat_age_s"] >= 0
    assert st["epoch"]["epoch_id"]
    assert set(st["books"]) == {"A", "B", "C"}
    assert st["books"]["A"]["last_cycle"]["status"] == "done"
    books = client.get("/api/agent/books").json()
    assert [b["book"] for b in books] == ["A", "B", "C"]
    nav = client.get("/api/agent/books/B/nav").json()
    assert len(nav) == 4 and nav[0]["as_of"] == populated[1][-4]
    assert client.get("/api/agent/books/Z/nav").status_code == 404


def test_decisions_and_llm_calls(client):
    dec = client.get("/api/agent/decisions?limit=48").json()
    assert len(dec) == 48
    b_rows = [d for d in dec if d["book"] == "B"]
    assert b_rows and all(d["stance"] for d in b_rows)
    assert all(isinstance(d["binding"], list) for d in dec)
    assert all(not d["ticker"].startswith("A0") for d in dec)  # de-anon.
    assert b_rows[0]["elfo"]["summary"]
    calls = client.get("/api/agent/llm-calls?limit=5").json()
    assert calls and all(c["valid"] for c in calls)
    assert "latency_s" in calls[0]["telemetry"]
    assert client.get("/api/agent/decisions?limit=0").status_code == 422


def test_get_endpoints_do_not_write(client, populated):
    before = Ledger(populated[0]).state_hash(ALL_STATE_TABLES)
    for url in ("/api/agent/status", "/api/agent/books",
                "/api/agent/books/A/nav", "/api/agent/decisions",
                "/api/agent/llm-calls"):
        assert client.get(url).status_code == 200
    assert Ledger(populated[0]).state_hash(ALL_STATE_TABLES) == before
    conn = readonly._connect(populated[0])
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM books")


def test_halt_requires_exact_confirmation(client, populated):
    r = client.post("/api/agent/halt", json={"book": "B", "confirm": "yes"})
    assert r.status_code == 400
    r = client.post("/api/agent/halt", json={"book": "Q", "confirm": "HALT"})
    assert r.status_code == 404
    r = client.post("/api/agent/halt", json={"book": "B", "confirm": "HALT"})
    assert r.status_code == 200 and r.json()["halted"]
    assert client.get("/api/agent/status").json()["books"]["B"]["halted"]
    Ledger(populated[0]).rearm("B")                   # CLI-only in real life


def test_no_rearm_endpoint(client):
    assert client.post("/api/agent/rearm", json={"book": "B"}).status_code \
        in (404, 405)


def test_uninitialized_ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_LEDGER_DB", str(tmp_path / "none.db"))
    st = readonly.status()
    assert st["initialized"] is False and st["books"] == {}
    assert readonly.books() == [] and readonly.decisions() == []
    assert not (tmp_path / "none.db").exists()          # reads never create


def test_router_registered_without_touching_schedulers():
    src = (BACKEND / "server.py").read_text()
    assert "from routes.agent import router as agent_router" in src
    assert "api_router.include_router(agent_router)" in src
    assert "agent.daemon" not in src and "run_cycle" not in src
