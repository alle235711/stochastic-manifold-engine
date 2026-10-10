"""services/sniper_supervisor.py with a stand-in runner
(`python -c "import time; time.sleep(60)" agent.daemon --sniper T`):
start / status / stop, adoption after a backend restart, orphan pidfile ->
crashed, a reused PID never mistaken for (nor signalled as) the runner.
Test group 7 of the Intraday Sniper signals (Linux only)."""

import json
import os
import subprocess
import sys
import time

import pytest

from services.sniper_supervisor import (
    SniperSupervisor, SupervisorConflict, UnsupportedPlatform, is_runner,
)

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"),
                                reason="process supervision needs /proc")


def fake_command(ticker, interval):
    return [sys.executable, "-c", "import time; time.sleep(60)",
            "agent.daemon", "--sniper", ticker, "--interval", interval]


@pytest.fixture
def sup(tmp_path):
    s = SniperSupervisor(run_dir=tmp_path / "run", log_dir=tmp_path / "logs",
                         command=fake_command, stop_timeout=5.0)
    yield s
    cur = s._read(s.pidfile)
    if cur and is_runner(cur["pid"]):
        s.stop()


def test_default_command_is_the_sniper_loop_without_llm(tmp_path):
    s = SniperSupervisor(run_dir=tmp_path, python="/venv/bin/python")
    assert s.command("AAPL", "5m") == [
        "/venv/bin/python", "-m", "agent.daemon", "--sniper", "AAPL",
        "--interval", "5m", "--backend", "none"]


def test_start_status_stop(sup):
    assert sup.status()["state"] == "off"
    out = sup.start("AAPL", "5m")
    assert out["running"] and out["already_running"] is False
    pid = out["pid"]
    rec = json.loads(sup.pidfile.read_text())
    assert rec["pid"] == pid and rec["ticker"] == "AAPL"
    assert rec["interval"] == "5m" and rec["started_utc"]
    assert rec["cmdline"] == fake_command("AAPL", "5m")
    assert is_runner(pid) and os.getpgid(pid) == pid      # own session
    assert sup.log_path("AAPL").exists()
    # idempotent on the same ticker and interval
    again = sup.start("AAPL", "5m")
    assert again["pid"] == pid and again["already_running"] is True
    t0 = time.monotonic()
    st = sup.stop()
    assert time.monotonic() - t0 < 5.0                    # SIGTERM worked
    assert not is_runner(pid) and not sup.pidfile.exists()
    assert st["state"] == "off" and st["last_exit"]["state"] == "stopped"
    assert sup.stop()["state"] == "off"                   # idempotent


def test_one_ticker_at_a_time(sup):
    first = sup.start("AAPL", "5m")["pid"]
    with pytest.raises(SupervisorConflict):
        sup.start("MSFT", "5m")
    assert is_runner(first)
    new = sup.start("MSFT", "15m", replace=True)
    assert new["ticker"] == "MSFT" and new["pid"] != first
    assert not is_runner(first)
    # same ticker, other interval: restart without replace
    newer = sup.start("MSFT", "5m")
    assert newer["interval"] == "5m" and newer["pid"] != new["pid"]


def test_adoption_after_a_backend_restart(sup, tmp_path):
    pid = sup.start("AAPL", "5m")["pid"]
    fresh = SniperSupervisor(run_dir=sup.run_dir, log_dir=sup.log_dir,
                             command=fake_command, stop_timeout=5.0)
    out = fresh.adopt()
    assert out["adopted"] is True and out["pid"] == pid
    assert out["state"] == "running"
    fresh.stop()                       # not its child: waits on /proc
    assert not is_runner(pid)


def test_orphan_pidfile_is_cleaned_and_recorded_as_crashed(sup):
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    sup.run_dir.mkdir(parents=True, exist_ok=True)
    sup.pidfile.write_text(json.dumps({
        "pid": p.pid, "ticker": "AAPL", "interval": "5m",
        "started_utc": "2026-10-09T10:00:00+00:00", "cmdline": []}))
    assert sup.status()["state"] == "crashed"
    out = sup.adopt()
    assert out["adopted"] is False and not sup.pidfile.exists()
    assert out["state"] == "crashed"
    assert out["last_exit"]["state"] == "crashed"
    assert out["last_exit"]["ticker"] == "AAPL"
    # a new start clears the crash record
    assert sup.start("AAPL", "5m")["state"] == "running"


def test_start_waits_for_exec_to_publish_the_command_line(sup, monkeypatch):
    # Popen returns before execve publishes argv: the first reads of
    # /proc/<pid>/cmdline may be empty. start() must not report "crashed".
    import services.sniper_supervisor as mod
    real = mod.proc_cmdline
    calls = {"n": 0}

    def not_yet_exec(pid):
        calls["n"] += 1
        return [] if calls["n"] <= 3 else real(pid)

    monkeypatch.setattr(mod, "proc_cmdline", not_yet_exec)
    out = sup.start("AAPL", "5m")
    assert out["state"] == "running" and out["running"] is True
    assert calls["n"] > 3


def test_reused_pid_is_not_the_runner_and_is_never_signalled(sup):
    other = subprocess.Popen([sys.executable, "-c",
                              "import time; time.sleep(30)"])
    try:
        sup.run_dir.mkdir(parents=True, exist_ok=True)
        sup.pidfile.write_text(json.dumps({
            "pid": other.pid, "ticker": "AAPL", "interval": "5m",
            "started_utc": "2026-10-09T10:00:00+00:00", "cmdline": []}))
        assert not is_runner(other.pid)
        assert sup.status()["running"] is False
        sup.stop()                                   # must not kill it
        assert other.poll() is None
        sup.pidfile.write_text(json.dumps({"pid": other.pid,
                                           "ticker": "AAPL"}))
        sup.adopt()
        assert other.poll() is None and not sup.pidfile.exists()
        assert sup.status()["state"] == "crashed"
    finally:
        other.kill()
        other.wait()


def test_non_linux_is_refused(tmp_path):
    s = SniperSupervisor(run_dir=tmp_path, platform="darwin")
    with pytest.raises(UnsupportedPlatform):
        s.start("AAPL", "5m")
    with pytest.raises(UnsupportedPlatform):
        s.stop()
    assert s.status()["supported"] is False
