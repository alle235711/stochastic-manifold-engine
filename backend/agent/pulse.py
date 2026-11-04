"""
agent/pulse.py — the Fast-Pulse job (intraday clock, ADR-03, §3.2).
================================================================================
Runs hourly at hh:33 New York (10:33-15:33, Mon-Fri) inside the daemon and
covers the bars ending 10:30..15:30 (the last half hour is the EOD's). For
every closed 60m bar of the session not yet processed:
  * frozen EOD references: sigma_hat_1, previous close C_{t-1} and spreads
    from the compiled record of the last completed EOD, exit levels and
    holdings of books A, B, X and H from the ledger;
  * z scores with the active calibration (profile V, z*, B*), events
    shock_down / breakout_up / systemic_pulse, and the exit proximity of
    held positions (protective_breach_intraday, target_reached_intraday);
  * events -> pulse_events (idempotent key session|bar_end|ticker|type),
    review items -> review queue, one pulse_runs row per bar;
  * book X only (shadow): a protective breach of an X holding is sold at the
    bar close minus (half spread + penalty_bps) and recorded as an intraday
    exit fill; X then starts its cooldown at the next EOD.
It never writes the daily archives of the protocol books: the ledger rows it
touches belong to book X alone (invariant N1). Without a new closed bar the
run is a no-op (holidays and half days are handled by the data).

Price basis: yfinance daily bars are auto-adjusted retroactively (dividends,
splits) while the 60m bars are not, so historical daily closes and intraday
prices live on different bases. Every intraday price is mapped onto the
basis of the EOD reference with the factor C_{t-1}(daily) / C_{t-1}(last 60m
bar of the previous session); live the factor is 1 (up to rounding), in a
replay it removes the dividend adjustment accumulated since then. The
calibration uses the last 60m bar of the previous session as C_{d-1}.

Weekly calibration (Saturday 10:00 New York): profile, z* and B* from the
calibration_sessions sessions strictly before the calibration date,
versioned in pulse_calibration.

Own database: backend/data/agent_intraday.db (env AGENT_V2_INTRADAY_DB).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from agent.config import BACKEND_DIR, AgentConfigV2, epoch_config_hash
from agent.ledger import Ledger, paper_broker_paths
from agent.nyse import (
    NY, is_session, previous_session, session_close, session_ordinal,
)
from agent.review import CODE_VERSION, ReviewStore, notify_items
from models.allocation.compiler import COMPILER_VERSION
from models.allocation.exits import exit_slippage
from models.pulse import (
    breadth, calibrate, classify_bar, cumulative_z, exit_proximity,
)
from models.pulse.detectors import (
    BREAKOUT_UP, PROTECTIVE_BREACH, SHOCK_DOWN, SYSTEMIC, magnitude,
)

INTRADAY_ENV = "AGENT_V2_INTRADAY_DB"
DEFAULT_INTRADAY = BACKEND_DIR / "data" / "agent_intraday.db"
K_BARS = 7
EXIT_BOOKS = ("A", "B", "X", "H")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pulse_runs (
    session TEXT NOT NULL, bar_end TEXT NOT NULL, run_utc TEXT NOT NULL,
    status TEXT NOT NULL, n_scored INTEGER, n_events INTEGER,
    calibration_version TEXT, reference_as_of TEXT, delay_s REAL,
    breadth REAL, detail TEXT, PRIMARY KEY (session, bar_end));
CREATE TABLE IF NOT EXISTS pulse_events (
    key TEXT PRIMARY KEY, session TEXT NOT NULL, bar_end TEXT NOT NULL,
    ticker TEXT, type TEXT NOT NULL, z REAL, z_star REAL, magnitude REAL,
    price REAL, detail TEXT, created_utc TEXT NOT NULL,
    calibration_version TEXT, config_hash TEXT, input_hash TEXT,
    code_version TEXT);
CREATE TABLE IF NOT EXISTS pulse_calibration (
    version TEXT PRIMARY KEY, calibration_date TEXT NOT NULL,
    created_utc TEXT NOT NULL, payload TEXT NOT NULL);
"""


