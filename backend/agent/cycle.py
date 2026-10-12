"""
agent/cycle.py — one daily cycle, the SAME code for live and replay
(blueprint §4.2); data provider, model suite, LLM backend and the session
calendar are injected.
================================================================================
 1. halt flags and data freshness: every symbol must have a bar for the
    current session, otherwise the cycle is a recorded no-op;
 2. PENDING orders valid for this session fill at its Open with the Phase-1
    costs (cost inputs from data up to the previous session), the others
    expire; a book halted manually cancels its pending orders, a book halted
    by the kill switch still executes its liquidation;
 3. mark at the close, NAV snapshot, kill switch (drawdown >= D_kill: target
    0 and HALTED, re-armed only from the CLI) and daily-loss inputs;
 4. Fast Loop: models -> Compiler -> w_C, w_A, features stored;
 5. Slow Loop: governor -> w_B (HOLD on any LLM failure);
 6. risk gate for every book -> whole-share PENDING orders valid for the
    next session (book B is gated on the anonymous ids, de-anonymised after);
 7. cycle records (epoch, hashes, fingerprint), idempotent on (as_of, book).
A stop event is checked between steps: every step is atomic and idempotent,
so an interrupted cycle is completed by re-running it.
"""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

import numpy as np
import pandas as pd

from agent.anonymize import id_mapping
from agent.config import AgentConfig, config_hash
from agent.fast_loop import model_params, models_hash, run_fast_loop
from agent.feature_store import FeatureStore
from agent.governor import GovernorInputs, gate_and_deanonymize, run_governor
from agent.ledger import CostInputs, Ledger, OrderSpec
from agent.prompt import BookView, prompt_file_hash
from agent.protocol import protocol_hash
from models.allocation import costs
from models.allocation.compiler import (
    COMPILER_VERSION, adv_usd, sigma1,
)
from models.allocation.features import drawdown_label
from models.allocation.graph_features import cs_mean
from models.allocation.risk_gate import GateLimits, run_gate

BOOKS = ("C", "A", "B")
FINAL = {"done", "halted", "noop_stale", "noop_data_gate"}


@dataclass
class CycleDeps:
    cfg: AgentConfig
    ledger: Ledger
    store: FeatureStore
    provider: Any
    models: Any
    backend: Any
    next_session: Callable[[str], str]
    stop: Optional[threading.Event] = None
    feature_namespace: str = ""          # "" live; "replay:<snapshot>"
    features_cache_only: bool = False    # replay pass 2: never recompute

    def stopped(self) -> bool:
        return self.stop is not None and self.stop.is_set()


def gate_limits(cfg: AgentConfig) -> GateLimits:
    lim = cfg.limits
    return GateLimits(
        w_max=lim.w_max, cluster_budget=lim.cluster_budget,
        gross_max=lim.gross_max, sigma_star=lim.sigma_star,
        turnover_max=lim.turnover_max,
        annualization=float(cfg.computation.vol_target_annualization),
        participation_max=cfg.liquidity.participation_max,
        liquidity_ref_bps=cfg.liquidity.cap_spread_ref_bps,
        min_trade_bps=cfg.costs.min_trade_bps, dd_kill=lim.dd_kill,
        loss_day=lim.loss_day)


def epoch_identity(cfg: AgentConfig) -> Dict[str, Any]:
    return {"model_fingerprint": cfg.llm.pinned_fingerprint,
            "prompt_hash": prompt_file_hash(),
            "compiler_version": COMPILER_VERSION,
            "config_hash": config_hash(cfg),
            "protocol_hash": protocol_hash()}


def epoch_id_of(ident: Dict[str, Any]) -> str:
    key = "|".join(str(ident[k]) for k in sorted(ident))
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def settlement_inputs(cfg: AgentConfig, bars: Dict[str, pd.DataFrame],
                      as_of: pd.Timestamp) -> Dict[str, CostInputs]:
    """Open of the session; spread, sigma_d, ADV from the previous data."""
    out = {}
    for t, df in bars.items():
        if df.empty or df.index[-1] != as_of:
            continue
        prev = df.iloc[:-1]
        cs = cs_mean(prev["High"], prev["Low"], prev["Close"],
                     cfg.costs.cs_window)
        s1 = sigma1(prev["Close"], cfg.computation.sigma1_window)
        adv = adv_usd(prev["Close"], prev["Volume"],
                      cfg.computation.adv_window)
        out[t] = CostInputs(
            open=float(df["Open"].iloc[-1]),
            spread=costs.effective_spread(cs, cfg.costs.spread_floor_bps),
            sigma_d=s1 or 0.0, adv_usd=adv or 1.0,
            impact_y=cfg.costs.impact_y)
    return out


