"""
Elfo DSS v2, Phase 5 — context provider, Advisor bridge and routes:
  F2  the Advisor's context equals the persisted records field by field;
  N2  50 explanation requests leave every v2 database byte-identical;
  grounding: numbers present, absent, rounded, percentages, log levels;
  streaming with a mocked Gemini: context, deltas, grounding, done;
  the journal is never written; rate limit (429) and the answer cache;
  deterministic ticker extraction and the context size cap;
  review actions through the route (accept on a live item, refusal on an
  expired one) and the JSON contract of every v2 route.
"""

import asyncio
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.readonly_v2 import ReadOnlyV2
from agent_v2_helpers import populated_v2
from services.elfo_context import (
    AskGuard, build_context, cap_context, estimate_tokens, extract_tickers,
    grounding,
)

BACKEND = Path(__file__).resolve().parents[1]
JOURNAL = BACKEND / "journal" / "entries.json"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    return populated_v2(tmp_path_factory.mktemp("advisor"))


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() \
        if Path(path).exists() else None


def _db_hashes(env):
    p = env["paths"]
    d = env["deps"]
    return {"ledger": d.ledger.state_hash(
        ("books", "positions", "orders", "fills", "nav_snapshots",
         "control", "cycles", "epochs", "features", "llm_calls",
         "decisions", "risk_events", "waterfall", "exit_levels",
         "exit_fills")),
        "review": env["review"].content_hash(),
        "intraday": env["intraday"].content_hash(),
        "market": env["cache"].content_hash(),
        "features": _sha(p.features)}


# ── F2 ───────────────────────────────────────────────────────────────────
def test_f2_context_equals_the_persisted_records(env):
    cfg, paths = env["cfg"], env["paths"]
    ctx = build_context("Perché l'Elfo propone REDUCE su AAA e BBB?", cfg,
                        paths)
    as_of = ctx["as_of"]
    assert as_of == env["days"][-1]
    led = env["deps"].ledger
    assert set(ctx["assets"]) == {"AAA", "BBB"}
    for t, a in ctx["assets"].items():
        for b, w in a["waterfall"].items():
            rec = led.waterfall(as_of, b, t)[0]
            for k in ("w_core", "w_final", "action", "steps"):
                assert w[k] == rec[k], (t, b, k)
        for b, e in a["exits"].items():
            rec = [r for r in led.exit_levels(as_of, b)
                   if r["ticker"] == t][0]
            for k in ("kind", "level_s", "level_t", "state", "provenance"):
                assert e[k] == rec[k]
        with ReadOnlyV2(cfg, paths) as ro:
            doc = ro.features_doc(as_of)
            assert a["features"] == doc["features"][t]
            dec = ro.decisions(t, "B", 10)
            for got, rec in zip(a["decisions_B"], dec):
                for k, v in got.items():
                    assert v == rec[k]
            ev = ro.pulse_events(ticker=t, limit=20)
            for got, rec in zip(a["pulse_events"], ev):
                for k, v in got.items():
                    assert v == rec[k]
        det = json.loads(led.cycle(as_of, "B")["detail"])
        assert a["stance"] == det["stances"][t]
    assert ctx["global"]["summary"] == det["elfo_summary"]
    assert ctx["global"]["gross_multiplier"] == det["g_elfo"]


def test_context_without_ticker_has_the_top_review_items(env):
    ctx = build_context("Com'è andata oggi?", env["cfg"], env["paths"])
    assert ctx["question_tickers"] == [] and "assets" not in ctx
    assert len(ctx["review_top"]) <= 5


def test_ticker_extraction_is_deterministic():
    uni = ["AAPL", "BRK.B", "C", "NOW", "MSFT", "T"]
    q = "Confronta NOW, AAPL, BRK.B e MSFT; il book C e $C?"
    assert extract_tickers(q, uni, 3) == ["NOW", "AAPL", "BRK.B"]
    assert extract_tickers("il book C e T", uni) == []
    assert extract_tickers("e $C?", uni) == ["C"]
    assert extract_tickers("aapl minuscolo", uni) == []


