"""Scorers of the study: Gemini (batched), Loughran-McDonald, seeded random control, Qwen (interface).

* Every scorer maps a ``ScoreItem`` to s in {-1, 0, +1} (YES / UNKNOWN / NO for the LLMs); an
  invalid or missing answer is ``None`` (stored as a null score with its reason, counted, and
  never retried into another value: the first record of a key stands).
* ``ScoreItem`` carries ONLY text fields (invariant I4): there is no slot for a price, a return
  or a volume, so none can reach a prompt.
* Gemini goes through the single Gemini service ``services.quant_agent`` (additional mode
  ``score_headlines``); this is the ONE place in ``reader/`` allowed to import ``services``
  (``tests/test_reader_boundaries.py`` pins that), and the import is lazy.
* The prompt is ``reader/prompts/reader_score_v1.md``: its sha256 is stored with every request.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

import jsonschema

from .config import GeminiScorerConfig
from .lm_dictionary import LMDictionary
from .score_store import ScoreStore
from .timeutil import Clock, iso_utc, utc_now

log = logging.getLogger("reader.scorers")

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "reader_score_v1.md"
ANSWER_SCORE = {"YES": 1, "NO": -1, "UNKNOWN": 0}

# Structural schema of the whole reply. The answer enum is checked per entry afterwards so that one
# bad entry nulls ONE item, not the whole batch.
REPLY_SCHEMA = {
    "type": "object", "required": ["results"], "additionalProperties": False,
    "properties": {"results": {"type": "array", "items": {
        "type": "object", "required": ["id", "answer"],
        "properties": {"id": {"type": ["string", "integer"]}, "answer": {"type": "string"}},
        "additionalProperties": True}}}}
_REPLY_VALIDATOR = jsonschema.Draft202012Validator(REPLY_SCHEMA)


@dataclass(frozen=True)
class ScoreItem:
    """One (news item, ticker) to score. Text fields only (invariant I4)."""
    source_id: str
    ticker: str
    company: str
    headline: str
    summary: str = ""

    @property
    def key(self) -> Tuple[str, str]:
        return (self.source_id, self.ticker)

    def text(self) -> str:
        return (self.headline or "").strip() + (". " + self.summary.strip() if (self.summary or "").strip() else "")


# ------------------------------------------------------------------------------ prompt
@dataclass(frozen=True)
class PromptTemplate:
    system: str
    user: str
    sha256: str
    version: str = "reader_score_v1"

    @staticmethod
    def load(path: Path = PROMPT_PATH) -> "PromptTemplate":
        raw = Path(path).read_bytes()
        text = raw.decode("utf-8")
        body = "\n".join(ln for ln in text.splitlines() if not ln.startswith("<!--") or ln.strip() in
                         ("<!-- SYSTEM -->", "<!-- USER -->"))
        if "<!-- SYSTEM -->" not in body or "<!-- USER -->" not in body:
            raise ValueError(f"{path}: SYSTEM/USER markers missing")
        system = body.split("<!-- SYSTEM -->", 1)[1].split("<!-- USER -->", 1)[0].strip()
        user = body.split("<!-- USER -->", 1)[1].strip()
        if "{items_json}" not in user:
            raise ValueError(f"{path}: the USER block has no {{items_json}} placeholder")
        return PromptTemplate(system=system, user=user, sha256=hashlib.sha256(raw).hexdigest())

    def render_user(self, items: Sequence[ScoreItem], summary_max_chars: int) -> Tuple[str, Dict[str, ScoreItem]]:
        """-> (user message, batch-local id -> item). Local ids ("0", "1", ...) carry no information."""
        mapping: Dict[str, ScoreItem] = {}
        payload = []
        for i, it in enumerate(items):
            bid = str(i)
            mapping[bid] = it
            d = {"id": bid, "ticker": it.ticker, "company": it.company or it.ticker, "headline": it.headline}
            s = (it.summary or "").strip()
            if s and summary_max_chars > 0:
                d["summary"] = s[:summary_max_chars]
            payload.append(d)
        return self.user.replace("{items_json}", json.dumps(payload, ensure_ascii=False, indent=0)), mapping


# ------------------------------------------------------------------------------ answers
@dataclass(frozen=True)
class ParsedAnswer:
    score: Optional[int]
    answer: Optional[str]
    status: str     # 'ok' | 'null_invalid' | 'null_missing' | 'null_blocked' | 'null_parse_error'


def parse_reply(text: Optional[str], ids: Sequence[str], *, block_reason: Optional[str] = None
                ) -> Tuple[Dict[str, ParsedAnswer], Dict[str, Any]]:
    """Validate a model reply against the requested ids. Returns ``({id: ParsedAnswer}, info)``.

    No value is ever invented: anything that is not a valid YES/NO/UNKNOWN for that exact id is a null
    with its reason. ``info`` counts the problems (``extra_ids``, ``duplicate_ids``)."""
    info: Dict[str, Any] = {"extra_ids": 0, "duplicate_ids": 0, "reply_error": None}
    if text is None:
        why = "null_blocked" if block_reason else "null_parse_error"
        info["reply_error"] = f"blocked: {block_reason}" if block_reason else "no text in the reply"
        return {i: ParsedAnswer(None, None, why) for i in ids}, info
    try:
        data = json.loads(text)
    except ValueError as exc:
        info["reply_error"] = f"invalid JSON ({exc})"
        return {i: ParsedAnswer(None, None, "null_parse_error") for i in ids}, info
    errors = sorted(_REPLY_VALIDATOR.iter_errors(data), key=lambda e: list(e.path))
    if errors:
        info["reply_error"] = f"schema: {errors[0].message[:200]}"
        return {i: ParsedAnswer(None, None, "null_parse_error") for i in ids}, info
    seen: Dict[str, List[str]] = {}
    for entry in data["results"]:
        seen.setdefault(str(entry["id"]), []).append(entry["answer"])
    wanted = set(ids)
    info["extra_ids"] = len([k for k in seen if k not in wanted])
    out: Dict[str, ParsedAnswer] = {}
    for i in ids:
        answers = seen.get(i)
        if not answers:
            out[i] = ParsedAnswer(None, None, "null_missing")
            continue
        if len(set(answers)) > 1:
            info["duplicate_ids"] += 1
            out[i] = ParsedAnswer(None, None, "null_invalid")   # conflicting answers: no value is picked
            continue
        a = answers[0]
        out[i] = ParsedAnswer(ANSWER_SCORE[a], a, "ok") if a in ANSWER_SCORE else ParsedAnswer(None, a, "null_invalid")
    return out, info


# ------------------------------------------------------------------------------ batching
def make_batches(items: Sequence[ScoreItem], batch_size: int, seed: int) -> List[List[ScoreItem]]:
    """Deterministic: sort by key, shuffle with a fixed seed (design D.1), cut in batches."""
    ordered = sorted(items, key=lambda it: it.key)
    random.Random(seed).shuffle(ordered)
    return [ordered[i:i + batch_size] for i in range(0, len(ordered), batch_size)]


def requests_needed(n_items: int, batch_size: int) -> int:
    return -(-n_items // batch_size)


# ------------------------------------------------------------------------------ Gemini
@dataclass
class GeminiRunResult:
    scored: int = 0          # items that got a record (valid or null) in this run
    valid: int = 0
    nulls: int = 0
    requests: int = 0
    skipped_already_scored: int = 0
    remaining: int = 0
    stopped: Optional[str] = None   # 'quota' | 'error:<text>' | None (finished)


CallFn = Callable[..., Awaitable[Dict[str, Any]]]


def default_gemini_call() -> CallFn:
    """``QuantAgentService.score_headlines`` of the single Gemini service (lazy import: the only
    place in ``reader/`` that reaches ``services``)."""
    from services.quant_agent import quant_agent
    return quant_agent.score_headlines


class GeminiScorer:
    """Batched headline scorer through ``QuantAgentService.score_headlines``."""

    def __init__(self, cfg: GeminiScorerConfig, store: ScoreStore, limiter: Any, *,
                 template: Optional[PromptTemplate] = None, call: Optional[CallFn] = None,
                 clock: Clock = utc_now, attempt: int = 1,
                 progress: Optional[Callable[[str], None]] = None):
        self.cfg, self.store, self.limiter = cfg, store, limiter
        self.template = template or PromptTemplate.load()
        self._call = call
        self.clock, self.attempt = clock, attempt
        self.progress = progress or (lambda m: None)

    @property
    def scorer_id(self) -> str:
        return f"gemini/{self.cfg.model}"

    def _resolve_call(self) -> CallFn:
        return self._call if self._call is not None else default_gemini_call()

    def pending(self, items: Sequence[ScoreItem]) -> List[ScoreItem]:
        done = self.store.scored_keys(self.scorer_id, self.template.sha256, self.attempt)
        return [it for it in items if it.key not in done]

    async def score(self, items: Sequence[ScoreItem], *, max_requests: Optional[int] = None) -> GeminiRunResult:
        """Score the items not yet scored. Stops cleanly when the quota is spent, on a request-level
        failure, or after ``max_requests``; what was scored stays persisted, so a rerun resumes."""
        from .ratelimit import QuotaExhausted
        res = GeminiRunResult()
        todo = self.pending(items)
        res.skipped_already_scored = len(items) - len(todo)
        batches = make_batches(todo, self.cfg.batch_size, self.cfg.shuffle_seed)
        call = self._resolve_call()
        for bi, batch in enumerate(batches):
            if max_requests is not None and res.requests >= max_requests:
                res.stopped = "max_requests"
                break
            user, mapping = self.template.render_user(batch, self.cfg.summary_max_chars)
            ts = iso_utc(self.clock())
            try:
                out = await call(user, model=self.cfg.model, system_instruction=self.template.system,
                                 temperature=self.cfg.temperature, max_output_tokens=self.cfg.output_cap,
                                 thinking_config=self.cfg.thinking_config, api_base=self.cfg.api_base,
                                 timeout_s=self.cfg.request_timeout_s, max_attempts=self.cfg.max_transport_attempts,
                                 limiter=self.limiter)
            except QuotaExhausted as exc:
                res.stopped = f"quota: {exc}"
                break
            except Exception as exc:   # request-level failure: record it, stop, items stay unscored
                http_status = getattr(exc, "http_status", None)
                self.store.record_request(
                    ts_utc=ts, scorer_id=self.scorer_id, model_requested=self.cfg.model, model_version=None,
                    prompt_sha256=self.template.sha256, n_items=len(batch), attempts=getattr(exc, "attempts", 1),
                    http_status=http_status, status="request_failed", latency_s=None, finish_reason=None, usage={},
                    request_body={"n_items": len(batch)}, response_json=None,
                    error=f"{type(exc).__name__}: {str(exc)[:300]}")
                res.requests += 1
                res.stopped = f"error: {type(exc).__name__}: {str(exc)[:200]}"
                break
            res.requests += 1
            parsed, info = parse_reply(out.get("text"), list(mapping), block_reason=out.get("block_reason"))
            nbad = sum(1 for p in parsed.values() if p.status != "ok")
            status = "ok" if not info["reply_error"] else "reply_error"
            rid = self.store.record_request(
                ts_utc=ts, scorer_id=self.scorer_id, model_requested=self.cfg.model,
                model_version=out.get("model_version"), prompt_sha256=self.template.sha256, n_items=len(batch),
                attempts=out.get("attempts", 1), http_status=out.get("http_status"), status=status,
                latency_s=out.get("latency_s"), finish_reason=out.get("finish_reason"), usage=out.get("usage") or {},
                request_body=out.get("request_body") or {}, response_json=out.get("response_json"),
                error=info["reply_error"])
            rows = []
            for bid, it in mapping.items():
                p = parsed[bid]
                rows.append((it.source_id, it.ticker, self.scorer_id, self.template.sha256, self.attempt,
                             p.score, p.answer, p.status, rid, ts))
            self.store.record_scores(rows)
            res.scored += len(rows)
            res.valid += len(rows) - nbad
            res.nulls += nbad
            if nbad:
                log.warning("batch %d: %d/%d null answers (%s)", bi, nbad, len(rows), info["reply_error"] or "per item")
            self.progress(f"  batch {bi + 1}/{len(batches)}: {len(rows) - nbad}/{len(rows)} valid "
                          f"(requests today: {getattr(self.limiter, 'used_today', lambda: '?')()})")
        res.remaining = len(self.pending(items))
        return res


# ------------------------------------------------------------------------------ LM and random
class LMScorer:
    scorer_id = "lm/loughran-mcdonald"

    def __init__(self, dictionary: LMDictionary):
        self.dictionary = dictionary

    def score_item(self, it: ScoreItem) -> int:
        return self.dictionary.score(it.text())

    def score_items(self, items: Sequence[ScoreItem]) -> Dict[Tuple[str, str], int]:
        return {it.key: self.score_item(it) for it in items}


def uniform_from(source_id: str, seed: int) -> float:
    """u in [0, 1) = first 8 bytes of sha256(source_id || seed) / 2^64 (pure; invariant I14)."""
    h = hashlib.sha256(f"{source_id}|{seed}".encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big") / 2.0 ** 64


class RandomScorer:
    """Random control: s = F^-1(u), F = a FROZEN empirical distribution of reference scores
    (development Gemini scores), u = uniform_from(source_id, seed). Keeps the leg sizes, uses no
    information. ``counts`` = {-1: n, 0: n, 1: n}."""
    scorer_id = "random/control"

    def __init__(self, counts: Dict[int, int], seed: int):
        if sum(counts.values()) <= 0:
            raise ValueError("empty reference distribution")
        self.seed = int(seed)
        self.counts = {int(k): int(counts.get(k, 0)) for k in (-1, 0, 1)}
        total = sum(self.counts.values())
        acc, self._edges = 0.0, []
        for v in (-1, 0, 1):
            acc += self.counts[v] / total
            self._edges.append((acc, v))

    @staticmethod
    def freeze(scores: Sequence[Optional[int]]) -> Dict[int, int]:
        out = {-1: 0, 0: 0, 1: 0}
        for s in scores:
            if s in out:
                out[s] += 1
        return out

    def digest(self) -> str:
        body = json.dumps({"counts": self.counts, "seed": self.seed}, sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()

    def score(self, source_id: str) -> int:
        u = uniform_from(source_id, self.seed)
        for edge, v in self._edges:
            if u < edge:
                return v
        return self._edges[-1][1]

    def score_items(self, items: Sequence[ScoreItem]) -> Dict[Tuple[str, str], int]:
        return {it.key: self.score(it.source_id) for it in items}


# ------------------------------------------------------------------------------ Qwen (interface)
class QwenScorer:
    """INTERFACE ONLY (design D.2): the local ``elfo-qwen2.5-14b`` scorer will run on a RENTED GPU
    (never on the Elfo laptop during the v4 epoch). Nothing here calls ``services.local_llm`` and
    nothing runs it; ``score_items`` raises so that it can never be mistaken for a result."""
    scorer_id = "qwen/elfo-qwen2.5-14b"

    def __init__(self, fingerprint: Optional[str] = None):
        self.fingerprint = fingerprint   # digest|ollama-version, pinned at the freeze

    def score_items(self, items: Sequence[ScoreItem]) -> Dict[Tuple[str, str], Optional[int]]:
        raise NotImplementedError("Qwen scorer is an interface only: it runs on a rented GPU in a later "
                                  "slice, not here and never on the Elfo host")
