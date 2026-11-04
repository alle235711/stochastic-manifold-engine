"""
agent/readonly_v2.py — read-only views of the v2 archives for the API, the
interface and the Advisor's context provider.
================================================================================
Every database is opened through an SQLite URI with mode=ro (the daemon is
the only writer; the review queue is written only by the action route).
Nothing here recomputes a decision: every value is read from a persisted
record (ledger cycles, waterfall, exit levels, decisions, features; pulse
events; review items), so what the interface and the Advisor show is what
happened (principle 3).

Attention Router (ADR-02): a deterministic score that orders the assets for
the review queue and the universe table; it never decides what is computed:
    4 held in any book + 3 exit or cooldown in any book + 2 risk flag
    (RV_ALARM on, LZ_EXP high, ILLIQ high) + 1 directional signal (|S_H| or
    |S_C| >= 0.02) + 1 topological outlier (mean correlation distance
    z-score >= 2 on the covariance of the cycle)
"Focus" = the 25 highest scores (ties by ticker) with a positive score.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from agent.config import (
    AgentConfigV2, epoch_config_hash, load_config_v2, resolve_storage_path,
)

DISCLAIMER = ("Sistema di ricerca e supporto decisionale su portafogli "
              "simulati. Non esegue ordini reali e non fornisce "
              "raccomandazioni personalizzate.")
BOOKS_V2 = ("C", "A", "B", "A0", "X", "H")
FOCUS_N = 25


@dataclass(frozen=True)
class Paths:
    ledger: Path
    features: Path
    intraday: Path
    review: Path
    market: Path

    @classmethod
    def of(cls, cfg: AgentConfigV2) -> "Paths":
        s = cfg.storage
        return cls(resolve_storage_path(s.ledger_db, s.ledger_db_env),
                   resolve_storage_path(s.features_db, s.features_db_env),
                   resolve_storage_path(s.intraday_db, s.intraday_db_env),
                   resolve_storage_path(s.review_db, s.review_db_env),
                   resolve_storage_path(s.market_cache_db,
                                        s.market_cache_db_env))


def _ro(path: Path) -> Optional[sqlite3.Connection]:
    if not Path(path).exists():
        return None
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _rows(conn, sql: str, args=()) -> List[Dict[str, Any]]:
    if conn is None:                         # database file does not exist yet
        return []
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    except sqlite3.OperationalError:         # table not created yet
        return []


def _json(v: Optional[str]) -> Any:
    return json.loads(v) if v else None


class ReadOnlyV2:
    """All the read-only connections of one request."""

    def __init__(self, cfg: Optional[AgentConfigV2] = None,
                 paths: Optional[Paths] = None):
        self.cfg = cfg or load_config_v2()
        self.paths = paths or Paths.of(self.cfg)
        self.ledger = _ro(self.paths.ledger)
        self.features = _ro(self.paths.features)
        self.intraday = _ro(self.paths.intraday)
        self.review = _ro(self.paths.review)
        self.market = _ro(self.paths.market)

    def close(self) -> None:
        for c in (self.ledger, self.features, self.intraday, self.review,
                  self.market):
            if c is not None:
                c.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ── ledger ───────────────────────────────────────────────────────────
    def last_as_of(self) -> Optional[str]:
        if self.ledger is None:
            return None
        r = _rows(self.ledger, "SELECT MAX(as_of) AS d FROM waterfall")
        return r[0]["d"] if r and r[0]["d"] else None

    def cycles(self, as_of: str) -> Dict[str, Dict[str, Any]]:
        out = {}
        for r in _rows(self.ledger, "SELECT * FROM cycles WHERE as_of = ?",
                       (as_of,)):
            r["detail"] = _json(r["detail"])
            out[r["book"]] = r
        return out

    def waterfall(self, as_of: str, book: Optional[str] = None,
                  ticker: Optional[str] = None) -> List[Dict[str, Any]]:
        sql, args = "SELECT * FROM waterfall WHERE as_of = ?", [as_of]
        if book:
            sql += " AND book = ?"
            args.append(book)
        if ticker:
            sql += " AND ticker = ?"
            args.append(ticker)
        out = []
        for r in _rows(self.ledger, sql + " ORDER BY book, ticker", args):
            r["steps"] = _json(r["steps"])
            r["provenance"] = _json(r["provenance"])
            out.append(r)
        return out

    def exit_levels(self, as_of: str, book: Optional[str] = None,
                    ticker: Optional[str] = None) -> List[Dict[str, Any]]:
        sql, args = "SELECT * FROM exit_levels WHERE as_of = ?", [as_of]
        if book:
            sql += " AND book = ?"
            args.append(book)
        if ticker:
            sql += " AND ticker = ?"
            args.append(ticker)
        out = []
        for r in _rows(self.ledger, sql + " ORDER BY book, ticker", args):
            r["state"] = _json(r["state"])
            r["provenance"] = _json(r["provenance"])
            out.append(r)
        return out

    def exit_history(self, book: str, ticker: str, limit: int = 60
                     ) -> List[Dict[str, Any]]:
        rows = _rows(self.ledger, "SELECT as_of, kind, level_s, level_t, "
                     "state FROM exit_levels WHERE book = ? AND ticker = ? "
                     "ORDER BY as_of DESC LIMIT ?", (book, ticker, limit))
        for r in rows:
            r["state"] = _json(r["state"])
        return rows[::-1]

    def decisions(self, ticker: str, book: str = "B", limit: int = 10
                  ) -> List[Dict[str, Any]]:
        rows = _rows(self.ledger, "SELECT * FROM decisions WHERE ticker = ? "
                     "AND book = ? ORDER BY as_of DESC LIMIT ?",
                     (ticker, book, int(limit)))
        for r in rows:
            r["evidence"] = _json(r["evidence"])
            r["binding"] = _json(r["binding"])
        return rows

    def features_doc(self, as_of: str) -> Optional[Dict[str, Any]]:
        r = _rows(self.ledger, "SELECT payload FROM features WHERE as_of = ? "
                  "ORDER BY epoch_id LIMIT 1", (as_of,))
        return _json(r[0]["payload"]) if r else None

    def compiled_risk(self, as_of: str) -> Optional[Dict[str, Any]]:
        if self.features is None:
            return None
        r = _rows(self.features, "SELECT record FROM compiled WHERE "
                  "as_of = ? LIMIT 1", (as_of,))
        return _json(r[0]["record"]) if r else None

    def epoch(self) -> Optional[Dict[str, Any]]:
        r = _rows(self.ledger, "SELECT * FROM epochs ORDER BY opened_as_of "
                  "DESC LIMIT 1")
        if not r:
            return None
        e = r[0]
        e["params"] = _json(e["params"])
        e.pop("anonymization", None)            # never shown
        return e

    def nav(self) -> Dict[str, List[Dict[str, Any]]]:
        out: Dict[str, List[Dict[str, Any]]] = {}
        for r in _rows(self.ledger, "SELECT n.book, n.as_of, n.nav, "
                       "n.drawdown, b.initial_nav FROM nav_snapshots n JOIN "
                       "books b USING (book) ORDER BY n.as_of"):
            out.setdefault(r["book"], []).append(
                {"as_of": r["as_of"], "nav": r["nav"],
                 "nav_norm": r["nav"] / r["initial_nav"],
                 "drawdown": r["drawdown"]})
        return out

    def control(self) -> Dict[str, Dict[str, Any]]:
        return {r["book"]: {"halted": bool(r["halted"]),
                            "reason": r["reason"]}
                for r in _rows(self.ledger, "SELECT * FROM control")}

    def heartbeat(self) -> Optional[Dict[str, Any]]:
        r = _rows(self.ledger, "SELECT * FROM heartbeat WHERE id = 1")
        if not r:
            return None
        hb = r[0]
        hb["age_s"] = (datetime.now(timezone.utc)
                       - datetime.fromisoformat(hb["ts"])).total_seconds()
        return hb

    def positions(self) -> Dict[str, Dict[str, float]]:
        out: Dict[str, Dict[str, float]] = {}
        for r in _rows(self.ledger, "SELECT book, ticker, qty FROM "
                       "positions WHERE qty > 0"):
            out.setdefault(r["ticker"], {})[r["book"]] = r["qty"]
        return out

    # ── intraday, review, market ─────────────────────────────────────────
    def pulse_events(self, since: Optional[str] = None,
                     ticker: Optional[str] = None,
                     limit: int = 500) -> List[Dict[str, Any]]:
        if self.intraday is None:
            return []
        sql, args = "SELECT * FROM pulse_events WHERE 1 = 1", []
        if since:
            sql += " AND session >= ?"
            args.append(since)
        if ticker:
            sql += " AND ticker = ?"
            args.append(ticker)
        rows = _rows(self.intraday, sql + " ORDER BY session DESC, bar_end "
                     "DESC, ticker LIMIT ?", args + [int(limit)])
        for r in rows:
            r["detail"] = _json(r["detail"])
        return rows

    def pulse_runs(self, since: Optional[str] = None,
                   limit: int = 50) -> List[Dict[str, Any]]:
        if self.intraday is None:
            return []
        sql, args = "SELECT * FROM pulse_runs", []
        if since:
            sql += " WHERE session >= ?"
            args.append(since)
        rows = _rows(self.intraday, sql + " ORDER BY session DESC, bar_end "
                     "DESC LIMIT ?", args + [int(limit)])
        for r in rows:
            r["detail"] = _json(r["detail"])
        return rows

    def calibration(self) -> Optional[Dict[str, Any]]:
        if self.intraday is None:
            return None
        r = _rows(self.intraday, "SELECT payload FROM pulse_calibration "
                  "ORDER BY calibration_date DESC, created_utc DESC LIMIT 1")
        return _json(r[0]["payload"]) if r else None

    def review_items(self, status: Optional[str] = None,
                     since: Optional[str] = None,
                     ticker: Optional[str] = None,
                     limit: int = 500) -> List[Dict[str, Any]]:
        from agent.review import ReviewStore
        if not self.paths.review.exists():
            return []
        st = ReviewStore(self.paths.review, self.cfg.review,
                         _eod_time(self.cfg), readonly=True)
        try:
            items = st.items(status=status, since=since, limit=10_000)
        finally:
            st.close()
        if ticker:
            items = [i for i in items if i["ticker"] == ticker]
        return items[:limit]

    def data_freshness(self) -> Dict[str, Any]:
        if self.market is None:
            return {"available": False}
        d = _rows(self.market, "SELECT MAX(date) AS d FROM daily")
        h = _rows(self.market, "SELECT MAX(bar_end) AS e FROM h60")
        miss = _rows(self.market, "SELECT ticker, interval FROM status "
                     "WHERE data_missing = 1")
        last = _rows(self.market, "SELECT * FROM fetch_log ORDER BY id DESC "
                     "LIMIT 2")
        return {"available": True, "last_daily": d[0]["d"] if d else None,
                "last_h60_end_utc": h[0]["e"] if h else None,
                "data_missing": [f"{m['ticker']}:{m['interval']}"
                                 for m in miss],
                "last_fetch": [{k: r[k] for k in ("interval", "started_utc",
                                                  "seconds", "n_missing")}
                               for r in last]}


def _eod_time(cfg):
    from datetime import time as dtime
    return dtime(cfg.schedule.eod_hour, cfg.schedule.eod_minute)


# ── attention router ─────────────────────────────────────────────────────
def outlier_z(record: Optional[Dict[str, Any]]) -> Dict[str, float]:
    """Mean correlation-distance z-score per ticker (M2 geometry) from the
    covariance of the cycle's compiled record."""
    if not record or record["risk"].get("sigma_daily") is None:
        return {}
    cov = np.asarray(record["risk"]["sigma_daily"], dtype=float)
    sd = np.sqrt(np.clip(np.diag(cov), 1e-18, None))
    rho = np.clip(cov / np.outer(sd, sd), -1.0, 1.0)
    dist = np.sqrt(2.0 * (1.0 - rho))
    n = dist.shape[0]
    mean_d = (dist.sum(axis=1)) / max(n - 1, 1)
    s = float(mean_d.std(ddof=1)) if n > 2 else 0.0
    z = (mean_d - mean_d.mean()) / s if s > 0 else np.zeros(n)
    return dict(zip(record["tickers"], [float(x) for x in z]))


