"""
services/sniper_query.py — read-only views of the Intraday Sniper runner and
of its simulated signals for the API (routes/sniper.py).
================================================================================
Every read of the sniper database uses SQLite mode=ro (SignalStore readonly);
nothing here writes. Every payload carries the fixed DISCLAIMER and is
sanitised (NaN / inf -> None) so the JSON never contains NaN.

Status = process liveness (services.sniper_supervisor) + the runner's own
state row (runner_state), re-read against the current clock:
  off | crashed                       no live runner (crashed: orphan
                                      pidfile or recorded crash)
  starting                            live, no state written since start
  waiting_market                      live, NYSE closed now
  stale_data | uncalibrated | running live, market open (stale_data also
                                      when the runner has not stepped for
                                      longer than (stale_after_bars + 1)
                                      bars after the first bar was due)
"""

from __future__ import annotations

import math
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from agent.nyse import NY, is_session
from agent.sniper import outcomes as oc
from agent.sniper.signal_config import load_signal_config
from agent.sniper.signal_store import SignalStore
from agent.sniper.signals import (
    INTERVAL_MINUTES, LIVE_STATUSES, next_open_utc, session_bounds,
)

DISCLAIMER = ("Output di modelli stocastici a scopo esclusivamente di "
              "ricerca accademica. Segnali e portafogli sono simulati; "
              "nessun ordine viene inviato. Non costituisce consulenza né "
              "sollecitazione all'investimento. Sotto l'ipotesi di assenza "
              "di drift il valore atteso è nullo al lordo e negativo al "
              "netto dei costi.")
STATES = ("off", "starting", "running", "waiting_market", "stale_data",
          "crashed", "uncalibrated")


