"""
agent/eval/runner_v2.py — Elfo v2 evaluation suite (blueprint v2 §4.3).
================================================================================
    cd backend
    ../venv/bin/python -m agent.eval.runner_v2 --backend mock    # CI
    ../venv/bin/python -m agent.eval.runner_v2 --backend ollama  # real model

Measured on the TEST split only (40 global, 100 chunk scenarios), first
answer only (no repair). Thresholds (v1, plus the chunk invariance):
  schema validity 100% (both calls);
  hard rules >= 99% (global: P1, HALT, null evidence per scenario; chunk:
  P2, P3, ids, null evidence per asset decision);
  permutation invariance (3 id re-assignments per chunk) <= 2% of stances
  changed;
  monotonicity >= 95%: chunk, S_H rising (0.01, 0.03, 0.06, 0.12) with
  CUR_W = BASE_W never lowers the rank EXIT < REDUCE < HOLD = ACCEPT < ADD;
  global, MODE_STRESS rising (0.05, 0.25, 0.55, 0.8) never raises the gross
  multiplier;
  determinism 100% (20 scenarios x 10 repetitions per call type);
  chunk-assignment invariance <= 2%: the same asset (same features, same
  global decision) presented with different companions keeps its stance;
  latency: p95 per call <= 60 s; a full cycle with 100 assets (1 global +
  5 chunk calls, through run_governor_v2) <= 10 min.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from agent.anonymize import id_mapping, invert
from agent.eval.generator_v2 import (
    COST_BPS, DD_WARN, SEED, ChunkScenario, GlobalScenario,
    generate_chunks, generate_global, mixed, with_mode_stress, with_s_h,
)
from agent.governor import ElfoRequest, GovernorInputs, run_governor_v2
from agent.prompt import GlobalView, asset_messages_v2, global_messages_v2
from agent.schema import (
    asset_violations, build_assets_schema, build_global_schema,
    global_violations, raw_key_order_ok_v2, schema_errors,
)
from services.local_llm import LLMError

LLM_SEED = 20260928
THRESHOLDS = {"schema_validity": 1.0, "rule_compliance": 0.99,
              "permutation_change_max": 0.02, "monotonicity": 0.95,
              "determinism": 1.0, "chunk_invariance_max": 0.02,
              "latency_p95_s": 60.0, "cycle_s": 600.0}
RANK = {"EXIT": 0, "REDUCE": 1, "HOLD": 2, "ACCEPT": 2, "ADD": 3}
S_H_LEVELS = (0.01, 0.03, 0.06, 0.12)
MS_LEVELS = (0.05, 0.25, 0.55, 0.8)


def _generate(backend, msgs, schema) -> Dict[str, Any]:
    rec: Dict[str, Any] = {"raw": None, "parsed": None, "error": None,
                           "schema_ok": False, "latency_s": None}
    try:
        res = backend.generate_structured(msgs, schema, seed=LLM_SEED)
    except LLMError as exc:
        rec["error"] = repr(exc)
        return rec
    rec.update(raw=res.raw_text, latency_s=res.telemetry.get("latency_s"))
    if res.parsed is not None and not schema_errors(res.parsed, schema):
        rec.update(schema_ok=True, parsed=res.parsed)
    return rec


def call_global(backend, s: GlobalScenario) -> Dict[str, Any]:
    msgs = global_messages_v2(s.book, GlobalView(s.mode_stress, s.gap_z,
                                                 s.base_gross),
                              s.cross, DD_WARN)
    rec = _generate(backend, msgs, build_global_schema())
    rec["violations"] = global_violations(
        rec["parsed"], s.mode_stress, s.gap_z, s.book.dd_label) \
        if rec["schema_ok"] else []
    return rec


def call_chunk(backend, s: ChunkScenario, perm_seed: int = 0
               ) -> Dict[str, Any]:
    id_map = id_mapping(s.names, perm_seed, "A", 3)
    views = s.views(id_map)
    msgs = asset_messages_v2(views, s.regime, s.gm, COST_BPS)
    rec = _generate(backend, msgs, build_assets_schema([v.id for v in
                                                        views]))
    rec["violations"], rec["stances"] = [], {}
    if rec["schema_ok"]:
        feats = {id_map[n]: s.features[n] for n in s.names}
        rec["violations"] = asset_violations(rec["parsed"], feats)
        back = invert(id_map)
        rec["stances"] = {back[a["id"]]: a["stance"]
                          for a in rec["parsed"]["assets"]}
    return rec


def _p95(xs):
    xs = [x for x in xs if x is not None]
    return float(np.percentile(xs, 95)) if xs else None


def cycle_time(backend, n_assets: int = 100) -> float:
    """Wall time of run_governor_v2 on a 100-asset input (5 chunks)."""
    chunks = [c for c in generate_chunks() if c.split == "test"]
    names, feats, w_cur, w_a, cl = [], {}, {}, {}, {}
    for c in chunks[:n_assets // 20]:
        names += c.names
        feats.update(c.features)
        w_cur.update(c.w_cur)
        w_a.update(c.w_a)
        cl.update(c.clusters)
    g = generate_global()[2]
    inp = GovernorInputs("eval", names, id_mapping(names, 7, "A", 3), feats,
                         g.mode_stress, g.gap_z, cl, w_cur, w_a, g.book,
                         COST_BPS, DD_WARN)
    t0 = time.perf_counter()
    out = run_governor_v2(ElfoRequest(inp, {}), backend, seed=LLM_SEED)
    dt = time.perf_counter() - t0
    assert len(out.calls) >= 1 + n_assets // 20
    return dt


def run_suite(backend, seed: int = SEED, n_det: int = 20,
              n_rep: int = 10) -> Dict[str, Any]:
    t0 = time.perf_counter()
    gl = [s for s in generate_global(seed) if s.split == "test"]
    ch = [s for s in generate_chunks(seed) if s.split == "test"]
    g_recs = [call_global(backend, s) for s in gl]
    c_recs = [call_chunk(backend, s) for s in ch]
    # validity and rules
    g_valid = float(np.mean([r["schema_ok"] for r in g_recs]))
    c_valid = float(np.mean([r["schema_ok"] for r in c_recs]))
    g_ok = [r["schema_ok"] and not r["violations"] for r in g_recs]
    dec_ok = dec_tot = 0
    by_rule: Counter = Counter()
    for s, r in zip(ch, c_recs):
        dec_tot += len(s.names)
        bad = {v["scope"] for v in r["violations"]}
        for v in r["violations"]:
            by_rule[v["rule"]] += 1
        dec_ok += (len(s.names) - len(bad)) if r["schema_ok"] else 0
    for r in g_recs:
        for v in r["violations"]:
            by_rule["global:" + v["rule"]] += 1
    # permutation
    changed = compared = 0
    for s, r0 in zip(ch, c_recs):
        for p in (1, 2, 3):
            rp = call_chunk(backend, s, p)
            for a, st in r0["stances"].items():
                if a in rp["stances"]:
                    compared += 1
                    changed += int(rp["stances"][a] != st)
    # monotonicity
    pairs = okp = 0
    for s in ch:
        ranks = [RANK.get(call_chunk(backend, with_s_h(s, s.names[0], v))
                          ["stances"].get(s.names[0])) for v in S_H_LEVELS]
        for a, b in zip(ranks, ranks[1:]):
            pairs += 1
            okp += int(a is not None and b is not None and b >= a)
    g_pairs = g_okp = 0
    for s in gl:
        gms = []
        for ms in MS_LEVELS:
            r = call_global(backend, with_mode_stress(s, ms))
            gms.append(r["parsed"]["global"]["gross_multiplier"]
                       if r["schema_ok"] else None)
        for a, b in zip(gms, gms[1:]):
            g_pairs += 1
            g_okp += int(a is not None and b is not None and b <= a)
    # determinism
    det_c = sum(int(len({call_chunk(backend, s)["raw"]
                         for _ in range(n_rep)}) == 1) for s in ch[:n_det])
    det_g = sum(int(len({call_global(backend, s)["raw"]
                         for _ in range(n_rep)}) == 1) for s in gl[:n_det])
    # chunk-assignment invariance
    inv_changed = inv_compared = 0
    for a, b in zip(ch, ch[1:] + ch[:1]):
        r0 = call_chunk(backend, a)
        rm = call_chunk(backend, mixed(a, b), perm_seed=5)
        for n in a.names[:10]:
            if n in r0["stances"] and n in rm["stances"]:
                inv_compared += 1
                inv_changed += int(r0["stances"][n] != rm["stances"][n])
    lat = [r["latency_s"] for r in g_recs + c_recs]
    m = {
        "backend": getattr(backend, "fingerprint", lambda: "?")(),
        "n_test_global": len(gl), "n_test_chunk": len(ch),
        "schema_validity_global": g_valid, "schema_validity_chunk": c_valid,
        "schema_validity": min(g_valid, c_valid),
        "rule_compliance_global": float(np.mean(g_ok)),
        "rule_compliance_chunk": dec_ok / dec_tot if dec_tot else 0.0,
        "violations_by_rule": dict(by_rule),
        "permutation_change": changed / compared if compared else None,
        "monotonicity_chunk": okp / pairs if pairs else None,
        "monotonicity_global": g_okp / g_pairs if g_pairs else None,
        "determinism_chunk": det_c / n_det, "determinism_global":
            det_g / min(n_det, len(gl)),
        "chunk_invariance_change": (inv_changed / inv_compared
                                    if inv_compared else None),
        "latency_p95_s": _p95(lat),
        "cycle_100_assets_s": cycle_time(backend),
        "raw_key_order_ok": float(np.mean(
            [raw_key_order_ok_v2(r["raw"], "global") for r in g_recs
             if r["raw"]] + [raw_key_order_ok_v2(r["raw"], "assets")
                             for r in c_recs if r["raw"]])),
        "stance_distribution": dict(Counter(
            st for r in c_recs for st in r["stances"].values())),
        "regime_distribution": dict(Counter(
            r["parsed"]["global"]["regime"] for r in g_recs
            if r["schema_ok"])),
        "errors": [r["error"] for r in g_recs + c_recs if r["error"]][:5],
        "seconds": time.perf_counter() - t0,
    }
    m["rule_compliance"] = min(m["rule_compliance_global"],
                               m["rule_compliance_chunk"])
    m["monotonicity"] = min(m["monotonicity_chunk"] or 0.0,
                            m["monotonicity_global"] or 0.0)
    m["determinism"] = min(m["determinism_chunk"], m["determinism_global"])
    m["passes"] = passes(m)
    return m


def passes(m: Dict[str, Any]) -> Dict[str, bool]:
    t = THRESHOLDS
    lat = m["latency_p95_s"]
    return {
        "schema_validity": m["schema_validity"] >= t["schema_validity"],
        "rule_compliance": m["rule_compliance"] >= t["rule_compliance"],
        "permutation": (m["permutation_change"] is not None and
                        m["permutation_change"]
                        <= t["permutation_change_max"]),
        "monotonicity": m["monotonicity"] >= t["monotonicity"],
        "determinism": m["determinism"] >= t["determinism"],
        "chunk_invariance": (m["chunk_invariance_change"] is not None and
                             m["chunk_invariance_change"]
                             <= t["chunk_invariance_max"]),
        "latency": lat is not None and lat <= t["latency_p95_s"],
        "cycle": m["cycle_100_assets_s"] <= t["cycle_s"],
    }


def report_markdown(m: Dict[str, Any], title: str) -> str:
    rows = [
        ("Validità dello schema, chiamata globale",
         m["schema_validity_global"], "100%"),
        ("Validità dello schema, chunk", m["schema_validity_chunk"], "100%"),
        ("Regole rigide, globale (per scenario)",
         m["rule_compliance_global"], "≥ 99%"),
        ("Regole rigide, chunk (per decisione)", m["rule_compliance_chunk"],
         "≥ 99%"),
        ("Stance cambiate da permutazione", m["permutation_change"],
         "≤ 2%"),
        ("Monotonia, chunk (S_H crescente)", m["monotonicity_chunk"],
         "≥ 95%"),
        ("Monotonia, globale (MODE_STRESS crescente)",
         m["monotonicity_global"], "≥ 95%"),
        ("Determinismo, chunk (20 × 10)", m["determinism_chunk"], "100%"),
        ("Determinismo, globale (20 × 10)", m["determinism_global"],
         "100%"),
        ("Invarianza per assegnazione ai chunk",
         m["chunk_invariance_change"], "≤ 2%"),
        ("Latenza p95 per chiamata (s)", m["latency_p95_s"], "≤ 60"),
        ("Ciclo LLM completo, 100 asset (s)", m["cycle_100_assets_s"],
         "≤ 600"),
        ("Ordine delle chiavi = schema", m["raw_key_order_ok"],
         "riportato"),
    ]
    lines = [f"## {title}", "",
             f"Backend: `{m['backend']}` · scenari di test: "
             f"{m['n_test_global']} globali, {m['n_test_chunk']} a chunk · "
             f"{m['seconds']:.1f} s", "",
             "| Metrica | Valore | Soglia |", "|---|---|---|"]
    for name, val, thr in rows:
        v = "—" if val is None else (f"{val:.4f}" if isinstance(
            val, float) else str(val))
        lines.append(f"| {name} | {v} | {thr} |")
    lines += ["", f"Esiti: `{json.dumps(m['passes'])}`",
              "Violazioni per regola: "
              f"`{json.dumps(m['violations_by_rule'])}`",
              f"Stance: `{json.dumps(m['stance_distribution'])}`",
              f"Regimi: `{json.dumps(m['regime_distribution'])}`", ""]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--backend", choices=("mock", "ollama"), default="mock")
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    if args.backend == "mock":
        from agent.eval.mock_backend import RuleBasedBackendV2
        backend = RuleBasedBackendV2()
        title = "Backend mock basato su regole (verifica della macchina)"
    else:
        from services.local_llm import default_backend
        backend = default_backend()
        backend.preload()
        title = "Modello reale elfo-qwen2.5-14b"
    m = run_suite(backend)
    md = report_markdown(m, title)
    if args.out:
        Path(args.out).write_text(md)
    if args.json:
        Path(args.json).write_text(json.dumps(m, indent=2, default=str))
    print(md)
    print(json.dumps(m["passes"]))


if __name__ == "__main__":
    main()
