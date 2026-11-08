"""services.quant_agent.score_headlines: the additional Gemini mode of the Reader (slice R3).

No network: httpx.MockTransport. Existing modes (Advisor, Oraculum, Elfo explain) must be unchanged
(invariant I12): their system instructions are pinned by hash to the values on main."""
# flake8: noqa: E501
import ast
import asyncio
import hashlib
import inspect
import json
from pathlib import Path

import httpx
import pytest

import services.quant_agent as qa

KEY = "AIzaSy-reader-test-key-0123456789"
BACKEND = Path(__file__).resolve().parents[1]

# sha256 of the constants as they are on main (before the Reader mode was added)
PINNED = {
    "SYSTEM_INSTRUCTION": "ed00a572cb4b14470c313b81b1cd26cb313ba3f39b61fc85b5109b2f1310fba5",
    "ORACULUM_SYSTEM_INSTRUCTION": "de93ea9ef7f391cf1fa91aed9737ff41647d7d655f7f46eb0fa11018ddc128ed",
    "ADVISOR_SYSTEM_INSTRUCTION": "cf7871b637a1fc6b1d7bf3b87b83fadc11fa08b8bc3ad2a317b8fc2ce8db1ff0",
    "ELFO_EXPLAIN_SYSTEM_INSTRUCTION": "d1548eefe07e2a519224ff2b9bc8fb1a0b52a3b8c3debc2c19aa2b920b661e24",
    "_BASE_SYSTEM_INSTRUCTION": "4c90d838d243eb75307cf56bcd420d0a67188ec261214ce79e310609fd807371",
    "_RISK_MANAGER_BRIEFING": "f1acc88c691fbadb7aabf3f4041f4fdf92dfdfbf2b73aa821a6f84a868bacc4e",
    "_DEFAULT_MODEL_NAME": "de40dabae318b22e40bba00919bc74ad7585757d97c327534c8a360392381ca6",
}


def ok_body(text='{"results": []}', version="gemini-3.1-flash-lite-001"):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 15, "thoughtsTokenCount": 0},
            "modelVersion": version}


class Transport:
    def __init__(self, script):
        self.script, self.requests = list(script), []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.script.pop(0) if self.script else (200, ok_body(), {})
        status, body, headers = item
        return httpx.Response(status, json=body, headers=headers)

    def factory(self):
        return lambda: httpx.AsyncClient(transport=httpx.MockTransport(self.handler))


class Limiter:
    def __init__(self, fail_at=None):
        self.n, self.fail_at = 0, fail_at

    async def acquire(self):
        if self.fail_at is not None and self.n >= self.fail_at:
            raise RuntimeError("quota")
        self.n += 1


@pytest.fixture
def svc(monkeypatch):
    monkeypatch.setenv("READER_GEMINI_API_KEY", KEY)
    return qa.QuantAgentService()


def call(svc, transport, **kw):
    sleeps = []

    async def sleep(s):
        sleeps.append(s)
    kw.setdefault("limiter", None)
    out = asyncio.run(svc.score_headlines("USER PROMPT", model="gemini-3.1-flash-lite", system_instruction="SYSTEM",
                                          client_factory=transport.factory(), sleep=sleep, **kw))
    return out, sleeps


def test_request_shape_temperature_zero_json_and_model_in_the_url(svc):
    t = Transport([(200, ok_body(), {})])
    out, _ = call(svc, t, max_output_tokens=777)
    req = t.requests[0]
    assert req.url.path.endswith("/models/gemini-3.1-flash-lite:generateContent")
    body = json.loads(req.content)
    assert body["generationConfig"] == {"temperature": 0.0, "maxOutputTokens": 777,
                                        "responseMimeType": "application/json"}
    assert body["systemInstruction"]["parts"][0]["text"] == "SYSTEM"
    assert body["contents"][0]["parts"][0]["text"] == "USER PROMPT"
    assert out["model_version"] == "gemini-3.1-flash-lite-001" and out["model_requested"] == "gemini-3.1-flash-lite"
    assert out["usage"]["promptTokenCount"] == 120 and out["finish_reason"] == "STOP"
    assert out["http_status"] == 200 and out["attempts"] == 1 and out["latency_s"] >= 0


