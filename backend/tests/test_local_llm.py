"""
Phase 3.2 — services.local_llm with mocked HTTP transports (no network, no
Ollama): request contract, timeouts (connect 2 s / read 1800 s, CPU-only inference), fallbacks,
context guards, introspection, loopback-only URLs, concurrency 1.
"""

import json
import threading
import time

import httpx
import pytest
from openai import OpenAI

from services.local_llm import (
    ContextTooLarge, LLMTruncated, LLMUnavailable, OllamaIntrospection,
    OpenAICompatBackend, default_backend, estimate_tokens,
)

SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}},
          "required": ["a"], "additionalProperties": False}
MSGS = [{"role": "system", "content": "static"},
        {"role": "user", "content": "dynamic"}]


def _completion(content, prompt_tokens=120, completion_tokens=30):
    return {"id": "c1", "object": "chat.completion", "created": 0,
            "model": "elfo-qwen2.5-14b",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant",
                                     "content": content}}],
            "usage": {"prompt_tokens": prompt_tokens,
                      "completion_tokens": completion_tokens,
                      "total_tokens": prompt_tokens + completion_tokens}}


def _native(request):
    path = request.url.path
    if path == "/api/tags":
        return httpx.Response(200, json={"models": [
            {"name": "qwen2.5:14b", "digest": "base"},
            {"name": "elfo-qwen2.5-14b:latest", "model":
             "elfo-qwen2.5-14b:latest", "digest": "sha256:abc"}]})
    if path == "/api/version":
        return httpx.Response(200, json={"version": "0.9.1"})
    if path == "/api/generate":
        body = json.loads(request.content)
        assert body == {"model": "elfo-qwen2.5-14b", "prompt": "",
                        "keep_alive": -1}
        return httpx.Response(200, json={"done": True})
    return httpx.Response(404)


def _backend(handler):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = OpenAI(base_url="http://127.0.0.1:11434/v1", api_key="x",
                    http_client=http, max_retries=0)
    intro = OllamaIntrospection(client=httpx.Client(
        transport=httpx.MockTransport(_native)))
    return OpenAICompatBackend(client=client, introspection=intro)


def test_request_contract_and_telemetry():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["timeout"] = request.extensions.get("timeout")
        return httpx.Response(200, json=_completion('{"a": "x"}'))

    res = _backend(handler).generate_structured(MSGS, SCHEMA, seed=7)
    body = seen["body"]
    assert body["model"] == "elfo-qwen2.5-14b"
    assert body["temperature"] == 0 and body["seed"] == 7
    assert body["max_tokens"] == 1500
    rf = body["response_format"]
    assert rf["type"] == "json_schema"
    assert rf["json_schema"] == {"name": "elfo_decision", "schema": SCHEMA,
                                 "strict": True}
    assert seen["timeout"]["connect"] == 2.0
    assert seen["timeout"]["read"] == 1800.0
    assert res.parsed == {"a": "x"} and res.raw_text == '{"a": "x"}'
    t = res.telemetry
    assert t["prompt_tokens"] == 120 and t["completion_tokens"] == 30
    assert len(t["prompt_hash"]) == 64 and t["latency_s"] >= 0
    assert t["options"]["temperature"] == 0


def test_default_client_timeouts_and_no_retries():
    b = OpenAICompatBackend()
    assert b.client.timeout.connect == 2.0 and b.client.timeout.read == 1800
    assert b.client.max_retries == 0


@pytest.mark.parametrize("exc", [httpx.ReadTimeout("slow"),
                                 httpx.ConnectError("refused")])
def test_timeouts_and_connection_errors_raise_unavailable(exc):
    def handler(request):
        raise exc
    with pytest.raises(LLMUnavailable):
        _backend(handler).generate_structured(MSGS, SCHEMA, seed=1)


def test_context_guard_refuses_before_calling():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=_completion("{}"))
    big = [{"role": "user", "content": "x" * 15_000}]   # 5000 > 4915
    assert estimate_tokens(big) == 5000
    with pytest.raises(ContextTooLarge):
        _backend(handler).generate_structured(big, SCHEMA, seed=1)
    assert calls == []


def test_truncated_prompt_is_invalid():
    def handler(request):
        return httpx.Response(200, json=_completion('{"a": "x"}',
                                                    prompt_tokens=6692))
    with pytest.raises(LLMTruncated):                  # 8192 - 1500
        _backend(handler).generate_structured(MSGS, SCHEMA, seed=1)


def test_invalid_json_gives_parsed_none():
    def handler(request):
        return httpx.Response(200, json=_completion("not json"))
    res = _backend(handler).generate_structured(MSGS, SCHEMA, seed=1)
    assert res.parsed is None and res.raw_text == "not json"


def test_introspection_fingerprint_and_preload():
    b = _backend(lambda r: httpx.Response(200, json=_completion("{}")))
    assert b.fingerprint() == "sha256:abc|ollama-0.9.1"
    b.preload()                                        # asserts body shape


def test_loopback_only():
    for url in ("http://10.0.0.1:11434/v1", "https://api.example.com/v1"):
        with pytest.raises(ValueError):
            OpenAICompatBackend(base_url=url)
    with pytest.raises(ValueError):
        OllamaIntrospection("http://192.168.1.5:11434")
    OpenAICompatBackend(base_url="http://localhost:11434/v1")


def test_env_configuration(monkeypatch):
    monkeypatch.setenv("LOCAL_LLM_MODEL", "elfo-test")
    b = default_backend()
    assert b.model == "elfo-test" and b.introspection.model == "elfo-test"
    monkeypatch.setenv("LOCAL_LLM_BASE_URL", "http://8.8.8.8:11434/v1")
    with pytest.raises(ValueError):
        default_backend()


def test_concurrency_is_one():
    state = {"now": 0, "max": 0}
    lock = threading.Lock()

    def handler(request):
        with lock:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
        time.sleep(0.05)
        with lock:
            state["now"] -= 1
        return httpx.Response(200, json=_completion('{"a": "x"}'))

    b = _backend(handler)
    threads = [threading.Thread(target=b.generate_structured,
                                args=(MSGS, SCHEMA), kwargs={"seed": 1})
               for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert state["max"] == 1
