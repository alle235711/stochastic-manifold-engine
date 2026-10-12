"""routes/sniper.py + services/sniper_query.py: activation (idempotent,
409, 422, 501), idempotent deactivation, the fixed disclaimer in every
response (errors included), JSON without NaN, /log for loopback only, and
the status state machine. A stand-in runner process, a temporary
database, no network. Test group 8 of the Intraday Sniper signals."""

import asyncio
import json
import math
import sys

import httpx
import pandas as pd
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from agent.sniper.signal_store import SignalStore
from agent.sniper.store import SniperStore
from routes import sniper as route
from services import sniper_query as q
from services import sniper_supervisor as ss

linux = pytest.mark.skipif(not sys.platform.startswith("linux"),
                           reason="process supervision needs /proc")


def fake_command(ticker, interval):
    return [sys.executable, "-c", "import time; time.sleep(60)",
            "agent.daemon", "--sniper", ticker, "--interval", interval]


def no_nan(text):
    def bad(c):
        raise AssertionError(f"{c} in the JSON")
    return json.loads(text, parse_constant=bad)


@pytest.fixture
def app(tmp_path, monkeypatch):
    sup = ss.SniperSupervisor(run_dir=tmp_path / "run",
                              log_dir=tmp_path / "logs",
                              command=fake_command, stop_timeout=5.0)
    ss.set_supervisor(sup)
    db = tmp_path / "sniper.db"
    SniperStore(db).close()
    monkeypatch.setattr(q, "default_db_path", lambda: db)
    api = APIRouter(prefix="/api")
    api.include_router(route.router)
    a = FastAPI()
    a.include_router(api)
    yield a, sup, db
    try:
        sup.stop()
    finally:
        ss.set_supervisor(None)


def call(client, method, path, **kw):
    r = client.request(method, path, **kw)
    body = no_nan(r.text)
    assert body["disclaimer"] == q.DISCLAIMER, (path, body)
    assert "nessun ordine viene inviato" in body["disclaimer"]
    return r.status_code, body


@linux
def test_activate_idempotent_conflict_replace_deactivate(app):
    a, sup, _db = app
    c = TestClient(a)
    code, b = call(c, "POST", "/api/sniper/activate",
                   json={"ticker": "aapl", "interval": "5m"})
    assert code == 200 and b["ticker"] == "AAPL" and b["interval"] == "5m"
    assert b["state"] == "starting" and b["process"]["running"]
    pid = b["process"]["pid"]
    code, b = call(c, "POST", "/api/sniper/activate",
                   json={"ticker": "AAPL", "interval": "5m"})
    assert code == 200 and b["already_running"] is True
    assert b["process"]["pid"] == pid
    code, b = call(c, "POST", "/api/sniper/activate",
                   json={"ticker": "MSFT", "interval": "5m"})
    assert code == 409 and "replace" in b["detail"]
    assert ss.is_runner(pid)
    code, b = call(c, "POST", "/api/sniper/activate",
                   json={"ticker": "MSFT", "interval": "15m",
                         "replace": True})
    assert code == 200 and b["ticker"] == "MSFT"
    assert not ss.is_runner(pid)
    code, b = call(c, "POST", "/api/sniper/deactivate")
    assert code == 200 and b["state"] == "off"
    code, b = call(c, "POST", "/api/sniper/deactivate")
    assert code == 200 and b["state"] == "off"


@pytest.mark.parametrize("body", [{"ticker": "AA PL$"}, {"ticker": ""},
                                  {"interval": "5m"},
                                  {"ticker": "AAPL", "interval": "1h"},
                                  {"ticker": "AAPL", "replace": "yes"},
                                  ["AAPL"]])
def test_activate_validation_is_422_with_disclaimer(app, body):
    a, sup, _db = app
    code, b = call(TestClient(a), "POST", "/api/sniper/activate",
                   json=body)
    assert code == 422 and b["detail"]
    assert sup.status()["running"] is False


def test_activate_rejects_non_json(app):
    a, _sup, _db = app
    code, b = call(TestClient(a), "POST", "/api/sniper/activate",
                   content=b"not json",
                   headers={"content-type": "application/json"})
    assert code == 422