def test_the_key_is_read_at_call_time_sent_in_a_header_and_never_returned_or_in_the_url(svc, monkeypatch):
    t = Transport([(200, ok_body(), {})])
    out, _ = call(svc, t)
    req = t.requests[0]
    assert req.headers["x-goog-api-key"] == KEY
    assert KEY not in str(req.url) and KEY not in json.dumps(out, default=str)
    assert KEY not in json.dumps(out["request_body"])
    # a key set AFTER the service was created is picked up (read at call time, not cached)
    monkeypatch.setenv("READER_GEMINI_API_KEY", "second-key-xyz")
    t2 = Transport([(200, ok_body(), {})])
    call(svc, t2)
    assert t2.requests[0].headers["x-goog-api-key"] == "second-key-xyz"


def test_missing_key_raises_not_configured(monkeypatch):
    monkeypatch.delenv("READER_GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "the-advisors-key")            # the Advisor's key must NOT be used
    s = qa.QuantAgentService()
    with pytest.raises(qa.NewsScorerNotConfigured):
        asyncio.run(s.score_headlines("u", model="m", system_instruction="s", client_factory=Transport([]).factory()))


def test_thinking_config_is_passed_through_only_when_given(svc):
    t = Transport([(200, ok_body(), {}), (200, ok_body(), {})])
    call(svc, t, thinking_config={"thinkingBudget": 0})
    call(svc, t)
    assert json.loads(t.requests[0].content)["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    assert "thinkingConfig" not in json.loads(t.requests[1].content)["generationConfig"]


def test_thought_parts_are_not_part_of_the_answer(svc):
    body = {"candidates": [{"content": {"parts": [{"text": "I am thinking", "thought": True},
                                                  {"text": '{"results": []}'}]}, "finishReason": "STOP"}]}
    out, _ = call(svc, Transport([(200, body, {})]))
    assert out["text"] == '{"results": []}'


def test_blocked_prompt_returns_no_text_and_the_block_reason(svc):
    out, _ = call(svc, Transport([(200, {"promptFeedback": {"blockReason": "SAFETY"}}, {})]))
    assert out["text"] is None and out["block_reason"] == "SAFETY"


def test_transport_errors_are_retried_with_the_same_request_then_succeed(svc):
    t = Transport([(429, {"error": "slow down"}, {"Retry-After": "7"}), (503, {"error": "busy"}, {}),
                   (200, ok_body(), {})])
    out, sleeps = call(svc, t, max_attempts=3)
    assert out["attempts"] == 3 and len(t.requests) == 3
    assert t.requests[0].content == t.requests[1].content == t.requests[2].content
    assert sleeps[0] == 7.0 and len(sleeps) == 2


def test_retries_run_out_as_a_retryable_error(svc):
    t = Transport([(500, {"error": "x"}, {})] * 3)
    with pytest.raises(qa.NewsScorerRequestError) as ei:
        call(svc, t, max_attempts=3)
    assert ei.value.retryable and ei.value.http_status == 500 and ei.value.attempts == 3


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_client_errors_are_not_retried(svc, status):
    t = Transport([(status, {"error": {"message": "nope"}}, {})])
    with pytest.raises(qa.NewsScorerRequestError) as ei:
        call(svc, t, max_attempts=3)
    assert not ei.value.retryable and ei.value.http_status == status and len(t.requests) == 1


def test_the_error_text_never_contains_the_key(svc):
    t = Transport([(400, {"error": f"API key not valid: {KEY}"}, {})])
    with pytest.raises(qa.NewsScorerRequestError) as ei:
        call(svc, t)
    assert KEY not in str(ei.value)


def test_limiter_is_awaited_before_every_attempt_and_its_errors_propagate(svc):
    lim = Limiter()
    t = Transport([(500, {}, {}), (200, ok_body(), {})])
    call(svc, t, limiter=lim, max_attempts=3)
    assert lim.n == 2                                                   # one acquire per HTTP attempt
    with pytest.raises(RuntimeError, match="quota"):
        call(svc, Transport([]), limiter=Limiter(fail_at=0))


def test_invalid_json_response_is_an_error(svc):
    class Bad:
        def factory(self):
            return lambda: httpx.AsyncClient(transport=httpx.MockTransport(
                lambda r: httpx.Response(200, content=b"not json")))
    with pytest.raises(qa.NewsScorerRequestError):
        asyncio.run(svc.score_headlines("u", model="m", system_instruction="s", client_factory=Bad().factory()))


# ------------------------------------------------------------------------------ nothing else changed (I12)
@pytest.mark.parametrize("name", sorted(PINNED))
def test_existing_modes_keep_their_instructions_and_defaults(name):
    assert hashlib.sha256(getattr(qa, name).encode()).hexdigest() == PINNED[name], name


def test_advisor_default_model_is_unchanged():
    assert qa._DEFAULT_MODEL_NAME == "gemini-2.5-flash"


def test_the_reader_mode_never_touches_the_journal_or_the_oraculum():
    src = inspect.getsource(qa.QuantAgentService.score_headlines)
    for forbidden in ("advisor_journal", "journal", "get_systemic_context", "build_context", "genai"):
        assert forbidden not in src, forbidden


def test_only_the_single_gemini_service_imports_the_sdk():
    """I12: no `google.generativeai` / `google.genai` import in reader/ or research/."""
    bad = []
    for sub in ("reader", "research"):
        for f in (BACKEND / sub).rglob("*.py"):
            for node in ast.walk(ast.parse(f.read_text())):
                names = ([a.name for a in node.names] if isinstance(node, ast.Import) else
                         [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
                bad += [f"{f.name}: {n}" for n in names if n.startswith(("google.generativeai", "google.genai"))]
    assert not bad, bad


def test_the_service_is_still_a_single_class_with_the_old_modes():
    for m in ("analyze", "analyze_stream", "systemic_analyze", "advisor_stream", "elfo_explain_stream"):
        assert hasattr(qa.QuantAgentService, m)
    assert [n for n, o in vars(qa).items() if inspect.isclass(o) and n.endswith("Service")] == ["QuantAgentService"]


# ------------------------------------------------------------------------------ the whole chain, only the wire faked
def test_scorer_limiter_store_and_service_work_together(tmp_path, svc):
    """GeminiScorer -> QuantAgentService.score_headlines (real code) -> mocked HTTP; quota rows count HTTP attempts."""
    import functools
    from datetime import datetime, timezone

    from reader import scorers as S
    from reader.config import GeminiScorerConfig
    from reader.ratelimit import PersistentQuotaLimiter
    from reader.score_store import ScoreStore

    def answer(request):
        payload = json.loads(json.loads(request.content)["contents"][0]["parts"][0]["text"].split("Items:\n", 1)[1])
        return [{"id": p["id"], "answer": "YES"} for p in payload]

    class T(Transport):
        def handler(self, request):
            self.requests.append(request)
            if len(self.requests) == 1:
                return httpx.Response(503, json={"error": "busy"})            # first attempt of the first batch fails
            return httpx.Response(200, json=ok_body(json.dumps({"results": answer(request)}), version="m-9"))

    t = T([])
    cfg = GeminiScorerConfig(batch_size=3, max_transport_attempts=3)
    store = ScoreStore(tmp_path / "s.db")
    limiter = PersistentQuotaLimiter(store, f"gemini/{cfg.model}", rpm=1000, rpd=1000,
                                     clock=lambda: datetime(2026, 11, 9, 20, tzinfo=timezone.utc))

    async def nosleep(_):
        return None
    sc = S.GeminiScorer(cfg, store, limiter, call=functools.partial(svc.score_headlines, client_factory=t.factory(),
                                                                    sleep=nosleep))
    its = [S.ScoreItem(f"n{i}", "AAPL", "Apple", f"Headline {i}", "") for i in range(7)]
    res = asyncio.run(sc.score(its))
    assert res.requests == 3 and res.valid == 7 and res.stopped is None
    assert len(t.requests) == 4                                         # 3 batches + 1 retry of the first
    assert limiter.used_today() == 4                                    # the failed attempt consumed quota too
    rows = store._con.execute("SELECT model_version, attempts, prompt_sha256 FROM requests ORDER BY id").fetchall()
    assert [r["model_version"] for r in rows] == ["m-9"] * 3 and rows[0]["attempts"] == 2
    assert {r["prompt_sha256"] for r in rows} == {sc.template.sha256}
    assert all(KEY not in r["request_json"] for r in store._con.execute("SELECT request_json FROM requests"))
    assert json.loads(t.requests[0].content)["generationConfig"]["temperature"] == 0.0
