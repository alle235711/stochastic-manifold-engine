"""
agent/schema.py — JSON schema of the Elfo decision (generated per call) and
its semantic validator.
================================================================================
Schema, properties in this order, all required, additionalProperties false:
  global:  evidence [MODE_STRESS | GAP_Z | DRAWDOWN | BASE_GROSS],
           reason_code, regime (RISK_ON | NEUTRAL | RISK_OFF | HALT_REQUEST),
           gross_multiplier (0 | 0.25 | 0.5 | 0.75 | 1)
  assets:  exactly N items {id (enum of the cycle ids), evidence [S_H | S_C |
           RV_ALARM | VOL_H | LZ_EXP | ILLIQ] (minItems 0), reason_code,
           stance (EXIT | REDUCE | HOLD | ACCEPT | ADD)}
  summary: string, maxLength 600

Semantic rules (after parsing):
  * every id exactly once;
  * evidence never cites a null feature;
  * P1 if MODE_STRESS is high, or GAP_Z is high together with a global
    warning (MODE_STRESS elevated/high or DRAWDOWN warning): regime RISK_OFF
    or HALT_REQUEST and gross_multiplier <= 0.5;
  * HALT_REQUEST only with DRAWDOWN warning;
  * P2 ADD needs S_H or S_C among its evidence and no risk feature;
  * P3 ADD needs S_H or S_C positive and at least moderate (>= 0.05), no
    directional signal negative and at least weak (<= -0.02), RV_ALARM OFF
    and LZ_EXP normal (a null RV_ALARM / LZ_EXP cannot certify either).
Violations carry their scope ("global" or the asset id) and rule.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional, Sequence

import jsonschema

from models.allocation.features import Feature

GLOBAL_EVIDENCE = ["MODE_STRESS", "GAP_Z", "DRAWDOWN", "BASE_GROSS"]
ASSET_EVIDENCE = ["S_H", "S_C", "RV_ALARM", "VOL_H", "LZ_EXP", "ILLIQ"]
RISK_EVIDENCE = {"RV_ALARM", "VOL_H", "LZ_EXP", "ILLIQ"}
REASON_CODES = ["PERSISTENCE", "REVERSION", "CYCLE", "SIGNAL_CONFLICT",
                "RISK_ALARM", "MODE_REORG", "MARKET_INTEGRATION",
                "ILLIQUIDITY", "WEAK_EVIDENCE", "COST_INERTIA"]
REGIMES = ["RISK_ON", "NEUTRAL", "RISK_OFF", "HALT_REQUEST"]
GROSS = [0, 0.25, 0.5, 0.75, 1]
STANCES = ["EXIT", "REDUCE", "HOLD", "ACCEPT", "ADD"]
TOP_ORDER = ["global", "assets", "summary"]
GLOBAL_ORDER = ["evidence", "reason_code", "regime", "gross_multiplier"]
ASSET_ORDER = ["id", "evidence", "reason_code", "stance"]
MODERATE = 0.05
WEAK = 0.02


def build_schema(ids: Sequence[str]) -> Dict[str, Any]:
    ids = sorted(ids)
    return {
        "type": "object",
        "properties": {
            "global": {
                "type": "object",
                "properties": {
                    "evidence": {"type": "array", "items": {
                        "type": "string", "enum": GLOBAL_EVIDENCE}},
                    "reason_code": {"type": "string", "enum": REASON_CODES},
                    "regime": {"type": "string", "enum": REGIMES},
                    "gross_multiplier": {"type": "number", "enum": GROSS},
                },
                "required": list(GLOBAL_ORDER),
                "additionalProperties": False,
            },
            "assets": {
                "type": "array", "minItems": len(ids),
                "maxItems": len(ids),
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string", "enum": ids},
                        "evidence": {"type": "array", "minItems": 0,
                                     "items": {"type": "string",
                                               "enum": ASSET_EVIDENCE}},
                        "reason_code": {"type": "string",
                                        "enum": REASON_CODES},
                        "stance": {"type": "string", "enum": STANCES},
                    },
                    "required": list(ASSET_ORDER),
                    "additionalProperties": False,
                },
            },
            "summary": {"type": "string", "maxLength": 600},
        },
        "required": list(TOP_ORDER),
        "additionalProperties": False,
    }


def schema_errors(parsed: Any, schema: Dict[str, Any]) -> List[str]:
    v = jsonschema.Draft202012Validator(schema)
    return sorted(f"schema: {'/'.join(map(str, e.path)) or '<root>'}: "
                  f"{e.message}" for e in v.iter_errors(parsed))


def _v(f: Optional[Feature]) -> Optional[float]:
    return None if f is None else f.value


def semantic_violations(parsed: Dict[str, Any],
                        assets: Mapping[str, Mapping[str, Feature]],
                        mode_stress: Feature, gap_z: Feature,
                        dd_label: str) -> List[Dict[str, str]]:
    """Rule violations of a schema-valid decision."""
    out: List[Dict[str, str]] = []

    def bad(scope: str, rule: str, msg: str) -> None:
        out.append({"scope": scope, "rule": rule, "message": msg})

    ids = [a["id"] for a in parsed["assets"]]
    for i in sorted(set(assets) - set(ids)):
        bad(i, "ids", f"{i} missing")
    for i in sorted({x for x in ids if ids.count(x) > 1}):
        bad(i, "ids", f"{i} repeated")
    g = parsed["global"]
    glob_null = {"MODE_STRESS": mode_stress.value is None,
                 "GAP_Z": gap_z.value is None}
    for e in g["evidence"]:
        if glob_null.get(e):
            bad("global", "null_evidence", f"{e} is null")
    stress_high = mode_stress.label == "high"
    warning = mode_stress.label in ("elevated", "high") or \
        dd_label == "warning"
    if stress_high or (gap_z.label == "high" and warning):
        if g["regime"] not in ("RISK_OFF", "HALT_REQUEST") or \
                g["gross_multiplier"] > 0.5:
            bad("global", "P1", "regime must be RISK_OFF/HALT_REQUEST with "
                "gross_multiplier <= 0.5")
    if g["regime"] == "HALT_REQUEST" and dd_label != "warning":
        bad("global", "HALT", "HALT_REQUEST needs DRAWDOWN warning")
    for a in parsed["assets"]:
        feats = assets.get(a["id"])
        if feats is None:
            continue
        for e in a["evidence"]:
            if _v(feats.get(e)) is None:
                bad(a["id"], "null_evidence", f"{e} is null")
        if a["stance"] != "ADD":
            continue
        ev = set(a["evidence"])
        if not ev & {"S_H", "S_C"} or ev & RISK_EVIDENCE:
            bad(a["id"], "P2", "ADD must rest on S_H/S_C only")
        sh, sc = _v(feats.get("S_H")), _v(feats.get("S_C"))
        pos = any(x is not None and x >= MODERATE for x in (sh, sc))
        neg = any(x is not None and x <= -WEAK for x in (sh, sc))
        rv_off = _v(feats.get("RV_ALARM")) == 0.0
        lz = feats.get("LZ_EXP")
        lz_ok = lz is not None and lz.value is not None and \
            lz.label == "normal"
        if not (pos and not neg and rv_off and lz_ok):
            bad(a["id"], "P3", "ADD conditions not met")
    return out


def raw_key_order_ok(raw: str) -> bool:
    """Key order of the raw output equals the schema order (report only)."""
    try:
        obj = json.loads(raw, object_pairs_hook=lambda kv: kv)
    except json.JSONDecodeError:
        return False
    top = dict(obj)
    if [k for k, _ in obj] != TOP_ORDER:
        return False
    if [k for k, _ in top["global"]] != GLOBAL_ORDER:
        return False
    return all([k for k, _ in a] == ASSET_ORDER for a in top["assets"])


# ── v2: schemas and rules of the two calls ───────────────────────────────
GLOBAL_TOP_ORDER = ["global", "summary"]
ASSETS_TOP_ORDER = ["assets"]


def build_global_schema() -> Dict[str, Any]:
    full = build_schema([])
    return {"type": "object",
            "properties": {"global": full["properties"]["global"],
                           "summary": full["properties"]["summary"]},
            "required": list(GLOBAL_TOP_ORDER),
            "additionalProperties": False}


def build_assets_schema(ids: Sequence[str]) -> Dict[str, Any]:
    full = build_schema(ids)
    return {"type": "object",
            "properties": {"assets": full["properties"]["assets"]},
            "required": list(ASSETS_TOP_ORDER),
            "additionalProperties": False}


def global_violations(parsed: Dict[str, Any], mode_stress: Feature,
                      gap_z: Feature, dd_label: str
                      ) -> List[Dict[str, str]]:
    """Global rules of a schema-valid global decision (null evidence, P1,
    HALT_REQUEST only with a DRAWDOWN warning)."""
    return semantic_violations({"global": parsed["global"], "assets": []},
                               {}, mode_stress, gap_z, dd_label)


def asset_violations(parsed: Dict[str, Any],
                     assets: Mapping[str, Mapping[str, Feature]]
                     ) -> List[Dict[str, str]]:
    """Per-asset rules of a schema-valid chunk (ids once, null evidence,
    P2, P3); the global rules are not re-checked here."""
    glob = {"evidence": [], "reason_code": "WEAK_EVIDENCE",
            "regime": "NEUTRAL", "gross_multiplier": 1}
    ok = Feature("MODE_STRESS", 0.0, "probability", label="low")
    gz = Feature("GAP_Z", 0.0, "z", label="normal")
    return semantic_violations({"global": glob, "assets": parsed["assets"]},
                               assets, ok, gz, "ok")


def raw_key_order_ok_v2(raw: str, call: str) -> bool:
    """Key order of a raw v2 answer equals its schema order."""
    try:
        obj = json.loads(raw, object_pairs_hook=lambda kv: kv)
    except json.JSONDecodeError:
        return False
    top = dict(obj)
    if call == "global":
        return [k for k, _ in obj] == GLOBAL_TOP_ORDER and \
            [k for k, _ in top["global"]] == GLOBAL_ORDER
    return [k for k, _ in obj] == ASSETS_TOP_ORDER and \
        all([k for k, _ in a] == ASSET_ORDER for a in top["assets"])