def test_non_linux_answers_501(app, tmp_path):
    a, _sup, _db = app
    ss.set_supervisor(ss.SniperSupervisor(run_dir=tmp_path / "r2",
                                          platform="darwin"))
    c = TestClient(a)
    code, _b = call(c, "POST", "/api/sniper/activate",
                    json={"ticker": "AAPL", "interval": "5m"})
    assert code == 501
    code, _b = call(c, "POST", "/api/sniper/deactivate")
    assert code == 501
    code, b = call(c, "GET", "/api/sniper/status")
    assert code == 200 and b["process"]["supported"] is False


def _seed_signals(db):
    """Two signals written by the real engine on synthetic bars."""
    from agent.sniper.signal_config import load_signal_config
    from agent.sniper.signals import SignalEngine
    from sniper_helpers import sessions_after, sniper_cfg, synthetic_5m
    from agent.nyse import NY
    sessions = sessions_after("2025-09-29", 45)
    books = SniperStore(db)
    books.put_fx({str(d.date()): 1.1 for d in pd.date_range(
        "2025-09-01", "2025-12-31")})
    books.close()
    st = SignalStore(db)
    df5 = synthetic_5m(["TGT"], sessions, seed=3)["TGT"]
    st.put_bars("TGT", "5m", pd.DataFrame({
        "open": df5["Open"], "high": df5["High"], "low": df5["Low"],
        "close": df5["Close"], "volume": df5["Volume"],
        "bar_end": df5["bar_end"], "source": "yahoo",
        "fetched_utc": None}, index=df5.index))
    scfg = load_signal_config().model_copy(update={
        "profile_sessions": 10, "ewma_init_sessions": 5,
        "ewma_max_sessions": 15, "z_star": 1e-6})
    e = SignalEngine(sniper_cfg(), scfg, st, "TGT", "5m")
    day = "2025-12-01"
    t = pd.Timestamp(f"{day} 10:03").tz_localize(NY).tz_convert("UTC")
    for k in range(10):
        e.step(t + pd.Timedelta(minutes=5 * k))
    st.put_runner_state("TGT", "5m", "running", "2025-12-01 15:48:00",
                        detail={"last_eval": {"z": float("nan")}})
    st.close()


def test_read_endpoints_carry_the_disclaimer_and_no_nan(app):
    a, _sup, db = app
    _seed_signals(db)
    c = TestClient(a)
    code, b = call(c, "GET", "/api/sniper/signals", params={"ticker": "TGT"})
    assert code == 200 and b["history"]
    assert b["open"] is not None and b["open"]["status"] in (
        "pending_fill", "open")
    opened = b["open"]
    assert opened["rr"] == pytest.approx(2.0)
    assert opened["cost_bps"] == pytest.approx(-opened["ev_h0_bps"])
    assert 0 < opened["p_tp_T"] < opened["p_tp_inf"] < 1
    done = [s for s in b["history"] if s["outcome"]]
    assert done and done[0]["outcome"]["reason"] in ("tp", "sl", "expiry")
    code, b = call(c, "GET", "/api/sniper/signals",
                   params={"ticker": "TGT", "limit": "1"})
    assert len(b["history"]) == 1
    code, b = call(c, "GET", "/api/sniper/stats",
                   params={"ticker": "TGT", "interval": "5m"})
    assert code == 200
    assert b["stats"]["status"] == "insufficient_sample"
    assert "tp_test" not in b["stats"]
    assert b["n_signals"] >= 2
    code, b = call(c, "GET", "/api/sniper/bars",
                   params={"ticker": "TGT", "interval": "5m"})
    assert code == 200 and b["session"] == "2025-12-02" and b["bars"]
    code, b = call(c, "GET", "/api/sniper/status")
    assert code == 200 and b["state"] == "off"
    for path, params in (("/api/sniper/signals", {"ticker": "A B"}),
                         ("/api/sniper/signals", {"limit": "x"}),
                         ("/api/sniper/stats", {"rule": "momentum"}),
                         ("/api/sniper/bars", {"interval": "2m"})):
        code, b = call(c, "GET", path, params=params)
        assert code == 422


