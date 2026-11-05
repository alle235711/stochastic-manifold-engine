"""
Elfo DSS v2, Phase 4 — prompts, governor and evaluation of the Elfo v2:
  the two prompts are the v1 text verbatim except the documented lines;
  per-call schemas with an enum of the call's ids;
  governor: one global call, ceil(N_eligible / 20) chunk calls formed in
  anonymous-id order, excluded assets as deterministic overrides, fallbacks
  (global failure -> NEUTRAL, gross 1, HOLD; chunk failure -> HOLD for the
  chunk only), one repair attempt, the prompt never contains a ticker;
  the evaluation machinery with the rule-based mock meets every threshold
  (the real model is marked `ollama`).
"""

import json
import math

import pytest

from agent.anonymize import id_mapping
from agent.eval.generator_v2 import generate_chunks, generate_global
from agent.eval.mock_backend import RuleBasedBackendV2
from agent.eval.runner_v2 import THRESHOLDS, run_suite
from agent.governor import ElfoRequest, GovernorInputs, run_governor_v2
from agent.prompt import PROMPT_PATH, PROMPT_V2_PATHS
from agent.schema import build_assets_schema, build_global_schema
from services.local_llm import LLMResult, LLMUnavailable

V1 = PROMPT_PATH.read_text().splitlines()
# lines of the v2 prompts that are not v1 lines (spec §4.1 + documented)
NEW_GLOBAL = {
    "[STATIC — identical on every call · elfo_global v2]",
    "Decide one global regime and one gross multiplier for this cycle. A",
    "separate step will decide per-asset stances using your decision as a",
    "fixed input. A deterministic risk gate enforces every hard limit after "
    "you.",
    "Cross-sectional summary (counts over the eligible universe)",
    "  N_ASSETS, N_EXCLUDED (protective exit or cooldown),",
    "  S_H by label and sign, S_C non-null count,",
    "  RV_ALARM fraction, LZ_EXP high fraction.",
    "Return only JSON matching the provided schema. For the global block,",
    "write evidence first, then reason_code, then the decision.",
}
NEW_ASSETS = {
    "[STATIC — identical on every call · elfo_assets v2]",
    "The global regime and gross multiplier have already been decided and "
    "are",
    "given below as fixed facts. Choose one stance per asset in the table.",
    "Return only JSON matching the provided schema. For each asset, write",
    "evidence first, then reason_code, then the decision.",
    "GLOBAL DECISION (fixed): REGIME={{REGIME}} GROSS_MULTIPLIER={{GM}}",
}


def _extra_lines(path):
    lines = path.read_text().splitlines()
    return [ln for ln in lines if ln not in V1 and not ln.startswith(
        "CROSS_SECTION:")]


def test_prompts_are_v1_verbatim_except_the_documented_lines():
    assert set(_extra_lines(PROMPT_V2_PATHS["global"])) <= NEW_GLOBAL
    assert set(_extra_lines(PROMPT_V2_PATHS["assets"])) <= NEW_ASSETS
    g = PROMPT_V2_PATHS["global"].read_text()
    a = PROMPT_V2_PATHS["assets"].read_text()
    assert "P1 Capital preservation" in g and "P2 Asymmetry" not in g
    assert "P2 Asymmetry" in a and "P3 ADD requires" in a and \
        "P4 Weak evidence" in a and "P1 Capital" not in a
    assert "STANCES (relative to BASE_W)" in a and "STANCES" not in g
    assert "GROSS_MULTIPLIER in {0, 0.25" in g and \
        "GROSS_MULTIPLIER in {0, 0.25" not in a
    assert '"summary"' in g and '"summary"' not in a


def test_schemas_are_generated_per_call():
    s = build_assets_schema(["A003", "A001"])
    items = s["properties"]["assets"]
    assert items["minItems"] == items["maxItems"] == 2
    assert items["items"]["properties"]["id"]["enum"] == ["A001", "A003"]
    g = build_global_schema()
    assert set(g["properties"]) == {"global", "summary"}
    assert g["properties"]["global"]["properties"]["gross_multiplier"][
        "enum"] == [0, 0.25, 0.5, 0.75, 1]


def _inputs(n=45, seed=3):
    chunks = [c for c in generate_chunks()][:math.ceil(n / 20)]
    names, feats, cur, wa, cl = [], {}, {}, {}, {}
    for c in chunks:
        names += c.names
        feats.update(c.features)
        cur.update(c.w_cur)
        wa.update(c.w_a)
        cl.update(c.clusters)
    names = names[:n]
    g = generate_global()[0]
    return GovernorInputs("t", names, id_mapping(names, seed, "A", 3),
                          feats, g.mode_stress, g.gap_z, cl, cur, wa, g.book,
                          58.0, 0.10)