def test_context_cap_drops_whole_entries(env):
    ctx = build_context("AAA BBB CCC", env["cfg"], env["paths"])
    assert ctx["estimated_tokens"] <= env["cfg"].advisor.max_context_tokens
    small = cap_context(json.loads(json.dumps(ctx)), 1500)
    assert small["truncated"] and list(small["assets"]) == ["AAA"]
    assert "glossary" in small["truncated"] or not ctx["glossary"]
    a = small["assets"]["AAA"]
    assert set(a["waterfall"]) == {"A", "B"} and set(a["exits"]) <= {"B"}
    for b, w in a["waterfall"].items():
        assert w == ctx["assets"]["AAA"]["waterfall"][b]   # never edited
    assert estimate_tokens(small) < estimate_tokens(ctx)


# ── grounding ────────────────────────────────────────────────────────────
def test_grounding_numbers():
    ctx = {"w": 0.012345, "nav": 1_000_000.0, "lvl": 4.5, "z": -3.2105,
           "reason": "Chiusura 90.00 sotto il livello 88,75"}
    g = grounding("Peso 0,0123 (1,23%), NAV 1.000.000, z = -3,21, "
                  "livello 90,02 e 88,75; 21 sedute; P3; A001; "
                  "2024-10-31 15:30.", ctx)
    assert g["unverified"] == []
    g = grounding("Il peso sale al 7,5% e z vale 4,4.", ctx)
    assert g["unverified"] == ["7,5%", "4,4"]
    assert grounding("", ctx)["checked"] == 0


# ── the Advisor stream (Gemini mocked) ───────────────────────────────────
class _Chunk:
    def __init__(self, text):
        self.text = text


class _Stream:
    def __init__(self, parts):
        self.parts = parts

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for p in self.parts:
            yield _Chunk(p)


class FakeGemini:
    def __init__(self, parts):
        self.parts = parts
        self.prompts = []

    async def generate_content_async(self, prompt, stream=False):
        assert stream is True
        self.prompts.append(prompt)
        return _Stream(self.parts)


def _service(monkeypatch, parts):
    from services import quant_agent as qa
    svc = qa.QuantAgentService.__new__(qa.QuantAgentService)
    svc._configured = True
    svc._model_name = "gemini-test"
    fake = FakeGemini(parts)
    monkeypatch.setattr(svc, "_elfo_explain_model", lambda: fake)

    def no_journal(*a, **k):
        raise AssertionError("the journal must never be written")
    monkeypatch.setattr(qa.advisor_journal, "log_prediction", no_journal)
    return svc, fake


def test_stream_emits_context_deltas_grounding_done(env, monkeypatch):
    ctx = build_context("REDUCE su AAA?", env["cfg"], env["paths"])
    w = ctx["assets"]["AAA"]["waterfall"]["B"]["w_final"]
    svc, fake = _service(monkeypatch, [
        f"Il peso finale è {w:.4f} ", "e la soglia inventata è 98765,43."])

    async def run():
        return [e async for e in svc.elfo_explain_stream(
            "REDUCE su AAA?", ctx, [{"role": "user", "text": "ciao"}])]
    ev = asyncio.run(run())
    assert [e["type"] for e in ev] == ["context", "delta", "delta",
                                       "grounding", "done"]
    assert ev[0]["tickers"] == ["AAA"]
    assert ev[3]["unverified"] == ["98765,43"]
    assert "CONTESTO JSON" in fake.prompts[0] and "ANALISTA: ciao" in \
        fake.prompts[0]
    from services.quant_agent import ELFO_EXPLAIN_SYSTEM_INSTRUCTION as S
    assert S.startswith("Sei l'assistente esplicativo") and \
        S.rstrip().endswith("non fornisce raccomandazioni personalizzate.")


