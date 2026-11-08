"""reader.score_store and reader.ratelimit: append-only, first record wins, persisted quota."""
# flake8: noqa: E501
import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from reader.ratelimit import PersistentQuotaLimiter, QuotaExhausted
from reader.score_store import ScoreStore

T0 = datetime(2026, 11, 9, 20, 0, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += timedelta(seconds=s)


def req(store, **kw):
    base = dict(ts_utc="2026-11-09T20:00:00Z", scorer_id="gemini/x", model_requested="x", model_version="x-001",
                prompt_sha256="p" * 64, n_items=2, attempts=1, http_status=200, status="ok", latency_s=1.2,
                finish_reason="STOP", usage={"promptTokenCount": 100}, request_body={"contents": []},
                response_json={"ok": True})
    base.update(kw)
    return store.record_request(**base)


# ------------------------------------------------------------------------------ store
def test_every_table_is_append_only(tmp_path):
    s = ScoreStore(tmp_path / "s.db")
    assert all(s.triggers_present().values())
    rid = req(s, model_version="m-1")
    req(s, model_version="m-2")                     # writes an events row, so the DELETE below has a row to hit
    s.quota_reserve("g", "2026-11-09T20:00:00Z", "2026-11-09")
    s.record_scores([("n1", "AAPL", "gemini/x", "p" * 64, 1, 1, "YES", "ok", rid, "2026-11-09T20:00:00Z")])
    for sql in ("UPDATE scores SET score = -1", "DELETE FROM scores", "UPDATE requests SET status='x'",
                "DELETE FROM requests", "DELETE FROM events", "UPDATE quota_log SET day_key='x'",
                "DELETE FROM quota_log"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            s._con.execute(sql)


def test_first_record_of_a_key_is_never_replaced(tmp_path):
    s = ScoreStore(tmp_path / "s.db")
    rid = req(s)
    row = ("n1", "AAPL", "gemini/x", "p" * 64, 1, 1, "YES", "ok", rid, "t")
    assert s.record_scores([row]) == 1
    # same key, other value: ignored, the first stands
    assert s.record_scores([("n1", "AAPL", "gemini/x", "p" * 64, 1, -1, "NO", "ok", rid, "t2")]) == 0
    assert s.get_scores("gemini/x", "p" * 64) == {("n1", "AAPL"): (1, "ok")}
    # another attempt number is another key
    assert s.record_scores([("n1", "AAPL", "gemini/x", "p" * 64, 2, -1, "NO", "ok", rid, "t3")]) == 1
    # the ticker is part of the key (the prompt names the ticker)
    assert s.record_scores([("n1", "MSFT", "gemini/x", "p" * 64, 1, 0, "UNKNOWN", "ok", rid, "t")]) == 1


def test_null_scores_are_stored_with_their_reason(tmp_path):
    s = ScoreStore(tmp_path / "s.db")
    rid = req(s)
    s.record_scores([("n1", "AAPL", "gemini/x", "p" * 64, 1, None, None, "null_invalid", rid, "t")])
    assert s.get_scores("gemini/x", "p" * 64)[("n1", "AAPL")] == (None, "null_invalid")
    assert ("n1", "AAPL") in s.scored_keys("gemini/x", "p" * 64)       # a null counts as done: never silently retried


def test_score_must_be_minus_one_zero_or_one(tmp_path):
    s = ScoreStore(tmp_path / "s.db")
    rid = req(s)
    with pytest.raises(sqlite3.IntegrityError):
        s.record_scores([("n1", "AAPL", "gemini/x", "p" * 64, 1, 2, "YES", "ok", rid, "t")])


def test_model_version_change_writes_an_event_and_never_rewrites(tmp_path):
    s = ScoreStore(tmp_path / "s.db")
    req(s, model_version="m-001")
    req(s, model_version="m-001")
    assert s.events() == []
    req(s, model_version="m-002")
    ev = s.events("gemini/x")
    assert len(ev) == 1 and ev[0]["kind"] == "model_version_change"
    assert ev[0]["detail"]["from"] == "m-001" and ev[0]["detail"]["to"] == "m-002"
    req(s, model_version=None, status="request_failed")           # a failed request has no version: no event
    assert len(s.events()) == 1


def test_request_row_keeps_prompt_hash_models_usage_latency(tmp_path):
    s = ScoreStore(tmp_path / "s.db")
    req(s)
    r = s._con.execute("SELECT * FROM requests").fetchone()
    assert r["prompt_sha256"] == "p" * 64 and r["model_requested"] == "x" and r["model_version"] == "x-001"
    assert r["latency_s"] == 1.2 and "promptTokenCount" in r["usage_json"]
    assert s.usage_totals("gemini/x")["promptTokenCount"] == 100


# ------------------------------------------------------------------------------ limiter
def run(coro):
    return asyncio.run(coro)


def test_daily_counter_is_persisted_across_processes(tmp_path):
    clock = Clock()
    path = tmp_path / "s.db"
    s1 = ScoreStore(path)
    lim1 = PersistentQuotaLimiter(s1, "g", rpm=1000, rpd=3, clock=clock)
    for _ in range(2):
        run(lim1.acquire())
    s1.close()
    s2 = ScoreStore(path)                                            # "restart"
    lim2 = PersistentQuotaLimiter(s2, "g", rpm=1000, rpd=3, clock=clock)
    assert lim2.used_today() == 2 and lim2.remaining_today() == 1
    run(lim2.acquire())
    with pytest.raises(QuotaExhausted) as ei:
        run(lim2.acquire())
    assert ei.value.limit == 3 and ei.value.used == 3


def test_the_day_rolls_over_at_midnight_in_the_quota_timezone(tmp_path):
    clock = Clock(datetime(2026, 11, 10, 6, 59, tzinfo=timezone.utc))        # 22:59 on Nov 9 in Los Angeles (PST)
    s = ScoreStore(tmp_path / "s.db")
    lim = PersistentQuotaLimiter(s, "g", rpm=1000, rpd=1, clock=clock)
    assert lim.day_key() == "2026-11-09"
    run(lim.acquire())
    with pytest.raises(QuotaExhausted):
        run(lim.acquire())
    clock.advance(2 * 3600)                                                  # 00:59 Nov 10 in Los Angeles
    assert lim.day_key() == "2026-11-10"
    run(lim.acquire())                                                       # new day, new budget
    assert lim.used_today() == 1


def test_per_minute_limit_waits_until_the_window_frees(tmp_path):
    clock = Clock()
    slept = []

    async def sleep(sec):
        slept.append(sec)
        clock.advance(sec)

    s = ScoreStore(tmp_path / "s.db")
    lim = PersistentQuotaLimiter(s, "g", rpm=3, rpd=100, clock=clock, sleep=sleep)
    for _ in range(3):
        run(lim.acquire())
        clock.advance(1)                                                     # 3 requests in 3 seconds
    assert slept == []
    run(lim.acquire())                                                       # the 4th must wait for the 1st to age out
    assert len(slept) == 1 and 56 <= slept[0] <= 58
    # never more than rpm reservations inside any 60 s window
    times = sorted(datetime.fromisoformat(t.replace("Z", "+00:00")) for t in s.quota_times("g", "0"))
    for i, t in enumerate(times):
        assert sum(1 for u in times if t <= u < t + timedelta(seconds=60)) <= 3


def test_other_scorers_have_separate_counters(tmp_path):
    clock = Clock()
    s = ScoreStore(tmp_path / "s.db")
    a = PersistentQuotaLimiter(s, "a", rpm=100, rpd=1, clock=clock)
    b = PersistentQuotaLimiter(s, "b", rpm=100, rpd=1, clock=clock)
    run(a.acquire())
    run(b.acquire())
    with pytest.raises(QuotaExhausted):
        run(a.acquire())


def test_invalid_limits_are_refused(tmp_path):
    with pytest.raises(ValueError):
        PersistentQuotaLimiter(ScoreStore(tmp_path / "s.db"), "g", rpm=0, rpd=1)
