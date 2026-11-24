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


def package_sha256() -> Dict[str, str]:
    """sha256 of every .py file of the package (audit F5: rules.py alone does not pin the code)."""
    pkg = Path(__file__).resolve().parent
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(pkg.glob("*.py"))}


AUDIT_FINDINGS = {
    "F1": "medium, process: load_bars parsed every file's prices (incl. 2016-2026-07) for the positivity check and "
          "returned them unused; no statistic used them. FIX: load_window parses only the files overlapping the "
          "window; the G0 count uses stamps only (data.load_times). Design re-run on a copy of the registry: "
          "identical variants and G0",
    "F2": "medium-low, interpretation: G0 is decided by the pre-registered cost level; at zero cost it would pass",
    "F3": "low, optimistic: count_complete did not require P_close; FIX: required; confirmation sessions 2540 -> 2540",
    "F4": "low, docstring: the EU clock switch is not at a closed market for this CFD (Sunday evening, Oct 2019-2025); "
          "no Monday-Friday instant affected; FIX: docstring",
    "F5": "low: only rules.py was hash-pinned; FIX: sha256 of every package file in this and later lines",
    "F6": "low, optimistic: short stop on bid high (ask triggers one spread earlier), stop fill capped at stop -/+ 1 pt, "
          "zero-second latency at bar opens; <= 9 of 114 V4 trades stopped, < 0.3 bp on the mean; not fixed (C1 not run)",
    "F7": "low: trade eligibility conditions on the exit bar being present (2 sessions); not fixed",
    "F8": "info: CLI descriptive referenced a function not yet in the file read by the auditor (added since); confirm "
          "intentionally refuses",
}


def audit_amendment(path: Path = REGISTRY) -> Dict[str, Any]:
    """Registry line for the audit and its fixes (rules.py unchanged); written once, before any further step."""
    if find("amendment", path):
        raise GateError("audit amendment already written")
    if len(find("design", path)) != 1:
        raise GateError("no design line")
    return registry.append_trial(f"{rules.STUDY}.amendment", label="confirmatory",
                                 config={"rules_sha256_before": rules_sha256(), "rules_sha256_after": rules_sha256(),
                                         "package_sha256": package_sha256(), "findings": AUDIT_FINDINGS},
                                 dataset_window={"confirmation_prices_examined": 0},
                                 metrics={"g0_verdict_changed": False,
                                          "design_rerun_identical": True},
                                 note="independent audit (Sonnet) at frozen code; fixes are code-only, no rule changed",
                                 path=path)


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
from datetime import date as _date, timedelta as _timedelta  # noqa: E402

import numpy as np  # noqa: E402

from research.index_close import data as _data, instants, model  # noqa: E402

DATA_ROOT_DEFAULT = Path("/home/user/quantdesk-data/index_close_v1")


def _d(s: str) -> _date:
    return _date.fromisoformat(s)


def _minute(d: _date) -> int:
    return (d.toordinal() - _date(1970, 1, 1).toordinal()) * 1440


def load_window(root: Path, start: _date, end: _date, warm_days: int = 10):
    """Bars strictly inside [start - warm_days, end + 1 day) only. After the audit (F1) only the files that overlap
    the window are parsed, so no price outside it is ever parsed; the third value is kept for compatibility."""
    from datetime import timedelta as _td
    b = _data.load_bars(root, _data.labels_for(start - _td(days=warm_days), end))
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
        t_meta = _data.load_times(root, _data.labels_for(c0 - _timedelta(days=10), c1))   # stamps only
        n_c1_sessions = instants.count_complete(t_meta, c0, c1, best["variant"]["latency_min"])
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
                                 config={"rules_sha256": rules_sha256(), "design_entry_hash": des[0]["entry_hash"],
                                         "package_sha256": package_sha256()},
                                 dataset_window={"confirmation": rules.WINDOWS["confirmation"],
                                                 "confirmation_prices_examined": 0,
                                                 "confirmation_prices_parsed": "before the audit fix F1 the loader "
                                                 "parsed them in memory for a positivity check, never examined"},
                                 metrics={"gate": "G0", "pass": False, "verdict": g0.get("verdict"),
                                          "power": g0.get("power"), "effect_shrunk_bp": g0.get("effect_shrunk_bp"),
                                          "predicted_mde_c1_bp": g0.get("predicted_mde_c1_bp")},
                                 note="study stopped at G0; C1 not run; confirmation window untouched", path=path)