@pytest.fixture
def app(env, monkeypatch, tmp_path):
    cfg, p = env["cfg"], env["paths"]
    monkeypatch.setenv("AGENT_V2_LEDGER_DB", str(p.ledger))
    monkeypatch.setenv("AGENT_V2_FEATURES_DB", str(p.features))
    monkeypatch.setenv("AGENT_V2_INTRADAY_DB", str(p.intraday))
    monkeypatch.setenv("AGENT_V2_REVIEW_DB", str(p.review))
    monkeypatch.setenv("AGENT_MARKET_CACHE_DB", str(p.market))
    import agent.config as ac
    import routes.agent as ra
    import routes.quant_agent as rq
    monkeypatch.setattr(ra, "load_config_v2", lambda: cfg)
    monkeypatch.setattr(ac, "load_config_v2", lambda path=None: cfg)
    monkeypatch.setattr(ac, "BACKEND_DIR", tmp_path)     # audit file
    monkeypatch.setattr(rq, "_elfo_guard", None)
    svc, _fake = _service(monkeypatch, ["Il book B vale 1 e 98765,43."])
    monkeypatch.setattr(rq, "quant_agent", svc)
    a = FastAPI()
    a.include_router(ra.router, prefix="/api")
    a.include_router(rq.router, prefix="/api")
    return TestClient(a)


def _sse(resp):
    return [json.loads(line[5:]) for line in resp.text.split("\n")
            if line.startswith("data:")]


def test_n2_fifty_explanations_leave_the_databases_unchanged(env, app,
                                                             tmp_path):
    before = _db_hashes(env)
    j0 = _sha(JOURNAL)
    import routes.quant_agent as rq
    from services.elfo_context import AskGuard as G
    rq._elfo_guard = G(per_minute=1000, ttl_s=0)
    for i in range(50):
        r = app.post("/api/quant-agent/elfo-ask",
                     json={"question": f"Perché REDUCE su AAA? ({i})"})
        assert r.status_code == 200
        ev = _sse(r)
        assert ev[-1]["type"] == "done"
        assert ev[-2]["type"] == "grounding" and "98765,43" in \
            ev[-2]["unverified"]
    assert _db_hashes(env) == before
    assert _sha(JOURNAL) == j0
    audit = (tmp_path / env["cfg"].storage.advisor_audit).read_text()
    lines = [json.loads(x) for x in audit.splitlines()]
    assert len(lines) == 50
    assert "text" not in lines[0] and lines[0]["answer_sha256"]
    assert "98765" not in audit