def attention(ticker: str, held: bool, exit_kinds: List[str],
              feats: Dict[str, Dict[str, Any]], out_z: Optional[float]
              ) -> Dict[str, Any]:
    def val(n):
        return (feats.get(n) or {}).get("value")
    risk = val("RV_ALARM") == 1.0 or \
        (feats.get("LZ_EXP") or {}).get("label") == "high" or \
        (feats.get("ILLIQ") or {}).get("label") == "high"
    sig = any(v is not None and abs(v) >= 0.02
              for v in (val("S_H"), val("S_C")))
    outlier = out_z is not None and out_z >= 2.0
    terms = {"held": 4 * held, "exit": 3 * bool(exit_kinds),
             "risk": 2 * risk, "signal": 1 * sig, "outlier": 1 * outlier}
    return {"score": sum(terms.values()), "terms": terms}


def universe(ro: ReadOnlyV2, as_of: Optional[str] = None
             ) -> Dict[str, Any]:
    """One row per ticker of the cycle as_of (latest by default)."""
    as_of = as_of or ro.last_as_of()
    if as_of is None:
        return {"as_of": None, "rows": []}
    doc = ro.features_doc(as_of) or {"features": {}, "global": {}}
    wf = ro.waterfall(as_of)
    exits = ro.exit_levels(as_of)
    held = ro.positions()
    cyc = ro.cycles(as_of)
    stances = ((cyc.get("B") or {}).get("detail") or {}).get("stances") or {}
    zmap = outlier_z(ro.compiled_risk(as_of))
    items = ro.review_items(since=as_of)
    rows: Dict[str, Dict[str, Any]] = {}
    for r in wf:
        t = r["ticker"]
        row = rows.setdefault(t, {"ticker": t, "weights": {},
                                  "actions": {}, "exits": {}})
        row["weights"][r["book"]] = r["w_final"]
        row["actions"][r["book"]] = r["action"]
        row["w_core"] = r["w_core"]
        if r["book"] == "A":
            row["w_a"] = next(s["value"] for s in r["steps"]
                              if s["step"] == "g")
        if r["book"] == "B":
            row["w_b"] = next(s["value"] for s in r["steps"]
                              if s["step"] == "stance")
    for e in exits:
        if e["kind"]:
            rows.setdefault(e["ticker"], {"ticker": e["ticker"],
                                          "weights": {}, "actions": {},
                                          "exits": {}})["exits"][
                e["book"]] = e["kind"]
    out = []
    for t in sorted(rows):
        row = rows[t]
        feats = doc["features"].get(t, {})
        row["features"] = feats
        row["stance"] = stances.get(t)
        row["held"] = sorted(held.get(t, {}))
        row["outlier_z"] = zmap.get(t)
        mine = [i for i in items if i["ticker"] == t]
        row["review"] = {"n": len(mine), "max_priority": max(
            (i["priority"] for i in mine), default=0.0)}
        row["attention"] = attention(t, bool(row["held"]),
                                     list(row["exits"].values()), feats,
                                     row["outlier_z"])
        out.append(row)
    ranked = sorted((r for r in out if r["attention"]["score"] > 0),
                    key=lambda r: (-r["attention"]["score"], r["ticker"]))
    focus = {r["ticker"] for r in ranked[:FOCUS_N]}
    for r in out:
        r["focus"] = r["ticker"] in focus
    return {"as_of": as_of, "global": doc.get("global"), "rows": out}


