"""
research/index_close/study.py — gates and steps of study S3 (I/O; registry lines).
================================================================================
Steps (each refuses unless the previous registry line exists):
    prereg   -> line 1 (rules.py sha256 + full config + a-priori power), BEFORE any price is read
    design   -> design line (8 variants, selection, gate G0) + freeze line
    confirm  -> one shot on the confirmation window (gates C1a, C1b), only if G0 passed
    portfolio-> 1000 EUR account on the confirmation window (objective gate, reported)
Registry: docs/research/index_close/registry.jsonl (research.registry format, own hash chain).
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

from research import registry
from research.index_close import rules, stats

REPO = Path(__file__).resolve().parents[3]
REGISTRY = REPO / "docs" / "research" / "index_close" / "registry.jsonl"
RESULTS = REPO / "docs" / "research" / "index_close" / "results"
RULES_FILE = Path(__file__).resolve().parent / "rules.py"


class GateError(RuntimeError):
    pass


def rules_sha256() -> str:
    return hashlib.sha256(RULES_FILE.read_bytes()).hexdigest()


def lines(path: Path = REGISTRY) -> List[Dict[str, Any]]:
    return registry.read_trials(path)


def find(study_suffix: str, path: Path = REGISTRY) -> List[Dict[str, Any]]:
    return [e for e in lines(path) if e["study"] == f"{rules.STUDY}.{study_suffix}"]


def apriori_power() -> List[Dict[str, float]]:
    a = rules.APRIORI_POWER_ASSUMPTIONS
    out = []
    for sd in a["sd_per_trade_bp"]:
        for frac in a["fraction_of_sessions_traded"]:
            n = a["confirmation_sessions_with_all_instants"] * frac
            se = sd / math.sqrt(n)
            out.append({"sd_bp": sd, "fraction_traded": frac, "n_trades": round(n), "se_bp": round(se, 3),
                        "mde_bp": round(stats.mde(se), 3),
                        "power_net_1bp": round(stats.power_one_sided(1.0, se), 3),
                        "power_net_2bp": round(stats.power_one_sided(2.0, se), 3),
                        "power_net_3bp": round(stats.power_one_sided(3.0, se), 3)})
    return out


def prereg(path: Path = REGISTRY) -> Dict[str, Any]:
    if lines(path):
        raise GateError(f"{path} already has lines: the pre-registration is line 1 and is written once")
    cfg = rules.as_config()
    cfg["rules_sha256"] = rules_sha256()
    cfg["frozen"] = True
    metrics = {"apriori_power": apriori_power(), "prices_read": 0,
               "note": "written before any price of the source was read; data files fixed by sha256 above"}
    return registry.append_trial(f"{rules.STUDY}.prereg", label="confirmatory", config=cfg,
                                 dataset_window={"design": rules.WINDOWS["design"],
                                                 "confirmation": rules.WINDOWS["confirmation"]},
                                 metrics=metrics, note="pre-registration", path=path)


def require_rules_unchanged(path: Path = REGISTRY) -> None:
    pre = find("prereg", path)
    if len(pre) != 1:
        raise GateError("no pre-registration line")
    amended = [e["config"].get("rules_sha256_after") for e in find("amendment", path)]
    allowed = {pre[0]["config"]["rules_sha256"], *[a for a in amended if a]}
    if rules_sha256() not in allowed:
        raise GateError("rules.py differs from the pre-registered (or amended) sha256")


def write_json(name: str, obj: Any) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    p = RESULTS / name
    p.write_text(json.dumps(registry._clean(obj), indent=1, ensure_ascii=False), encoding="utf-8")
    return p