def resolve_intraday_path(path: Optional[os.PathLike] = None) -> Path:
    raw = path or os.environ.get(INTRADAY_ENV) or DEFAULT_INTRADAY
    return Path(raw).expanduser().resolve()


def _utc_iso(t) -> str:
    return pd.Timestamp(t).tz_convert("UTC").strftime("%Y-%m-%d %H:%M:%S")


class IntradayStore:
    def __init__(self, path: Optional[os.PathLike] = None,
                 busy_timeout_ms: int = 5000, readonly: bool = False):
        self.path = resolve_intraday_path(path)
        if self.path in paper_broker_paths():
            raise ValueError("refusing to open PaperBroker's database")
        self._lock = threading.RLock()
        if readonly:
            self._conn = sqlite3.connect(f"file:{self.path}?mode=ro",
                                         uri=True, check_same_thread=False)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self.path),
                                         check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        if not readonly:
            self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def run_done(self, session: str, bar_end: str) -> bool:
        """A bar is done once scored. The v4 rows `stale_reference` and
        `partial_discarded` mean "not scored": the bar is looked at again."""
        return self._conn.execute(
            "SELECT 1 FROM pulse_runs WHERE session = ? AND bar_end = ? "
            "AND status IN ('done', 'no_calibration')",
            (session, bar_end)).fetchone() is not None

    def put_run(self, row: Dict[str, Any]) -> None:
        cols = ", ".join(row)
        with self._lock, self._conn:
            self._conn.execute(f"INSERT OR REPLACE INTO pulse_runs ({cols}) "
                               f"VALUES ({', '.join('?' for _ in row)})",
                               list(row.values()))

    def put_events(self, events: Sequence[Dict[str, Any]]) -> int:
        n = 0
        with self._lock, self._conn:
            for e in events:
                cur = self._conn.execute(
                    "INSERT OR IGNORE INTO pulse_events (key, session, "
                    "bar_end, ticker, type, z, z_star, magnitude, price, "
                    "detail, created_utc, calibration_version, config_hash, "
                    "input_hash, code_version) VALUES "
                    "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (e["key"], e["session"], e["bar_end"], e.get("ticker"),
                     e["type"], e.get("z"), e.get("z_star"),
                     e.get("magnitude"), e.get("price"),
                     json.dumps(e.get("detail"), sort_keys=True,
                                default=str), e["created_utc"],
                     e.get("calibration_version"), e.get("config_hash"),
                     e.get("input_hash"), CODE_VERSION))
                n += cur.rowcount
        return n

    def events(self, since: Optional[str] = None,
               ticker: Optional[str] = None) -> List[Dict[str, Any]]:
        sql, args = "SELECT * FROM pulse_events WHERE 1 = 1", []
        if since:
            sql += " AND session >= ?"
            args.append(since)
        if ticker:
            sql += " AND ticker = ?"
            args.append(ticker)
        out = []
        for r in self._conn.execute(sql + " ORDER BY session, bar_end, "
                                    "ticker, type", args):
            d = dict(r)
            d["detail"] = json.loads(d["detail"]) if d["detail"] else None
            out.append(d)
        return out

    def runs(self, since: Optional[str] = None) -> List[Dict[str, Any]]:
        sql, args = "SELECT * FROM pulse_runs", []
        if since:
            sql += " WHERE session >= ?"
            args.append(since)
        return [dict(r) for r in self._conn.execute(
            sql + " ORDER BY session, bar_end", args)]

    def put_calibration(self, cal: Dict[str, Any], now: datetime) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO pulse_calibration (version, "
                "calibration_date, created_utc, payload) VALUES (?,?,?,?)",
                (cal["version"], cal["calibration_date"],
                 now.astimezone(timezone.utc).isoformat(),
                 json.dumps(cal, sort_keys=True)))

    def calibration(self, on_or_before: str) -> Optional[Dict[str, Any]]:
        """Latest calibration whose date is <= the session."""
        r = self._conn.execute(
            "SELECT payload FROM pulse_calibration WHERE calibration_date "
            "<= ? ORDER BY calibration_date DESC, created_utc DESC LIMIT 1",
            (on_or_before,)).fetchone()
        return json.loads(r["payload"]) if r else None

    def content_hash(self) -> str:
        h = hashlib.sha256()
        for t, order in (("pulse_runs", "session, bar_end"),
                         ("pulse_events", "key"),
                         ("pulse_calibration", "version")):
            for row in self._conn.execute(f"SELECT * FROM {t} ORDER BY "
                                          f"{order}"):
                h.update(repr(tuple(row)).encode())
        return h.hexdigest()