def overview(ro: ReadOnlyV2) -> Dict[str, Any]:
    cfg = ro.cfg
    as_of = ro.last_as_of()
    cyc = ro.cycles(as_of) if as_of else {}
    b = (cyc.get("B") or {}).get("detail") or {}
    doc = ro.features_doc(as_of) if as_of else None
    nav = ro.nav()
    control = ro.control()
    books = []
    for bk in BOOKS_V2:
        s = nav.get(bk) or []
        books.append({"book": bk, "last": s[-1] if s else None,
                      "status": (cyc.get(bk) or {}).get("status"),
                      "halted": control.get(bk, {}).get("halted", False)})
    tele = []
    for r in _rows(ro.ledger, "SELECT as_of, book, attempt, valid, "
                   "violations, telemetry FROM llm_calls WHERE as_of = ? "
                   "ORDER BY book, attempt", (as_of,)) if as_of else []:
        t = _json(r["telemetry"]) or {}
        tele.append({"as_of": r["as_of"], "call": r["book"],
                     "attempt": r["attempt"], "valid": bool(r["valid"]),
                     "violations": _json(r["violations"]),
                     "latency_s": t.get("latency_s"),
                     "prompt_tokens": t.get("prompt_tokens"),
                     "completion_tokens": t.get("completion_tokens"),
                     "finish_reason": t.get("finish_reason"),
                     "fingerprint": t.get("fingerprint")})
    today = datetime.now(timezone.utc).date().isoformat()
    ev_today = ro.pulse_events(since=today)
    runs = ro.pulse_runs(limit=1)
    items = ro.review_items(limit=10_000)
    return {
        "disclaimer": DISCLAIMER,
        "enabled": cfg.enabled,
        "heartbeat": ro.heartbeat(),
        "epoch": ro.epoch(),
        "config_hash": epoch_config_hash(cfg),
        "protocol": {"file": cfg.protocol.file},
        "last_eod": {"as_of": as_of, "books": {
            k: v["status"] for k, v in cyc.items()}},
        "last_pulse": runs[0] if runs else None,
        "data": ro.data_freshness(),
        "halts": control,
        "global": {"regime": (b.get("elfo_global") or {}).get("regime"),
                   "gross_multiplier": b.get("g_elfo"),
                   "summary": b.get("elfo_summary"),
                   "fallback": b.get("fallback"),
                   "features": (doc or {}).get("global")},
        "books": books,
        "pulse_today": {"n": len(ev_today), "by_type": _count(
            e["type"] for e in ev_today)},
        "review": {"open": sum(1 for i in items if i["status"] in
                               ("new", "acknowledged")),
                   "by_status": _count(i["status"] for i in items)},
        "telemetry": tele,
    }


