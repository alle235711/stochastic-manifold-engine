"""
services.local_llm — client of the LOCAL LLM (Ollama) used by the execution
agent's governor ("Elfo"). This is not a Gemini service: services/
quant_agent.py remains the only Gemini client of the backend.
================================================================================
Generation (OpenAICompatBackend): the `openai` client pointed at Ollama's
OpenAI-compatible endpoint, response_format json_schema (strict),
temperature 0, fixed seed, max_tokens 1500, connect timeout 2 s, read
timeout 1800 s (sized for CPU-only inference of the 14B model; the per-call
value comes from agent_config*.json llm.read_timeout_s), no automatic
retries, concurrency 1 (semaphore).

Metadata and preload (OllamaIntrospection, native endpoints): model digest
from /api/tags, Ollama version from /api/version; preload through
/api/generate with an empty prompt and keep_alive = -1 (the /v1 endpoint does
not accept keep_alive).

Context guards: the call is refused when ceil(chars / 3) > 0.6 * num_ctx;
after the call, usage.prompt_tokens >= num_ctx - max_tokens means the prompt
was truncated, so the output is invalid (LLMTruncated).

Configuration (env): LOCAL_LLM_BASE_URL (http://127.0.0.1:11434/v1),
LOCAL_LLM_NATIVE_URL (http://127.0.0.1:11434), LOCAL_LLM_MODEL
(elfo-qwen2.5-14b). Loopback hosts only.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

DEFAULT_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_NATIVE_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "elfo-qwen2.5-14b"
NUM_CTX = 8192
MAX_TOKENS = 1500
CONNECT_TIMEOUT_S = 2.0
READ_TIMEOUT_S = 1800.0      # CPU-only 14B: cold load + prompt eval + decode
CONTEXT_BUDGET = 0.6
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
SCHEMA_NAME = "elfo_decision"


class LLMError(Exception):
    """Base class of local-LLM failures (the governor falls back to HOLD)."""


class LLMUnavailable(LLMError):
    """Connection error or timeout."""


class ContextTooLarge(LLMError):
    """Estimated prompt exceeds the context budget; the call is refused."""


class LLMTruncated(LLMError):
    """The server truncated the prompt; the output is invalid."""


def check_loopback(url: str) -> str:
    host = urlparse(url).hostname
    if host not in LOOPBACK_HOSTS:
        raise ValueError(f"local LLM URL must be a loopback host, got {url!r}")
    return url


def estimate_tokens(messages: List[Dict[str, str]]) -> int:
    """ceil(total characters / 3)."""
    return math.ceil(sum(len(m.get("content", "")) for m in messages) / 3)


def prompt_hash(messages: List[Dict[str, str]]) -> str:
    canon = json.dumps(messages, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


@dataclass
class LLMResult:
    raw_text: str
    parsed: Optional[Dict[str, Any]]
    telemetry: Dict[str, Any] = field(default_factory=dict)


class OllamaIntrospection:
    """Native Ollama endpoints: digest, version, preload."""

    def __init__(self, native_url: str = DEFAULT_NATIVE_URL,
                 model: str = DEFAULT_MODEL,
                 client: Optional[httpx.Client] = None):
        self.native_url = check_loopback(native_url).rstrip("/")
        self.model = model
        self.client = client or httpx.Client(timeout=httpx.Timeout(
            READ_TIMEOUT_S, connect=CONNECT_TIMEOUT_S))

    def version(self) -> str:
        r = self.client.get(f"{self.native_url}/api/version")
        r.raise_for_status()
        return str(r.json()["version"])

    def digest(self) -> str:
        r = self.client.get(f"{self.native_url}/api/tags")
        r.raise_for_status()
        for m in r.json().get("models", []):
            if m.get("name") in (self.model, f"{self.model}:latest") or \
                    m.get("model") in (self.model, f"{self.model}:latest"):
                return str(m["digest"])
        raise LLMUnavailable(f"model {self.model!r} not found in /api/tags")

    def fingerprint(self) -> str:
        """digest of the derived model + Ollama version."""
        return f"{self.digest()}|ollama-{self.version()}"

    def preload(self) -> None:
        r = self.client.post(f"{self.native_url}/api/generate",
                             json={"model": self.model, "prompt": "",
                                   "keep_alive": -1})
        r.raise_for_status()


class OpenAICompatBackend:
    """Structured generation through Ollama's OpenAI-compatible API."""

    def __init__(self, base_url: str = DEFAULT_BASE_URL,
                 model: str = DEFAULT_MODEL,
                 introspection: Optional[OllamaIntrospection] = None,
                 client: Any = None, num_ctx: int = NUM_CTX):
        from openai import OpenAI
        self.base_url = check_loopback(base_url)
        self.model = model
        self.num_ctx = int(num_ctx)
        self.introspection = introspection or OllamaIntrospection(
            model=model)
        self.client = client or OpenAI(
            base_url=self.base_url, api_key="ollama", max_retries=0,
            timeout=httpx.Timeout(READ_TIMEOUT_S,
                                  connect=CONNECT_TIMEOUT_S))
        self._sem = threading.Semaphore(1)

    def fingerprint(self) -> str:
        try:
            return self.introspection.fingerprint()
        except httpx.HTTPError as exc:
            raise LLMUnavailable(f"introspection failed: {exc}") from exc

    def preload(self) -> None:
        try:
            self.introspection.preload()
        except httpx.HTTPError as exc:
            raise LLMUnavailable(f"preload failed: {exc}") from exc

    def generate_structured(self, messages: List[Dict[str, str]],
                            json_schema: Dict[str, Any], *, seed: int,
                            max_tokens: int = MAX_TOKENS,
                            timeout_s: float = READ_TIMEOUT_S
                            ) -> LLMResult:
        import openai
        est = estimate_tokens(messages)
        if est > CONTEXT_BUDGET * self.num_ctx:
            raise ContextTooLarge(f"estimated {est} tokens > "
                                  f"{CONTEXT_BUDGET} * {self.num_ctx}")
        options = {"model": self.model, "temperature": 0, "seed": int(seed),
                   "max_tokens": int(max_tokens), "num_ctx": self.num_ctx,
                   "timeout_s": float(timeout_s)}
        with self._sem:
            t0 = time.perf_counter()
            try:
                resp = self.client.chat.completions.create(
                    model=self.model, messages=messages, temperature=0,
                    seed=int(seed), max_tokens=int(max_tokens),
                    response_format={"type": "json_schema", "json_schema": {
                        "name": SCHEMA_NAME, "schema": json_schema,
                        "strict": True}},
                    timeout=httpx.Timeout(float(timeout_s),
                                          connect=CONNECT_TIMEOUT_S))
            except openai.APITimeoutError as exc:
                raise LLMUnavailable("timeout") from exc
            except openai.APIConnectionError as exc:
                raise LLMUnavailable(f"connection error: {exc}") from exc
            latency = time.perf_counter() - t0
        choice = resp.choices[0]
        raw = choice.message.content or ""
        usage = resp.usage
        p_tok = getattr(usage, "prompt_tokens", None) if usage else None
        c_tok = getattr(usage, "completion_tokens", None) if usage else None
        telemetry = {"latency_s": latency, "prompt_tokens": p_tok,
                     "completion_tokens": c_tok, "estimated_tokens": est,
                     "prompt_hash": prompt_hash(messages),
                     "finish_reason": choice.finish_reason,
                     "options": options}
        if p_tok is not None and p_tok >= self.num_ctx - int(max_tokens):
            raise LLMTruncated(f"prompt_tokens {p_tok} >= "
                               f"{self.num_ctx} - {max_tokens}")
        try:
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                parsed = None
        except json.JSONDecodeError:
            parsed = None
        return LLMResult(raw, parsed, telemetry)


def default_backend() -> OpenAICompatBackend:
    """Backend configured from LOCAL_LLM_* environment variables."""
    model = os.environ.get("LOCAL_LLM_MODEL", DEFAULT_MODEL)
    intro = OllamaIntrospection(
        os.environ.get("LOCAL_LLM_NATIVE_URL", DEFAULT_NATIVE_URL), model)
    return OpenAICompatBackend(
        os.environ.get("LOCAL_LLM_BASE_URL", DEFAULT_BASE_URL), model,
        introspection=intro)