def sanitize(obj: Any) -> Any:
    """NaN / inf -> None, recursively (JSON without NaN)."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize(v) for v in obj]
    if hasattr(obj, "item") and not isinstance(obj, (str, bytes)):
        try:
            return sanitize(obj.item())
        except (TypeError, ValueError):
            return obj
    return obj


def envelope(**payload) -> Dict[str, Any]:
    return sanitize({**payload, "disclaimer": DISCLAIMER})


def default_db_path() -> Path:
    from agent.sniper.config import load_sniper_config, resolve_db_path
    return resolve_db_path(load_sniper_config())


def open_ro(path: Optional[Path] = None) -> Optional[SignalStore]:
    try:
        return SignalStore(path or default_db_path(), readonly=True)
    except (FileNotFoundError, OSError):
        return None
    except Exception:                         # corrupt or locked: no data
        return None


def _utc(s: Optional[str]) -> Optional[pd.Timestamp]:
    if not s:
        return None
    t = pd.Timestamp(s)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _ny(s: Optional[str]) -> Optional[str]:
    t = _utc(s)
    return None if t is None else t.tz_convert(NY).strftime("%Y-%m-%d %H:%M")


def market_open(now: pd.Timestamp) -> bool:
    d = now.tz_convert(NY).date()
    if not is_session(d):
        return False
    op, cl = session_bounds(d)
    return op <= now < cl


# ── status ───────────────────────────────────────────────────────────────
def assemble_status(sup: Dict[str, Any], store: Optional[SignalStore],
                    now: Optional[datetime] = None, scfg=None
                    ) -> Dict[str, Any]:
    now = pd.Timestamp(now or datetime.now(timezone.utc))
    now = now.tz_localize("UTC") if now.tzinfo is None else \
        now.tz_convert("UTC")
    scfg = scfg or load_signal_config()
    ticker, interval = sup.get("ticker"), sup.get("interval")
    rs = store.runner_state(ticker, interval) if (store is not None and
                                                  ticker) else None
    mopen = market_open(now)
    out: Dict[str, Any] = {
        "state": "off", "ticker": ticker, "interval": interval,
        "data_source": None, "fallback_reason": None, "last_bar_end": None,
        "last_bar_end_ny": None, "data_age_s": None, "market_open": mopen,
        "next_open_utc": next_open_utc(now).strftime("%Y-%m-%d %H:%M:%S"),
        "signals_state": None, "signals_reason": None, "rule": None,
        "last_eval": None, "process": {
            k: sup.get(k) for k in ("supported", "running", "pid",
                                    "started_utc", "cmdline", "last_exit",
                                    "log_path")}}
    out["next_open_ny"] = _ny(out["next_open_utc"])
    if rs is not None:
        det = rs.get("detail") or {}
        last_end = _utc(rs.get("last_bar_end"))
        out.update({"data_source": rs.get("data_source"),
                    "fallback_reason": rs.get("fallback_reason"),
                    "last_bar_end": rs.get("last_bar_end"),
                    "last_bar_end_ny": _ny(rs.get("last_bar_end")),
                    "data_age_s": None if last_end is None else
                    float((now - last_end).total_seconds()),
                    "signals_state": rs.get("signals_state"),
                    "signals_reason": det.get("signals_reason"),
                    "rule": det.get("rule"),
                    "last_eval": det.get("last_eval"),
                    "last_step_utc": rs.get("last_step_utc")})
    if not sup.get("running"):
        out["state"] = "crashed" if sup.get("state") == "crashed" else "off"
        return out
    started = _utc(sup.get("started_utc"))
    updated = _utc(rs.get("updated_utc")) if rs else None
    if rs is None or rs.get("state") in ("starting", "stopped") or (
            started is not None and updated is not None and
            updated < started.floor("s")):
        out["state"] = "starting"
        return out
    if not mopen:
        out["state"] = "waiting_market"
        return out
    state = rs.get("state")
    minutes = INTERVAL_MINUTES.get(interval or "", 5)
    op, _cl = session_bounds(now.tz_convert(NY).date())
    grace = pd.Timedelta(minutes=3)
    limit = pd.Timedelta(minutes=(scfg.stale_after_bars + 1) * minutes)
    first_due = op + pd.Timedelta(minutes=minutes) + grace
    last_step = _utc(rs.get("last_step_utc"))
    hung = now > first_due + limit and (last_step is None or
                                        now - last_step > limit)
    if state in ("stale_data", "uncalibrated") and not hung:
        out["state"] = state
    elif hung:
        out["state"] = "stale_data"
    elif state == "waiting_market":           # first bar not stepped yet
        out["state"] = "running"
    else:
        out["state"] = state if state in STATES else "running"
    return out


# ── signals ──────────────────────────────────────────────────────────────
def _mark(store: SignalStore, sig: Dict[str, Any]) -> Optional[Dict]:
    """Latest close after the signal bar (1m if newer, else Delta)."""
    best = None
    for iv in ("1m", sig["interval"]):
        df = store.bars(sig["ticker"], iv, sig["bar_end"])
        if not df.empty:
            row = df.iloc[-1]
            cand = {"price": float(row["close"]),
                    "bar_end": row["bar_end"].strftime("%Y-%m-%d %H:%M:%S"),
                    "interval": iv, "source": row["source"]}
            if best is None or cand["bar_end"] > best["bar_end"]:
                best = cand
    return best


def signal_view(sig: Dict[str, Any], store: Optional[SignalStore] = None
                ) -> Dict[str, Any]:
    side = sig["side"]
    filled = sig.get("entry") is not None
    v = {k: sig.get(k) for k in (
        "signal_id", "ticker", "interval", "rule", "session", "bar_end",
        "slot", "n_b", "side", "z", "z_star", "sigma2", "S", "H", "k_tp",
        "k_sl", "a", "b", "e_ref", "tp_ref", "sl_ref", "entry", "tp", "sl",
        "spread", "commission_usd", "notional", "p_tp_T", "p_sl_T",
        "p_tp_inf", "ev_h0", "status", "void_reason", "data_source",
        "fill_bar_start", "expiry_bar_end", "calibration_version",
        "config_hash")}
    v.update({"filled": filled,
              "bar_end_ny": _ny(sig["bar_end"]),
              "fill_ny": _ny(sig["fill_bar_start"]),
              "expiry_ny": _ny(sig["expiry_bar_end"]),
              "rr": sig["k_tp"] / sig["k_sl"],
              "tp_shown": sig["tp"] if filled else sig["tp_ref"],
              "sl_shown": sig["sl"] if filled else sig["sl_ref"],
              "ev_h0_bps": None if sig.get("ev_h0") is None else
              sig["ev_h0"] * 1e4,
              "cost_bps": None if sig.get("ev_h0") is None else
              -sig["ev_h0"] * 1e4})
    if sig.get("out_reason"):
        v["outcome"] = {
            "reason": sig["out_reason"], "exit_price": sig["exit_price"],
            "exit_bar_start": sig["exit_bar_start"],
            "exit_ny": _ny(sig["exit_bar_start"]),
            "gap": bool(sig["gap"]), "ambiguous": bool(sig["ambiguous"]),
            "optimistic_reason": sig["optimistic_reason"],
            "optimistic_ret_net_log": sig["optimistic_ret_net_log"],
            "bars_used": sig["bars_used"], "source": sig["out_source"],
            "ret_net_log": sig["ret_net_log"],
            "net_bps": sig["ret_net_log"] * 1e4,
            "r_multiple": sig["r_multiple"], "tp_hit": sig["tp_hit"]}
    else:
        v["outcome"] = None
    if store is not None and sig["status"] in LIVE_STATUSES:
        mark = _mark(store, sig)
        v["mark"] = mark
        if mark and filled and sig["entry"] and sig["b"]:
            lr = math.log(mark["price"] / sig["entry"])
            v["unrealized_r"] = (lr if side == "LONG" else -lr) / sig["b"]
        else:
            v["unrealized_r"] = None
    return v


def list_signals(store: Optional[SignalStore], ticker: Optional[str],
                 limit: int = 100, since: Optional[str] = None,
                 interval: Optional[str] = None) -> Dict[str, Any]:
    if store is None or not ticker:
        return {"ticker": ticker, "open": None, "history": []}
    live = store.signals(ticker, interval, status=LIVE_STATUSES, limit=1)
    hist = store.signals(ticker, interval, since=since, limit=limit)
    return {"ticker": ticker,
            "open": signal_view(live[0], store) if live else None,
            "history": [signal_view(s) for s in hist]}


def signal_stats(store: Optional[SignalStore], ticker: Optional[str],
                 rule: Optional[str], interval: Optional[str], scfg=None
                 ) -> Dict[str, Any]:
    scfg = scfg or load_signal_config()
    rule = rule or scfg.direction_rule
    interval = interval or scfg.interval_default
    base = {"ticker": ticker, "rule": rule, "interval": interval,
            "min_n": scfg.stats_min_n}
    if store is None or not ticker:
        return {**base, "stats": oc.forward_stats([], scfg.stats_min_n),
                "exits": oc.summarize_outcomes([]), "n_signals": 0,
                "n_open": 0, "n_void": 0}
    rows = store.signals(ticker, interval, rule)
    done = sorted([r for r in rows if r["status"] == "resolved" and
                   r.get("out_reason")], key=lambda r: r["bar_end"])
    flat = [{"tp_hit": r["tp_hit"], "p_tp_T": r["p_tp_T"],
             "ret_net_log": r["ret_net_log"], "ambiguous": r["ambiguous"],
             "reason": r["out_reason"], "r_multiple": r["r_multiple"]}
            for r in done]
    st = oc.forward_stats(flat, scfg.stats_min_n, scfg.stats_exact_max_n)
    return {**base, "stats": st, "exits": oc.summarize_outcomes(flat),
            "n_signals": len(rows),
            "n_open": sum(1 for r in rows if r["status"] in LIVE_STATUSES),
            "n_void": sum(1 for r in rows if r["status"] == "void"),
            "p_bar": (sum(r["p_tp_T"] for r in done) / len(done)
                      if done else None),
            "mean_net_bps": (sum(r["ret_net_log"] for r in done) /
                             len(done) * 1e4 if done else None),
            "mean_ev_h0_bps": (sum(r["ev_h0"] for r in done) / len(done)
                               * 1e4 if done else None),
            "config_hashes": sorted({r["config_hash"] for r in rows})}


def session_bars(store: Optional[SignalStore], ticker: Optional[str],
                 interval: Optional[str]) -> Dict[str, Any]:
    """Bars of the latest session with data, and the open signal."""
    out = {"ticker": ticker, "interval": interval, "session": None,
           "bars": [], "signal": None}
    if store is None or not ticker or not interval:
        return out
    newest = store.newest_bar(ticker, interval)
    if newest is None:
        return out
    end = _utc(newest["bar_end"])
    day = end.tz_convert(NY).date()
    op, _cl = session_bounds(day)
    df = store.bars(ticker, interval, (op - pd.Timedelta(seconds=1))
                    .strftime("%Y-%m-%d %H:%M:%S"))
    out["session"] = str(day)
    out["bars"] = [{"t": i.strftime("%Y-%m-%d %H:%M:%S"),
                    "t_ny": i.tz_convert(NY).strftime("%H:%M"),
                    "open": r["open"], "high": r["high"], "low": r["low"],
                    "close": r["close"], "volume": r["volume"],
                    "source": r["source"]} for i, r in df.iterrows()]
    live = store.signals(ticker, interval, status=LIVE_STATUSES, limit=1)
    if live:
        out["signal"] = signal_view(live[0], store)
    return out


def log_tail(path: Optional[str], n: int = 50) -> List[str]:
    if not path:
        return []
    try:
        with open(path, "r", errors="replace") as f:
            return [ln.rstrip("\n") for ln in deque(f, maxlen=n)]
    except OSError:
        return []