def _count(it) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for x in it:
        out[x] = out.get(x, 0) + 1
    return out


# ── meta (thresholds shown by the interface come from here) ───────────────
def meta(cfg: AgentConfigV2, ro: Optional[ReadOnlyV2] = None
         ) -> Dict[str, Any]:
    """Configuration values behind every tooltip threshold (ADR-08)."""
    from models.allocation.features import DIRECTIONAL_EDGES
    cal = ro.calibration() if ro is not None else None
    lab, ex, pu, rv = cfg.labels, cfg.exits, cfg.pulse, cfg.review
    return {
        "disclaimer": DISCLAIMER,
        "epoch": "v2",
        "books": {"protocol": list(cfg.books.protocol),
                  "X": cfg.books.X.enabled, "H": cfg.books.H.enabled,
                  "X_penalty_bps": cfg.books.X.penalty_bps},
        "thresholds": {
            "directional": {"none": DIRECTIONAL_EDGES[0],
                            "weak": DIRECTIONAL_EDGES[1],
                            "moderate": DIRECTIONAL_EDGES[2]},
            "mode_stress": {"elevated": lab.mode_stress_elevated,
                            "high": lab.mode_stress_high},
            "gap_z_high": lab.gap_z_high, "lz_exp_high": lab.lz_exp_high,
            "illiq_bps": {"mid": lab.illiq_mid_bps,
                          "high": lab.illiq_high_bps},
            "dd_warn": cfg.operations.dd_warn, "dd_kill": cfg.limits.dd_kill,
            "loss_day": cfg.limits.loss_day,
            "limits": cfg.limits.model_dump(),
            "min_trade_bps": cfg.costs.min_trade_bps,
            "participation_max": cfg.liquidity.participation_max,
            "haircuts": cfg.haircuts.model_dump(),
            "exits": ex.model_dump(),
            "pulse": {**pu.model_dump(),
                      "z_star": cal["z_star"] if cal else None,
                      "b_star": cal["b_star"] if cal else None,
                      "calibration_version": cal["version"] if cal
                      else None,
                      "calibration_date": cal["calibration_date"] if cal
                      else None,
                      "profile": cal["profile"] if cal else None},
            "review": {**rv.model_dump(),
                       "formula": "priority = s_type * (1 + 2*held) * "
                                  "min(3, m)"},
            "advisor": cfg.advisor.model_dump(),
            "authority": cfg.authority.model_dump(),
        },
        "schedule": cfg.schedule.model_dump(),
        "universe": {"n": cfg.universe.n_symbols,
                     "sha256": cfg.universe.sha256,
                     "frozen_as_of": str(cfg.universe.frozen_as_of)},
        "initial_nav_usd": cfg.costs.initial_nav_usd,
    }