class Recorder(RuleBasedBackendV2):
    """Mock that records prompts and can fail selected calls."""

    def __init__(self, fail=(), invalid_once=()):
        super().__init__()
        self.prompts = []
        self.fail = set(fail)
        self.invalid_once = set(invalid_once)

    def generate_structured(self, messages, json_schema, **kw):
        user = messages[1]["content"]
        kind = "chunk" if "GLOBAL DECISION" in user else "global"
        n = len(self.prompts)
        self.prompts.append((kind, messages))
        if n in self.fail:
            raise LLMUnavailable("down")
        res = super().generate_structured(messages, json_schema, **kw)
        if n in self.invalid_once:
            return LLMResult("{}", {}, res.telemetry)
        return res


def test_governor_calls_global_then_chunks_in_id_order():
    inp = _inputs(45)
    excluded = {inp.tickers[0]: "protective_exit",
                inp.tickers[1]: "cooldown"}
    rec = Recorder()
    out = run_governor_v2(ElfoRequest(inp, excluded), rec, seed=1)
    kinds = [k for k, _m in rec.prompts]
    assert kinds == ["global", "chunk", "chunk", "chunk"]   # ceil(43/20)
    elig = sorted(inp.id_map[t] for t in inp.tickers if t not in excluded)
    seen = []
    for k, m in rec.prompts[1:]:
        rows = [ln.split("|")[0] for ln in m[1]["content"].splitlines()
                if ln[:1] == "A" and ln[1:4].isdigit()]
        seen += rows
        assert len(rows) <= 20
    assert seen == elig
    assert out.ok and out.fallback is None
    for t, k in excluded.items():
        assert out.stances[t] == {"stance": "OVERRIDE", "reason_code": k,
                                  "evidence": [], "source": "override"}
    assert all(out.stances[t]["source"] == "elfo" for t in inp.tickers
               if t not in excluded)
    fixed = rec.prompts[1][1][1]["content"].splitlines()[1]
    assert fixed.startswith("GLOBAL DECISION (fixed): REGIME=")
    for _k, m in rec.prompts:                     # anonymity
        text = json.dumps(m)
        assert not any(t in text for t in inp.tickers)


def test_global_failure_falls_back_to_neutral_hold():
    inp = _inputs(30)
    out = run_governor_v2(ElfoRequest(inp, {inp.tickers[2]: "cooldown"}),
                          Recorder(fail={0}), seed=1)
    assert not out.ok and out.fallback.startswith("global:")
    assert out.g == 1.0 and out.global_decision["regime"] == "NEUTRAL"
    assert {out.stances[t]["stance"] for t in inp.tickers
            if t != inp.tickers[2]} == {"HOLD"}
    assert out.stances[inp.tickers[2]]["stance"] == "OVERRIDE"


def test_chunk_failure_holds_that_chunk_only():
    inp = _inputs(45)
    out = run_governor_v2(ElfoRequest(inp, {}), Recorder(fail={2}), seed=1)
    assert out.fallback == "chunks:c02"
    back = {v: k for k, v in inp.id_map.items()}
    ids = sorted(inp.id_map.values())
    held = {back[i] for i in ids[20:40]}
    assert all(out.stances[t]["stance"] == "HOLD" for t in held)
    assert all(out.stances[t]["source"] == "elfo" for t in inp.tickers
               if t not in held)


def test_one_repair_attempt_then_valid():
    inp = _inputs(10)
    rec = Recorder(invalid_once={1})
    out = run_governor_v2(ElfoRequest(inp, {}), rec, seed=1)
    assert out.ok
    c1 = [c for c in out.calls if c["call"] == "c01"]
    assert [c["attempt"] for c in c1] == [1, 2]
    assert not c1[0]["valid"] and c1[1]["valid"]
    assert "invalid" in rec.prompts[2][1][-1]["content"]


def test_evaluation_machinery_with_the_mock_meets_every_threshold():
    m = run_suite(RuleBasedBackendV2(), n_det=5, n_rep=3)
    assert all(m["passes"].values()), m["passes"]
    assert m["n_test_global"] == 40 and m["n_test_chunk"] == 100
    assert m["chunk_invariance_change"] <= \
        THRESHOLDS["chunk_invariance_max"]


@pytest.mark.ollama
def test_real_model_meets_the_v2_thresholds():
    from services.local_llm import default_backend
    backend = default_backend()
    backend.preload()
    m = run_suite(backend)
    assert all(m["passes"].values()), m["passes"]


