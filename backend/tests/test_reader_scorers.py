"""reader.scorers: prompt, batching, answer validation, Gemini orchestration (fake call), LM, random, Qwen."""
# flake8: noqa: E501
import asyncio
import dataclasses
import json
from datetime import datetime, timezone

import pytest

from reader import scorers as S
from reader.config import GeminiScorerConfig
from reader.lm_dictionary import LMDictionary, LMDictionaryError, load_master_csv, load_word_lists
from reader.ratelimit import PersistentQuotaLimiter, QuotaExhausted
from reader.score_store import ScoreStore


def items(n, prefix="n"):
    return [S.ScoreItem(f"{prefix}{i}", "AAPL" if i % 2 else "MSFT", "Co", f"Headline {i}", f"Summary {i}")
            for i in range(n)]


# ------------------------------------------------------------------------------ prompt / invariant I4
def test_score_item_has_only_text_fields_so_no_price_can_reach_a_prompt():
    for f in dataclasses.fields(S.ScoreItem):
        assert f.type in (str, "str"), f"{f.name} is not text"
    assert {f.name for f in dataclasses.fields(S.ScoreItem)} == {"source_id", "ticker", "company", "headline", "summary"}


def test_prompt_template_hash_is_the_file_hash_and_has_both_blocks():
    t = S.PromptTemplate.load()
    import hashlib
    assert t.sha256 == hashlib.sha256(S.PROMPT_PATH.read_bytes()).hexdigest()
    assert "YES" in t.system and "UNKNOWN" in t.system and "{items_json}" in t.user
    assert "price" not in t.user.lower()


def test_prompt_template_rejects_a_file_without_markers(tmp_path):
    p = tmp_path / "p.md"
    p.write_text("no markers")
    with pytest.raises(ValueError):
        S.PromptTemplate.load(p)


def test_render_user_uses_batch_local_ids_and_truncates_the_summary():
    t = S.PromptTemplate.load()
    its = [S.ScoreItem("real-id-123", "AAPL", "Apple Inc", "H1", "x" * 1000), S.ScoreItem("real-id-456", "MSFT", "", "H2", "")]
    user, mapping = t.render_user(its, summary_max_chars=50)
    assert "real-id-123" not in user and "real-id-456" not in user
    payload = json.loads(user.split("Items:\n", 1)[1])
    assert [p["id"] for p in payload] == ["0", "1"] and mapping["1"].ticker == "MSFT"
    assert len(payload[0]["summary"]) == 50 and "summary" not in payload[1]
    assert payload[1]["company"] == "MSFT"                      # unknown company falls back to the ticker


# ------------------------------------------------------------------------------ answers
IDS = ["0", "1", "2"]


def reply(*pairs):
    return json.dumps({"results": [{"id": i, "answer": a} for i, a in pairs]})


def test_valid_reply_maps_yes_no_unknown():
    out, info = S.parse_reply(reply(("0", "YES"), ("1", "NO"), ("2", "UNKNOWN")), IDS)
    assert [(out[i].score, out[i].status) for i in IDS] == [(1, "ok"), (-1, "ok"), (0, "ok")]
    assert info["reply_error"] is None


def test_missing_id_is_null_missing_and_extra_id_is_ignored_and_counted():
    out, info = S.parse_reply(reply(("0", "YES"), ("1", "NO"), ("9", "YES")), IDS)
    assert out["2"].score is None and out["2"].status == "null_missing"
    assert info["extra_ids"] == 1 and "9" not in out


def test_invalid_answer_value_nulls_only_that_item():
    out, _ = S.parse_reply(reply(("0", "YES"), ("1", "MAYBE"), ("2", "no")), IDS)
    assert out["0"].score == 1
    assert out["1"].score is None and out["1"].status == "null_invalid"
    assert out["2"].score is None and out["2"].status == "null_invalid"       # lower case is NOT silently fixed


def test_conflicting_duplicate_ids_are_null_but_identical_duplicates_are_fine():
    out, info = S.parse_reply(reply(("0", "YES"), ("0", "NO"), ("1", "NO"), ("1", "NO"), ("2", "YES")), IDS)
    assert out["0"].score is None and out["0"].status == "null_invalid" and info["duplicate_ids"] == 1
    assert out["1"].score == -1