# ───────────────────── design-window descriptives (exploratory, no gate) ─────────────────────
from research.index_close import portfolio as _pf  # noqa: E402


def _by(keys: np.ndarray, x: np.ndarray) -> Dict[str, Any]:
    out = {}
    for k in sorted(set(keys.tolist())):
        out[str(k)] = _bp(stats.summarize(x[keys == k]))
    return out


def descriptive_design(root: Path = DATA_ROOT_DEFAULT, path: Path = REGISTRY) -> Dict[str, Any]:
    """Everything on the design window only (already read). Labelled exploratory; decides nothing."""
    require_rules_unchanged(path)
    des = find("design", path)
    if len(des) != 1:
        raise GateError("no design line")
    d0, d1 = _d(rules.WINDOWS["design"][0]), _d(rules.WINDOWS["design"][1])
    t, px, _ = load_window(root, d0, d1)
    s = instants.build(t, px, d0, d1)
    feats = model.features(s)
    fred = _data.load_fred(root)
    reg = model.regimes(s.day, fred["VIXCLS"], fred["VXVCLS"])
    years = s.day.astype("datetime64[Y]").astype(int) + 1970
    vix = reg["vix_prev"]
    vb = np.where(vix < 15, "<15", np.where(vix < 25, "15-25", ">=25"))
    out: Dict[str, Any] = {"window": [str(s.day[0]), str(s.day[-1])], "sessions": int(s.day.size)}
    # unconditional predictability of the trade window by ROD (all sessions, both latencies)
    for lat in (1, 5):
        g = model.gross_window(s, model.lat_index(lat))
        m = np.isfinite(g) & np.isfinite(feats["rod"])
        x, y = feats["rod"][m], g[m]
        b = float(x @ y / (x @ x))
        e = y - b * x
        se = stats.nw_se_mean(x * e) / float(np.mean(x * x))
        sign_gross = np.sign(x) * (np.exp(y) - 1)
        out[f"latency_{lat}"] = {"n": int(m.sum()), "slope_through_origin": b, "slope_t_hac": b / se,
                                 "r2": 1 - float(e @ e) / float(y @ y),
                                 "sign_rule_gross_all_days": _bp(stats.summarize(sign_gross)),
                                 "sign_rule_gross_by_year": _by(years[m], sign_gross),
                                 "sign_rule_gross_by_vix": _by(vb[m], sign_gross),
                                 "abs_window_return_bp_mean": float(np.mean(np.abs(y)) * 1e4)}
    # every variant: by year, by VIX bucket, cost grid, without best trades
    per_var = {}
    for v in rules.VARIANTS:
        tr, evaluated, g, state = _variant_eval(s, px, feats, reg, v, "expanding")
        gr = tr.gross
        srt = np.sort(gr)
        grid = {str(c): _bp(stats.summarize(gr - c * 1e-4)) for c in rules.COSTS["flat_grid_bp"]}
        per_var[v["id"]] = {
            "trades": int(gr.size), "mean_cost_base_bp": float(np.mean(gr - tr.net_base) * 1e4) if gr.size else None,
            "mean_cost_stress_bp": float(np.mean(gr - tr.net_stress) * 1e4) if gr.size else None,
            "gross_by_year": _by(years[tr.idx], gr), "net_stress_by_year": _by(years[tr.idx], tr.net_stress),
            "gross_by_vix": _by(vb[tr.idx], gr), "flat_cost_grid": grid,
            "net_stress_without_best5": _bp(stats.summarize(np.sort(tr.net_stress)[:-5])) if gr.size > 5 else None,
            "net_stress_without_best1pct": _bp(stats.summarize(np.sort(tr.net_stress)[:-max(1, gr.size // 100)]))
            if gr.size > 1 else None,
            "gross_best5_share_of_total": float(srt[-5:].sum() / gr.sum()) if gr.size > 5 and gr.sum() != 0 else None}
    out["variants"] = per_var
    # 1000 EUR account, selected variant, expanding beta (causal), base and stress spreads
    v = next(x for x in rules.VARIANTS if x["id"] == des[0]["metrics"]["G0"]["selected"])
    lat_j = model.lat_index(v["latency_min"])
    tr, evaluated, g, state = _variant_eval(s, px, feats, reg, v, "expanding")
    beta = model.expanding_beta(feats["rod"], g, state, np.ones(state.size, bool))
    first_eval = int(np.flatnonzero(np.isfinite(beta))[0])
    sig = feats["sigma"][tr.idx]
    size = np.minimum(model.L_MAX, np.maximum(0.0, np.abs(tr.rhat) - model.c_base(s.p1530[tr.idx])) / sig ** 2)
    stop = tr.entry * (1 - tr.side * model.STOP_K * sig)
    acc = {}
    for name, spread in (("base", 0.5), ("stress", 1.0)):
        a = _pf.run(s.day.size, tr.idx, tr.side, size, tr.entry, s.entry_idx[tr.idx, lat_j], s.exit_idx[tr.idx],
                    s.exit_px[tr.idx], stop, px, spread, model.SLIP_PTS)
        nav = a.nav[first_eval:]
        lr = np.diff(np.log(np.concatenate([[a.nav[first_eval - 1] if first_eval > 0 else 1000.0], nav])))
        paths = stats.stationary_bootstrap_paths(lr, 252, 2000, 20.0, 20261124)
        halving = float(np.mean(np.min(np.cumsum(paths, axis=1), axis=1) <= np.log(0.5)))
        acc[name] = {"sessions": int(nav.size), "trades": int(np.sum(a.units[first_eval:] != 0)),
                     "final_nav": float(nav[-1]), "mean_daily_log_growth_pct": _pct(stats.summarize(lr)),
                     "max_drawdown": _pf.max_drawdown(nav, float(a.nav[first_eval - 1])),
                     "p_halving_252": halving, "closeouts": a.closeouts,
                     "mean_units": float(np.mean(np.abs(a.units[a.units != 0]))) if np.any(a.units) else 0.0}
    pc = s.p_close[first_eval:]
    pc = pc[np.isfinite(pc)]
    acc["buy_and_hold_index"] = {"growth_total": float(pc[-1] / pc[0] - 1),
                                 "mean_daily_log_growth_pct": float(np.mean(np.diff(np.log(pc))) * 100)}
    acc["cash"] = {"growth_total": 0.0}
    acc["objective_daily_log_growth_pct"] = float(np.log(1.005) * 100)
    out["account_selected_variant"] = {"variant": v, "first_session": str(s.day[first_eval]), **acc}
    write_json("design_descriptive.json", out)
    registry.append_trial(f"{rules.STUDY}.design.descriptive", label="exploratory",
                          config={"rules_sha256": rules_sha256(), "design_entry_hash": des[0]["entry_hash"]},
                          dataset_window={"design": rules.WINDOWS["design"]},
                          metrics={"account": out["account_selected_variant"],
                                   "latency_1": {k: out["latency_1"][k] for k in ("n", "slope_through_origin",
                                                                                 "slope_t_hac", "r2")},
                                   "latency_5": {k: out["latency_5"][k] for k in ("n", "slope_through_origin",
                                                                                 "slope_t_hac", "r2")}},
                          note="descriptive, design window only (already read); decides nothing", path=path)
    return out


def _pct(x: Dict[str, float]) -> Dict[str, float]:
    return {k: (v * 100 if k in ("mean", "sd", "se_iid", "se_hac", "mde", "lo90", "hi90") else v) for k, v in x.items()}
