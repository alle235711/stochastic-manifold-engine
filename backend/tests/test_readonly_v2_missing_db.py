"""Fresh install: no Elfo v2 database exists yet. The read-only monitor
endpoints must answer with empty data, not raise (found by scripts/smoke_rooms.py:
GET /api/agent/v2/overview and /v2/nav returned HTTP 500)."""

from agent import readonly_v2
from agent.config import load_config_v2


def _empty_env(monkeypatch, tmp_path):
    for var in ("AGENT_V2_LEDGER_DB", "AGENT_V2_FEATURES_DB", "AGENT_V2_INTRADAY_DB", "AGENT_V2_REVIEW_DB",
                "AGENT_V2_COMPUTE_CACHE_DB", "AGENT_MARKET_CACHE_DB"):
        monkeypatch.setenv(var, str(tmp_path / (var.lower() + ".db")))


def test_rows_on_missing_connection_is_empty():
    assert readonly_v2._rows(None, "SELECT 1") == []


def test_overview_and_nav_without_databases(monkeypatch, tmp_path):
    _empty_env(monkeypatch, tmp_path)
    with readonly_v2.ReadOnlyV2(load_config_v2()) as ro:
        ov = readonly_v2.overview(ro)
        nav = ro.nav()
    assert isinstance(ov, dict)
    assert isinstance(nav, dict)