def test_rate_limit_and_cache(app):
    import routes.quant_agent as rq
    rq._elfo_guard = AskGuard(per_minute=3, ttl_s=600)
    codes = [app.post("/api/quant-agent/elfo-ask",
                      json={"question": "Perché REDUCE su BBB?"}).status_code
             for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert len(rq._elfo_guard.cache) == 1        # same question and context


def test_guard_token_bucket_refills():
    t = [0.0]
    g = AskGuard(per_minute=2, ttl_s=10, clock=lambda: t[0])
    assert g.allow() and g.allow() and not g.allow()
    t[0] = 30.0
    assert g.allow() and not g.allow()
    k = g.key("q", {"a": 1})
    g.put(k, [{"type": "done"}])
    assert g.get(k) == [{"type": "done"}]
    t[0] = 41.0
    assert g.get(k) is None


# ── review actions and route contracts ───────────────────────────────────
def test_review_action_route(env, app):
    items = app.get("/api/agent/review-queue").json()
    assert items and all(i["status"] == "expired" for i in items)
    r = app.post(f"/api/agent/review-queue/{items[0]['id']}/action",
                 json={"action": "accept", "note": "ok"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "expired"
    now = datetime.now(timezone.utc)
    session = str(now.astimezone(__import__("agent.nyse", fromlist=["NY"])
                                 .NY).date())
    iid = env["review"].emit_eod(session, [{
        "type": "elfo_divergence", "ticker": "AAA", "held": True,
        "magnitude": 1.2, "reason": "test", "detail": {}}], now=now)[0]
    r = app.post(f"/api/agent/review-queue/{iid}/action",
                 json={"action": "accept", "note": "va bene"})
    assert r.status_code == 200 and r.json()["status"] == "accepted"
    assert app.post(f"/api/agent/review-queue/{iid}/action",
                    json={"action": "reject"}).status_code == 409
    assert app.post(f"/api/agent/review-queue/{iid}/action",
                    json={"action": "delete"}).status_code == 422
    assert app.post("/api/agent/review-queue/nope/action",
                    json={"action": "accept"}).status_code == 404
    assert [a["action"] for a in env["review"].actions(iid)] == ["accept"]


def test_json_contract_of_the_v2_routes(env, app):
    ov = app.get("/api/agent/v2/overview").json()
    assert {"disclaimer", "heartbeat", "epoch", "last_eod", "last_pulse",
            "data", "halts", "global", "books", "pulse_today",
            "review"} <= set(ov)
    assert [b["book"] for b in ov["books"]] == ["C", "A", "B", "A0", "X",
                                                "H"]
    assert "anonymization" not in (ov["epoch"] or {})
    uni = app.get("/api/agent/v2/universe").json()
    assert uni["as_of"] == env["days"][-1] and len(uni["rows"]) == 12
    row = uni["rows"][0]
    assert {"ticker", "weights", "features", "stance", "held", "exits",
            "attention", "focus", "review", "w_a", "w_b"} <= set(row)
    nav = app.get("/api/agent/v2/nav").json()
    assert set(nav) == {"C", "A", "B", "A0", "X", "H"}
    q = app.get("/api/agent/review-queue?status=expired").json()
    assert q and {"id", "type", "ticker", "priority", "terms", "reason",
                  "status", "expires_utc"} <= set(q[0])
    assert q == sorted(q, key=lambda i: (-i["priority"], i["ticker"] or "",
                                         i["type"], i["session"]))
    ex = app.get("/api/agent/assets/AAA/explain").json()
    assert {"ticker", "as_of", "features", "waterfall", "exits",
            "decisions_B", "pulse_events", "review", "exit_history",
            "prices"} <= set(ex)
    assert app.get("/api/agent/assets/ZZZ/explain").status_code == 404
    assert app.get("/api/agent/assets/AAA/explain?book=Q").status_code == \
        404
    pu = app.get("/api/agent/pulse").json()
    assert {"events", "runs", "calibration"} <= set(pu) and pu["events"]
    exits = app.get("/api/agent/exits?book=B").json()
    assert {"as_of", "levels"} <= set(exits)
    assert app.get("/api/agent/exits?book=Z").status_code == 404
    meta = app.get("/api/agent/meta").json()
    assert meta["thresholds"]["directional"] == {"none": 0.02,
                                                 "weak": 0.05,
                                                 "moderate": 0.10}
    assert meta["thresholds"]["exits"]["k_s"] == 2.5
    assert meta["thresholds"]["pulse"]["z_star"] == 3.0
    assert meta["disclaimer"].startswith("Sistema di ricerca")


def test_halt_of_a_v2_book(env, app):
    r = app.post("/api/agent/halt", json={"book": "X", "confirm": "HALT",
                                          "epoch": "v2"})
    assert r.status_code == 200 and r.json() == {"book": "X",
                                                 "halted": True,
                                                 "epoch": "v2"}
    assert env["deps"].ledger.is_halted("X")
    assert app.post("/api/agent/halt", json={
        "book": "Q", "confirm": "HALT", "epoch": "v2"}).status_code == 404
    assert app.post("/api/agent/halt", json={
        "book": "X", "confirm": "halt", "epoch": "v2"}).status_code == 400
    env["deps"].ledger.rearm("X")                     # CLI only in real life


def test_glossary_excerpt_cites_the_asset_features(env):
    from services.elfo_context import cited_names
    ctx = build_context("REDUCE su AAA?", env["cfg"], env["paths"])
    assert "glossary" not in ctx["truncated"]
    g = ctx["glossary"]
    assert {"S_H", "VOL_H", "ILLIQ"} <= set(g)
    assert set(g) <= cited_names(ctx)
    assert all(set(e) == {"label", "what"} and e["what"] for e in g.values())
    assert ctx["estimated_tokens"] <= env["cfg"].advisor.max_context_tokens