# ── frozen EOD references ────────────────────────────────────────────────
@dataclass
class References:
    as_of: str
    tickers: List[str]
    prev_close: Dict[str, float]
    sigma1: Dict[str, Optional[float]]
    spreads: Dict[str, float]
    levels: Dict[str, Dict[str, Dict[str, Optional[float]]]]  # book->t->
    held: Dict[str, Dict[str, float]]                         # book->t->q
    basis: Optional[Dict[str, float]] = None     # daily / intraday factor


def frozen_references(cfg: AgentConfigV2, ledger: Ledger, store,
                      session: str, namespace: str = "v2"
                      ) -> Optional[References]:
    """Daily references of the last completed EOD strictly before the
    session (the pulse never recomputes a daily quantity)."""
    from agent.fast_loop import feature_key_v2
    key = feature_key_v2(cfg, namespace)
    dates = [d for d in store.compiled_dates(COMPILER_VERSION, key)
             if d < session]
    if not dates:
        return None
    as_of = dates[-1]
    rec = store.get_compiled(as_of, COMPILER_VERSION, key)
    risk = rec["risk"]
    tick = list(rec["tickers"])
    levels: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {}
    held: Dict[str, Dict[str, float]] = {}
    books = {b["book"] for b in ledger.books()}
    for b in EXIT_BOOKS:
        if b not in books:
            continue
        held[b] = {t: float(p["qty"]) for t, p in
                   ledger.positions(b).items() if p["qty"] > 0}
        levels[b] = {r["ticker"]: {"level_s": r["state"].get("level_s")
                                   if r["state"].get("status") == "open"
                                   else None,
                                   "level_t": r["level_t"]}
                     for r in ledger.exit_levels(as_of, b)}
    return References(as_of, tick, dict(zip(tick, risk["closes"])),
                      dict(zip(tick, risk["sigma1"])),
                      dict(zip(tick, risk["spreads"])), levels, held)


def intraday_basis(provider, refs: References, now: datetime
                   ) -> Dict[str, float]:
    """C_{t-1}(daily reference) / close of the last 60m bar of the
    reference session, per ticker (1 when that bar is missing)."""
    lo = pd.Timestamp(f"{refs.as_of} 09:30", tz=NY)
    hi = pd.Timestamp(f"{refs.as_of} 23:59", tz=NY)
    bars = provider.intraday(refs.tickers, min(pd.Timestamp(now), hi),
                             since_utc=_utc_iso(lo))
    out = {}
    for t in refs.tickers:
        df = bars.get(t)
        c = refs.prev_close.get(t)
        if df is None or df.empty or not c:
            out[t] = 1.0
            continue
        last = float(df["Close"].iloc[-1])
        out[t] = float(c) / last if last > 0 else 1.0
    return out