def test_integer_ids_are_accepted_as_their_string_form():
    out, _ = S.parse_reply(json.dumps({"results": [{"id": 0, "answer": "YES"}]}), ["0"])
    assert out["0"].score == 1


@pytest.mark.parametrize("text", ["not json", "[]", '{"results": "x"}', '{"results": [{"id": "0"}]}',
                                  '{"answers": []}', '{"results": [], "extra": 1}', ""])
def test_schema_violations_null_the_whole_batch_without_inventing_values(text):
    out, info = S.parse_reply(text, IDS)
    assert all(p.score is None and p.status == "null_parse_error" for p in out.values())
    assert info["reply_error"]


def test_no_text_is_null_and_a_block_reason_is_kept_apart():
    out, _ = S.parse_reply(None, IDS)
    assert {p.status for p in out.values()} == {"null_parse_error"}
    out, info = S.parse_reply(None, IDS, block_reason="SAFETY")
    assert {p.status for p in out.values()} == {"null_blocked"} and "SAFETY" in info["reply_error"]


# ------------------------------------------------------------------------------ batching
def test_batches_are_deterministic_cover_everything_and_respect_size():
    its = items(60)
    a, b = S.make_batches(its, 25, seed=7), S.make_batches(list(reversed(its)), 25, seed=7)
    assert [[x.key for x in bt] for bt in a] == [[x.key for x in bt] for bt in b]      # input order irrelevant
    assert [len(x) for x in a] == [25, 25, 10]
    assert sorted(x.key for bt in a for x in bt) == sorted(x.key for x in its)
    assert [[x.key for x in bt] for bt in S.make_batches(its, 25, seed=8)] != [[x.key for x in bt] for bt in a]
    assert S.requests_needed(60, 25) == 3 and S.requests_needed(50, 25) == 2 and S.requests_needed(0, 25) == 0


# ------------------------------------------------------------------------------ Gemini orchestration
class FakeCall:
    """Replaces QuantAgentService.score_headlines: answers every id by a rule."""

    def __init__(self, rule=lambda item: "YES", model_version="gemini-3.1-flash-lite-001", fail_at=None, quota=None,
                 text_override=None):
        self.calls, self.rule, self.mv, self.fail_at, self.quota, self.text_override = [], rule, model_version, fail_at, quota, text_override

    async def __call__(self, user_prompt, **kw):
        n = len(self.calls)
        self.calls.append((user_prompt, kw))
        if self.quota is not None and n >= self.quota:
            raise QuotaExhausted("2026-11-09", 250, 250)
        if self.fail_at is not None and n == self.fail_at:
            raise RuntimeError("HTTP 500 persistent")
        payload = json.loads(user_prompt.split("Items:\n", 1)[1])
        text = self.text_override if self.text_override is not None else reply(
            *[(p["id"], self.rule(p)) for p in payload])
        return {"text": text, "finish_reason": "STOP", "usage": {"promptTokenCount": 10 * len(payload),
                                                                "candidatesTokenCount": 3 * len(payload)},
                "model_version": self.mv, "block_reason": None, "model_requested": kw["model"], "latency_s": 0.5,
                "http_status": 200, "attempts": 1, "request_body": {"contents": [{"parts": [{"text": user_prompt}]}]},
                "response_json": {"candidates": []}}


def gem(tmp_path, call, **cfg_over):
    store = ScoreStore(tmp_path / "s.db")
    cfg = GeminiScorerConfig(**{"batch_size": 5, **cfg_over})
    limiter = PersistentQuotaLimiter(store, f"gemini/{cfg.model}", rpm=1000, rpd=1000,
                                     clock=lambda: datetime(2026, 11, 9, 20, tzinfo=timezone.utc))
    return S.GeminiScorer(cfg, store, limiter, call=call), store


