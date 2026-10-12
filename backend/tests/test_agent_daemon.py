"""
Phase 4.5 — daemon: CLI paths, CronTrigger at 17:30 America/New_York across
the US and EU daylight-saving changes, NYSE calendar.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from agent import daemon
from agent.config import load_config
from agent.ledger import Ledger
from agent.nyse import (
    NY, is_session, next_session, previous_session, session_of,
)

UTC = ZoneInfo("UTC")


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_LEDGER_DB", str(tmp_path / "ledger.db"))
    monkeypatch.setenv("AGENT_FEATURES_DB", str(tmp_path / "features.db"))
    return tmp_path


def test_disabled_daemon_exits_zero(isolated_db):
    assert load_config().enabled is False
    assert daemon.main([]) == 0
    assert daemon.main(["--once", "--as-of", "2026-09-25"]) == 0


def test_rearm_cli(isolated_db):
    led = Ledger(isolated_db / "ledger.db")
    led.create_book("B", 50_000.0, "2026-09-25")
    led.halt("B", "kill_switch", "2026-09-25")
    led.close()
    assert daemon.main(["--rearm", "B"]) == 0
    assert not Ledger(isolated_db / "ledger.db").is_halted("B")
    with pytest.raises(SystemExit):
        daemon.main(["--rearm", "Z"])


def test_run_once_skips_non_sessions(isolated_db):
    assert daemon.run_once("2026-09-26")["status"] == "not_a_session"
    assert daemon.run_once("2026-12-25")["status"] == "not_a_session"


def _fires(start: datetime, n: int):
    trig = daemon.build_trigger(load_config())
    out, prev = [], None
    now = start
    for _ in range(n):
        nxt = trig.get_next_fire_time(prev, now)
        out.append(nxt)
        prev, now = nxt, nxt + timedelta(seconds=1)
    return out


@pytest.mark.parametrize("label,start", [
    ("US spring forward 2026-03-08", datetime(2026, 3, 4, 12, tzinfo=NY)),
    ("US fall back 2026-11-01", datetime(2026, 10, 28, 12, tzinfo=NY)),
    ("EU spring forward 2026-03-29", datetime(2026, 3, 25, 12, tzinfo=NY)),
    ("EU fall back 2026-10-25", datetime(2026, 10, 21, 12, tzinfo=NY)),
])
def test_trigger_fires_at_1730_new_york_across_dst(label, start):
    fires = _fires(start, 8)
    for f in fires:
        local = f.astimezone(NY)
        assert (local.hour, local.minute) == (17, 30), label
        assert local.weekday() < 5, label
    offsets = {f.astimezone(NY).utcoffset() for f in fires}
    if label.startswith("US"):
        assert len(offsets) == 2                     # EST and EDT both seen
    utc_hours = {f.astimezone(UTC).hour for f in fires}
    assert utc_hours <= {21, 22}


def test_trigger_configuration():
    trig = daemon.build_trigger(load_config())
    assert str(trig.timezone) == "America/New_York"
    fields = {f.name: str(f) for f in trig.fields}
    assert fields["day_of_week"] == "mon-fri"
    assert fields["hour"] == "17" and fields["minute"] == "30"


def test_nyse_calendar():
    assert is_session("2026-09-25") and not is_session("2026-09-26")
    assert not is_session("2026-04-03")               # Good Friday
    assert not is_session("2026-07-03")               # July 4th observed
    assert not is_session("2026-11-26")               # Thanksgiving
    assert next_session("2026-12-24") == date(2026, 12, 28)
    assert previous_session("2026-01-02") == date(2025, 12, 31)
    assert session_of(datetime(2026, 9, 26, 12, tzinfo=NY)) == \
        date(2026, 9, 25)
    assert session_of(datetime(2026, 9, 28, 21, 45, tzinfo=UTC)) == \
        date(2026, 9, 28)
