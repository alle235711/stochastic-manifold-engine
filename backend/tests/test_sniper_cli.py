"""Intraday Sniper: CLI (agent.daemon --sniper, replay, report); no network,
no Ollama."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import services.local_llm as local_llm
from agent.sniper.store import SniperStore
from sniper_helpers import (
    PEERS, SESSIONS, TARGET, populate, put_calibration, sniper_cfg,
)

BACKEND = Path(__file__).resolve().parents[1]
DAY = SESSIONS[7]


def small_config(tmp_path) -> Path:
    path = tmp_path / "sniper_config.json"
    path.write_text(json.dumps(sniper_cfg().model_dump(mode="json")))
    return path


@pytest.fixture
def no_llm_client(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("LLM client instantiated")
    monkeypatch.setattr(local_llm.OpenAICompatBackend, "__init__", boom)
    monkeypatch.setattr(local_llm.OllamaIntrospection, "__init__", boom)
    monkeypatch.setattr(local_llm, "default_backend", boom)


def prepared_db(tmp_path) -> Path:
    db = tmp_path / "sniper.db"
    st = SniperStore(db)
    populate(st, SESSIONS)
    put_calibration(st, sniper_cfg(), SESSIONS[5])
    st.close()
    return db


def test_daemon_once_no_llm_never_builds_the_client(tmp_path, monkeypatch,
                                                    capsys, no_llm_client):
    import agent.daemon as daemon
    import agent.sniper.daemon as sd
    monkeypatch.setattr(sd, "load_sniper_config", lambda: sniper_cfg())
    monkeypatch.setattr(sd, "setup_logging", lambda cfg: None)
    monkeypatch.setattr(sd, "require_protocol",
                        lambda cfg: {"version": 0, "sha256": "test"})

    def make_refresh(cfg, store, ticker, deps_ref, fetcher=None):
        def refresh(now, session):
            deps_ref["deps"].peers = list(PEERS)
        return refresh
    monkeypatch.setattr(sd, "make_refresh", make_refresh)
    db = prepared_db(tmp_path)
    rc = daemon.main(["--sniper", TARGET, "--no-llm", "--once", "--at",
                      f"{DAY} 10:03", "--db", str(db)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["status"] == "done" and out["bar_end"].endswith("15:00:00")
    st = SniperStore(db)
    row = st.session(DAY, TARGET)
    assert row["mode"] == "no_llm"
    assert row["detail"]["protocol"] == {"version": 0, "sha256": "test"}
    assert st.payload(TARGET, out["bar_end"]) is not None


def test_live_run_is_refused_without_a_matching_protocol(
        tmp_path, monkeypatch):
    import agent.sniper.daemon as sd
    monkeypatch.setattr(sd, "setup_logging", lambda cfg: None)
    db = prepared_db(tmp_path)
    with pytest.raises(RuntimeError, match="protocol"):
        sd.run_once(sniper_cfg(), TARGET, f"{DAY} 10:03", True, str(db),
                    offline=True)


def test_no_llm_mode_does_not_import_openai(tmp_path):
    """In a fresh interpreter, a --no-llm step never imports openai."""
    db = prepared_db(tmp_path)
    code = f"""
import sys, json
sys.path.insert(0, {str(BACKEND / 'tests')!r})
from sniper_helpers import sniper_cfg, PEERS
import pandas as pd
from agent.sniper import daemon as d
from agent.sniper.books import run_step
cfg = sniper_cfg()
deps, close = d.build_deps(cfg, "TGT", {str(db)!r}, no_llm=True,
                           offline=True)
deps.peers = list(PEERS)
t = pd.Timestamp("{DAY} 10:03").tz_localize("America/New_York")
out = run_step(deps, t)
close()
assert deps.backend is None
print(json.dumps({{"status": out["status"],
                   "openai": "openai" in sys.modules}}))
"""
    res = subprocess.run([sys.executable, "-c", code], cwd=BACKEND,
                         capture_output=True, text=True, timeout=300)
    assert res.returncode == 0, res.stderr[-2000:]
    out = json.loads(res.stdout.strip().splitlines()[-1])
    assert out == {"status": "done", "openai": False}


def test_v2_daemon_arguments_are_unaffected():
    import agent.daemon as daemon
    with pytest.raises(SystemExit, match="unknown book"):
        daemon.main(["--v2", "--rearm", "ZZ"])


def test_replay_and_report_cli_end_to_end(tmp_path, no_llm_client):
    from agent.sniper import replay, report
    cfg_path = small_config(tmp_path)
    db = tmp_path / "replay.db"
    st = SniperStore(db)
    populate(st, SESSIONS)
    st.close()
    rc = replay.main(["--ticker", TARGET, "--from", SESSIONS[0], "--to",
                      SESSIONS[-1], "--db", str(db), "--offline",
                      "--peers", ",".join(PEERS), "--config",
                      str(cfg_path)])
    assert rc == 0
    st = SniperStore(db)
    meta = st.meta("replay_result")
    assert meta["split"]["evaluation"] == [SESSIONS[8], SESSIONS[10], 3]
    assert meta["split"]["calibration"][2] == 3
    cal = st.calibrations()
    assert len(cal) == 1 and cal[0]["window_to"] == SESSIONS[7]
    assert {s["session"] for s in st.sessions()} == set(SESSIONS[8:])
    st.close()
    out = tmp_path / "rep"
    assert report.main(["--db", str(db), "--out", str(out), "--config",
                        str(cfg_path)]) == 0
    md = (out / "report.md").read_text()
    assert "S0 − BH" in md and "Soglia di pareggio" in md
    rep = json.loads((out / "report.json").read_text())
    c = rep["tickers"][TARGET]["contrasts"]["S0-BH"]
    assert c["test"]["T"] == 3 and len(c["mde"]) == 6