def cost_bps_for_prompt(cfg: AgentConfig, risk: Dict[str, Any], nav: float,
                        commission: float) -> float:
    """Median round trip of a 5%-of-NAV trade, rounded to 5 bps."""
    vals = []
    for sp, s1, adv in zip(risk["spreads"], risk["sigma1"], risk["adv_usd"]):
        if s1 is None or adv is None:
            continue
        vals.append(costs.round_trip_cost_bps(0.05 * nav, sp, s1, adv,
                                              commission, cfg.costs.impact_y))
    return float(5 * round(np.median(vals) / 5)) if vals else 60.0


def _weights(ledger: Ledger, book: str, closes: Dict[str, float],
             nav: float, symbols: List[str]):
    pos = ledger.positions(book)
    held = {t: float(pos.get(t, {}).get("qty", 0.0)) for t in symbols}
    w = {t: held[t] * closes[t] / nav for t in symbols}
    return w, held


def _sessions_since_rebalance(ledger: Ledger, book: str) -> int:
    fills = ledger.fills(book)
    last = fills[-1]["session"] if fills else ""
    return sum(1 for s in ledger.nav_history(book) if s["as_of"] > last)


def _record_all(ledger: Ledger, as_of: str, status: str,
                detail: Dict[str, Any], ident: Dict[str, Any]) -> None:
    for b in BOOKS:
        ledger.record_cycle(as_of, b, status, epoch_id=None,
                            config_hash=ident["config_hash"],
                            prompt_hash=ident["prompt_hash"],
                            compiler_version=ident["compiler_version"],
                            model_fingerprint=ident["model_fingerprint"],
                            detail=detail)