def test_cycle_with_the_v2_governor_records_every_call(tmp_path):
    from agent.cycle_v2 import run_cycle_v2
    from agent.governor import elfo_v2
    from agent_v2_helpers import MemoryReview, make_deps_v2
    syms = [f"T{i:02d}" for i in range(45)]
    review = MemoryReview()
    deps, sessions, _c = make_deps_v2(tmp_path, symbols=syms, n_days=1000,
                                      review=review)
    deps.elfo = elfo_v2(RuleBasedBackendV2(), deps.cfg)
    d = sessions[-2]
    out = run_cycle_v2(deps, d)
    assert out["status"] == "done"
    books = {c["book"] for c in deps.ledger._all(
        "SELECT DISTINCT book FROM llm_calls")}
    assert books == {"B:global", "B:c01", "B:c02", "B:c03"}
    det = json.loads(deps.ledger.cycle(d, "B")["detail"])
    assert det["fallback"] is None and det["elfo_summary"]
    assert set(det["stances"]) == set(syms)
    div = [it for it in review.items[d] if it["type"] == "elfo_divergence"]
    assert {it["ticker"] for it in div} == set(out["divergent"])
    for it in div:
        assert it["magnitude"] >= 1.0 and it["detail"]["stance"] != "ACCEPT"


def test_frozen_protocol_matches_the_artefacts():
    from agent.config import (
        BACKEND_DIR, epoch_config_hash, file_sha256, load_config_v2,
        pending_parameters,
    )
    from agent.protocol import PROTOCOL_PATH, load_protocol_v2
    cfg = load_config_v2()
    p = load_protocol_v2(cfg)
    # current protocol: v4 (docs/agent_v2/PROTOCOL_V4_DESIGN.md)
    assert p["frozen"] is True and p["version"] == 4
    assert not pending_parameters(cfg)
    h = p["hashes"]
    # the pin is an operational step (`--v2 --repin-model`, committed after
    # the protocol): the registered hash is the one with a null pin
    unpinned = cfg.model_copy(update={"llm": cfg.llm.model_copy(
        update={"pinned_fingerprint": None})})
    assert h["config"] == h["config_pre_pin"] == epoch_config_hash(unpinned)
    assert h["universe"] == cfg.universe.sha256
    assert h["prompt_global"] == file_sha256(PROMPT_V2_PATHS["global"])
    assert h["prompt_assets"] == file_sha256(PROMPT_V2_PATHS["assets"])
    assert h["modelfile"] == file_sha256(BACKEND_DIR / cfg.llm.modelfile)
    assert set(p["books"]) == {"C", "A", "B", "A0", "X", "H"}
    assert all(p["eval_v2"]["passes"].values())
    # chain v4 -> v3 -> v2 -> v1, each file byte-identical to what it
    # superseded (v3 is never edited)
    v3_path = BACKEND_DIR / "agent/protocol/elfo_protocol_v3.json"
    v2_path = BACKEND_DIR / "agent/protocol/elfo_protocol_v2.json"
    assert p["supersedes"]["version"] == 3
    assert p["supersedes"]["sha256"] == file_sha256(v3_path) == \
        "0537a54422cb85cabd734f568eb9dc473fa3a7b0d57de218242c36d2c0718d0a"
    v3 = json.loads(v3_path.read_text())
    assert v3["frozen"] is True and v3["version"] == 3
    assert v3["supersedes"]["sha256"] == file_sha256(v2_path) == \
        "ffc74339adbf0e161296a32b0d9440a6012c5c1db13c21cb00c5d266867bb061"
    v2 = json.loads(v2_path.read_text())
    assert v2["frozen"] is True and v2["version"] == 2
    assert v2["supersedes"]["sha256"] == file_sha256(PROTOCOL_PATH) == \
        "51e32ab0cacbea5e461832543c6489beb8669731ee0051c37ec609be49b95023"
    # an amendment may change the config hash only, never the design
    same = ("books", "start", "returns", "secondary_endpoints", "windows",
            "eval_v2", "invariants")
    assert all(p[k] == v2[k] == v3[k] for k in same)
    pe = {k: v for k, v in p["primary_endpoint"].items()
          if k not in ("id", "unchanged_from_v3", "window_note")}
    assert pe == v3["primary_endpoint"] == v2["primary_endpoint"]
    unchanged = ("universe", "prompt_global", "prompt_assets", "modelfile")
    assert {k: h[k] for k in unchanged} == {k: v3["hashes"][k]
                                            for k in unchanged}
    assert p["model"]["fingerprint"] is None
    n3 = len(v3["amendment_log"])
    assert p["amendment_log"][:n3] == v3["amendment_log"]
    # v4 entry + pre-epoch amendments (2026-11-05: S-TIMING), still v4
    assert len(p["amendment_log"]) > n3
    assert all(e["version"] == 4 for e in p["amendment_log"][n3:])
    assert p["analysis"]["no_success_threshold"] is True
