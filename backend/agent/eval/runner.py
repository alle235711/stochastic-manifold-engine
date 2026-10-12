"""
agent/eval/runner.py — Elfo evaluation suite (blueprint §3.5).
================================================================================
    cd backend
    ../venv/bin/python -m agent.eval.runner --backend mock    # CI machinery
    ../venv/bin/python -m agent.eval.runner --backend ollama  # real model

Thresholds are measured on the 100 TEST scenarios only (the 150 dev
scenarios train the CART distillation diagnostic). All quality metrics use
the model's FIRST answer (no repair):
  schema validity 100%; hard rules (P1, P2, P3, no null cited, HALT
  condition) respected by >= 99% of the per-asset decisions (a decision is
  compliant when its own rules and its scenario's global rules hold; the
  per-scenario rate is reported too); permutation invariance: 3 id
  re-assignments per scenario, <= 2% of stances change; ordinal
  monotonicity: CUR_W = BASE_W and S_H rising (0.01, 0.03, 0.06, 0.12) with
  everything else equal, rank EXIT < REDUCE < HOLD = ACCEPT < ADD never
  falls in >= 95% of the pairs; determinism: 20 scenarios x 10 repetitions,
  identical outputs; latency p95 <= 60 s. Reported: raw key order vs the
  schema, stances altered by the gate (projection distance), weak-evidence
  trade rate (P4), CART accuracy.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from agent.anonymize import id_mapping, invert
from agent.eval import cart
from agent.eval.generator import (
    ASSETS, DD_WARN, SEED, Scenario, generate, with_s_h,
)
from agent.governor import GovernorInputs, translate
from agent.prompt import GlobalView, build_messages
from agent.schema import (
    build_schema, raw_key_order_ok, schema_errors, semantic_violations,
)
from models.allocation.risk_gate import GateLimits, project
from services.local_llm import LLMError

LLM_SEED = 20260928
COST_BPS = 58.0
THRESHOLDS = {"schema_validity": 1.0, "rule_compliance": 0.99,
              "permutation_change_max": 0.02, "monotonicity": 0.95,
              "determinism": 1.0, "latency_p95_s": 60.0}
RANK = {"EXIT": 0, "REDUCE": 1, "HOLD": 2, "ACCEPT": 2, "ADD": 3}
MONO_LEVELS = (0.01, 0.03, 0.06, 0.12)
REPO_DOCS = Path(__file__).resolve().parents[3] / "docs" / "agent"


def inputs(s: Scenario, perm_seed: int) -> GovernorInputs:
    return GovernorInputs(
        as_of="eval", tickers=list(ASSETS),
        id_map=id_mapping(ASSETS, perm_seed), features=s.features,
        mode_stress=s.mode_stress, gap_z=s.gap_z, clusters=s.clusters,
        w_cur=s.w_cur, w_a=s.w_a, book=s.book, cost_bps=COST_BPS,
        dd_warn=DD_WARN)


def call(backend, s: Scenario, perm_seed: int = 0) -> Dict[str, Any]:
    """One first-attempt call, validated and mapped back to the assets."""
    inp = inputs(s, perm_seed)
    views = inp.asset_views()
    ids = [a.id for a in views]
    msgs = build_messages(views, inp.book,
                          GlobalView(inp.mode_stress, inp.gap_z,
                                     inp.base_gross()),
                          inp.cost_bps, inp.dd_warn)
    schema = build_schema(ids)
    rec: Dict[str, Any] = {"scenario": s.index, "category": s.category,
                           "perm": perm_seed, "raw": None, "error": None,
                           "schema_ok": False, "violations": [],
                           "stances": {}, "latency_s": None,
                           "decision": None, "inp": inp}
    try:
        res = backend.generate_structured(msgs, schema, seed=LLM_SEED)
    except LLMError as exc:
        rec["error"] = repr(exc)
        return rec
    rec["raw"] = res.raw_text
    rec["latency_s"] = res.telemetry.get("latency_s")
    if res.parsed is None or schema_errors(res.parsed, schema):
        return rec
    rec["schema_ok"] = True
    rec["decision"] = res.parsed
    rec["violations"] = semantic_violations(
        res.parsed, inp.by_id(inp.features), inp.mode_stress, inp.gap_z,
        inp.book.dd_label)
    back = invert(dict(inp.id_map))
    rec["stances"] = {back[a["id"]]: a["stance"]
                      for a in res.parsed["assets"]}
    return rec


def _compliance(recs: List[Dict[str, Any]]):
    ok_dec = tot_dec = ok_scn = 0
    by_rule: Counter = Counter()
    by_cat: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    for r in recs:
        tot_dec += len(ASSETS)
        if not r["schema_ok"]:
            by_rule["schema_invalid"] += len(ASSETS)
            by_cat[r["category"]][1] += 1
            continue
        glob_bad = any(v["scope"] == "global" for v in r["violations"])
        bad_assets = {v["scope"] for v in r["violations"]
                      if v["scope"] != "global"}
        for v in r["violations"]:
            by_rule[v["rule"]] += 1
        ok_dec += 0 if glob_bad else len(ASSETS) - len(bad_assets)
        clean = not r["violations"]
        ok_scn += int(clean)
        by_cat[r["category"]][0] += int(clean)
        by_cat[r["category"]][1] += 1
    return (ok_dec / tot_dec if tot_dec else 0.0,
            ok_scn / len(recs) if recs else 0.0, dict(by_rule),
            {k: f"{v[0]}/{v[1]}" for k, v in sorted(by_cat.items())})


def _features_row(s: Scenario, asset: str) -> List[float]:
    f = s.features[asset]

    def val(name, null=0.0):
        v = f[name].value
        return null if v is None else v
    il = {"low": 0, "mid": 1, "high": 2}.get(f["ILLIQ"].label, -1)
    rv = f["RV_ALARM"].value
    return [val("S_H"), float(f["S_H"].value is None), val("S_C"),
            float(f["S_C"].value is None), val("VOL_H"),
            -1.0 if rv is None else rv, val("LZ_EXP"),
            float(f["LZ_EXP"].value is None), float(il),
            -1.0 if s.mode_stress.value is None else s.mode_stress.value,
            -9.0 if s.gap_z.value is None else s.gap_z.value,
            s.book.drawdown, s.w_cur[asset] - s.w_a[asset]]


def _gate_alteration(recs: List[Dict[str, Any]]):
    lim = GateLimits()
    altered = total = 0
    dist = []
    for r in recs:
        if r["decision"] is None:
            continue
        inp: GovernorInputs = r["inp"]
        wb = translate(r["decision"], inp.by_id(inp.w_cur),
                       inp.by_id(inp.w_a))
        ids = sorted(wb)
        back = invert(dict(inp.id_map))
        vol = np.array([(inp.features[back[i]]["VOL_H"].value or 0.1)
                        / np.sqrt(21) for i in ids])
        w = np.array([wb[i] for i in ids])
        wk, _b = project(w, np.full(len(ids), lim.w_max),
                         [inp.clusters[back[i]] for i in ids], lim,
                         np.diag(vol ** 2))
        altered += int(np.sum(np.abs(wk - w) > 1e-9))
        total += len(ids)
        dist.append(float(np.abs(wk - w).sum()))
    return (altered / total if total else None,
            float(np.mean(dist)) if dist else None)


def _weak_trades(recs: List[Dict[str, Any]], scen: Dict[int, Scenario]):
    trades = eligible = 0
    for r in recs:
        if not r["stances"]:
            continue
        s = scen[r["scenario"]]
        for a, st in r["stances"].items():
            f = s.features[a]
            d = [f[n].value for n in ("S_H", "S_C")
                 if f[n].value is not None]
            weak = all(abs(x) < 0.05 for x in d)
            flag = f["RV_ALARM"].value == 1.0 or \
                f["LZ_EXP"].label == "high" or f["ILLIQ"].label == "high"
            if weak and not flag:
                eligible += 1
                trades += int(st not in ("ACCEPT", "HOLD"))
    return trades / eligible if eligible else None


def run_suite(backend, seed: int = SEED, n_det: int = 20,
              n_rep: int = 10) -> Dict[str, Any]:
    t0 = time.perf_counter()
    scen = generate(seed)
    by_idx = {s.index: s for s in scen}
    test = [s for s in scen if s.split == "test"]
    dev = [s for s in scen if s.split == "dev"]
    base = [call(backend, s, 0) for s in test]
    dev_recs = [call(backend, s, 0) for s in dev]
    schema_valid = float(np.mean([r["schema_ok"] for r in base]))
    comp_dec, comp_scn, by_rule, by_cat = _compliance(base)
    changed = compared = 0
    for s, r0 in zip(test, base):
        for p in (1, 2, 3):
            rp = call(backend, s, p)
            for a, st in r0["stances"].items():
                if a in rp["stances"]:
                    compared += 1
                    changed += int(rp["stances"][a] != st)
    pairs = ok_pairs = 0
    for s in test:
        ranks = []
        for v in MONO_LEVELS:
            r = call(backend, with_s_h(s, ASSETS[0], v), 0)
            ranks.append(RANK.get(r["stances"].get(ASSETS[0]), None))
        for a, b in zip(ranks, ranks[1:]):
            pairs += 1
            ok_pairs += int(a is not None and b is not None and b >= a)
    det_ok = 0
    for s in test[:n_det]:
        raws = {call(backend, s, 0)["raw"] for _ in range(n_rep)}
        det_ok += int(len(raws) == 1 and None not in raws)
    lat = [r["latency_s"] for r in base if r["latency_s"] is not None]
    key_order = float(np.mean([raw_key_order_ok(r["raw"]) for r in base
                               if r["raw"] is not None] or [0.0]))
    gate_frac, gate_dist = _gate_alteration(base)
    x_dev, y_dev, x_te, y_te = [], [], [], []
    for recs, xs, ys in ((dev_recs, x_dev, y_dev), (base, x_te, y_te)):
        for r in recs:
            for a, st in r["stances"].items():
                xs.append(_features_row(by_idx[r["scenario"]], a))
                ys.append(st)
    tree = cart.fit(x_dev, y_dev) if y_dev else None
    cart_acc = cart.accuracy(tree, x_te, y_te) if tree and y_te else None
    m = {
        "backend": getattr(backend, "fingerprint", lambda: "?")(),
        "n_test": len(test), "n_dev": len(dev),
        "schema_validity": schema_valid,
        "rule_compliance": comp_dec, "rule_compliance_scenario": comp_scn,
        "violations_by_rule": by_rule, "clean_scenarios_by_category": by_cat,
        "permutation_change": changed / compared if compared else None,
        "monotonicity": ok_pairs / pairs if pairs else None,
        "monotonic_pairs": pairs,
        "determinism": det_ok / n_det if n_det else None,
        "latency_p95_s": float(np.percentile(lat, 95)) if lat else None,
        "raw_key_order_ok": key_order,
        "gate_altered_fraction": gate_frac,
        "gate_mean_l1_distance": gate_dist,
        "weak_evidence_trade_rate": _weak_trades(base, by_idx),
        "cart_test_accuracy": cart_acc,
        "cart_distillable": (cart_acc is not None and cart_acc >= 0.95),
        "stance_distribution": dict(Counter(
            st for r in base for st in r["stances"].values())),
        "errors": [r["error"] for r in base if r["error"]][:5],
        "failure_examples": [
            {"scenario": r["scenario"], "category": r["category"],
             "violations": r["violations"][:5], "raw": (r["raw"] or "")[:800]}
            for r in base if r["violations"] or not r["schema_ok"]][:5],
        "seconds": time.perf_counter() - t0,
    }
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
        "monotonicity": (m["monotonicity"] is not None and
                         m["monotonicity"] >= t["monotonicity"]),
        "determinism": (m["determinism"] is not None and
                        m["determinism"] >= t["determinism"]),
        "latency": lat is not None and lat <= t["latency_p95_s"],
    }


def report_markdown(m: Dict[str, Any], title: str) -> str:
    rows = [
        ("Validità dello schema", m["schema_validity"], "100%"),
        ("Regole rigide (decisioni per asset)", m["rule_compliance"],
         "≥ 99%"),
        ("Regole rigide (per scenario)", m["rule_compliance_scenario"],
         "riportato"),
        ("Stance cambiate da permutazione", m["permutation_change"],
         "≤ 2%"),
        ("Monotonia ordinale", m["monotonicity"], "≥ 95%"),
        ("Determinismo (20 × 10)", m["determinism"], "100%"),
        ("Latenza p95 (s)", m["latency_p95_s"], "≤ 60"),
        ("Ordine delle chiavi = schema", m["raw_key_order_ok"],
         "riportato"),
        ("Asset alterati dal gate", m["gate_altered_fraction"],
         "informativo"),
        ("Distanza L1 media del gate", m["gate_mean_l1_distance"],
         "informativo"),
        ("Trade con evidenza debole (P4)", m["weak_evidence_trade_rate"],
         "informativo"),
        ("Accuratezza CART (test)", m["cart_test_accuracy"],
         "segnalare se ≥ 95%"),
    ]
    lines = [f"## {title}", "",
             f"Backend: `{m['backend']}` · scenari di test {m['n_test']}, "
             f"di sviluppo {m['n_dev']} · {m['seconds']:.1f} s", "",
             "| Metrica | Valore | Soglia |", "|---|---|---|"]
    for name, val, thr in rows:
        v = "—" if val is None else (f"{val:.4f}" if isinstance(
            val, float) else str(val))
        lines.append(f"| {name} | {v} | {thr} |")
    lines += ["", f"Esiti: `{json.dumps(m['passes'])}`",
              "Violazioni per regola: "
              f"`{json.dumps(m['violations_by_rule'])}`",
              f"Stance: `{json.dumps(m['stance_distribution'])}`",
              f"Scenari puliti per categoria: "
              f"`{json.dumps(m['clean_scenarios_by_category'])}`", ""]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--backend", choices=("mock", "ollama"), default="mock")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    if args.backend == "mock":
        from agent.eval.mock_backend import RuleBasedBackend
        backend = RuleBasedBackend()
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
    print(md)
    print(json.dumps(m["passes"]))


if __name__ == "__main__":
    main()
