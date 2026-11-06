"""CLI: status / check / backfill (no network)."""
# flake8: noqa: E501

import json
import sqlite3

import pytest
from reader_helpers import news_msg

from reader.archiver.__main__ import main
from reader.archiver.alpaca_news import parse_alpaca_item
from reader.archiver.store import NewsStore
from reader.timeutil import iso_utc, utc_now


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = tmp_path / "cli.db"
    monkeypatch.setenv("READER_NEWS_DB", str(db))
    for k in ("ALPACA_API_KEY_ID", "ALPACA_API_SECRET_KEY", "READER_EDGAR_USER_AGENT"):
        monkeypatch.delenv(k, raising=False)
    return db


def seed(db, n=3, fresh=True):
    s = NewsStore(db)
    now = iso_utc(utc_now())
    for i in range(1, n + 1):
        s.insert_news(parse_alpaca_item(news_msg(i, created=now), receive_ts=now, origin="stream"))
    if fresh:
        s.record_event(now, "alpaca_news", "alive")
    s.close()


def test_status_without_database(env, capsys):
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "no database" in out and "DISABLED" in out


def test_status_json_reports_items_and_disabled_reason(env, capsys):
    seed(env)
    assert main(["status", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    a = data["sources"]["alpaca_news"]
    assert a["items"] == 3 and a["configured"] is False and "ALPACA_API_KEY_ID" in a["reason"]
    assert data["sources"]["sec_edgar_8k"]["items"] == 0


def test_status_text(env, capsys):
    seed(env)
    assert main(["status"]) == 0
    assert "[alpaca_news]" in capsys.readouterr().out


def test_check_json_healthy_has_no_errors(env, capsys):
    seed(env)
    code = main(["check", "--json", "--expect-configured"])
    rep = json.loads(capsys.readouterr().out)
    assert code == 0 and rep["errors"] == 0 and rep["rows_checked"] == 3


def test_check_detects_tampering_and_missing_triggers(env, capsys):
    seed(env)
    con = sqlite3.connect(env)
    con.execute("DROP TRIGGER news_raw_no_update")
    con.execute("UPDATE news_raw SET headline='forged', raw_json=replace(raw_json,'Headline 1','forged') WHERE source_id='1'")
    con.commit()
    con.close()
    code = main(["check", "--json"])
    rep = json.loads(capsys.readouterr().out)
    codes = {f["code"] for f in rep["findings"]}
    assert code == 2 and {"trigger_missing", "hash_mismatch"} <= codes


def test_check_warns_when_the_process_is_silent_or_stale(env, capsys):
    s = NewsStore(env)
    old = "2026-01-01T00:00:00.000000Z"
    s.insert_news(parse_alpaca_item(news_msg(1, created=old), receive_ts=old, origin="stream"))
    s.close()
    assert main(["check", "--json", "--strict"]) == 1
    codes = {f["code"] for f in json.loads(capsys.readouterr().out)["findings"]}
    assert {"stale", "process_silent"} <= codes


def test_check_reports_unfilled_gaps(env, capsys):
    seed(env)
    s = NewsStore(env)
    now = iso_utc(utc_now())
    s.record_gap(source="alpaca_news", gap_start_utc=now, gap_end_utc=now, detected_utc=now, reason="reconnect",
                 status="failed", fetched=0, new_items=0)
    s.close()
    main(["check", "--json"])
    assert "gap_not_filled" in {f["code"] for f in json.loads(capsys.readouterr().out)["findings"]}


def test_backfill_without_credentials_fails_cleanly(env, capsys):
    assert main(["backfill", "--from", "2026-11-01", "--to", "2026-11-02"]) == 2
    assert "credentials" in capsys.readouterr().err


def test_backfill_rejects_reversed_range(env, capsys):
    assert main(["backfill", "--from", "2026-11-05", "--to", "2026-11-01"]) == 2
