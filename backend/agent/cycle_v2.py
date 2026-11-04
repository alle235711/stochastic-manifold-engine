"""
agent/cycle_v2.py — the v2 EOD cycle (daily clock), the SAME code for live
and replay; provider, compute engine, Elfo and review sink are injected.
================================================================================
Books (§4): C core; A core + tilt/risk + exits; B = A modulated by the Elfo
+ exits (primary endpoint B - A); A0 = A without exits; X (shadow) = B's
decisions on X's own holdings + intraday protective exits executed by the
pulse; H = B with the analyst's choices.

Steps for session t:
 1. freshness (every symbol has a bar for t; otherwise a recorded no-op);
 2. H: the analyst's valid overrides on the previous decision (a reject of
    an Elfo divergence recorded by 09:00 New York of this session) are
    applied before the fill; without any, nothing is recomputed;
 3. settlement of the PENDING orders at the Open of t (protective exit fills
    get their slippage against the level);
 4. mark at the close, drawdown kill switch, daily return;
 5. Fast Loop v2 (compute engine T0-T3) -> compiled features -> w_C, w_A;
 6. exits per book (A, B, X, H), state machine of models.allocation.exits
    on each book's own holdings;
 7. Elfo on book B: the assets in protective exit or cooldown are excluded
    and recorded as deterministic overrides;
 8. risk gate v2 per book (exits as priority overrides) -> whole-share
    orders for t+1 -> decision waterfall per (book, asset), F1-checked;
 9. EOD review items (exits, Elfo divergences, data quality, model
    failures) to the injected review sink; cycle records.
Nothing here reads the intraday tables: the only intraday input is book X's
own ledger (its intraday fills), so C, A, B and A0 never depend on the pulse
(invariant N1). Analyst actions reach only H (N3).
All gates run in the universe (ticker) order, the same for every book.

Book H (ADR-07) is B plus an override layer on B's target BEFORE the gate:
at the EOD it receives B's target vector unchanged (same values, no
recomputation) and runs the same gate and fill path with its own state, so
without overrides H equals B bit for bit (invariant N5). An override is only
a `reject` of an elfo_divergence recorded by 09:00 New York of the next
session; at the next cycle, before the fill, the rejected assets get w_A of
that cycle, every other target stays B's, the same gate runs again with H's
state and H's still-pending orders of that decision are replaced (the
superseded ones are kept in H's cycle record).
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
from dataclasses import dataclass
from datetime import datetime, time as dtime
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, \
    Tuple

import numpy as np
import pandas as pd

from agent.anonymize import id_mapping
from agent.config import AgentConfigV2, epoch_config_hash, file_sha256
from agent.cycle import cost_bps_for_prompt, gate_limits, settlement_inputs
from agent.fast_loop import (
    allocator_params, compiled_from_record, feature_key_v2, run_fast_loop_v2,
)
from agent.feature_store import FeatureStore
from agent.governor import (
    STANCE_MULT, ElfoOutcome, ElfoRequest, GovernorInputs,
)
from agent.ledger import CostInputs, Ledger, OrderSpec
from agent.nyse import NY, session_ordinal
from agent.prompt import BookView
from models.allocation import costs
from models.allocation import waterfall as wf
from models.allocation.allocator import propose
from models.allocation.compiler import COMPILER_VERSION
from models.allocation.exits import (
    COOLDOWN, OPEN, PROTECTIVE, ExitDecision, ExitInputs, ExitParams,
    ExitState, exit_slippage, step,
)
from models.allocation.features import drawdown_label
from models.allocation.risk_gate import run_gate_v2

FINAL = {"done", "halted", "noop_stale", "noop_data_gate"}
EXIT_BOOKS = ("A", "B", "X", "H")


def final_statuses(cfg: AgentConfigV2) -> Set[str]:
    """Cycle statuses that close a session. Protocol v4
    (`hardening.noop_stale_retry`): a `noop_stale` session may be run again
    the same evening (the late bar can arrive); every other status stays
    final, and without `hardening` the set is the v3 one."""
    h = cfg.hardening
    if h is not None and h.noop_stale_retry:
        return FINAL - {"noop_stale"}
    return set(FINAL)


DESCRIPTIONS = {
    "C": "core: inverse-volatility weights, no signals, no exits",
    "A": "core + deterministic tilt and risk + exits",
    "B": "A modulated by the Elfo v2 + exits",
    "A0": "A without exit rules (shadow)",
    "X": "B + intraday protective exits at the hourly close (shadow)",
    "H": "B with the analyst's choices",
}


def books_of(cfg: AgentConfigV2) -> Tuple[str, ...]:
    out = list(cfg.books.protocol)
    if cfg.books.X.enabled:
        out.append("X")
    if cfg.books.H.enabled:
        out.append("H")
    return tuple(out)


def exit_params(cfg: AgentConfigV2) -> ExitParams:
    e = cfg.exits
    return ExitParams(k_s=e.k_s, tau_s=e.tau_s, cooldown=e.cooldown_sessions,
                      k_t=e.k_t, tau_t=e.tau_t, f_t=e.f_t,
                      target_gap=e.target_min_gap_sessions,
                      h_default=e.h_default)


def stance_weight(stance: Dict[str, Any], g: float, w_a: float,
                  w_cur: float) -> float:
    """w_B of one asset: g m(stance) w_A; HOLD keeps w_cur; an override
    passes w_A through (the exit step then applies)."""
    s = stance["stance"]
    if s == "OVERRIDE":
        return float(w_a)
    m = STANCE_MULT[s]
    return float(w_cur) if m is None else float(g) * m * float(w_a)


# ── deps ─────────────────────────────────────────────────────────────────
@dataclass
class CycleDepsV2:
    cfg: AgentConfigV2
    ledger: Ledger
    store: FeatureStore
    provider: Any
    engine: Any
    elfo: Callable[[ElfoRequest], ElfoOutcome]
    next_session: Callable[[str], str]
    review: Any = None          # emit_eod(), rejected_divergences()
    stop: Optional[threading.Event] = None
    namespace: str = "v2"
    cache_only: bool = False

    def stopped(self) -> bool:
        return self.stop is not None and self.stop.is_set()


def _sha_or_none(path) -> Optional[str]:
    return file_sha256(path) if path.exists() else None


def epoch_identity_v2(cfg: AgentConfigV2) -> Dict[str, Any]:
    from agent.prompt import PROMPT_V2_PATHS
    from agent.protocol import protocol_v2_path
    return {"epoch": "v2",
            "model_fingerprint": cfg.llm.pinned_fingerprint,
            "prompt_global_hash": _sha_or_none(PROMPT_V2_PATHS["global"]),
            "prompt_assets_hash": _sha_or_none(PROMPT_V2_PATHS["assets"]),
            "compiler_version": COMPILER_VERSION,
            "config_hash": epoch_config_hash(cfg),
            "protocol_hash": _sha_or_none(protocol_v2_path(cfg)),
            "universe_hash": cfg.universe.sha256}


def epoch_id_of(ident: Dict[str, Any]) -> str:
    key = "|".join(f"{k}={ident[k]}" for k in sorted(ident))
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def h_deadline(cfg: AgentConfigV2, session: str) -> datetime:
    hh, mm = (int(x) for x in cfg.review.h_deadline_local.split(":"))
    d = pd.Timestamp(session).date()
    return datetime.combine(d, dtime(hh, mm), tzinfo=NY)


# ── exits of one book ────────────────────────────────────────────────────
def evaluate_exits(led: Ledger, book: str, as_of: str, symbols: List[str],
                   comp: Dict[str, Any], closes: Dict[str, float],
                   p: ExitParams, intraday: Set[str] = frozenset()
                   ) -> Dict[str, ExitDecision]:
    """Exit decisions of `book` at the close of as_of (recorded)."""
    pos = led.positions(book)
    idx = session_ordinal(as_of)
    s1 = dict(zip(comp["tickers"], comp["risk"]["sigma1"]))
    h_t = (comp["diagnostics"].get("rough") or {}).get("h_tilde") or {}
    out: Dict[str, ExitDecision] = {}
    for t in symbols:
        prev = ExitState.from_dict(led.exit_state_before(book, t, as_of))
        q = float(pos.get(t, {}).get("qty", 0.0))
        held = q > 0
        f = comp["features"][t]
        x = ExitInputs(as_of, idx, held, float(closes[t]), s1.get(t),
                       h_t.get(t), pos[t]["avg_cost"] if held else None,
                       f["S_H"].value, f["S_C"].value)
        if t in intraday and prev.status == OPEN:
            st = ExitState(status=COOLDOWN, cooldown_left=p.cooldown,
                           level_s=prev.level_s, ratchet=prev.ratchet,
                           entry_session=prev.entry_session,
                           p_entry=prev.p_entry) if p.cooldown > 0 \
                else ExitState()
            dec = ExitDecision(PROTECTIVE, 0.0, prev.level_s, None,
                               {"session": as_of, "intraday": True})
        else:
            st, dec = step(prev, x, p)
        if st != ExitState() or prev != ExitState() or held:
            led.record_exit_level(as_of, book, t, dec.kind, dec.level_s,
                                  dec.level_t, st.to_dict(), dec.provenance)
        out[t] = dec
    return out


def _weights(led: Ledger, book: str, closes: Dict[str, float], nav: float,
             symbols: List[str]):
    pos = led.positions(book)
    held = {t: float(pos.get(t, {}).get("qty", 0.0)) for t in symbols}
    return {t: held[t] * closes[t] / nav for t in symbols}, held


def _sessions_since_rebalance(led: Ledger, book: str) -> int:
    fills = led.fills(book)
    last = fills[-1]["session"] if fills else ""
    return sum(1 for s in led.nav_history(book) if s["as_of"] > last)


def _b_run(led: Ledger, symbols: List[str], closes: Dict[str, float],
           nav_b: float, elfo: ElfoOutcome, alloc: Dict[str, Any],
           exits_b: Dict[str, ExitDecision]) -> BookRun:
    """Book B's target and causes (the B branch of the cycle), for H when
    B has already been decided in an earlier run of this session."""
    w_cur, _h = _weights(led, "B", closes, nav_b, symbols)
    target = {t: stance_weight(elfo.stances[t], elfo.g, alloc["w_A"][t],
                               w_cur[t]) for t in symbols}
    cause = {t: {k: elfo.stances[t].get(k) for k in
                 ("stance", "reason_code", "source")} for t in symbols}
    return BookRun("B", target, cause, exits_b)


# ── gate + orders + waterfall of one book ────────────────────────────────
@dataclass
class BookRun:
    book: str
    target: Dict[str, float]
    stance_cause: Dict[str, Any]
    exits: Dict[str, ExitDecision]


def gate_book(cfg: AgentConfigV2, led: Ledger, run: BookRun, as_of: str,
              valid_for: str, eid: Optional[str], symbols: List[str],
              alloc: Dict[str, Any], comp: Dict[str, Any],
              closes: Dict[str, float], snap: Dict[str, Any],
              day_ret: float, commission: Optional[float],
              stances: Optional[Dict[str, Dict[str, Any]]] = None
              ) -> Dict[str, Any]:
    """Risk gate v2 for one book, orders for valid_for, waterfall."""
    lim = gate_limits(cfg)
    risk = comp["risk"]
    sigma = np.asarray(risk["sigma_daily"], dtype=float)
    labels = comp["clusters"].get("labels")
    cl = None if labels is None else [labels.get(t) for t in symbols]
    spreads = np.array(risk["spreads"], dtype=float)
    adv = np.array([(a or 1.0) for a in risk["adv_usd"]], dtype=float)
    w_cur, held = _weights(led, run.book, closes, snap["nav"], symbols)
    caps, kinds = [], []
    for t in symbols:
        d = run.exits.get(t)
        caps.append(None if d is None or d.kind is None
                    else d.cap_factor * w_cur[t])
        kinds.append(None if d is None else d.kind)
    res = run_gate_v2(np.array([run.target[t] for t in symbols]),
                      np.array([w_cur[t] for t in symbols]),
                      np.array([held[t] for t in symbols]),
                      np.array([closes[t] for t in symbols]), snap["nav"],
                      sigma, cl, spreads, adv, commission or 0.0, lim,
                      snap["drawdown"], day_ret, caps, kinds)
    orders, records, rows = [], [], []
    for i, t in enumerate(symbols):
        dq = int(res["shares"][i] - held[t])
        if dq != 0:
            orders.append(OrderSpec(t, dq, float(res["w_final"][i]),
                                    note=kinds[i] or ""))
        pre = wf.pre_values(run.book, alloc["w_C"][t], alloc["w_hat"][t],
                            alloc["haircut"][t], alloc["w_A"][t],
                            run.target[t])
        causes = {"tilt": {"signal": alloc["signal"][t],
                           "no_signal": alloc["no_signal"][t]},
                  "haircut": alloc["haircuts_applied"][t] or None,
                  "g": {"g": alloc["g"]},
                  "stance": run.stance_cause.get(t),
                  **wf.gate_causes(res["binding"][i], res["theta"],
                                   kinds[i])}
        if run.book == "C":
            causes.update(tilt=None, haircut=None, g=None, stance=None)
        rec = wf.record(t, alloc["w_C"][t], pre,
                        wf.gate_values(res["steps"], i), causes, w_cur[t])
        d = run.exits.get(t)
        rec["provenance"] = {
            "exit": None if d is None else {
                "kind": d.kind, "level_s": d.level_s, "level_t": d.level_t},
            "w_cur": w_cur[t], "held": held[t], "close": closes[t]}
        records.append(rec)
        s = (stances or {}).get(t)
        rows.append({"ticker": t, "w_cur": w_cur[t],
                     "w_a": alloc["w_A"][t],
                     "w_b": run.target[t] if run.book in ("B", "X", "H")
                     else None,
                     "w_final": rec["w_final"],
                     "stance": s["stance"] if s else None,
                     "reason_code": s.get("reason_code") if s else None,
                     "evidence": s.get("evidence") if s else None,
                     "binding": res["binding"][i], "action": rec["action"]})
    if commission is not None:
        led.place_orders(run.book, as_of, valid_for, orders)
    led.record_waterfall(as_of, run.book, eid, records)
    led.record_decisions(as_of, run.book, rows)
    return {"orders": len(orders), "kill_switch": res["kill_switch"],
            "loss_day": res["loss_day"], "records": records}


def _stale_attempt(led: Ledger, books, as_of: str) -> int:
    """Number of `noop_stale` freshness failures already recorded for the
    session (protocol v4 retry counter, cycles.detail.attempt)."""
    n = 0
    for b in books:
        c = led.cycle(as_of, b)
        if c is not None and c["status"] == "noop_stale":
            det = json.loads(c["detail"]) if c["detail"] else {}
            n = max(n, int(det.get("attempt", 1)))
    return n


def _record_all(led, books, as_of, status, detail, ident):
    for b in books:
        led.record_cycle(as_of, b, status, epoch_id=None,
                         config_hash=ident["config_hash"],
                         prompt_hash=ident["prompt_assets_hash"],
                         compiler_version=ident["compiler_version"],
                         model_fingerprint=ident["model_fingerprint"],
                         detail=detail)


def _hashes(ident):
    return {"config_hash": ident["config_hash"],
            "prompt_hash": ident["prompt_assets_hash"],
            "compiler_version": ident["compiler_version"],
            "model_fingerprint": ident["model_fingerprint"]}


def _exit_fill_slippage(led: Ledger, book: str, fills: Sequence[Dict]):
    """Protective exits filled at the Open: slippage against the level."""
    if not fills:
        return
    notes = {o["order_key"]: o for o in led.orders(book)}
    for f in fills:
        o = notes.get(f["order_key"])
        if o is None or o["note"] != PROTECTIVE:
            continue
        lv = [r for r in led.exit_levels(o["as_of"], book)
              if r["ticker"] == f["ticker"]]
        if lv and lv[0]["level_s"] is not None:
            sl = exit_slippage(lv[0]["level_s"], f["fill_price"])
            led.record_exit_fill(f["order_key"], book, f["ticker"],
                                 f["session"], lv[0]["level_s"],
                                 f["fill_price"], sl["slippage_rel"], False)


def _intraday_exits(led: Ledger, as_of: str) -> Set[str]:
    return led.intraday_exit_tickers("X", as_of)


# ── H: B plus the analyst's overrides ────────────────────────────────────
def divergent_assets(stances: Dict[str, Dict[str, Any]],
                     target: Dict[str, float], w_a: Dict[str, float],
                     beta: float) -> List[str]:
    """Elfo divergences (review items): an Elfo stance other than ACCEPT
    moving the weight by at least beta from book A."""
    return [t for t in sorted(target)
            if stances[t].get("source") == "elfo"
            and stances[t]["stance"] != "ACCEPT"
            and abs(target[t] - w_a[t]) >= beta]


def _withdraw_pending(led: Ledger, book: str, as_of: str
                      ) -> List[Dict[str, Any]]:
    """Remove the still-PENDING orders of one decision (returns them)."""
    with led._lock, led._tx():
        rows = [dict(r) for r in led._all(
            "SELECT * FROM orders WHERE book = ? AND as_of = ? AND "
            "status = 'PENDING' ORDER BY order_key", (book, as_of))]
        led._conn.execute("DELETE FROM orders WHERE book = ? AND as_of = ? "
                          "AND status = 'PENDING'", (book, as_of))
    return rows


def _snapshot_at(led: Ledger, book: str, as_of: str):
    hist = led.nav_history(book)
    i = next(k for k, r in enumerate(hist) if r["as_of"] == as_of)
    return hist[i], (hist[i - 1] if i > 0 else None)


def apply_h_overrides(deps: CycleDepsV2, as_of: str, eid: Optional[str]
                      ) -> Optional[Dict[str, Any]]:
    """Apply the valid overrides on H's latest decision before as_of.

    Without any valid override nothing is written: H keeps the records it
    got at the EOD, identical to B's. With overrides the decision is taken
    again on the inputs of its own session (features, closes, NAV, EURUSD,
    exit state, B's persisted targets and stances)."""
    led, cfg = deps.ledger, deps.cfg
    prev = [c for c in led.cycles("H") if c["as_of"] < as_of
            and c["status"] == "done"]
    if not prev:
        return None
    last = prev[-1]
    det = json.loads(last["detail"]) if last["detail"] else {}
    t_prev = last["as_of"]
    if det.get("finalized"):
        return {"as_of": t_prev, "rejected": det.get("rejected", []),
                "orders": det.get("orders")}
    deadline = h_deadline(cfg, deps.next_session(t_prev))
    rejected: Set[str] = set()
    if deps.review is not None:
        rejected = set(deps.review.rejected_divergences(t_prev, deadline))
    rejected &= set(det.get("divergent") or [])
    if not rejected:
        return {"as_of": t_prev, "rejected": [], "orders": None}
    symbols = list(cfg.symbols)
    rec = deps.store.get_compiled(t_prev, COMPILER_VERSION,
                                  feature_key_v2(cfg, deps.namespace))
    comp = compiled_from_record(rec)
    alloc = propose(symbols, comp["features"], comp["global"],
                    allocator_params(cfg))
    closes = dict(zip(comp["tickers"], comp["risk"]["closes"]))
    snap, before = _snapshot_at(led, "H", t_prev)
    day_ret = snap["nav"] / before["nav"] - 1.0 if before else 0.0
    commission = costs.commission_usd(deps.provider.eurusd(t_prev),
                                      cfg.costs.commission_eur)
    b_steps = {r["ticker"]: {x["step"]: x for x in r["steps"]}
               for r in led.waterfall(t_prev, "B")}
    stances = json.loads(led.cycle(t_prev, "B")["detail"])["stances"]
    target, cause = {}, {}
    for t in symbols:
        if t in rejected:
            target[t] = alloc["w_A"][t]
            cause[t] = {"analyst": "reject",
                        "elfo": stances[t]["stance"]}
        else:
            target[t] = b_steps[t]["stance"]["value"]
            cause[t] = b_steps[t]["stance"]["cause"]
    p = exit_params(cfg)
    exits = {}
    for r in led.exit_levels(t_prev, "H"):
        cap = None if r["kind"] is None else (
            p.f_t if r["kind"] == "target_exit" else 0.0)
        exits[r["ticker"]] = ExitDecision(r["kind"], cap, r["level_s"],
                                          r["level_t"], r["provenance"])
    superseded = _withdraw_pending(led, "H", t_prev)
    out = gate_book(cfg, led, BookRun("H", target, cause, exits), t_prev,
                    deps.next_session(t_prev), eid, symbols, alloc, comp,
                    closes, snap, day_ret, commission, stances)
    if out["kill_switch"]:
        led.halt("H", "kill_switch", t_prev)
    det.update(finalized=True, rejected=sorted(rejected),
               deadline=deadline.isoformat(), orders=out["orders"],
               superseded_orders=superseded)
    led.record_cycle(t_prev, "H", last["status"], last["epoch_id"],
                     config_hash=last["config_hash"],
                     prompt_hash=last["prompt_hash"],
                     compiler_version=last["compiler_version"],
                     model_fingerprint=last["model_fingerprint"],
                     detail=det)
    return {"as_of": t_prev, "rejected": sorted(rejected),
            "orders": out["orders"]}


# ── the cycle ────────────────────────────────────────────────────────────
def run_cycle_v2(deps: CycleDepsV2, as_of: str) -> Dict[str, Any]:
    cfg, led = deps.cfg, deps.ledger
    symbols = list(cfg.symbols)
    books = books_of(cfg)
    ident = epoch_identity_v2(cfg)
    final = final_statuses(cfg)
    for b in books:
        led.create_book(b, cfg.costs.initial_nav_usd, as_of,
                        description=DESCRIPTIONS[b])
    done = {b: (led.cycle(as_of, b) or {}).get("status") for b in books}
    prior_stale = _stale_attempt(led, books, as_of) \
        if cfg.hardening is not None and cfg.hardening.noop_stale_retry \
        else 0
    if all(done[b] in final for b in books):
        return {"as_of": as_of, "status": "already_done"}
    ts = pd.Timestamp(as_of)
    eid = epoch_id_of(ident)
    items: List[Dict[str, Any]] = []

    # 1 — freshness ---------------------------------------------------------
    bars = deps.provider.bars(symbols, as_of)
    stale = [s for s in symbols if s not in bars or bars[s].empty
             or bars[s].index[-1] != ts]
    if stale:
        detail: Dict[str, Any] = {"stale": stale}
        if cfg.hardening is not None and cfg.hardening.noop_stale_retry:
            detail["attempt"] = _stale_attempt(led, books, as_of) + 1
        _record_all(led, books, as_of, "noop_stale", detail, ident)
        if deps.review is not None:
            deps.review.emit_eod(as_of, [{"type": "data_quality",
                                          "ticker": t, "held": False,
                                          "magnitude": 1.0,
                                          "reason": "no bar for the session",
                                          "detail": {"stale": True}}
                                         for t in stale])
        return {"as_of": as_of, "status": "noop_stale", "stale": stale}
    eurusd = deps.provider.eurusd(as_of)
    commission = costs.commission_usd(eurusd, cfg.costs.commission_eur)

    # 2 — H: the analyst's overrides on yesterday's decision --------------
    h_final = None
    if "H" in books and done["H"] not in final and not led.is_halted("H"):
        h_final = apply_h_overrides(deps, as_of, eid)

    # 3 — settlement at the Open --------------------------------------------
    inputs: Dict[str, CostInputs] = settlement_inputs(cfg, bars, ts)
    for b in books:
        if done[b] in final:
            continue
        if led.is_halted(b) and led.halt_reason(b) != "kill_switch":
            led.cancel_pending(b, "halted")
            continue
        fills = led.settle_session(b, as_of, inputs, eurusd,
                                   cfg.costs.commission_eur)
        _exit_fill_slippage(led, b, fills)
    if deps.stopped():
        return {"as_of": as_of, "status": "interrupted", "step": 3}

    # 4 — mark, kill switch, daily return ------------------------------------
    closes = {t: float(bars[t]["Close"].iloc[-1]) for t in symbols}
    snaps, day_ret = {}, {}
    for b in books:
        prev = led.last_snapshot(b, before=as_of)
        snaps[b] = led.mark_to_market(b, as_of, closes)
        day_ret[b] = snaps[b]["nav"] / prev["nav"] - 1.0 if prev else 0.0

    # 5 — Fast Loop v2 -----------------------------------------------------
    fl = run_fast_loop_v2(as_of, cfg, bars, deps.engine, deps.store,
                          deps.namespace, deps.cache_only)
    comp, alloc = fl.compiled, fl.allocation
    eng = comp["diagnostics"].get("engine") or {}
    for t, why in sorted((eng.get("failed_tickers") or {}).items()):
        items.append({"type": "data_quality", "ticker": t, "held": False,
                      "magnitude": 1.0, "reason": f"model inputs: {why}",
                      "detail": {"reason": why}})
    for t, err in sorted((eng.get("model_errors") or {}).items()):
        items.append({"type": "model_failure", "ticker": t, "held": False,
                      "magnitude": 1.0, "reason": "per-ticker model error",
                      "detail": {"error": err}})
    if not fl.gate["ok"] or comp["risk"]["sigma_daily"] is None:
        reason = fl.gate["reason"] or "sigma_unavailable"
        _record_all(led, books, as_of, "noop_data_gate",
                    {"reason": reason, **fl.gate}, ident)
        items.append({"type": "data_quality", "ticker": None, "held": False,
                      "magnitude": 1.0, "reason": f"data gate: {reason}",
                      "detail": fl.gate})
        if deps.review is not None:
            deps.review.emit_eod(as_of, items)
        return {"as_of": as_of, "status": "noop_data_gate",
                "reason": reason}
    if led.epoch(eid) is None:
        seed = int(eid[:8], 16)
        led.open_epoch(
            eid, seed=seed, anonymization=id_mapping(
                symbols, seed, cfg.anonymization.id_prefix,
                cfg.anonymization.id_width),
            opened_as_of=as_of, model_fingerprint=ident["model_fingerprint"],
            prompt_hash=ident["prompt_assets_hash"],
            compiler_version=ident["compiler_version"],
            config_hash=ident["config_hash"],
            params={"cost_bps": cost_bps_for_prompt(
                cfg, comp["risk"], cfg.costs.initial_nav_usd,
                commission or 3.4), **ident})
    ep = led.epoch(eid)
    led.record_features(as_of, eid, fl.doc)
    if deps.stopped():
        return {"as_of": as_of, "status": "interrupted", "step": 5}

    # 6 — exits per book -----------------------------------------------------
    p = exit_params(cfg)
    exits: Dict[str, Dict[str, ExitDecision]] = {}
    intraday = _intraday_exits(led, as_of)
    for b in ("A", "B", "X", "H"):
        if b in books and done[b] not in final and not led.is_halted(b):
            exits[b] = evaluate_exits(led, b, as_of, symbols, comp, closes,
                                      p, intraday if b == "X" else set())

    # 7 — Elfo on book B -----------------------------------------------------
    w_cur_b, _h = _weights(led, "B", closes, snaps["B"]["nav"], symbols)
    excluded = {t: d.kind for t, d in exits.get("B", {}).items()
                if d.excluded_from_elfo}
    gov_in = GovernorInputs(
        as_of, symbols, ep["anonymization"], comp["features"],
        comp["global"]["MODE_STRESS"], comp["global"]["GAP_Z"],
        {t: (comp["clusters"].get("labels") or {}).get(t) for t in symbols},
        w_cur_b, alloc["w_A"],
        BookView(snaps["B"]["nav"] / cfg.costs.initial_nav_usd,
                 snaps["B"]["cash"] / snaps["B"]["nav"],
                 snaps["B"]["drawdown"],
                 drawdown_label(snaps["B"]["drawdown"],
                                cfg.operations.dd_warn),
                 _sessions_since_rebalance(led, "B")),
        float(ep["params"]["cost_bps"]), cfg.operations.dd_warn)
    elfo = None
    if done["B"] not in final and not led.is_halted("B"):
        elfo = deps.elfo(ElfoRequest(gov_in, excluded))
        if elfo.interrupted:        # stop before an LLM call: nothing kept
            return {"as_of": as_of, "status": "interrupted", "step": 7}
        for c in elfo.calls:
            led.record_llm_call(
                as_of, f"B:{c['call']}", c["attempt"], epoch_id=eid,
                prompt_hash=c.get("prompt_hash"), raw_text=c.get("raw_text"),
                parsed=c.get("parsed"), valid=c.get("valid", False),
                violations=c.get("violations"),
                telemetry={**(c.get("telemetry") or {}),
                           "fingerprint": elfo.fingerprint})
        for ev in elfo.risk_events:
            led.record_risk_event(as_of, "B", ev["kind"], ev["subject"],
                                  ev.get("detail"))
    if elfo is None and done["B"] in final:          # resumed cycle
        det = json.loads(led.cycle(as_of, "B")["detail"] or "{}")
        if det.get("stances"):
            elfo = ElfoOutcome(True, det.get("fallback"), det["g_elfo"],
                               det["stances"], det.get("elfo_global"),
                               det.get("elfo_summary"))
    if elfo is None:                                   # B halted
        elfo = ElfoOutcome(False, "book_inactive", 1.0, {
            t: {"stance": "HOLD", "reason_code": None, "evidence": [],
                "source": "fallback"} for t in symbols})
    if deps.stopped():
        return {"as_of": as_of, "status": "interrupted", "step": 7}

    # 8 — gate, orders, waterfall per book ----------------------------------
    nxt = deps.next_session(as_of)
    out = {"as_of": as_of, "status": "done", "epoch": eid, "books": {},
           "h_finalized": h_final}
    b_run: Optional[BookRun] = None
    for b in books:
        if done[b] in final:
            continue
        if led.is_halted(b):
            led.record_cycle(as_of, b, "halted", eid, **_hashes(ident))
            out["books"][b] = "halted"
            continue
        if b == "H":                    # B's target before the gate
            if b_run is None:
                b_run = _b_run(led, symbols, closes, snaps["B"]["nav"],
                               elfo, alloc, exits.get("B", {}))
            run = BookRun("H", dict(b_run.target), dict(b_run.stance_cause),
                          exits.get("H", {}))
        elif b == "C":
            run = BookRun(b, dict(alloc["w_C"]), {}, {})
        elif b in ("A", "A0"):
            run = BookRun(b, dict(alloc["w_A"]), {},
                          exits.get("A", {}) if b == "A" else {})
        else:                                           # B and X
            w_cur, _h = _weights(led, b, closes, snaps[b]["nav"], symbols)
            target = {t: stance_weight(elfo.stances[t], elfo.g,
                                       alloc["w_A"][t], w_cur[t])
                      for t in symbols}
            cause = {t: {k: elfo.stances[t].get(k) for k in
                         ("stance", "reason_code", "source")}
                     for t in symbols}
            run = BookRun(b, target, cause, exits.get(b, {}))
            if b == "B":
                b_run = run
        res = gate_book(cfg, led, run, as_of, nxt, eid, symbols, alloc,
                        comp, closes, snaps[b], day_ret[b], commission,
                        elfo.stances if b in ("B", "X", "H") else None)
        if res["kill_switch"]:
            led.halt(b, "kill_switch", as_of)
            led.record_risk_event(as_of, b, "kill_switch", "",
                                  {"drawdown": snaps[b]["drawdown"]})
        if commission is None:
            led.record_risk_event(as_of, b, "no_fx_rate", "", None)
        detail = {
            "orders": res["orders"], "kill_switch": res["kill_switch"],
            "fallback": elfo.fallback if b in ("B", "X") else None,
            "g_elfo": elfo.g if b in ("B", "X") else None,
            "elfo_global": elfo.global_decision if b == "B" else None,
            "elfo_summary": elfo.summary if b == "B" else None,
            "stances": elfo.stances if b == "B" else None,
            "excluded": excluded if b == "B" else None}
        if prior_stale:                 # v4: this run recovered a noop_stale
            detail["recovered_after_stale_attempts"] = prior_stale
        if b == "H":                    # only H's record carries it
            detail["divergent"] = divergent_assets(
                elfo.stances, run.target, alloc["w_A"],
                cfg.review.divergence_beta)
        led.record_cycle(as_of, b, "done", eid, **_hashes(ident),
                         detail=detail)
        out["books"][b] = "done"
        if b == "B":
            beta = cfg.review.divergence_beta
            div = []
            for r in res["records"]:
                t = r["ticker"]
                st = elfo.stances[t]
                gap = abs(run.target[t] - alloc["w_A"][t])
                if st.get("source") == "elfo" and st["stance"] != "ACCEPT" \
                        and gap >= beta:
                    div.append(t)
                    items.append({
                        "type": "elfo_divergence", "ticker": t,
                        "held": None, "magnitude": gap / beta,
                        "reason": f"Proposta {st['stance']} "
                                  f"({st.get('reason_code')}): peso "
                                  f"{run.target[t]:.4f} contro "
                                  f"{alloc['w_A'][t]:.4f} del book A",
                        "detail": {"stance": st["stance"],
                                   "reason_code": st.get("reason_code"),
                                   "w_b": run.target[t],
                                   "w_a": alloc["w_A"][t]}})
            out["divergent"] = div

    # 9 — EOD review items ---------------------------------------------------
    held_any = {t for b in books for t, q in led.positions(b).items()
                if q["qty"] > 0}
    for b, decs in sorted(exits.items()):
        if b == "H":                    # H's exits are B's (no review item)
            continue
        for t, d in sorted(decs.items()):
            if d.kind in (PROTECTIVE, "target_exit"):
                items.append({"type": d.kind, "ticker": t, "held": True,
                              "magnitude": 1.0, "book": b,
                              "reason": _exit_reason(d, closes[t]),
                              "detail": {"book": b, "level_s": d.level_s,
                                         "level_t": d.level_t}})
    for it in items:
        if it.get("held") is None:
            it["held"] = it["ticker"] in held_any
    if elfo.fallback and elfo.fallback != "book_inactive":
        items.append({"type": "model_failure", "ticker": None,
                      "held": False, "magnitude": 1.0,
                      "reason": f"Elfo in fallback: {elfo.fallback}",
                      "detail": {"fallback": elfo.fallback}})
    if deps.review is not None:
        deps.review.emit_eod(as_of, items)
    out["review_items"] = len(items)
    return out


def _exit_reason(d: ExitDecision, close: float) -> str:
    if d.kind == PROTECTIVE:
        lvl = "—" if d.level_s is None else f"{math.exp(d.level_s):.2f}"
        return (f"Uscita protettiva: chiusura {close:.2f} sotto il livello "
                f"{lvl}")
    lvl = "—" if d.level_t is None else f"{math.exp(d.level_t):.2f}"
    return (f"Uscita su obiettivo: chiusura {close:.2f} sopra {lvl} con "
            "segnale esaurito")
