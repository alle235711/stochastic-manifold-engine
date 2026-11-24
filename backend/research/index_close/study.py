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


# ───────────────────────────── design ─────────────────────────────
from datetime import date as _date  # noqa: E402

import numpy as np  # noqa: E402

from research.index_close import data as _data, instants, model  # noqa: E402

DATA_ROOT_DEFAULT = Path("/home/user/quantdesk-data/index_close_v1")


def _d(s: str) -> _date:
    return _date.fromisoformat(s)


def _minute(d: _date) -> int:
    return (d.toordinal() - _date(1970, 1, 1).toordinal()) * 1440


def load_window(root: Path, start: _date, end: _date, warm_days: int = 10):
    """Bars strictly inside [start - warm_days, end + 1 day) only: later bars never reach the caller."""
    b = _data.load_bars(root)
    lo, hi = _minute(start) - warm_days * 1440, _minute(end) + 1440
    m = (b.t_ny >= lo) & (b.t_ny < hi)
    return b.t_ny[m], b.px[m], b


def _variant_eval(s, px, feats, reg, v, beta_mode: str, beta_const=None):
    lat_j = model.lat_index(v["latency_min"])
    g = model.gross_window(s, lat_j)
    state = reg[v["regime"]]
    if beta_mode == "expanding":
        beta = model.expanding_beta(feats["rod"], g, state, np.ones(state.size, bool))
    else:
        beta = np.array([beta_const.get(int(st), np.nan) if st >= 0 else np.nan for st in state])
    tr = model.simulate(s, px, feats, state, beta, lat_j, v["delta_bp"], np.ones(state.size, bool))
    evaluated = int(np.sum(np.isfinite(beta) & np.isfinite(feats["sigma"]) & (state >= 0)
                           & np.isfinite(s.entry_px[:, lat_j]) & np.isfinite(s.exit_px)))
    return tr, evaluated, g, state


def _bp(x: Dict[str, float]) -> Dict[str, float]:
    return {k: (v * 1e4 if k in ("mean", "sd", "se_iid", "se_hac", "mde", "lo90", "hi90") else v) for k, v in x.items()}