def test_status_sanitises_nan_from_the_runner_state(app):
    a, sup, db = app
    st = SignalStore(db)
    st.put_runner_state("TGT", "5m", "running", "2025-12-01 15:48:00",
                        detail={"last_eval": {"z": float("nan")},
                                "signals_reason": None})
    st.close()
    store = q.open_ro(db)
    out = q.envelope(**q.assemble_status(
        {"running": True, "ticker": "TGT", "interval": "5m",
         "started_utc": "2025-12-01T15:00:00+00:00"}, store,
        now=pd.Timestamp("2025-12-01 15:49", tz="UTC")))
    store.close()
    assert out["last_eval"]["z"] is None
    assert "NaN" not in json.dumps(out)


def test_log_is_served_to_loopback_only(app):
    a, sup, _db = app
    sup.log_dir.mkdir(parents=True, exist_ok=True)
    sup.log_path("AAPL").write_text("".join(f"line {i}\n"
                                            for i in range(80)))
    code, b = call(TestClient(a), "GET", "/api/sniper/log",
                   params={"ticker": "AAPL"})
    assert code == 403

    async def local():
        tr = httpx.ASGITransport(app=a, client=("127.0.0.1", 50000))
        async with httpx.AsyncClient(transport=tr,
                                     base_url="http://x") as cl:
            return await cl.get("/api/sniper/log",
                                params={"ticker": "AAPL"})
    r = asyncio.run(local())
    body = no_nan(r.text)
    assert r.status_code == 200 and body["disclaimer"] == q.DISCLAIMER
    assert len(body["lines"]) == 50 and body["lines"][-1] == "line 79"


# ── status state machine ─────────────────────────────────────────────────
def _status(db, sup, now, **rs):
    if rs:
        st = SignalStore(db)
        st.put_runner_state("TGT", "5m", rs.pop("state"),
                            rs.pop("updated"), **rs)
        st.close()
    store = q.open_ro(db)
    try:
        return q.assemble_status(sup, store, now=pd.Timestamp(now,
                                                              tz="UTC"))
    finally:
        store.close()


def test_status_states(tmp_path):
    db = tmp_path / "s.db"
    SniperStore(db).close()
    live = {"running": True, "ticker": "TGT", "interval": "5m",
            "started_utc": "2025-12-01T14:00:00+00:00"}
    mon = "2025-12-01 15:10"                         # 10:10 New York
    assert _status(db, {"running": False, "state": "off"}, mon)["state"] \
        == "off"
    assert _status(db, {"running": False, "state": "crashed",
                        "ticker": "TGT"}, mon)["state"] == "crashed"
    assert _status(db, live, mon)["state"] == "starting"     # no row yet
    s = _status(db, live, mon, state="running",
                updated="2025-12-01 15:08:00",
                last_step_utc="2025-12-01 15:08:00",
                last_bar_end="2025-12-01 15:05:00", data_source="ibkr")
    assert s["state"] == "running" and s["data_age_s"] == 300.0
    assert s["market_open"] is True and s["data_source"] == "ibkr"
    s = _status(db, live, mon, state="uncalibrated",
                updated="2025-12-01 15:08:00",
                last_step_utc="2025-12-01 15:08:00")
    assert s["state"] == "uncalibrated"
    s = _status(db, live, "2025-12-01 15:40", state="running",
                updated="2025-12-01 15:08:00",
                last_step_utc="2025-12-01 15:08:00")
    assert s["state"] == "stale_data"                # runner not stepping
    s = _status(db, live, "2025-12-06 15:40", state="running",
                updated="2025-12-01 15:08:00")
    assert s["state"] == "waiting_market"
    assert s["next_open_utc"] == "2025-12-08 14:30:00"
    assert s["next_open_ny"] == "2025-12-08 09:30"
    s = _status(db, live, mon, state="stale_data",
                updated="2025-12-01 15:08:00",
                last_step_utc="2025-12-01 15:08:00")
    assert s["state"] == "stale_data"
    assert math.isfinite(s["data_age_s"])
