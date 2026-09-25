"""
journal.advisor_verification — scheduled empirical verification of Quant
Advisor predictions.

Runs periodically via APScheduler (same library/mechanism as
alerts/alert_engine.py's BackgroundScheduler — a separate scheduler instance
here since the two concerns are unrelated, but the identical pattern: one
BackgroundScheduler, one interval job, started/stopped from server.py).

For every advisor_prediction journal entry whose horizon has matured
(created_at + horizon_days <= now) and whose `esito` is still null, fetches
the realized daily OHLC for the ticker over the prediction window and writes
a structured outcome. Never re-touches the prediction fields — only ever
writes the `esito` key (see journal_store.set_advisor_verification).

For INTERESSANTE entries with operational levels, `esito` also carries an
honest trade simulation (_simulate_honest_fill: realistic limit-fill
condition + round-trip costs from automation/automation_config.json) and a
buy-and-hold benchmark (`benchmark_6d_return`, computed for every verified
entry) — this is independent of automation/auto_screener.py's enabled flag;
it runs whenever this module's own scheduler verifies a matured entry,
whether that entry came from an interactive call or the auto-screener.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import pandas as pd
import yfinance as yf

from automation.config import load_automation_config
from journal import journal_store
from utils.peer_resolver import resolve_yahoo

logger = logging.getLogger("quant.advisor.verification")

_scheduler = None

# How often the scheduled check runs. Independent of horizon_days (which
# controls WHEN an entry becomes eligible) — this just controls how promptly
# a matured entry gets picked up.
DEFAULT_CHECK_INTERVAL_HOURS = 24

# Calendar-day buffer added past the nominal horizon end when fetching OHLC,
# to make sure enough trading days are captured across weekends/holidays
# sitting right at the boundary.
_FETCH_BUFFER_DAYS = 5

# Fixed notional assumption for the honest-fill cost model (see _simulate_
# honest_fill / _round_trip_cost_frac) — not config-overridable, only
# commission_per_order_eur and spread_bps are (automation/automation_config.json).
_SIM_NOTIONAL_EUR = 1000.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _round_trip_cost_frac(commission_per_order_eur: float, spread_bps: float) -> float:
    """Fractional cost of a full round-trip (entry + exit): 2 flat
    commissions on _SIM_NOTIONAL_EUR plus 2 one-sided spread crossings."""
    commission_frac = 2 * commission_per_order_eur / _SIM_NOTIONAL_EUR
    spread_frac = 2 * (spread_bps / 10_000.0)
    return commission_frac + spread_frac


def _fetch_oos_ohlc(ticker: str, start_date: str, end_date: str) -> pd.DataFrame:
    """Daily OHLC between start_date and end_date (inclusive), same fetch
    pattern as services/backtester.py's _fetch_ticker_close but keeping the
    High/Low columns needed for level-touch detection."""
    sym = resolve_yahoo(ticker.strip().upper())
    df = yf.Ticker(sym).history(start=start_date, end=end_date, interval="1d", auto_adjust=True)
    if df is None or df.empty:
        raise ValueError(f"No price history for {ticker} between {start_date} and {end_date}.")
    df.index = pd.to_datetime(df.index).tz_localize(None)
    df = df[["Open", "High", "Low", "Close"]].dropna()
    if df.empty:
        raise ValueError(f"No usable OHLC rows for {ticker} between {start_date} and {end_date}.")
    return df


def _direzione_corretta(signal: Optional[str], variazione_pct: Optional[float]) -> Optional[bool]:
    if not signal or variazione_pct is None:
        return None
    s = signal.upper()
    if "LONG" in s:
        return variazione_pct > 0
    if "SHORT" in s:
        return variazione_pct < 0
    if s == "FLAT":
        return abs(variazione_pct) < 1.0
    return None


def _classify_levels(
    df_horizon: pd.DataFrame,
    entry_price: float,
    take_profit: Optional[float],
    invalidation_level: Optional[float],
) -> str:
    """
    Day-by-day walk over the horizon window. Daily OHLC only gives a High/Low
    range per bar, not intrabar order, so when a single bar's range contains
    BOTH take_profit and invalidation_level we conservatively classify it as
    "invalidato" (can't prove the target was hit first).
    """
    entry_touched_idx = None
    for i in range(len(df_horizon)):
        row = df_horizon.iloc[i]
        if row["Low"] <= entry_price <= row["High"]:
            entry_touched_idx = i
            break
    if entry_touched_idx is None:
        return "entry_mai_toccato"

    for i in range(entry_touched_idx, len(df_horizon)):
        row = df_horizon.iloc[i]
        inv_hit = invalidation_level is not None and row["Low"] <= invalidation_level <= row["High"]
        tp_hit = take_profit is not None and row["Low"] <= take_profit <= row["High"]
        if inv_hit:
            return "invalidato"
        if tp_hit:
            return "target_raggiunto"
    return "ne_target_ne_invalidato"


def _is_valid_long(
    entry_price: float, take_profit: Optional[float], invalidation_level: Optional[float],
) -> bool:
    """A long setup requires TP strictly above entry and the stop strictly
    below it (when each is present). Anything else (TP below entry, stop
    above entry) is either a malformed level extraction or an actual short
    setup — the simulator is long-only, so it must not silently mis-simulate
    those as a long trade."""
    if take_profit is not None and take_profit <= entry_price:
        return False
    if invalidation_level is not None and invalidation_level >= entry_price:
        return False
    return True


def _simulate_honest_fill(
    df_horizon: pd.DataFrame,
    entry_price: float,
    take_profit: Optional[float],
    invalidation_level: Optional[float],
    *,
    commission_per_order_eur: float,
    spread_bps: float,
    ticker: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Simulates the user's actual proposed trade (limit buy + TP/invalidation
    exit) with realistic fill conditions and round-trip costs — deliberately
    NOT using PaperBroker/`POST /api/execute`, which fill unconditionally at
    any requested price with zero cost (see the prior audit).

    Long-only: if the levels don't form a valid long (TP <= entry, or stop
    >= entry), the trade is NOT simulated — returns sim_filled=None with
    sim_exit_reason="non_long_skipped" rather than silently corrupting the
    aggregate stats with a mis-simulated trade (compute_advisor_stats already
    treats sim_filled is None as "not attempted", not as a loss).

    Fill conditions are intentionally ONE-SIDED (not the bracketed
    `Low <= level <= High` used by _classify_levels' "was this level ever
    visited" question): a buy-limit at `entry_price` fills the first day the
    Low trades AT OR BELOW it; a take-profit fills the first day the High
    trades AT OR ABOVE it (from the bar AFTER the entry fill — see below); an
    invalidation/stop fills the first day the Low trades AT OR BELOW it.

    Two conservative refinements vs. a naive level-touch model:
      - Stop fill price is min(Open, invalidation_level): a day that opens
        already through the stop (gap-down) fills at the worse Open price,
        not at the nominal stop level. TP fills are NOT given the same
        gap-favorable treatment — a TP fill is always at take_profit exactly
        (conservative: we don't credit a better-than-TP gap-up).
      - On the SAME bar the entry fills, only a stop exit (gap-through
        included) is allowed — a TP exit on that same bar is never counted,
        since daily OHLC can't prove the TP was touched after the entry
        fill rather than before it. The TP starts being evaluated from the
        next bar onward.

    Same tie-break convention as _classify_levels when a (non-entry) bar
    touches both exits: invalidation wins (conservative — daily OHLC can't
    prove which happened first intrabar).
    """
    if not _is_valid_long(entry_price, take_profit, invalidation_level):
        logger.warning(
            "[advisor-verification] non-long levels skipped for honest-fill sim "
            "ticker=%s entry=%.4f tp=%s inv=%s",
            ticker, entry_price, take_profit, invalidation_level,
        )
        return {
            "sim_filled": None,
            "sim_exit_reason": "non_long_skipped",
            "sim_gross_return": None,
            "sim_net_return": None,
        }

    entry_touched_idx = None
    for i in range(len(df_horizon)):
        if df_horizon.iloc[i]["Low"] <= entry_price:
            entry_touched_idx = i
            break

    if entry_touched_idx is None:
        return {
            "sim_filled": False,
            "sim_exit_reason": "entry_non_riempito",
            "sim_gross_return": None,
            "sim_net_return": None,
        }

    exit_price = None
    exit_reason = None
    for i in range(entry_touched_idx, len(df_horizon)):
        row = df_horizon.iloc[i]
        inv_hit = invalidation_level is not None and row["Low"] <= invalidation_level
        allow_tp = i > entry_touched_idx
        tp_hit = allow_tp and take_profit is not None and row["High"] >= take_profit
        if inv_hit:
            fill = min(float(row["Open"]), float(invalidation_level))
            exit_price, exit_reason = fill, "SL"
            break
        if tp_hit:
            exit_price, exit_reason = float(take_profit), "TP"
            break
    if exit_price is None:
        exit_price = float(df_horizon["Close"].iloc[-1])
        exit_reason = "horizon"

    gross_return = (exit_price - entry_price) / entry_price
    cost_frac = _round_trip_cost_frac(commission_per_order_eur, spread_bps)
    net_return = gross_return - cost_frac

    return {
        "sim_filled": True,
        "sim_exit_reason": exit_reason,
        "sim_gross_return": round(gross_return, 6),
        "sim_net_return": round(net_return, 6),
    }


def _verify_one(entry: Dict[str, Any]) -> Dict[str, Any]:
    ticker = entry.get("ticker") or ""
    created_at = entry.get("created_at")
    horizon_days = entry.get("horizon_days", journal_store.DEFAULT_ADVISOR_HORIZON_DAYS)
    price_at_creation = entry.get("price_at_creation")

    try:
        created_dt = datetime.strptime(created_at, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError) as exc:
        return {"status": "verifica_fallita", "reason": f"invalid created_at: {exc}", "verified_at": _now_iso()}

    horizon_end = created_dt + timedelta(days=horizon_days)
    fetch_start = created_dt.date().isoformat()
    fetch_end = (horizon_end + timedelta(days=_FETCH_BUFFER_DAYS)).date().isoformat()

    try:
        df = _fetch_oos_ohlc(ticker, fetch_start, fetch_end)
    except Exception as exc:
        return {"status": "verifica_fallita", "reason": str(exc), "verified_at": _now_iso()}

    df_horizon = df[df.index <= pd.Timestamp(horizon_end.date())]
    if df_horizon.empty:
        return {
            "status": "verifica_fallita",
            "reason": "no trading bars found within the horizon window",
            "verified_at": _now_iso(),
        }

    prezzo_a_scadenza = float(df_horizon["Close"].iloc[-1])
    variazione_pct = None
    if price_at_creation:
        variazione_pct = round(100.0 * (prezzo_a_scadenza - price_at_creation) / price_at_creation, 4)

    esito: Dict[str, Any] = {
        "status": "ok",
        "verified_at": _now_iso(),
        "prezzo_a_scadenza": prezzo_a_scadenza,
        "variazione_pct": variazione_pct,
        "direzione_corretta": _direzione_corretta(entry.get("signal"), variazione_pct),
    }

    entry_price = entry.get("entry_price")
    take_profit = entry.get("take_profit")
    invalidation_level = entry.get("invalidation_level")
    cost_config = load_automation_config()
    commission_per_order_eur = cost_config.get("commission_per_order_eur", 2.95)
    spread_bps = cost_config.get("spread_bps", 5.0)

    if entry.get("verdict") == "INTERESSANTE" and entry_price and (take_profit or invalidation_level):
        esito["livelli_classificazione"] = _classify_levels(
            df_horizon, entry_price, take_profit, invalidation_level,
        )
        esito.update(_simulate_honest_fill(
            df_horizon, entry_price, take_profit, invalidation_level,
            commission_per_order_eur=commission_per_order_eur,
            spread_bps=spread_bps,
            ticker=entry.get("ticker"),
        ))

    # Buy & hold benchmark applies to EVERY verified entry regardless of
    # verdict/levels — it's the control comparison: does the advisor's
    # entry/TP management beat just buying at the moment of the call?
    if price_at_creation:
        cost_frac = _round_trip_cost_frac(commission_per_order_eur, spread_bps)
        benchmark_gross = (prezzo_a_scadenza - price_at_creation) / price_at_creation
        esito["benchmark_6d_return"] = round(benchmark_gross - cost_frac, 6)
    else:
        esito["benchmark_6d_return"] = None

    return esito


def run_verification_check() -> Dict[str, Any]:
    """Check + verify every matured, unverified advisor_prediction entry.
    Idempotent and safe to call manually (e.g. /journal route) or from the
    scheduler. Every entry processed gets its `esito` written exactly once -
    failures are terminal (no infinite retry), since list_pending_advisor_
    predictions() only returns entries with esito still null."""
    pending = journal_store.list_pending_advisor_predictions()
    n_ok, n_failed = 0, 0
    for entry in pending:
        esito = _verify_one(entry)
        journal_store.set_advisor_verification(entry["id"], esito)
        if esito.get("status") == "ok":
            n_ok += 1
        else:
            n_failed += 1
    if pending:
        logger.info(
            "[advisor-verification] checked %d entries: %d ok, %d failed",
            len(pending), n_ok, n_failed,
        )
    return {"checked": len(pending), "ok": n_ok, "failed": n_failed}


def start_scheduler(interval_hours: int = DEFAULT_CHECK_INTERVAL_HOURS) -> None:
    """Start the APScheduler background job. Same mechanism/pattern as
    alerts.alert_engine.start_scheduler() — a separate BackgroundScheduler
    instance since the two concerns (alert rules vs advisor verification)
    are unrelated, not a new scheduling mechanism."""
    global _scheduler
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
    except ImportError:
        logger.warning(
            "[advisor-verification] APScheduler not installed — verification "
            "will only run on manual trigger",
        )
        return

    if _scheduler is not None:
        return

    _scheduler = BackgroundScheduler()
    _scheduler.add_job(
        run_verification_check,
        "interval",
        hours=interval_hours,
        id="advisor_verification_check",
        replace_existing=True,
    )
    _scheduler.start()
    logger.info("[advisor-verification] scheduler started — interval %dh", interval_hours)


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None