def run_cycle(deps: CycleDeps, as_of: str) -> Dict[str, Any]:
    cfg, led = deps.cfg, deps.ledger
    symbols = list(cfg.universe.symbols)
    ident = epoch_identity(cfg)
    for b in BOOKS:
        led.create_book(b, cfg.costs.initial_nav_usd, as_of,
                        description={"C": "core", "A": "core + tilt/risk",
                                     "B": "A modulated by the Elfo"}[b])
    done = {b: (led.cycle(as_of, b) or {}).get("status") for b in BOOKS}
    if all(done[b] in FINAL for b in BOOKS):
        return {"as_of": as_of, "status": "already_done"}
    ts = pd.Timestamp(as_of)

    # 1 — freshness ---------------------------------------------------------
    bars = deps.provider.bars(symbols, as_of)
    stale = [s for s in symbols if s not in bars or bars[s].empty
             or bars[s].index[-1] != ts]
    if stale:
        _record_all(led, as_of, "noop_stale", {"stale": stale}, ident)
        return {"as_of": as_of, "status": "noop_stale", "stale": stale}
    eurusd = deps.provider.eurusd(as_of)
    commission = costs.commission_usd(eurusd, cfg.costs.commission_eur)

    # 2 — settlement at the Open --------------------------------------------
    inputs = settlement_inputs(cfg, bars, ts)
    halt_reason = {}
    for b in BOOKS:
        if done[b] in FINAL:
            continue
        if led.is_halted(b):
            reason = led.halt_reason(b)
            halt_reason[b] = reason
            if reason != "kill_switch":
                led.cancel_pending(b, "halted")
                continue
        led.settle_session(b, as_of, inputs, eurusd,
                           cfg.costs.commission_eur)
    if deps.stopped():
        return {"as_of": as_of, "status": "interrupted", "step": 2}

    # 3 — mark at the close, kill switch, daily loss ------------------------
    closes = {t: float(bars[t]["Close"].iloc[-1]) for t in symbols}
    snaps, day_ret = {}, {}
    for b in BOOKS:
        prev = led.last_snapshot(b, before=as_of)
        snaps[b] = led.mark_to_market(b, as_of, closes)
        day_ret[b] = snaps[b]["nav"] / prev["nav"] - 1.0 if prev else 0.0
    if deps.stopped():
        return {"as_of": as_of, "status": "interrupted", "step": 3}

    # 4 — Fast Loop ---------------------------------------------------------
    fl = run_fast_loop(as_of, cfg, bars, deps.models, deps.store,
                       namespace=deps.feature_namespace,
                       cache_only=deps.features_cache_only)
    risk = fl.compiled["risk"]
    if not fl.gate["ok"] or risk["sigma_daily"] is None:
        reason = fl.gate["reason"] or "sigma_unavailable"
        _record_all(led, as_of, "noop_data_gate", {"reason": reason,
                                                   **fl.gate}, ident)
        return {"as_of": as_of, "status": "noop_data_gate",
                "reason": reason}
    eid = epoch_id_of(ident)
    ep = led.epoch(eid)
    if ep is None:
        seed = int(eid[:8], 16)
        led.open_epoch(
            eid, seed=seed, anonymization=id_mapping(symbols, seed),
            opened_as_of=as_of, model_fingerprint=ident["model_fingerprint"],
            prompt_hash=ident["prompt_hash"],
            compiler_version=ident["compiler_version"],
            config_hash=ident["config_hash"],
            params={"cost_bps": cost_bps_for_prompt(
                cfg, risk, cfg.costs.initial_nav_usd, commission or 3.4),
                "protocol_hash": ident["protocol_hash"],
                "models_hash": models_hash(model_params(cfg))})
        ep = led.epoch(eid)
    led.record_features(as_of, eid, fl.doc)
    alloc = fl.allocation
    if deps.stopped():
        return {"as_of": as_of, "status": "interrupted", "step": 4}

    # 5 — Slow Loop (book B) --------------------------------------------------
    sigma = np.asarray(risk["sigma_daily"], dtype=float)
    feats = fl.compiled["features"]
    labels = fl.compiled["clusters"]["labels"]
    clusters = {t: (labels or {}).get(t) for t in symbols}
    gov = None
    w_cur, held = {}, {}
    for b in BOOKS:
        w_cur[b], held[b] = _weights(led, b, closes, snaps[b]["nav"],
                                     symbols)
    if done["B"] not in FINAL and not led.is_halted("B"):
        book_b = BookView(
            snaps["B"]["nav"] / cfg.costs.initial_nav_usd,
            snaps["B"]["cash"] / snaps["B"]["nav"], snaps["B"]["drawdown"],
            drawdown_label(snaps["B"]["drawdown"], cfg.operations.dd_warn),
            _sessions_since_rebalance(led, "B"))
        g = fl.compiled["global"]
        gov_in = GovernorInputs(
            as_of, symbols, ep["anonymization"], feats, g["MODE_STRESS"],
            g["GAP_Z"], clusters, w_cur["B"], alloc["w_A"], book_b,
            float(ep["params"]["cost_bps"]), cfg.operations.dd_warn)
        gov = run_governor(gov_in, deps.backend, seed=cfg.llm.seed,
                           pinned_fingerprint=cfg.llm.pinned_fingerprint,
                           max_tokens=cfg.llm.max_tokens,
                           timeout_s=cfg.llm.read_timeout_s)
        for att in gov.attempts:
            led.record_llm_call(
                as_of, "B", att["attempt"], epoch_id=eid,
                prompt_hash=gov.prompt_file_hash,
                raw_text=att.get("raw_text"), parsed=att.get("parsed"),
                valid=att.get("valid", False),
                violations=att.get("violations") or (
                    [att["error"]] if "error" in att else None),
                telemetry={**(att.get("telemetry") or {}),
                           "fingerprint": gov.fingerprint})
        for ev in gov.risk_events:
            led.record_risk_event(as_of, "B", ev["kind"], ev["subject"],
                                  ev["detail"])
    if deps.stopped():
        return {"as_of": as_of, "status": "interrupted", "step": 5}

    # 6 — risk gate and orders; 7 — cycle records ---------------------------
    lim = gate_limits(cfg)
    nxt = deps.next_session(as_of)
    spreads = dict(zip(symbols, risk["spreads"]))
    adv = {t: (a or 1.0) for t, a in zip(symbols, risk["adv_usd"])}
    cl_list = None if labels is None else [clusters[t] for t in symbols]
    if labels is None:
        led.record_risk_event(as_of, "ALL", "clusters_unavailable",
                              fl.compiled["clusters"]["reason"] or "", None)
    stance = {}
    if gov is not None and gov.decision is not None:
        back = {v: k for k, v in ep["anonymization"].items()}
        stance = {back[a["id"]]: a for a in gov.decision["assets"]}
    out = {"as_of": as_of, "status": "done", "epoch": eid, "books": {}}
    for b in BOOKS:
        if done[b] in FINAL:
            continue
        snap = snaps[b]
        kill = snap["drawdown"] >= lim.dd_kill
        if led.is_halted(b):                  # manual halt or earlier kill
            led.record_cycle(as_of, b, "halted", eid, **_hashes(ident))
            out["books"][b] = "halted"
            continue
        if b == "B":
            w_b = gov.w_b_by_id if gov is not None else {
                ep["anonymization"][t]: w_cur["B"][t] for t in symbols}
            gb = gate_and_deanonymize(
                gov_in, w_b, held[b], closes, snap["nav"], sigma, spreads,
                adv, commission or 0.0, lim, snap["drawdown"], day_ret[b])
            per = gb["per_ticker"]
            shares = {t: per[t]["shares"] for t in symbols}
            final = {t: per[t]["w_final"] for t in symbols}
            binding = {t: per[t]["binding"] for t in symbols}
            target = {t: per[t]["w_b"] for t in symbols}
        else:
            target = alloc["w_C"] if b == "C" else alloc["w_A"]
            res = run_gate(np.array([target[t] for t in symbols]),
                           np.array([w_cur[b][t] for t in symbols]),
                           np.array([held[b][t] for t in symbols]),
                           np.array([closes[t] for t in symbols]),
                           snap["nav"], sigma, cl_list,
                           np.array([spreads[t] for t in symbols]),
                           np.array([adv[t] for t in symbols]),
                           commission or 0.0, lim, snap["drawdown"],
                           day_ret[b])
            shares = dict(zip(symbols, res["shares"].tolist()))
            final = dict(zip(symbols, res["w_final"].tolist()))
            binding = dict(zip(symbols, res["binding"]))
        orders = [OrderSpec(t, int(shares[t] - held[b][t]),
                            target_weight=float(final[t]))
                  for t in symbols if int(shares[t] - held[b][t]) != 0]
        if commission is not None:
            led.place_orders(b, as_of, nxt, orders)
        rows = []
        for t in symbols:
            d = int(shares[t] - held[b][t])
            s = stance.get(t) if b == "B" else None
            rows.append({"ticker": t, "w_cur": w_cur[b][t],
                         "w_a": alloc["w_A"][t],
                         "w_b": target[t] if b == "B" else None,
                         "w_final": final[t],
                         "stance": s["stance"] if s else None,
                         "reason_code": s["reason_code"] if s else None,
                         "evidence": s["evidence"] if s else None,
                         "binding": binding[t],
                         "action": "buy" if d > 0 else ("sell" if d < 0
                                                        else "hold")})
        led.record_decisions(as_of, b, rows)
        if kill:
            led.halt(b, "kill_switch", as_of)
            led.record_risk_event(as_of, b, "kill_switch", "",
                                  {"drawdown": snap["drawdown"]})
        if commission is None:
            led.record_risk_event(as_of, b, "no_fx_rate", "", None)
        status = "done"
        led.record_cycle(as_of, b, status, eid, **_hashes(ident),
                         detail={"orders": len(orders),
                                 "fallback": (gov.fallback if (b == "B" and
                                                               gov) else None),
                                 "kill_switch": kill})
        out["books"][b] = status
    return out


def _hashes(ident: Dict[str, Any]) -> Dict[str, Any]:
    return {"config_hash": ident["config_hash"],
            "prompt_hash": ident["prompt_hash"],
            "compiler_version": ident["compiler_version"],
            "model_fingerprint": ident["model_fingerprint"]}
