"""
agent/sniper/signals.py — the simulated intraday signals inside the Sniper
loop: generation, simulated fill, first-touch resolution, runner state.
================================================================================
Math in levels.py / outcomes.py (pure); this module only orchestrates and
persists (SignalStore: own tables in agent_sniper.db). Nothing here writes a
table of the books: BH, S0 and S are identical with the signals on or off
(tests/test_sniper_neutrality.py). No order is ever sent anywhere.

One step at `now` (every closed bar of width Delta, after the books' step):
  1. refresh: closed Delta bars of the target from the BarSource (IBKR ->
     Yahoo; backfill when the history is short), plus today's 1m bars while
     a signal is pending or open; stored in signal_bars with their source;
  2. fill and resolution of the pending / open signals (spec §3.5): the fill
     is the Open of bar k+1 -+ half the frozen spread; the barriers move from
     E_ref to E; first touch on 1m bars when they cover the window, else on
     Delta bars; a signal still unresolved `void_after_close_minutes` after
     the close is void (missing bars), never carried overnight;
  3. evaluation of the latest closed bar k of the session (once per bar):
     score z, direction rule, eligibility (no open signal on the ticker,
     closed and fresh bar, profile / sigma / spread calibrated, H >= H_min
     bars before the close, not a half day, EURUSD known for the
     commission), then a new signal with its provisional levels on
     E_ref = C_k and its null probabilities;
  4. runner_state: waiting_market | stale_data | uncalibrated | running,
     data source and fallback reason, newest bar, next open.

Volatility state (profile, Sigma_hat) of session t: computed from the
complete full sessions strictly before t and cached for the session (frozen
at its open). Spread: median Corwin-Schultz of the Delta bars of the Sniper
calibration sessions (the `calibration_sessions` sessions after
`warmup_sessions`, the same split as S0), floored at spread_floor_bps and
frozen in signal_calibration; used only by sessions after its window.

The fill at Open(k+1) is the spec's: the decision exists `grace` minutes
after that price (zero-latency assumption, as the optimistic follower books
of the Sniper; DESIGN S6) — an optimism shared by every rule and recorded in
the documentation.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from agent.nyse import NY, is_early_close, is_session, next_session, \
    session_close
from agent.sniper import levels as lv
from agent.sniper import outcomes as oc
from agent.sniper.clock import fmt, parse, session_of_ts, utc
from agent.sniper.signal_config import signal_config_hash
from agent.sniper.signal_store import SignalStore
from models.allocation import costs

log = logging.getLogger("agent.sniper.signals")

INTERVAL_MINUTES = {"1m": 1, "5m": 5, "15m": 15}
PENDING, OPEN, RESOLVED, VOID = "pending_fill", "open", "resolved", "void"
LIVE_STATUSES = (PENDING, OPEN)


class SignalUnavailable(Exception):
    """Signals cannot be evaluated (reason in .args[0])."""


def session_bounds(session) -> Tuple[pd.Timestamp, pd.Timestamp]:
    d = pd.Timestamp(session).date()
    op = utc(datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY))
    return op, utc(session_close(d))


def session_grid(session, minutes: int
                 ) -> Tuple[List[pd.Timestamp], List[pd.Timestamp]]:
    """(bar starts, bar ends) of the session on the `minutes` grid."""
    op, cl = session_bounds(session)
    step = pd.Timedelta(minutes=minutes)
    starts, t = [], op
    while t < cl:
        starts.append(t)
        t = t + step
    return starts, [min(s + step, cl) for s in starts]


def next_open_utc(now) -> pd.Timestamp:
    now = utc(now)
    d = session_of_ts(now)
    if is_session(d):
        op, _ = session_bounds(d)
        if now < op:
            return op
    return session_bounds(next_session(d))[0]


def _capitalized(df: pd.DataFrame) -> pd.DataFrame:
    return df.rename(columns={"open": "Open", "high": "High", "low": "Low",
                              "close": "Close", "volume": "Volume"})


def complete_sessions(bars: pd.DataFrame, minutes: int, before: str
                      ) -> List[Tuple[str, np.ndarray]]:
    """(session, within-session returns) of the full (not early-close)
    sessions strictly before `before` with every slot of the grid present,
    oldest first."""
    if bars.empty:
        return []
    days = [str(x.date()) for x in bars.index.tz_convert(NY)]
    out = []
    for s, g in bars.groupby(days, sort=True):
        if s >= before or not is_session(s) or is_early_close(s):
            continue
        starts, _ends = session_grid(s, minutes)
        if len(g) != len(starts) or not (g.index == pd.DatetimeIndex(
                starts)).all():
            continue
        out.append((s, lv.session_returns(g["open"].to_numpy(),
                                          g["close"].to_numpy())))
    return out


class SignalEngine:
    """Signals of one ticker at one interval (one process, one thread)."""

    def __init__(self, cfg, scfg, store: SignalStore, ticker: str,
                 interval: str, source: Any = None,
                 pid: Optional[int] = None):
        if interval not in ("5m", "15m"):
            raise ValueError(f"signal interval must be 5m or 15m, got "
                             f"{interval!r}")
        self.cfg, self.scfg, self.store = cfg, scfg, store
        self.ticker, self.interval = ticker, interval
        self.minutes = INTERVAL_MINUTES[interval]
        self.step_td = pd.Timedelta(minutes=self.minutes)
        self.grace = pd.Timedelta(minutes=cfg.schedule.grace_minutes)
        self.source = source
        self.pid = pid
        self.config_hash = signal_config_hash(scfg)
        self.notional = cfg.book.nav_usd * cfg.book.position_frac
        self._vol: Dict[str, Any] = {}
        self.last_data: Dict[str, Any] = {}

    # ── data ─────────────────────────────────────────────────────────────
    def closed_bars(self, interval: str, now, since: Optional[str] = None
                    ) -> pd.DataFrame:
        until = utc(now) - self.grace
        df = self.store.bars(self.ticker, interval, since, fmt(until))
        assert df.empty or df["bar_end"].max() <= until, \
            "look-ahead signal bar"
        return df

    def _history_short(self, session: str) -> bool:
        have = [s for s in self.store.bar_sessions(self.ticker,
                                                   self.interval)
                if s < session]
        need = max(self.scfg.ewma_max_sessions,
                   self.cfg.s0.warmup_sessions +
                   self.cfg.s0.calibration_sessions)
        return len(have) < need

    def refresh(self, now, session: str) -> Dict[str, Any]:
        if self.source is None:
            return {"source": "store"}
        days = self.scfg.backfill_days if self._history_short(session) \
            else self.scfg.step_days
        df = self.source.bars(self.ticker, self.interval, days, now)
        info = dict(getattr(self.source, "last", None) or
                    {"source": getattr(self.source, "name", None),
                     "fallback_reason": None})
        if not df.empty:
            self.store.put_bars(self.ticker, self.interval, df)
        if self.store.signals(self.ticker, self.interval,
                              status=LIVE_STATUSES, limit=1):
            fine = self.source.bars(self.ticker, self.scfg.fine_interval, 1,
                                    now)
            if not fine.empty:
                self.store.put_bars(self.ticker, self.scfg.fine_interval,
                                    fine)
        info["rows"] = int(len(df))
        self.last_data = info
        return info

    # ── volatility state and calibration ─────────────────────────────────
    def vol(self, session: str) -> lv.VolState:
        """Profile and Sigma_hat of the session, from complete sessions
        strictly before it; cached once computed (frozen for the session).
        Failures are not cached (a backfill of past sessions may arrive
        later in the session; the state stays causal either way)."""
        hit = self._vol.get(session)
        if isinstance(hit, lv.VolState):
            return hit
        if isinstance(hit, str):
            raise SignalUnavailable(hit)
        n_b = len(session_grid(session, self.minutes)[0])
        full_n_b = 390 // self.minutes
        if n_b != full_n_b or is_early_close(session):
            self._vol[session] = "half_day"
            raise SignalUnavailable("half_day")
        op, _ = session_bounds(session)
        span = int(self.scfg.ewma_max_sessions * 1.6) + 15
        bars = self.store.bars(self.ticker, self.interval,
                               fmt(op - pd.Timedelta(days=span)), fmt(op))
        hist = complete_sessions(bars, self.minutes, session)
        try:
            v = lv.vol_state(session, hist, full_n_b,
                             self.scfg.profile_sessions,
                             self.scfg.ewma_lambda,
                             self.scfg.ewma_init_sessions,
                             self.scfg.ewma_max_sessions)
        except ValueError as exc:        # not cached: a later backfill of
            raise SignalUnavailable(        # past sessions may fix it
                f"vol_unavailable: {exc}")
        self._vol[session] = v
        return v

    def calibrate(self, window: Sequence[str], now) -> Dict[str, Any]:
        """Frozen spread of the calibration sessions (Corwin-Schultz median
        of consecutive bars of the same session, floored)."""
        from agent.sniper.rules import cs_spread_median
        window = sorted(window)
        if not window:
            raise ValueError("empty signal calibration window")
        op, _ = session_bounds(window[0])
        _, cl = session_bounds(window[-1])
        bars = self.store.bars(self.ticker, self.interval,
                               fmt(op - pd.Timedelta(seconds=1)), fmt(cl))
        bars = bars.loc[[str(x.date()) in set(window) for x in
                         bars.index.tz_convert(NY)]]
        sp = cs_spread_median(_capitalized(bars),
                              self.cfg.costs.spread_floor_bps)
        blob = json.dumps([self.ticker, self.interval, window, sp["spread"],
                           self.config_hash], sort_keys=True)
        row = {"version": f"sig-{self.ticker}-{self.interval}-{window[-1]}-"
                          + hashlib.sha256(blob.encode()).hexdigest()[:10],
               "ticker": self.ticker, "interval": self.interval,
               "window_from": window[0], "window_to": window[-1],
               "n_sessions": len(window), "spread": float(sp["spread"]),
               "detail": {"spread": sp, "sessions": window},
               "created_utc": fmt(now)}
        self.store.put_calibration(row)
        return self.store.calibration(self.ticker, self.interval,
                                      _after(window[-1]))

    def ensure_calibration(self, session: str, now
                           ) -> Optional[Dict[str, Any]]:
        row = self.store.calibration(self.ticker, self.interval, session)
        if row is not None:
            return row
        sess = [s for s in self.store.bar_sessions(self.ticker,
                                                   self.interval)
                if s < session]
        need = self.cfg.s0.warmup_sessions + self.cfg.s0.calibration_sessions
        if len(sess) < need:
            return None
        return self.calibrate(sess[-self.cfg.s0.calibration_sessions:], now)

    # ── the step ─────────────────────────────────────────────────────────
    def step(self, now) -> Dict[str, Any]:
        now = utc(now)
        d = session_of_ts(now)
        session = str(d)
        trading = is_session(d)
        op, cl = session_bounds(d) if trading else (None, None)
        window_end = None if not trading else cl + pd.Timedelta(
            minutes=self.scfg.void_after_close_minutes) + self.grace
        in_market = trading and op <= now <= cl + self.grace
        data: Dict[str, Any] = {}
        if (trading and op <= now <= window_end) or \
                self._history_short(session):
            try:
                data = self.refresh(now, session)
            except Exception as exc:                 # never kill the loop
                log.exception("signal refresh failed")
                data = {"source": None, "fallback_reason": "error",
                        "detail": f"{type(exc).__name__}: {exc}"}
                self.last_data = data
        resolved = self.resolve(now)
        evaluation: Dict[str, Any] = {}
        sig_state, sig_reason = "ok", None
        if in_market:
            evaluation = self.evaluate(now, session)
            sig_reason = evaluation.get("unavailable")
            if sig_reason:
                sig_state = "uncalibrated"
        newest = self.store.newest_bar(self.ticker, self.interval)
        newest_end = parse(newest["bar_end"]) if newest else None
        stale = False
        if in_market:
            _starts, ends = session_grid(session, self.minutes)
            due = [e for e in ends if e <= now - self.grace]
            if due:
                limit = due[-1] - (self.scfg.stale_after_bars - 1) * \
                    self.step_td
                stale = newest_end is None or newest_end < limit
        state = ("waiting_market" if not in_market else
                 "stale_data" if stale else
                 "uncalibrated" if sig_state != "ok" else "running")
        data_source = data.get("source") if data else \
            (newest["source"] if newest else None)
        detail = {"market_open": bool(in_market),
                  "next_open_utc": fmt(next_open_utc(now)),
                  "data_age_s": None if newest_end is None else
                  float((now - newest_end).total_seconds()),
                  "data_detail": data.get("detail") if data else None,
                  "signals_reason": sig_reason,
                  "last_eval": evaluation or None,
                  "resolved": resolved,
                  "config_hash": self.config_hash,
                  "rule": self.scfg.direction_rule}
        if not in_market:
            detail.pop("last_eval")
        self.store.put_runner_state(
            self.ticker, self.interval, state, fmt(now),
            signals_state=sig_state, data_source=data_source,
            fallback_reason=data.get("fallback_reason") if data else None,
            last_bar_end=None if newest_end is None else fmt(newest_end),
            last_step_utc=fmt(now), detail=detail)
        return {"state": state, "session": session, "evaluation":
                evaluation, "resolved": resolved,
                "data_source": data_source}

    # ── evaluation of the latest closed bar ──────────────────────────────
    def evaluate(self, now, session: str) -> Dict[str, Any]:
        scfg = self.scfg
        starts, ends = session_grid(session, self.minutes)
        due = [e for e in ends if e <= now - self.grace]
        if not due:
            return {"reasons": ["before_first_bar"]}
        latest = due[-1]
        k = ends.index(latest) + 1
        out: Dict[str, Any] = {"bar_end": fmt(latest), "slot": k,
                               "n_b": len(ends), "z": None, "side": None,
                               "reasons": []}
        reasons: List[str] = out["reasons"]
        cur = self.store.runner_state(self.ticker, self.interval)
        prev = ((cur or {}).get("detail") or {}).get("last_eval") or {}
        if prev.get("bar_end") == fmt(latest) and prev.get("evaluated"):
            return prev                             # once per bar
        vol = None
        try:
            vol = self.vol(session)
        except SignalUnavailable as exc:
            reason = str(exc.args[0])
            reasons.append("half_day" if reason == "half_day" else
                           "uncalibrated")
            if reason != "half_day":
                out["unavailable"] = reason
        cal = self.ensure_calibration(session, now)
        if cal is None:
            reasons.append("uncalibrated")
            out["unavailable"] = out.get("unavailable") or \
                "no_spread_calibration"
        if is_early_close(session) and "half_day" not in reasons:
            reasons.append("half_day")
        today = self.closed_bars(self.interval, now,
                                 fmt(starts[0] - pd.Timedelta(seconds=1)))
        row = today.loc[today["bar_end"] == latest]
        first = today.loc[today.index == starts[0]]
        if row.empty:
            reasons.append("stale_bar")
        elif latest < now - self.step_td - self.grace:
            reasons.append("stale_bar")
        if vol is not None and not row.empty and not first.empty:
            V_k = float(vol.V[k - 1])
            out["z"] = lv.score(float(row["close"].iloc[-1]),
                                float(first["open"].iloc[0]), vol.sigma2,
                                V_k)
        elif first.empty and not row.empty:
            reasons.append("no_first_bar")
        if self.store.signals(self.ticker, self.interval,
                              status=LIVE_STATUSES, limit=1):
            reasons.append("open_signal")
        H = lv.horizon_bars(k, len(ends), scfg.h_max)
        if H < scfg.h_min:
            reasons.append("too_close_to_close")
        fx = self.store.fx_before(session)
        commission = costs.commission_usd(fx, self.cfg.costs.commission_eur)
        if commission is None:
            reasons.append("no_fx")
        s0_long = None
        if scfg.direction_rule == "s0_filter":
            s0_long = self.store.s0_stance(self.ticker, fmt(starts[0]),
                                           fmt(latest)) == "LONG"
        side = lv.direction(scfg.direction_rule, out["z"], scfg.z_star,
                            s0_long)
        out["side"] = side
        out["evaluated"] = not row.empty
        if side is None:
            reasons.append("no_direction")
        out["reasons"] = sorted(set(reasons))
        if side is not None and not reasons:
            out["signal_id"] = self.create(now, session, k, latest, starts,
                                           ends, row, vol, cal, side,
                                           commission, out["z"])
        return out

    def create(self, now, session, k, latest, starts, ends, row, vol, cal,
               side, commission, z) -> str:
        scfg = self.scfg
        c_k = float(row["close"].iloc[-1])
        L = lv.make_levels(side, k, len(ends), c_k, vol, scfg.k_tp,
                           scfg.k_sl, scfg.h_max)
        spread = float(cal["spread"])
        sid = f"{self.ticker}|{self.interval}|{scfg.direction_rule}|" \
              f"{fmt(latest)}"
        self.store.insert_signal({
            "signal_id": sid, "ticker": self.ticker,
            "interval": self.interval, "rule": scfg.direction_rule,
            "session": session, "bar_end": fmt(latest), "slot": k,
            "n_b": len(ends), "side": side, "z": z, "z_star": scfg.z_star,
            "sigma2": vol.sigma2, "V_k": float(vol.V[k - 1]), "S": L.S,
            "H": L.H, "k_tp": scfg.k_tp, "k_sl": scfg.k_sl, "a": L.a,
            "b": L.b, "e_ref": c_k, "tp_ref": L.tp_ref, "sl_ref": L.sl_ref,
            "fill_bar_start": fmt(starts[k]),
            "expiry_bar_end": fmt(ends[k + L.H - 1]),
            "spread": spread, "commission_usd": float(commission),
            "notional": self.notional, "p_tp_T": L.p_tp_T,
            "p_sl_T": L.p_sl_T, "p_tp_inf": L.p_tp_inf,
            "ev_h0": lv.h0_expected_net(side, spread, commission,
                                        self.notional),
            "status": PENDING, "data_source": str(row["source"].iloc[-1]),
            "config_hash": self.config_hash,
            "calibration_version": cal["version"],
            "created_utc": fmt(now),
            "detail": {"profile_sessions": list(vol.profile_sessions),
                       "ewma_sessions": len(vol.ewma_sessions),
                       "hypotheses_status": scfg.hypotheses_status}})
        log.info("signal %s %s z=%.3f", sid, side, z if z is not None
                 else float("nan"))
        return sid

    # ── fill and resolution ──────────────────────────────────────────────
    def resolve(self, now) -> List[Dict[str, Any]]:
        out = []
        for sig in self.store.signals(self.ticker, self.interval,
                                      status=LIVE_STATUSES):
            try:
                r = self._resolve_one(sig, now)
            except Exception:                        # never kill the loop
                log.exception("resolution of %s failed", sig["signal_id"])
                continue
            if r:
                out.append(r)
        return out

    def _resolve_one(self, sig: Dict[str, Any], now) -> Optional[Dict]:
        now = utc(now)
        op, cl = session_bounds(sig["session"])
        void_at = cl + pd.Timedelta(
            minutes=self.scfg.void_after_close_minutes) + self.grace
        fiv = self.scfg.fine_interval
        fill_start = parse(sig["fill_bar_start"])
        since = fmt(fill_start - pd.Timedelta(seconds=1))
        coarse = self.closed_bars(self.interval, now, since)
        coarse = coarse.loc[coarse.index < cl]
        fine = self.closed_bars(fiv, now, since)
        fine = fine.loc[fine.index < cl]
        side = sig["side"]
        if sig["status"] == PENDING:
            src = coarse.loc[coarse.index == fill_start]
            if src.empty:
                src = fine.loc[fine.index == fill_start]
            if src.empty:
                if now >= void_at:
                    self.store.update_signal(sig["signal_id"], status=VOID,
                                             void_reason="missing_fill_bar")
                    return {"signal_id": sig["signal_id"], "status": VOID}
                return None
            entry = lv.entry_price(float(src["open"].iloc[0]), side,
                                   float(sig["spread"]))
            tp, sl = lv.barriers(entry, side, float(sig["a"]),
                                 float(sig["b"]))
            self.store.update_signal(sig["signal_id"], status=OPEN,
                                     entry=entry, tp=tp, sl=sl,
                                     filled_utc=fmt(now))
            sig = {**sig, "status": OPEN, "entry": entry, "tp": tp,
                   "sl": sl}
        starts = oc.window_starts(op, cl, self.minutes, int(sig["slot"]),
                                  int(sig["H"]))
        window_end = parse(sig["expiry_bar_end"])
        bars, exp, label = oc.pick_resolution_bars(
            coarse, starts, self.minutes, window_end, fine,
            INTERVAL_MINUTES[fiv], self.interval)
        touch = oc.resolve_window(bars, exp, side, float(sig["tp"]),
                                  float(sig["sl"]))
        if touch is None:
            if now >= void_at:
                self.store.update_signal(sig["signal_id"], status=VOID,
                                         void_reason="missing_bars")
                return {"signal_id": sig["signal_id"], "status": VOID}
            return None
        pre = oc.contiguous_prefix(bars, exp)
        o = oc.outcome_of(touch, pre, side, float(sig["entry"]),
                          float(sig["b"]), float(sig["spread"]),
                          float(sig["commission_usd"]),
                          float(sig["notional"]), label)
        used = pre.iloc[:touch.index + 1]
        srcs = sorted(set(used["source"])) if "source" in used else []
        self.store.put_outcome(sig["signal_id"], o.as_dict(),
                               "+".join(srcs) or None, fmt(now))
        return {"signal_id": sig["signal_id"], "status": RESOLVED,
                "reason": o.reason}


def _after(day: str) -> str:
    """A key strictly greater than `day` (for window_to < before)."""
    return day + "~"


def run_signal_step(engine: Optional[SignalEngine], now
                    ) -> Optional[Dict[str, Any]]:
    """The loop's call: never raises."""
    if engine is None:
        return None
    try:
        return engine.step(now)
    except Exception:
        log.exception("signal step failed")
        return None