def exits_view(ro: ReadOnlyV2, book: Optional[str] = None,
               as_of: Optional[str] = None) -> Dict[str, Any]:
    """Exit levels of the latest cycle, with provenance and the
    first-passage diagnostic recorded by the EOD."""
    as_of = as_of or ro.last_as_of()
    if as_of is None:
        return {"as_of": None, "levels": []}
    rows = [r for r in ro.exit_levels(as_of, book)
            if r["state"].get("status") != "flat" or r["kind"]]
    return {"as_of": as_of, "levels": rows}


def halt_v2(book: str, cfg: Optional[AgentConfigV2] = None
            ) -> Dict[str, Any]:
    """Halt one v2 book (with the v1 halt, the only mutation of a ledger
    exposed to the API; re-arming is CLI only)."""
    from agent.ledger import Ledger
    cfg = cfg or load_config_v2()
    if book not in BOOKS_V2:
        raise ValueError(f"unknown book {book!r}")
    led = Ledger(Paths.of(cfg).ledger)
    try:
        if not any(b["book"] == book for b in led.books()):
            led.create_book(book, cfg.costs.initial_nav_usd, "api")
        led.halt(book, "manual_halt_api", None)
        return {"book": book, "halted": True, "epoch": "v2"}
    finally:
        led.close()