def test_gemini_scorer_scores_in_batches_and_persists_everything(tmp_path):
    call = FakeCall(rule=lambda p: "YES" if "Headline 1" in p["headline"] else "NO")
    sc, store = gem(tmp_path, call)
    res = asyncio.run(sc.score(items(12)))
    assert (res.requests, res.scored, res.valid, res.nulls, res.remaining, res.stopped) == (3, 12, 12, 0, 0, None)
    assert len(call.calls) == 3
    kw = call.calls[0][1]
    assert kw["model"] == "gemini-3.1-flash-lite" and kw["temperature"] == 0.0 and kw["max_attempts"] == 3
    assert "YES" in kw["system_instruction"]
    assert len(store.get_scores(sc.scorer_id, sc.template.sha256)) == 12
    rows = store._con.execute("SELECT * FROM requests").fetchall()
    assert len(rows) == 3 and all(r["model_version"] == "gemini-3.1-flash-lite-001" for r in rows)
    assert all(r["prompt_sha256"] == sc.template.sha256 for r in rows)


def test_rerun_scores_nothing_twice(tmp_path):
    call = FakeCall()
    sc, store = gem(tmp_path, call)
    asyncio.run(sc.score(items(7)))
    n = len(call.calls)
    res = asyncio.run(sc.score(items(7)))
    assert res.requests == 0 and res.skipped_already_scored == 7 and len(call.calls) == n


def test_invalid_answers_become_null_and_are_not_retried_into_another_value(tmp_path):
    call = FakeCall(text_override="this is not json")
    sc, store = gem(tmp_path, call)
    res = asyncio.run(sc.score(items(5)))
    assert res.nulls == 5 and res.valid == 0
    assert {v for v in store.get_scores(sc.scorer_id, sc.template.sha256).values()} == {(None, "null_parse_error")}
    calls_before = len(call.calls)
    call.text_override = reply(*[(str(i), "YES") for i in range(5)])          # the model would now answer fine
    res = asyncio.run(sc.score(items(5)))
    assert res.requests == 0 and len(call.calls) == calls_before              # the null stands: no silent retry
    assert {v for v in store.get_scores(sc.scorer_id, sc.template.sha256).values()} == {(None, "null_parse_error")}


def test_quota_exhaustion_stops_cleanly_and_a_rerun_resumes(tmp_path):
    call = FakeCall(quota=2)
    sc, store = gem(tmp_path, call)
    res = asyncio.run(sc.score(items(20)))                 # 4 batches of 5, quota allows 2
    assert res.stopped.startswith("quota") and res.scored == 10 and res.remaining == 10
    call.quota = None
    res = asyncio.run(sc.score(items(20)))
    assert res.stopped is None and res.remaining == 0 and res.scored == 10
    assert len(store.get_scores(sc.scorer_id, sc.template.sha256)) == 20


def test_request_level_failure_records_the_request_and_scores_nothing_for_that_batch(tmp_path):
    call = FakeCall(fail_at=1)
    sc, store = gem(tmp_path, call)
    res = asyncio.run(sc.score(items(15)))
    assert res.stopped.startswith("error") and res.scored == 5 and res.remaining == 10
    failed = store._con.execute("SELECT * FROM requests WHERE status='request_failed'").fetchall()
    assert len(failed) == 1 and "HTTP 500" in failed[0]["error"]
    assert len(store.get_scores(sc.scorer_id, sc.template.sha256)) == 5       # no null was invented for the failed batch


def test_max_requests_limits_one_run(tmp_path):
    call = FakeCall()
    sc, store = gem(tmp_path, call)
    res = asyncio.run(sc.score(items(20), max_requests=1))
    assert res.requests == 1 and res.stopped == "max_requests" and res.remaining == 15


def test_model_version_change_between_runs_is_an_event_not_a_failure(tmp_path):
    call = FakeCall(model_version="m-001")
    sc, store = gem(tmp_path, call)
    asyncio.run(sc.score(items(5)))
    call.mv = "m-002"
    asyncio.run(sc.score(items(5, prefix="z")))
    assert [e["kind"] for e in store.events()] == ["model_version_change"]


def test_the_prompt_sent_has_no_numbers_but_the_text_of_the_news(tmp_path):
    call = FakeCall()
    sc, _ = gem(tmp_path, call)
    asyncio.run(sc.score([S.ScoreItem("n1", "AAPL", "Apple Inc", "Apple wins contract", "Details")]))
    user = call.calls[0][0]
    payload = json.loads(user.split("Items:\n", 1)[1])
    assert set(payload[0]) == {"id", "ticker", "company", "headline", "summary"}