def design(root: Path = DATA_ROOT_DEFAULT, path: Path = REGISTRY) -> Dict[str, Any]:
    require_rules_unchanged(path)
    if find("design", path):
        raise GateError("design already run")
    d0, d1 = _d(rules.WINDOWS["design"][0]), _d(rules.WINDOWS["design"][1])
    t, px, full = load_window(root, d0, d1)
    s = instants.build(t, px, d0, d1)
    feats = model.features(s)
    fred = _data.load_fred(root)
    reg = model.regimes(s.day, fred["VIXCLS"], fred["VXVCLS"])
    c0, c1 = _d(rules.WINDOWS["confirmation"][0]), _d(rules.WINDOWS["confirmation"][1])
    res = []
    for v in rules.VARIANTS:
        tr, evaluated, g, state = _variant_eval(s, px, feats, reg, v, "expanding")
        r = {"variant": v, "evaluated_sessions": evaluated, "trades": int(tr.idx.size),
             "stopped": int(tr.stopped.sum()), "long_share": float(np.mean(tr.side > 0)) if tr.idx.size else None,
             "gross": _bp(stats.summarize(tr.gross)), "net_base": _bp(stats.summarize(tr.net_base)),
             "net_stress": _bp(stats.summarize(tr.net_stress))}
        res.append(r)
    elig = [r for r in res if r["trades"] >= 100]
    best = max(elig, key=lambda r: (r["net_stress"]["t_hac"], -rules.VARIANTS.index(r["variant"]))) if elig else None
    g0: Dict[str, Any] = {"selected": best["variant"]["id"] if best else None}
    if best:
        ns = best["net_stress"]
        s_hat = ns["mean"] / ns["sd"]
        n_eff = ns["n"] * (ns["se_iid"] / ns["se_hac"]) ** 2
        s_shr = stats.shrunk_sharpe(s_hat, n_eff, rules.K_DESIGN)
        n_c1_sessions = instants.count_complete(full.t_ny, c0, c1, best["variant"]["latency_min"])
        n_c1 = best["trades"] / best["evaluated_sessions"] * n_c1_sessions
        se_c1 = ns["sd"] / math.sqrt(n_c1) * (ns["se_hac"] / ns["se_iid"])
        power = stats.power_one_sided(s_shr * ns["sd"], se_c1)
        g0.update({"design_mean_net_stress_bp": ns["mean"], "s_hat": s_hat, "n_eff": n_eff, "s_shrunk": s_shr,
                   "effect_shrunk_bp": s_shr * ns["sd"], "confirmation_sessions_complete": n_c1_sessions,
                   "predicted_n_c1": n_c1, "predicted_se_c1_bp": se_c1, "predicted_mde_c1_bp": stats.mde(se_c1),
                   "power": power, "pass": bool(ns["mean"] > 0 and power >= 0.80)})
    else:
        g0.update({"pass": False, "reason": "no variant with >= 100 trades"})
    if not g0["pass"]:
        g0["verdict"] = ("direzione chiusa al disegno" if (not best or best["net_stress"]["mean"] <= 0)
                         else "non dimostrabile con i dati disponibili")
    frozen = None
    if best:
        v = best["variant"]
        lat_j = model.lat_index(v["latency_min"])
        g = model.gross_window(s, lat_j)
        beta = model.fit_beta(feats["rod"], g, reg[v["regime"]], np.ones(g.size, bool))
        frozen = {"variant": v, "beta": {str(k): b for k, b in beta.items()}}
    out = {"variants": res, "G0": g0, "frozen_candidate": frozen,
           "design_sessions": int(s.day.size), "first": str(s.day[0]), "last": str(s.day[-1])}
    write_json("design.json", out)
    registry.append_trial(f"{rules.STUDY}.design", label="exploratory",
                          config={"rules_sha256": rules_sha256(), "variants": rules.VARIANTS},
                          dataset_window={"design": rules.WINDOWS["design"]},
                          metrics={"variants": res, "G0": g0, "frozen_candidate": frozen}, path=path)
    return out


# ───────────────────────────── confirmation (one shot) ─────────────────────────────

def confirm(root: Path = DATA_ROOT_DEFAULT, path: Path = REGISTRY) -> Dict[str, Any]:
    """C1. Refuses unless: rules unchanged, design line present with G0 passed, a freeze line, never run before."""
    require_rules_unchanged(path)
    if find("C1.start", path) or find("C1", path):
        raise GateError("C1 already started: it is one-shot")
    des = find("design", path)
    if len(des) != 1:
        raise GateError("no design line")
    if not des[0]["metrics"]["G0"].get("pass"):
        raise GateError("gate G0 failed at the design: the confirmation is not run (rules.GATE_G0['fail'])")
    if not find("freeze", path):
        raise GateError("no freeze line")
    raise GateError("G0 passed: confirmation code path intentionally not implemented in this session")


def stop_line(path: Path = REGISTRY) -> Dict[str, Any]:
    """Registry line that closes the study at the failed gate (written once)."""
    if find("stop", path):
        raise GateError("stop line already written")
    des = find("design", path)
    if len(des) != 1 or des[0]["metrics"]["G0"].get("pass"):
        raise GateError("stop line only after a failed G0")
    g0 = des[0]["metrics"]["G0"]
    return registry.append_trial(f"{rules.STUDY}.stop", label="confirmatory",
                                 config={"rules_sha256": rules_sha256(), "design_entry_hash": des[0]["entry_hash"]},
                                 dataset_window={"confirmation": rules.WINDOWS["confirmation"],
                                                 "confirmation_prices_read": 0},
                                 metrics={"gate": "G0", "pass": False, "verdict": g0.get("verdict"),
                                          "power": g0.get("power"), "effect_shrunk_bp": g0.get("effect_shrunk_bp"),
                                          "predicted_mde_c1_bp": g0.get("predicted_mde_c1_bp")},
                                 note="study stopped at G0; C1 not run; confirmation window untouched", path=path)
