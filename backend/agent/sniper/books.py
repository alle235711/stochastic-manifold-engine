"""
agent/sniper/books.py — one step of the Intraday Sniper (design §4, S6, S7).
================================================================================
Books (simulated, USD, one Ledger in agent_sniper.db; ids "<kind>:<ticker>"):
  BH      long at the Open of 09:30, flat at flat_at (benchmark, no limits)
  S0      rule A of agent.sniper.rules on the market payload
  S       the local Elfo model on the same payload (full mode only)
  S0_opt, S_opt   followers: the same targets as S0 / S, filled at the
          OPTIMISTIC Open(t+1) of the decision interval (sensitivity only)

Fill rule (approval 7): an order decided at instant u fills at the Open of
the first 5m bar starting at or after u (u = step time + elapsed compute and
LLM time), +- half the frozen spread, plus the commission in USD at the
session's EURUSD (last close before the session). Time-triggered orders (BH
entry at the open, flat at flat_at) are known in advance and fill at the
5m bar starting at their scheduled time. Orders settle at the first step at
which their fill bar is closed (bar_end <= now - grace); a missing fill bar
is replaced by the next closed bar of the session (event
fill_bar_substituted).

Step at bar_end t (now >= t + grace): finalise earlier open sessions ->
session row (peers, spread, fx frozen) -> BH entry -> settlement -> mark at
Close(t) -> daily stop -> payload and decisions (decision bars, not late)
-> forced flat at flat_at -> close of the session at its last bar.

Hard limits (S and S0; never BH): daily_stop_pct of the session-start NAV
(forced FLAT, entries blocked for the rest of the session);
max_trades_per_session orders including the final flat: an entry is
accepted only if orders + 2 <= max (it reserves its exit); exits are never
blocked. A book with an unsettled order does not place a new one.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

import pandas as pd

from agent.ledger import (
    CostInputs, EXPIRED, FILLED, Ledger, OrderSpec, PENDING,
)
from agent.nyse import is_session
from agent.sniper import rules
from agent.sniper.clock import SessionClock, fmt, parse, session_of_ts, utc
from agent.sniper.config import sniper_config_hash
from agent.sniper.features import (
    StaleBar, compute_market_payload, cost_sigma, decision_payload,
)
from agent.sniper.store import SniperStore
from models.allocation import costs

log = logging.getLogger("agent.sniper")

BH, S0, S = "BH", "S0", "S"
FOLLOWERS = {S0: "S0_opt", S: "S_opt"}
LONG, FLAT = rules.LONG, rules.FLAT
DECISION, ENTRY, EXIT_FLAT, STOP = "decision", "entry", "flat", "stop"


def book_id(kind: str, ticker: str) -> str:
    return f"{kind}:{ticker}"


def default_peers(ticker: str, n: int) -> List[str]:
    from utils.geometry_guard import resolve_peers_safe
    basket, _err = resolve_peers_safe(ticker, n_peers=n + 1)
    return [p for p in basket if p != ticker][:n]


@dataclass
class SniperDeps:
    cfg: Any
    ticker: str
    store: SniperStore
    ledger: Ledger
    provider: Any                         # bars(ticker, interval, now, since)
    backend: Any = None                   # None: --no-llm, book S not run
    refresh: Optional[Callable[[Any, str], Any]] = None
    peers: Optional[List[str]] = None     # frozen basket (replay)
    resolve_peers: Callable[[str, int], List[str]] = default_peers
    features: Callable[..., Any] = compute_market_payload
    clock_fn: Callable[[], float] = time.perf_counter
    protocol: Optional[Dict[str, Any]] = None   # frozen protocol (live)
    status: Dict[str, Any] = field(default_factory=dict)

    @property
    def full(self) -> bool:
        return self.backend is not None


# ── small helpers on the ledger ──────────────────────────────────────────
def _position(ledger: Ledger, book: str, ticker: str) -> float:
    p = ledger.positions(book).get(ticker)
    return float(p["qty"]) if p else 0.0


def _orders(ledger: Ledger, book: str, session: str) -> List[Dict]:
    return [o for o in ledger.orders(book)
            if (o["note"] or "").startswith(session + "|")]


def _pending(ledger: Ledger, book: str) -> List[Dict]:
    return ledger.orders(book, PENDING)


def _decisions_before(ledger: Ledger, book: str, session_open: str,
                      bar_end: str) -> int:
    return ledger._conn.execute(
        "SELECT COUNT(*) FROM decisions WHERE book = ? AND as_of >= ? AND "
        "as_of < ?", (book, session_open, bar_end)).fetchone()[0]


def _note(session: str, kind: str, interval: str) -> str:
    return f"{session}|{kind}|{interval}"


def _note_interval(note: str) -> str:
    return (note or "||").split("|")[2]


class Step:
    """State of one step (kept small and explicit)."""

    def __init__(self, deps: SniperDeps, now):
        self.deps = deps
        self.cfg = deps.cfg
        self.tk = deps.ticker
        self.now = utc(now)
        self.t0 = deps.clock_fn()
        self.grace = pd.Timedelta(minutes=self.cfg.schedule.grace_minutes)
        self.session = str(session_of_ts(self.now))
        self.clock = SessionClock.of(self.session, self.cfg)
        self.t = self.clock.latest_bar_end(self.now, self.grace)
        self.events: List[Dict[str, Any]] = []
        self.orders: List[Dict[str, Any]] = []

    # instants and bars
    def elapsed(self) -> pd.Timedelta:
        return pd.Timedelta(seconds=max(0.0, self.deps.clock_fn() - self.t0))

    def bars(self, interval: str, since) -> pd.DataFrame:
        return self.deps.provider.bars(self.tk, interval, self.now,
                                       fmt(since))

    def event(self, book: str, kind: str, detail=None,
              bar_end: Optional[str] = None) -> None:
        be = bar_end or fmt(self.t)
        self.deps.store.put_event(self.tk, be, self.session, book, kind,
                                  detail)
        self.events.append({"book": book, "kind": kind})


# ── session row ──────────────────────────────────────────────────────────
def ensure_session(deps: SniperDeps, clock: SessionClock
                   ) -> Optional[Dict[str, Any]]:
    """Frozen per-session inputs; None when no S0 calibration exists."""
    cfg, st, tk = deps.cfg, deps.store, deps.ticker
    sess = str(clock.session)
    row = st.session(sess, tk)
    if row is not None:
        return row
    cal = st.calibration(tk, cfg.instrument.interval, sess)
    if cal is None:
        return None
    if deps.peers is not None:
        peers = list(deps.peers)
    elif cfg.instrument.peers is not None:
        peers = list(cfg.instrument.peers)
    else:
        peers = deps.resolve_peers(tk, cfg.instrument.max_peers)
    peers = [p for p in peers if p != tk][:cfg.instrument.max_peers]
    spread = (cfg.costs.spread_bps * 1e-4 if cfg.costs.spread_bps is not
              None else float(cal["spread"]))
    from agent.sniper.governor import prompt_file_hash
    row = {"session": sess, "ticker": tk,
           "mode": "full" if deps.full else "no_llm",
           "interval": cfg.instrument.interval, "peers": json.dumps(peers),
           "peers_hash": hashlib.sha256(json.dumps(peers).encode())
           .hexdigest()[:16],
           "spread": spread, "eurusd": st.fx_before(sess),
           "config_hash": sniper_config_hash(cfg),
           "prompt_hash": prompt_file_hash(cfg),
           "s0_version": cal["version"], "status": "open",
           "detail": json.dumps({"thresholds": cal["thresholds"],
                                 "calibration_window": [cal["window_from"],
                                                        cal["window_to"]],
                                 "protocol": deps.protocol})}
    st.put_session(row)
    return st.session(sess, tk)


def active_books(deps: SniperDeps, srow: Dict[str, Any]) -> List[str]:
    kinds = [BH, S0, FOLLOWERS[S0]]
    if srow["mode"] == "full":
        kinds += [S, FOLLOWERS[S]]
    return [book_id(k, deps.ticker) for k in kinds]


def ensure_books(deps: SniperDeps, books: Sequence[str],
                 session: str) -> None:
    for b in books:
        deps.ledger.create_book(b, deps.cfg.book.nav_usd, session,
                                description="intraday sniper (simulated)")


# ── orders ───────────────────────────────────────────────────────────────
def place(step: Step, book: str, target: str, kind: str, as_of: str,
          fill_start, fill_interval: str, ref_price: Optional[float]
          ) -> Optional[Dict[str, Any]]:
    """Order that moves `book` to `target`; None when nothing to do."""
    led, tk = step.deps.ledger, step.tk
    pos = _position(led, book, tk)
    if target == LONG and pos <= 0:
        snap = led.last_snapshot(book)
        nav = snap["nav"] if snap else led.cash(book)
        if not ref_price or ref_price <= 0:
            return None
        qty = math.floor(step.cfg.book.position_frac * nav / ref_price)
    elif target == FLAT and pos > 0:
        qty = -int(round(pos))
    else:
        return None
    if qty == 0:
        return None
    led.place_orders(book, as_of, fmt(fill_start), [OrderSpec(
        tk, int(qty), note=_note(step.session, kind, fill_interval))])
    o = {"book": book, "kind": kind, "qty": int(qty),
         "fill_start": fmt(fill_start), "interval": fill_interval}
    step.orders.append(o)
    return o


def settle(step: Step, books: Sequence[str], srow: Dict[str, Any],
           session_over: bool = False) -> int:
    """Fill every pending order whose fill bar (or a later bar of the same
    session) is closed."""
    led, tk = step.deps.ledger, step.tk
    n = 0
    for b in books:
        for o in _pending(led, b):
            start = parse(o["valid_for_session"])
            iv = _note_interval(o["note"])
            sess = str(session_of_ts(start))
            clock = step.clock if sess == step.session else \
                SessionClock.of(sess, step.cfg)
            df = step.bars(iv, start - pd.Timedelta(seconds=1))
            df = df.loc[(df.index >= start) & (df.index < clock.close_utc)]
            if df.empty:
                if session_over:
                    led._conn.execute(
                        "UPDATE orders SET status = ?, reason = 'no_bar' "
                        "WHERE order_key = ?", (EXPIRED, o["order_key"]))
                    step.event(b, "order_expired_no_bar",
                               {"order": o["order_key"]})
                continue
            bar = df.iloc[0]
            if df.index[0] != start:
                step.event(b, "fill_bar_substituted",
                           {"order": o["order_key"],
                            "used": fmt(df.index[0])})
            led.settle_session(b, o["valid_for_session"],
                               {tk: CostInputs(open=float(bar["Open"]),
                                               spread=float(srow["spread"]))},
                               srow["eurusd"],
                               step.cfg.costs.commission_eur)
            n += 1
    return n


def session_start_nav(led: Ledger, book: str, clock: SessionClock) -> float:
    snap = led.last_snapshot(book, before=fmt(clock.open_utc))
    if snap is not None:
        return float(snap["nav"])
    return float(next(x["initial_nav"] for x in led.books()
                      if x["book"] == book))


def stopped(step: Step, book: str) -> bool:
    return bool(step.deps.store.events(step.tk, step.session, book,
                                       "daily_stop"))


def entry_allowed(step: Step, book: str) -> bool:
    used = [o for o in _orders(step.deps.ledger, book, step.session)
            if o["status"] in (FILLED, PENDING)]
    return (not stopped(step, book) and
            len(used) + 2 <= step.cfg.book.max_trades_per_session)


# ── the step ─────────────────────────────────────────────────────────────
def run_step(deps: SniperDeps, now) -> Dict[str, Any]:
    now = utc(now)
    sess_d = session_of_ts(now)
    if not is_session(sess_d):
        return {"session": str(sess_d), "status": "not_a_session"}
    step = Step(deps, now)
    if step.t is None:
        return {"session": step.session, "status": "before_first_bar"}
    t_s = fmt(step.t)
    out = {"session": step.session, "bar_end": t_s}
    if deps.store.step_done(deps.ticker, t_s):
        return {**out, "status": "already_done"}
    if deps.refresh is not None:
        deps.refresh(now, step.session)
    finalize_previous(deps, step.session, now)
    srow = ensure_session(deps, step.clock)
    if srow is None:
        _record(step, "no_calibration", {})
        return {**out, "status": "no_calibration"}
    books = active_books(deps, srow)
    ensure_books(deps, books, step.session)
    led, tk, cfg = deps.ledger, deps.ticker, deps.cfg
    clock = step.clock
    iv = cfg.instrument.interval
    fiv = cfg.instrument.fill_interval
    day = step.bars(iv, clock.open_utc - pd.Timedelta(seconds=1))
    day = day.loc[day.index < clock.close_utc]
    bh = book_id(BH, tk)
    # 1. BH entry (time-triggered at the open)
    if not _orders(led, bh, step.session) and not day.empty:
        place(step, bh, LONG, ENTRY, f"{step.session} open",
              clock.open_utc, fiv, float(day["Open"].iloc[0]))
    # 2. settlement
    settle(step, books, srow)
    # 3. mark at Close(t)
    row = day.loc[day["bar_end"] == step.t]
    stale = row.empty
    close_t = None if stale else float(row["Close"].iloc[-1])
    if stale:
        step.event("*", "stale_bar", {"expected": t_s})
    marks = {}
    for b in books:
        marks[b] = led.mark_to_market(b, t_s, {tk: close_t} if close_t
                                      else {})["nav"]
    # 4. daily stop (S0, S)
    stop_pct = cfg.book.daily_stop_pct / 100.0
    forced: Dict[str, str] = {}
    for kind in (S0, S):
        b = book_id(kind, tk)
        if b not in books or stopped(step, b):
            continue
        nav0 = session_start_nav(led, b, clock)
        if marks[b] <= nav0 * (1.0 - stop_pct):
            step.event(b, "daily_stop", {"nav": marks[b], "nav0": nav0})
            if _position(led, b, tk) > 0:
                forced[kind] = STOP
    late = (now - (step.t + step.grace)).total_seconds() > \
        cfg.schedule.max_decision_delay_s
    decided: Dict[str, Any] = {}
    if clock.is_decision_bar(step.t) and step.t < clock.flat_at:
        if stale:
            pass
        elif late:
            step.event("*", "late_step", {"delay_s": (now - step.t)
                                          .total_seconds()})
        else:
            decided = decide(step, srow, books, close_t, forced)
    for kind in forced:                       # stops outside a decision
        if kind not in decided:
            _apply(step, kind, FLAT, STOP, close_t,
                   step.now + step.elapsed())
    # 5. forced flat at flat_at (time-triggered)
    if step.t >= clock.flat_at:
        flatten(step, books, clock.flat_at)
    # 6. close of the session at its last bar
    status = "done"
    if step.t >= clock.close_utc:
        status = close_session(step, books, srow)
    _record(step, status if not stale else "stale_bar",
            {"decisions": decided, "orders": step.orders,
             "events": step.events, "late": late})
    return {**out, "status": status, "decisions": decided,
            "orders": step.orders, "events": [e["kind"] for e in
                                              step.events]}


def _record(step: Step, status: str, detail: Dict[str, Any]) -> None:
    step.deps.store.put_step({
        "ticker": step.tk, "bar_end": fmt(step.t), "session": step.session,
        "run_utc": fmt(step.now),
        "delay_s": float((step.now - step.t).total_seconds()),
        "status": status, "detail": detail})


def _apply(step: Step, kind: str, target: str, order_kind: str,
           ref_price: Optional[float], instant) -> Optional[Dict]:
    """Order of a decision book and of its optimistic follower."""
    led, tk, cfg = step.deps.ledger, step.tk, step.cfg
    t_s = fmt(step.t)
    out = None
    b = book_id(kind, tk)
    if _pending(led, b):
        step.event(b, "pending_fill", {"target": target})
    else:
        out = place(step, b, target, order_kind, t_s,
                    step.clock.fill_bar_start(instant),
                    cfg.instrument.fill_interval, ref_price)
    f = book_id(FOLLOWERS[kind], tk)
    if not _pending(led, f):
        place(step, f, target, order_kind, t_s, step.t,
              cfg.instrument.interval, ref_price)
    return out


def decide(step: Step, srow: Dict[str, Any], books: Sequence[str],
           close_t: float, forced: Dict[str, str]) -> Dict[str, Any]:
    deps, cfg, tk, led = step.deps, step.cfg, step.tk, step.deps.ledger
    t_s = fmt(step.t)
    try:
        mp = deps.features(deps.provider, cfg, tk, srow["peers"], step.t,
                           step.now)
    except StaleBar as exc:
        step.event("*", "stale_bar", {"detail": str(exc)})
        return {}
    deps.store.put_payload(tk, t_s, step.session, mp.features,
                           mp.payload_hash, mp.diagnostics, mp.compute_ms)
    th = srow["detail"]["thresholds"]
    open_s = fmt(step.clock.open_utc)
    out: Dict[str, Any] = {"payload_hash": mp.payload_hash}
    # S0
    b0 = book_id(S0, tk)
    if S0 in forced:
        _apply(step, S0, FLAT, STOP, close_t, step.now + step.elapsed())
        led.record_decisions(t_s, b0, [{"ticker": tk, "stance": FLAT,
                                        "reason_code": "DAILY_STOP",
                                        "action": "FLAT"}])
        out[S0] = "DAILY_STOP"
    else:
        prior = prior_risk(step, th, cfg.s0.confirm_bars)
        first = _decisions_before(led, b0, open_s, t_s) == 0
        pos = LONG if _position(led, b0, tk) > 0 else FLAT
        d = rules.s0_decide(mp.features, th, pos, first, prior,
                            cfg.s0.confirm_bars)
        target = d.target
        if target == LONG and pos == FLAT and not entry_allowed(step, b0):
            target, blocked = FLAT, True
        else:
            blocked = False
        o = _apply(step, S0, target, DECISION, close_t,
                   step.now + step.elapsed())
        led.record_decisions(t_s, b0, [{
            "ticker": tk, "stance": d.target, "reason_code": d.reason_code,
            "evidence": d.evidence,
            "binding": {"shock": d.shock, "gap": d.gap, "blocked": blocked,
                        "thresholds": th},
            "action": _action(o)}])
        out[S0] = {"target": d.target, "reason": d.reason_code,
                   "blocked": blocked}
    # S
    bs = book_id(S, tk)
    if bs in books:
        out[S] = decide_s(step, srow, mp, close_t, forced)
    return out


def _action(o: Optional[Dict[str, Any]]) -> str:
    if o is None:
        return "NONE"
    return "BUY" if o["qty"] > 0 else "SELL"


def prior_risk(step: Step, th, confirm_bars: int) -> List[Optional[bool]]:
    """RISK of the previous confirm_bars - 1 decision bars (oldest first)."""
    out = []
    m = pd.Timedelta(minutes=step.clock.minutes)
    for k in range(confirm_bars - 1, 0, -1):
        e = step.t - k * m
        if not step.clock.is_decision_bar(e):
            out.append(None)
            continue
        p = step.deps.store.payload(step.tk, fmt(e))
        if p is None:
            out.append(None)
            continue
        sh, gp = rules.risk_flags(p["payload"], th)
        out.append(sh or gp)
    return out


def decide_s(step: Step, srow: Dict[str, Any], mp, close_t: float,
             forced: Dict[str, str]) -> Dict[str, Any]:
    from agent.sniper.governor import run_sniper
    deps, cfg, tk, led = step.deps, step.cfg, step.tk, step.deps.ledger
    t_s = fmt(step.t)
    b = book_id(S, tk)
    if S in forced:
        _apply(step, S, FLAT, STOP, close_t, step.now + step.elapsed())
        led.record_decisions(t_s, b, [{"ticker": tk, "stance": FLAT,
                                       "reason_code": "DAILY_STOP",
                                       "action": "FLAT"}])
        return {"target": FLAT, "reason": "DAILY_STOP"}
    pos = LONG if _position(led, b, tk) > 0 else FLAT
    allowed = entry_allowed(step, b)
    commission = costs.commission_usd(srow["eurusd"],
                                      cfg.costs.commission_eur)
    snap = led.last_snapshot(b)
    notional = cfg.book.position_frac * (snap["nav"] if snap else
                                         cfg.book.nav_usd)
    payload = decision_payload(
        mp.features, pos, step.clock.bars_to_flat(step.t), allowed,
        cost_sigma(commission, notional, float(srow["spread"]),
                   mp.diagnostics.get("sigma_bar")))
    first = _decisions_before(led, b, fmt(step.clock.open_utc), t_s) == 0
    res = run_sniper(cfg, payload, deps.backend, now=step.now,
                     close_utc=step.clock.close_utc, preload=first)
    c = res.call or {}
    led.record_llm_call(t_s, b, 1, epoch_id=None,
                        prompt_hash=c.get("prompt_hash"),
                        raw_text=c.get("raw_text"), parsed=c.get("parsed"),
                        valid=bool(c.get("valid")),
                        violations=c.get("violations"),
                        telemetry={**(c.get("telemetry") or {}),
                                   "payload_hash": mp.payload_hash})
    if not res.ok:
        step.event(b, "llm_fallback", {"reason": res.fallback})
        led.record_risk_event(t_s, b, "llm_fallback", res.fallback or "")
        led.record_decisions(t_s, b, [{"ticker": tk, "stance": pos,
                                       "reason_code": None,
                                       "binding": {"fallback": res.fallback},
                                       "action": "NONE"}])
        return {"target": pos, "fallback": res.fallback}
    instant = step.now + step.elapsed()
    o = _apply(step, S, res.target, DECISION, close_t, instant)
    led.record_decisions(t_s, b, [{
        "ticker": tk, "stance": res.target, "reason_code": res.reason_code,
        "evidence": res.evidence, "binding": {"llm_action": res.action},
        "action": _action(o)}])
    return {"target": res.target, "action": res.action,
            "reason": res.reason_code, "latency_s": round(res.latency_s, 3)}


def flatten(step: Step, books: Sequence[str], flat_at) -> None:
    """Time-triggered flat of every book at flat_at (cancels unsettled
    decision orders first)."""
    led, cfg = step.deps.ledger, step.cfg
    for b in books:
        pend = _pending(led, b)
        if any(o["note"].split("|")[1] == EXIT_FLAT for o in pend):
            continue
        if pend:
            led.cancel_pending(b, "superseded_by_flat_at")
        follower = b.split(":")[0] in FOLLOWERS.values()
        iv = cfg.instrument.interval if follower else \
            cfg.instrument.fill_interval
        place(step, b, FLAT, EXIT_FLAT, f"{step.session} flat", flat_at, iv,
              None)


def close_session(step: Step, books: Sequence[str], srow: Dict[str, Any]
                  ) -> str:
    """Settle what remains; a position still open (missing flat bar) is
    closed at the last close of the session (late_flat)."""
    led, tk = step.deps.ledger, step.tk
    settle(step, books, srow, session_over=True)
    day = step.bars(step.cfg.instrument.interval,
                    step.clock.open_utc - pd.Timedelta(seconds=1))
    day = day.loc[day.index < step.clock.close_utc]
    last = float(day["Close"].iloc[-1]) if not day.empty else None
    for b in books:
        led.cancel_pending(b, "session_closed")
        q = _position(led, b, tk)
        if q > 0:
            if last is None:
                step.event(b, "late_flat_pending", {})
                continue
            key = f"{step.session} late_flat"
            led.place_orders(b, key, fmt(step.clock.close_utc), [OrderSpec(
                tk, -int(round(q)), note=_note(step.session, EXIT_FLAT,
                                               "close"))])
            led.settle_session(b, fmt(step.clock.close_utc),
                               {tk: CostInputs(open=last,
                                               spread=float(srow["spread"]))},
                               srow["eurusd"], step.cfg.costs.commission_eur)
            step.event(b, "late_flat", {"price": last})
        led.mark_to_market(b, fmt(step.clock.close_utc),
                           {tk: last} if last else {})
    open_left = [b for b in books if _position(led, b, tk) > 0]
    status = "closed" if not open_left else "open"
    step.deps.store.set_session_status(step.session, tk, status)
    return "closed" if not open_left else "close_pending"


def finalize_previous(deps: SniperDeps, session: str, now) -> None:
    """Close earlier sessions left open (crash, missing data): no
    overnight position survives the next step (design §4)."""
    for row in deps.store.sessions(deps.ticker):
        if row["session"] >= session or row["status"] == "closed":
            continue
        clock = SessionClock.of(row["session"], deps.cfg)
        step = Step(deps, now)
        step.session, step.clock, step.t = row["session"], clock, \
            clock.close_utc
        books = active_books(deps, row)
        settle(step, books, row)
        flatten(step, books, clock.flat_at)
        settle(step, books, row)
        status = close_session(step, books, row)
        log.info("finalised %s %s: %s", deps.ticker, row["session"], status)