# ------------------------------------------------------------------------------ LM
def lm():
    return LMDictionary(frozenset({"GAIN", "IMPROVED", "STRONG"}), frozenset({"LOSS", "WEAK", "DECLINE"}), "h", "t")


def test_lm_score_is_sign_of_positive_minus_negative_counts():
    d = lm()
    assert d.score("Company posts strong gain") == 1
    assert d.score("Weak results and a decline") == -1
    assert d.score("Gain offsets loss") == 0
    assert d.score("Quarterly meeting scheduled") == 0
    assert d.counts("gain gain loss") == (2, 1)
    assert d.score("") == 0


def test_lm_scorer_uses_headline_and_summary_deterministically():
    sc = S.LMScorer(lm())
    its = [S.ScoreItem("a", "X", "X", "Strong quarter", "Weak outlook decline"), S.ScoreItem("b", "X", "X", "Loss", "")]
    r1, r2 = sc.score_items(its), sc.score_items(its)
    assert r1 == r2 == {("a", "X"): -1, ("b", "X"): -1}


def test_lm_master_csv_loader_and_licence_pointer(tmp_path):
    p = tmp_path / "lm.csv"
    p.write_text("Word,Seq_num,Negative,Positive,Uncertainty\nABANDON,1,2009,0,0\nGAIN,2,0,2009,0\nHELLO,3,0,0,0\n",
                 encoding="utf-8")
    d = load_master_csv(p)
    assert d.negative == {"ABANDON"} and d.positive == {"GAIN"} and len(d.sha256) == 64
    with pytest.raises(LMDictionaryError, match="sraf.nd.edu|where to get"):
        load_master_csv(tmp_path / "missing.csv")
    bad = tmp_path / "bad.csv"
    bad.write_text("a,b\n1,2\n")
    with pytest.raises(LMDictionaryError, match="missing column"):
        load_master_csv(bad)


def test_lm_word_lists_loader(tmp_path):
    (tmp_path / "p.txt").write_text("# comment\ngain\nstrong\n")
    (tmp_path / "n.txt").write_text("loss\n")
    d = load_word_lists(tmp_path / "p.txt", tmp_path / "n.txt")
    assert d.positive == {"GAIN", "STRONG"} and d.negative == {"LOSS"}
    (tmp_path / "e.txt").write_text("\n")
    with pytest.raises(LMDictionaryError):
        load_word_lists(tmp_path / "e.txt", tmp_path / "n.txt")


# ------------------------------------------------------------------------------ random control (I14)
def test_random_score_is_a_pure_function_of_source_id_and_seed():
    r1 = S.RandomScorer({-1: 30, 0: 40, 1: 30}, seed=20261218)
    r2 = S.RandomScorer({-1: 30, 0: 40, 1: 30}, seed=20261218)
    ids = [f"n{i}" for i in range(500)]
    assert [r1.score(i) for i in ids] == [r2.score(i) for i in ids]
    assert r1.score("n1") == r1.score("n1")
    r3 = S.RandomScorer({-1: 30, 0: 40, 1: 30}, seed=1)
    assert [r1.score(i) for i in ids] != [r3.score(i) for i in ids]
    assert 0.0 <= S.uniform_from("x", 1) < 1.0


def test_random_score_follows_the_frozen_distribution():
    r = S.RandomScorer({-1: 20, 0: 50, 1: 30}, seed=5)
    vals = [r.score(f"id{i}") for i in range(20000)]
    for v, p in ((-1, 0.2), (0, 0.5), (1, 0.3)):
        assert abs(vals.count(v) / len(vals) - p) < 0.02
    assert S.RandomScorer.freeze([1, 1, 0, -1, None]) == {-1: 1, 0: 1, 1: 2}
    assert len(r.digest()) == 64
    with pytest.raises(ValueError):
        S.RandomScorer({-1: 0, 0: 0, 1: 0}, seed=1)


# ------------------------------------------------------------------------------ Qwen (interface only)
def test_qwen_scorer_is_an_interface_that_never_runs():
    q = S.QwenScorer(fingerprint="digest|0.1")
    assert q.scorer_id.startswith("qwen/")
    with pytest.raises(NotImplementedError, match="rented GPU"):
        q.score_items(items(2))