def bar_index(start_utc: pd.Timestamp) -> int:
    """0-based index of a 60m bar in its session (09:30 -> 0)."""
    t = pd.Timestamp(start_utc).tz_convert(NY)
    return int(((t.hour * 60 + t.minute) - (9 * 60 + 30)) // 60)


# ── one bar ──────────────────────────────────────────────────────────────
def score_bar(refs: References, cal: Optional[Dict[str, Any]],
              prices: Dict[str, float], k: int, session: str,
              bar_end: str, cfg_hash: str, now: datetime
              ) -> List[Dict[str, Any]]:
    """Events of one bar (pure given its inputs)."""
    tick = refs.tickers
    events: List[Dict[str, Any]] = []
    created = now.astimezone(timezone.utc).isoformat(timespec="seconds")
    basis = refs.basis or {}
    prices = {t: p * basis.get(t, 1.0) for t, p in prices.items()}

    def ev(ticker, typ, **kw):
        base = {"key": f"{session}|{bar_end}|{ticker or 'GLOBAL'}|{typ}",
                "session": session, "bar_end": bar_end, "ticker": ticker,
                "type": typ, "created_utc": created, "config_hash": cfg_hash,
                "calibration_version": cal["version"] if cal else None}
        base.update(kw)
        base["input_hash"] = hashlib.sha256(json.dumps(
            [refs.as_of, ticker, kw.get("price"), kw.get("z")],
            default=str).encode()).hexdigest()[:16]
        events.append(base)

    if cal is not None:
        vk = cal["profile_cum"][min(k, len(cal["profile_cum"]) - 1)]
        p = np.array([prices.get(t, np.nan) for t in tick], dtype=float)
        c = np.array([refs.prev_close.get(t, np.nan) for t in tick])
        s = np.array([np.nan if refs.sigma1.get(t) is None
                      else refs.sigma1[t] for t in tick], dtype=float)
        z = cumulative_z(p, c, s, vk)
        zs = cal["z_star"]
        for t, typ, zi, pi in zip(tick, classify_bar(z, zs), z, p):
            if typ:
                ev(t, typ, z=float(zi), z_star=zs,
                   magnitude=magnitude(zi, zs), price=float(pi),
                   detail={"bar": k + 1, "V_k": vk})
        b = breadth(z)
        if b is not None and b >= cal["b_star"]:
            ev(None, SYSTEMIC, z=None, z_star=None,
               magnitude=b / cal["b_star"] if cal["b_star"] > 0 else 1.0,
               price=None, detail={"breadth": b, "b_star": cal["b_star"],
                                   "bar": k + 1})
    for b, lv in sorted(refs.levels.items()):
        for t, q in sorted(refs.held.get(b, {}).items()):
            L = lv.get(t)
            if L is None or t not in prices:
                continue
            typ = exit_proximity(prices[t], L["level_s"], L["level_t"])
            if typ:
                lvl = L["level_s"] if typ == PROTECTIVE_BREACH \
                    else L["level_t"]
                ev(t, typ, z=None, z_star=None, magnitude=1.0,
                   price=float(prices[t]),
                   detail={"book": b, "level": lvl,
                           "level_price": math.exp(lvl), "bar": k + 1})
    return events


def review_items(events: Sequence[Dict[str, Any]],
                 held_any: set) -> List[Dict[str, Any]]:
    """One review item per (ticker, type) of the bar; books merged."""
    merged: Dict[Any, Dict[str, Any]] = {}
    for e in events:
        key = (e["ticker"], e["type"])
        it = merged.get(key)
        books = [e["detail"]["book"]] if e["detail"] and "book" in \
            e["detail"] else []
        if it is None:
            merged[key] = {"type": e["type"], "ticker": e["ticker"],
                           "held": e["ticker"] in held_any,
                           "magnitude": e.get("magnitude") or 1.0,
                           "reason": _reason(e), "detail": {
                               "z": e.get("z"), "z_star": e.get("z_star"),
                               "price": e.get("price"), "books": books,
                               **(e["detail"] or {})}}
        else:
            it["detail"]["books"] = sorted(set(it["detail"]["books"]) |
                                           set(books))
    return list(merged.values())


def _reason(e: Dict[str, Any]) -> str:
    t = e["type"]
    if t in (SHOCK_DOWN, BREAKOUT_UP):
        word = "Calo" if t == SHOCK_DOWN else "Rialzo"
        return (f"{word} intraday anomalo: z = {e['z']:.2f} oltre la soglia "
                f"{e['z_star']:.2f}")
    if t == SYSTEMIC:
        d = e["detail"]
        return (f"Movimento diffuso: {d['breadth']:.0%} dell'universo con "
                f"|z| ≥ 2 (soglia {d['b_star']:.0%})")
    d = e["detail"]
    if t == PROTECTIVE_BREACH:
        return (f"Prezzo {e['price']:.2f} sotto il livello di uscita "
                f"protettiva {d['level_price']:.2f} (book {d['book']})")
    return (f"Prezzo {e['price']:.2f} sopra il livello di uscita su "
            f"obiettivo {d['level_price']:.2f} (book {d['book']})")


# ── the job ──────────────────────────────────────────────────────────────
@dataclass
class PulseDeps:
    cfg: AgentConfigV2
    ledger: Ledger
    store: Any                       # feature store (read)
    provider: Any                    # intraday(), eurusd()
    intraday: IntradayStore
    review: Optional[ReviewStore] = None
    refresh: Optional[Any] = None    # callable(now) that updates the cache
    namespace: str = "v2"
    notify: Optional[Any] = None


def run_pulse(deps: PulseDeps, now: Optional[datetime] = None
              ) -> Dict[str, Any]:
    """Process every closed, not yet processed bar of today's session.
    After session_close + grace the session belongs to the EOD: the run is
    refused before any refresh or write (a late, coalesced pulse after a
    suspension never races the EOD on book X), and a bar ending at or
    after the close (the last half hour, also on half days) is never
    scored."""
    now = now or datetime.now(timezone.utc)
    cfg = deps.cfg
    session = str(pd.Timestamp(now).tz_convert(NY).date())
    if not is_session(session):
        return {"session": session, "status": "not_a_session"}
    close = pd.Timestamp(session_close(session)).tz_convert("UTC")
    if pd.Timestamp(now) > close + pd.Timedelta(
            minutes=cfg.pulse.grace_minutes):
        return {"session": session, "status": "session_closed"}
    if deps.refresh is not None:
        deps.refresh(now)
    refs = frozen_references(cfg, deps.ledger, deps.store, session,
                             deps.namespace)
    if refs is None:
        return {"session": session, "status": "no_eod_reference"}
    hard = cfg.hardening
    if hard is not None:                       # protocol v4: stale reference
        age = reference_age_sessions(refs.as_of, session)
        if age > hard.pulse_reference_max_age_sessions:
            return _stale_reference_run(deps, refs, session, now, close, age)
    refs.basis = intraday_basis(deps.provider, refs, now)
    cal = deps.intraday.calibration(session)
    start = pd.Timestamp(f"{session} 09:30", tz=NY)
    bars = deps.provider.intraday(refs.tickers, now,
                                  since_utc=_utc_iso(start))
    ends = sorted({e for df in bars.values() for e in df["bar_end"]
                   if e < close})
    cfg_h = epoch_config_hash(cfg)
    done, total_events, discarded = [], 0, []
    for end in ends:
        end_s = _utc_iso(end)
        if deps.intraday.run_done(session, end_s):
            continue
        prices, k = {}, None
        for t, df in bars.items():
            row = df.loc[df["bar_end"] == end]
            if not row.empty:
                prices[t] = float(row["Close"].iloc[-1])
                k = bar_index(row.index[-1])
        if hard is not None:                   # protocol v4: partial bar
            cover = len(prices) / max(len(refs.tickers), 1)
            if cover < hard.pulse_min_bar_coverage:
                _put_unscored_run(deps, session, end_s, now, "partial_discarded",
                                  len(prices), refs.as_of, {
                                      "coverage": cover,
                                      "min_coverage":
                                      hard.pulse_min_bar_coverage,
                                      "n_universe": len(refs.tickers)})
                discarded.append(end_s)
                continue
        events = score_bar(refs, cal, prices, k or 0, session, end_s,
                           cfg_h, now)
        n_new = deps.intraday.put_events(events)
        held_any = {t for b in refs.held.values() for t in b}
        items = review_items(events, held_any)
        if deps.review is not None and items:
            ids = deps.review.emit_pulse(session, end_s, items, now)
            if deps.notify is not None:
                deps.notify([deps.review.item(i, now) for i in ids])
        x_fills = execute_book_x(deps, refs, events, session, end_s)
        z_b = [e for e in events if e["type"] == SYSTEMIC]
        deps.intraday.put_run({
            "session": session, "bar_end": end_s,
            "run_utc": now.astimezone(timezone.utc).isoformat(
                timespec="seconds"),
            "status": "done" if cal else "no_calibration",
            "n_scored": len(prices), "n_events": len(events),
            "calibration_version": cal["version"] if cal else None,
            "reference_as_of": refs.as_of,
            "delay_s": float((pd.Timestamp(now) - end).total_seconds()),
            "breadth": z_b[0]["detail"]["breadth"] if z_b else None,
            "detail": json.dumps({"new_events": n_new, "x_fills": x_fills,
                                  "review_items": len(items)})})
        done.append(end_s)
        total_events += len(events)
    out = {"session": session, "status": "done" if done else "no_new_bar",
           "bars": done, "events": total_events,
           "reference_as_of": refs.as_of,
           "calibration": cal["version"] if cal else None}
    if hard is not None:
        out["partial_discarded"] = discarded
    return out


def reference_age_sessions(reference_as_of: str, session: str) -> int:
    """NYSE sessions from the EOD reference to the pulse session: 1 when the
    reference is the EOD of the previous session (the nominal case)."""
    return session_ordinal(session) - session_ordinal(reference_as_of)


def _put_unscored_run(deps: "PulseDeps", session: str, end_s: str,
                      now: datetime, status: str, n_scored: int,
                      reference_as_of: str, detail: Dict[str, Any]) -> None:
    """pulse_runs row of a bar that was looked at but not scored (v4)."""
    end = pd.Timestamp(end_s, tz="UTC")
    deps.intraday.put_run({
        "session": session, "bar_end": end_s,
        "run_utc": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "status": status, "n_scored": int(n_scored), "n_events": 0,
        "calibration_version": None, "reference_as_of": reference_as_of,
        "delay_s": float((pd.Timestamp(now) - end).total_seconds()),
        "breadth": None, "detail": json.dumps(detail, sort_keys=True)})


def _stale_reference_run(deps: "PulseDeps", refs: References, session: str,
                         now: datetime, close: pd.Timestamp, age: int
                         ) -> Dict[str, Any]:
    """Protocol v4: the EOD reference is older than the previous session
    (a noop_stale or missed EOD): no event, no review item, no fill on X.
    One `stale_reference` row per closed bar, so the gap is countable; the
    bar is looked at again at the next pulse."""
    start = pd.Timestamp(f"{session} 09:30", tz=NY)
    bars = deps.provider.intraday(refs.tickers, now,
                                  since_utc=_utc_iso(start))
    ends = sorted({e for df in bars.values() for e in df["bar_end"]
                   if e < close})
    marked = []
    for end in ends:
        end_s = _utc_iso(end)
        if deps.intraday.run_done(session, end_s):
            continue
        _put_unscored_run(deps, session, end_s, now, "stale_reference", 0,
                          refs.as_of, {
                              "age_sessions": age, "max_age_sessions":
                              deps.cfg.hardening.
                              pulse_reference_max_age_sessions})
        marked.append(end_s)
    return {"session": session, "status": "stale_reference",
            "reference_as_of": refs.as_of, "age_sessions": age,
            "bars": marked}


def execute_book_x(deps: PulseDeps, refs: References,
                   events: Sequence[Dict[str, Any]], session: str,
                   bar_end: str) -> List[Dict[str, Any]]:
    """Book X (shadow): protective breaches of X holdings are sold at the
    bar close minus (half spread + penalty)."""
    cfg = deps.cfg
    if not cfg.books.X.enabled or "X" not in refs.held:
        return []
    if deps.ledger.is_halted("X"):
        return []
    eurusd = deps.provider.eurusd(refs.as_of)
    out = []
    for e in events:
        if e["type"] != PROTECTIVE_BREACH or e["detail"]["book"] != "X":
            continue
        t = e["ticker"]
        pen = cfg.books.X.penalty_bps * 1e-4
        price = e["price"] * (1.0 - (0.5 * refs.spreads.get(t, 0.0) + pen))
        key = f"X:{session}:{t}:intraday"
        fill = deps.ledger.fill_intraday("X", session, key, t, price,
                                         eurusd or 0.0,
                                         cfg.costs.commission_eur)
        if fill is None:
            continue
        lvl = e["detail"]["level"]
        sl = exit_slippage(lvl, price)
        deps.ledger.record_exit_fill(key, "X", t, session, lvl, price,
                                     sl["slippage_rel"], True)
        out.append({"ticker": t, "price": price, "bar_end": bar_end,
                    "slippage_rel": sl["slippage_rel"]})
    return out


# ── weekly calibration ───────────────────────────────────────────────────
def calibration_arrays(cache, tickers: Sequence[str], sessions: List[str],
                       sigma_window: int = 63):
    """(closes (D, N, K), prev_close (D, N), sigma1 (D, N)) from the cache:
    bar closes by bar index; C_{d-1} = close of the last 60m bar of the
    previous session (the same price basis as the bars); sigma_hat_1 from
    the daily log-returns up to d-1 (what the EOD knew before the session;
    returns do not depend on the adjustment basis)."""
    D, N = len(sessions), len(tickers)
    closes = np.full((D, N, K_BARS), np.nan)
    prev = np.full((D, N), np.nan)
    s1 = np.full((D, N), np.nan)
    pos = {d: i for i, d in enumerate(sessions)}
    lo = pd.Timestamp(f"{sessions[0]} 00:00", tz=NY)
    hi = pd.Timestamp(f"{sessions[-1]} 23:59", tz=NY)
    lo = lo - pd.Timedelta(days=7)            # the session before the first
    for j, t in enumerate(tickers):
        h = cache.h60(t, _utc_iso(lo), _utc_iso(hi))
        last_close: Dict[str, float] = {}
        if not h.empty:
            ny = h.index.tz_convert(NY)
            for ts, c, d in zip(h.index, h["Close"].to_numpy(),
                                [str(x.date()) for x in ny]):
                last_close[d] = float(c)          # bars are time-ordered
                i = pos.get(d)
                k = bar_index(ts)
                if i is not None and 0 <= k < K_BARS:
                    closes[i, j, k] = c
        daily = cache.daily(t)
        if daily.empty:
            continue
        cl = daily["Close"]
        lr = np.log(cl / cl.shift(1))
        sd = lr.rolling(sigma_window).std(ddof=1)
        for d, i in pos.items():
            before = cl.index[cl.index < pd.Timestamp(d)]
            if len(before):
                pd_ = str(before[-1].date())
                prev[i, j] = last_close.get(pd_, np.nan)
                v = sd.loc[before[-1]]
                s1[i, j] = float(v) if np.isfinite(v) else np.nan
    return closes, prev, s1


def run_calibration(cfg: AgentConfigV2, cache, intraday: IntradayStore,
                    calibration_date: str,
                    now: Optional[datetime] = None) -> Dict[str, Any]:
    """Calibrate on the sessions strictly before calibration_date."""
    now = now or datetime.now(timezone.utc)
    tickers = list(cfg.symbols)
    ref = tickers[0]
    days = sorted({str(pd.Timestamp(x).tz_convert(NY).date())
                   for x in cache.h60(ref).index})
    days = [d for d in days if d < calibration_date]
    sessions = days[-cfg.pulse.calibration_sessions:]
    if len(sessions) < cfg.pulse.profile_sessions:
        raise ValueError("not enough intraday history to calibrate")
    closes, prev, s1 = calibration_arrays(cache, tickers, sessions)
    p = cfg.pulse
    cal = calibrate(closes, prev, s1, sessions, calibration_date,
                    p.alpha_td, p.alpha_sys, p.profile_sessions,
                    p.winsor_quantile, p.breadth_z)
    intraday.put_calibration(cal, now)
    return cal


def last_saturday(day) -> str:
    d = pd.Timestamp(day).date()
    return str(d - timedelta(days=(d.weekday() - 5) % 7))


def previous_session_str(day) -> str:
    return str(previous_session(day))


def email_notifier(cfg: AgentConfigV2):
    """Daily-capped e-mail of high-priority items (off by default)."""
    state = {"day": None, "sent": 0}

    def notify(items):
        today = datetime.now(NY).date()
        if state["day"] != today:
            state.update(day=today, sent=0)
        state["sent"] += notify_items([i for i in items if i],
                                      cfg.email, state["sent"])
    return notify
