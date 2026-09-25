"""
automation.auto_screener — "Dislocation Hunter": scheduled (configurable
cadence; default weekday evenings), non-interactive Deep Value / Extreme
Mean Reversion screening. OFF by default.

Strategy pivot: prior approaches on this platform (short-horizon swing
momentum, geometry relative-value) failed to beat the market. This job
targets a narrower, much lower-turnover setup suited to a Fineco account
(~100 free trades/year, long-only EUR): assets in apparent free-fall that
the mathematics says are isolated panic — not a structural decline — and
that are right now testing a statistically reliable support level.

Pipeline:
    1. services.dislocation_hunter.find_dislocation_candidates() funnels the
       configured `universe` (broad, e.g. a liquid S&P-500-class list) down
       to AT MOST dislocation_hunter.MAX_SURVIVORS (2) tickers via:
         a) Topological Dislocation — massive price drawdown AND a highly
            positive outlier z-score on the cross-sectional manifold
            (services.screener.m2_ranking) — isolated panic, not sector beta.
         b) Value Trap Filter — models.holomorphic.detect_singularity():
            reject genuine structural breaks (POLE/TOPOLOGICAL_BREAK/
            ESSENTIAL_SINGULARITY), keep only REGULAR ("removable" —
            temporary panic, not structural deterioration).
         c) Asymmetric Entry — services.support_matrix Kaplan-Meier bounce
            probability > 80% on a support level currently being tested.
    2. Each survivor is handed to the Systemic Oraculum (the existing Quant
       Advisor / Gemini path, services.quant_agent.advisor_stream(), called
       in-process — same context assembly, system prompt, VERDETTO parsing,
       and journal logging as the interactive POST /api/quant-agent/advisor
       endpoint) with a query that states the funnel's quantitative findings
       and asks for a strict macro-regime sanity check on the mean-reversion
       thesis for that specific ticker.

It does NOT touch PaperBroker, /api/execute, REAL trading mode, or the live
broker feed (services/market_data.py) — it only calls the advisor and lets
the existing journal write path record the result.

CLI (for manual testing): `python -m automation.auto_screener --dry-run`
runs only the mathematical funnel (no Gemini calls, no journal writes,
ignores enabled/configured) and prints a report. See main() / --help.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import smtplib
import ssl
import sys
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

from automation import paper_logger
from automation.config import load_automation_config
from services import dislocation_hunter
from services.dislocation_hunter import find_dislocation_candidates, hunt
from services.quant_agent import quant_agent

load_dotenv()

logger = logging.getLogger("quant.automation.auto_screener")

_scheduler = None

# Empirically observed Gemini free-tier limit (see the prior audit's 429
# error: "limit: 20, model: gemini-2.5-flash"). Set slightly below the hard
# 20/day ceiling so the warning fires before exhausting it. With the
# Dislocation Hunter funnel this should essentially never trip — at most
# dislocation_hunter.MAX_SURVIVORS (2) calls are made per run regardless of
# how broad the scanned `universe` is — but it's kept as a defensive check.
_GEMINI_FREE_TIER_DAILY_QUOTA = 18

# Fixed framing for the Oraculum validation step (criterion 4): the
# per-ticker quantitative evidence from the funnel is appended dynamically
# (see _build_dislocation_evidence_block) so each call is grounded in that
# ticker's actual numbers, not generic boilerplate.
FIXED_SCREENING_QUERY = (
    "Questo ticker e' stato isolato da un funnel quantitativo automatico "
    "(\"Dislocation Hunter\") su un universo ampio di equity liquide, per una "
    "strategia di Deep Value / Extreme Mean Reversion su un conto Fineco "
    "long-only in EUR con turnover bassissimo (~100 trade gratuiti l'anno: "
    "ogni trade deve avere un edge robusto, non e' un conto da trading ad "
    "alta frequenza).\n"
    "\n"
    "Il ticker ha gia' superato tre filtri matematici (dettagli numerici nel "
    "blocco sottostante):\n"
    "1. Dislocazione topologica: drop di prezzo marcato MA outlier Z-score "
    "fortemente positivo sulla manifold cross-sectional dei peer — segno di "
    "panico isolato e idiosincratico, non di un calo di settore.\n"
    "2. Filtro value-trap (rilevatore di singolarita' olomorfe): la "
    "singolarita' rilevata e' rimovibile (nessuna structural break "
    "persistente, niente polo di ordine superiore) — coerente con un panico "
    "temporaneo di mercato, non con un deterioramento strutturale.\n"
    "3. Ingresso asimmetrico: il prezzo sta testando un livello di supporto "
    "storico con probabilita' di rimbalzo Kaplan-Meier superiore all'80%.\n"
    "\n"
    "Il tuo compito ora e' fare da ultimo filtro (Systemic Oraculum): valuta "
    "in modo rigoroso se il regime macro attuale (volatilita', regime HMM, "
    "dispersione tra i modelli di geometria, contesto sistemico allegato) "
    "supporta davvero una tesi di mean-reversion su QUESTO ticker specifico, "
    "o se la dislocazione e' invece coerente con un sell-off strutturalmente "
    "giustificato che la sola geometria non cattura (es. deterioramento dei "
    "fondamentali, notizie societarie, regime di volatilita' strutturalmente "
    "alto).\n"
    "\n"
    "- Se il regime macro CONFERMA il setup, dichiara INTERESSANTE con tre "
    "livelli concreti — ingresso a limite vicino al supporto Kaplan-Meier, "
    "take-profit, invalidazione/stop — ancorati ai numeri del blocco "
    "sottostante e al resto del contesto sistemico allegato.\n"
    "- Se il regime macro NON supporta una mean-reversion pulita, dichiara "
    "DA SCARTARE senza forzare: e' un value-trap nonostante il filtro "
    "matematico, e su questo conto un trade sbagliato costa una delle poche "
    "operazioni gratuite disponibili nell'anno.\n"
    "\n"
    "Niente opinioni scollegate dai dati."
)


def _build_dislocation_evidence_block(detail: Dict[str, Any]) -> str:
    """Per-ticker quantitative evidence appended to FIXED_SCREENING_QUERY so
    the macro-regime check is grounded in this ticker's actual funnel
    numbers, not a generic prompt."""
    holo = detail.get("holomorphic") or {}
    support = detail.get("support_test") or {}
    return (
        "EVIDENZA QUANTITATIVA DEL FUNNEL (dati grezzi, non interpretazioni):\n"
        f"- Drop di prezzo: {detail.get('price_drop_pct')}% (drawdown dal massimo "
        f"degli ultimi {dislocation_hunter.PRICE_DROP_LOOKBACK_DAYS} giorni di "
        f"mercato; soglia funnel: <= {dislocation_hunter.PRICE_DROP_THRESHOLD_PCT}%).\n"
        f"- Outlier Z-score (manifold cross-sectional dei peer): "
        f"{detail.get('outlier_zscore')} (soglia funnel: >= "
        f"{dislocation_hunter.OUTLIER_ZSCORE_THRESHOLD}).\n"
        f"- Holomorphic singularity detector: tipo={holo.get('singularity_type')}, "
        f"structural_break_alert={holo.get('structural_break_alert')}, "
        f"winding_number={holo.get('winding_number')}, "
        f"residuo={holo.get('current_residue')}.\n"
        f"- Supporto Kaplan-Meier testato: livello={support.get('level')}, "
        f"distanza dal prezzo corrente={support.get('distance_pct')}%, "
        f"probabilita' di rimbalzo KM={support.get('km_bounce_probability')} "
        f"(soglia funnel: > {dislocation_hunter.KM_SUPPORT_THRESHOLD}), "
        f"numero di tocchi storici={support.get('n_touches')}."
    )


def _cohort_id(now: datetime) -> str:
    return now.strftime("%Y-%m-%dT%H:%M:%S")


def _send_alert_email(responses: Dict[str, str]) -> None:
    """Send a plain-text alert email for each Gemini response produced by a run.

    Reads EMAIL_SENDER, EMAIL_PASSWORD, EMAIL_RECIPIENT from the environment
    (populated via the project .env file). Silently no-ops when any of the
    three variables is absent so a misconfigured mailer never crashes the
    nightly scheduler. Auth and connection failures are caught and logged at
    ERROR level — not re-raised.
    """
    sender = os.environ.get("EMAIL_SENDER", "").strip()
    password = os.environ.get("EMAIL_PASSWORD", "").strip()
    recipient = os.environ.get("EMAIL_RECIPIENT", "").strip()

    if not sender or not password or not recipient:
        logger.debug(
            "[auto-screener] email alert skipped — "
            "EMAIL_SENDER / EMAIL_PASSWORD / EMAIL_RECIPIENT not fully set",
        )
        return

    tickers = list(responses.keys())
    subject = f"[PAPER] QUANT ALERT: Dislocation Survivor Found — {', '.join(tickers)}"

    lines: List[str] = [
        f"Dislocation Hunter — {len(tickers)} survivor(s) cleared all funnel filters.",
        f"Run timestamp: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
    ]
    for ticker, text in responses.items():
        separator = "=" * 72
        lines += [separator, f"GEMINI ANALYSIS — {ticker}", separator, text, ""]
    body = "\n".join(lines)

    msg = MIMEMultipart()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain", "utf-8"))

    try:
        ctx = ssl.create_default_context()
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ctx) as smtp:
            smtp.login(sender, password)
            smtp.sendmail(sender, recipient, msg.as_string())
        logger.info(
            "[auto-screener] alert email sent → %s (ticker(s): %s)",
            recipient, ", ".join(tickers),
        )
    except smtplib.SMTPAuthenticationError:
        logger.error(
            "[auto-screener] email alert failed — SMTP authentication error; "
            "verify EMAIL_SENDER and EMAIL_PASSWORD (Gmail: use an App Password, "
            "not your account password)",
        )
    except Exception as exc:
        logger.error(
            "[auto-screener] email alert failed — %s: %s", type(exc).__name__, exc,
        )


async def run_auto_screening(*, config_override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    One full pass: funnel the universe down to 1-2 dislocation candidates,
    then run each one through the Quant Advisor. Best-effort per ticker: a
    failed or rate-limited (429) call is logged and skipped, never crashes
    the run — the next scheduled run picks back up. No aggressive retry.

    `config_override`, if given, is used instead of load_automation_config()
    — only the CLI passes this (e.g. for a one-off --universe run).

    Returns a small summary dict (also useful for manual/test invocation).
    """
    config = config_override if config_override is not None else load_automation_config()
    if not config.get("enabled", False):
        logger.info("[auto-screener] enabled=false in automation_config.json — skipping run")
        return {"status": "disabled", "screened": 0, "errors": 0}

    if not quant_agent.configured:
        logger.warning("[auto-screener] Gemini not configured (GEMINI_API_KEY missing) — skipping run")
        return {"status": "not_configured", "screened": 0, "errors": 0}

    universe = list(config.get("universe") or [])
    max_calls = int(config.get("max_calls_per_run", 16))
    lookback_days = int(config.get("lookback_days", 252))
    cohort = _cohort_id(datetime.now(timezone.utc))

    try:
        hunt_result = await asyncio.to_thread(hunt, universe, lookback_days)
        candidates = hunt_result.get("survivor_details") or []
        stage2_rows = hunt_result.get("stage2_rows") or []
    except Exception:
        logger.exception(
            "[auto-screener] dislocation hunt failed over a %d-ticker universe", len(universe),
        )
        return {"status": "hunt_failed", "cohort_id": cohort, "screened": 0, "errors": 0}

    log_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if not candidates:
        logger.info(
            "[auto-screener] cohort=%s no dislocation candidates survived the funnel "
            "(universe_size=%d) — nothing to screen this run", cohort, len(universe),
        )
        # Still log stage2 rows: captures stage1-only candidates for diagnostic value.
        if stage2_rows:
            try:
                paper_logger.log_run(stage2_rows, {}, set(), log_date)
            except Exception:
                logger.warning("[auto-screener] paper logging failed (no-candidates path)")
        return {
            "status": "ok", "cohort_id": cohort, "screened": 0, "errors": 0,
            "candidates_found": 0, "universe_size": len(universe),
        }

    if len(candidates) > _GEMINI_FREE_TIER_DAILY_QUOTA:
        logger.warning(
            "[auto-screener] %d candidates survived the funnel, above the ~%d/day "
            "Gemini free-tier quota observed empirically — consider lowering "
            "max_calls_per_run.", len(candidates), _GEMINI_FREE_TIER_DAILY_QUOTA,
        )

    if len(candidates) > max_calls:
        logger.warning(
            "[auto-screener] %d candidates survived the funnel but max_calls_per_run=%d — "
            "screening only the first %d this run", len(candidates), max_calls, max_calls,
        )

    screened, errors = 0, 0
    screened_tickers: List[str] = []
    responses: Dict[str, str] = {}
    # NOTE on `responses`: advisor_stream()'s journal write is fire-and-forget
    # (asyncio.create_task — intentional, so the interactive SSE endpoint
    # never waits on it). That's a non-issue for the live scheduler (a
    # long-lived event loop gives it time to run), but a CLI one-shot
    # asyncio.run() tears the loop down the instant this coroutine returns,
    # before that task executes — so the journal entry never gets written.
    # We capture the streamed text directly here instead of depending on it.
    for detail in candidates[:max_calls]:
        ticker = detail["ticker"]
        query = f"{FIXED_SCREENING_QUERY}\n\n{_build_dislocation_evidence_block(detail)}"
        response_parts: List[str] = []
        try:
            had_error = False
            async for event in quant_agent.advisor_stream(
                ticker,
                query=query,
                capital_eur=config.get("capital_eur", 1000.0),
                include_rd_models=bool(config.get("include_rd_models", False)),
                cohort_id=cohort,
            ):
                etype = event.get("type")
                if etype == "delta":
                    response_parts.append(event.get("text") or "")
                elif etype == "error":
                    logger.warning("[auto-screener] %s: %s", ticker, event.get("message"))
                    had_error = True
                    break
            if had_error:
                errors += 1
            else:
                screened += 1
                screened_tickers.append(ticker)
                responses[ticker] = "".join(response_parts)
        except Exception:
            logger.exception("[auto-screener] unexpected failure screening %s", ticker)
            errors += 1

    logger.info(
        "[auto-screener] cohort=%s screened=%d errors=%d candidates_found=%d universe_size=%d",
        cohort, screened, errors, len(candidates), len(universe),
    )

    # Paper-trading log: record all stage2 rows with Gemini outputs attached.
    invoked_tickers = {d["ticker"] for d in candidates[:max_calls]}
    try:
        paper_logger.log_run(stage2_rows, responses, invoked_tickers, log_date)
    except Exception:
        logger.warning("[auto-screener] paper logging failed — outcomes missing for this run")

    if responses:
        _send_alert_email(responses)
    return {
        "status": "ok",
        "cohort_id": cohort,
        "screened": screened,
        "errors": errors,
        "candidates_found": len(candidates),
        "universe_size": len(universe),
        "tickers": screened_tickers,
        "responses": responses,
    }


def _sync_run() -> None:
    """Wrapper for APScheduler (sync context) — mirrors alerts/alert_engine.py's
    _sync_run_checks()."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.ensure_future(run_auto_screening())
        else:
            loop.run_until_complete(run_auto_screening())
    except RuntimeError:
        asyncio.run(run_auto_screening())


def start_scheduler() -> None:
    """
    Start the APScheduler background job — but ONLY if automation_config.json
    has enabled=true. Safe to call unconditionally from server.py's startup
    (mirrors alerts/alert_engine.py and journal/advisor_verification.py's own
    start_scheduler() pattern, a separate BackgroundScheduler instance) since
    this function itself no-ops when the feature flag is off.

    Timezone: BackgroundScheduler() with no explicit `timezone=` argument
    uses the machine's LOCAL timezone for cron triggers (confirmed: this
    machine is Europe/Rome). schedule_hour/schedule_minute are therefore
    local time — the default 22:30 Europe/Rome is ~30 min after the US
    market close, so the day's OHLC is settled before screening runs.
    """
    global _scheduler
    config = load_automation_config()
    if not config.get("enabled", False):
        logger.info("[auto-screener] disabled via automation_config.json — scheduler not started")
        return

    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger
    except ImportError:
        logger.warning("[auto-screener] APScheduler not installed — auto-screening disabled")
        return

    if _scheduler is not None:
        return

    _scheduler = BackgroundScheduler()
    _scheduler.add_job(
        _sync_run,
        CronTrigger(
            day_of_week=config.get("schedule_day_of_week", "mon"),
            hour=config.get("schedule_hour", 8),
            minute=config.get("schedule_minute", 0),
        ),
        id="auto_screener_run",
        replace_existing=True,
    )
    _scheduler.start()
    logger.info(
        "[auto-screener] scheduler started — day=%s hour=%s minute=%s (local tz=%s) "
        "universe_size=%d max_calls_per_run=%s",
        config.get("schedule_day_of_week", "mon"), config.get("schedule_hour", 8),
        config.get("schedule_minute", 0), _scheduler.timezone,
        len(config.get("universe") or []), config.get("max_calls_per_run", 16),
    )


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None


# ─────────────────────────────────────────────────────────────────────────
# CLI — for manual testing without waiting on the schedule.
# ─────────────────────────────────────────────────────────────────────────

def _format_human_report(result: Dict[str, Any]) -> str:
    lines = [
        f"Dislocation Hunter — universe={result['universe_size']} tickers, "
        f"stage1_candidates={result['stage1_candidates']}, "
        f"survivors={len(result['survivor_details'])}",
        "",
        "Stage 1 (topological dislocation) — top rows by outlier z-score:",
    ]
    for row in result["stage1_rows"][:25]:
        marker = "PASS" if row["stage1_passed"] else "    "
        lines.append(
            f"  [{marker}] {row['ticker']:<8} drop={row['price_drop_pct']:>8.2f}%  "
            f"z={row['outlier_zscore']:>6.2f}"
        )
    if len(result["stage1_rows"]) > 25:
        lines.append(f"  ... ({len(result['stage1_rows']) - 25} more)")

    if result["stage2_rows"]:
        lines.append("")
        lines.append("Stage 2 (value-trap filter + asymmetric entry) on stage-1 survivors:")
        for row in result["stage2_rows"]:
            support = row.get("support_test") or {}
            holo = row.get("holomorphic") or {}
            verdict = "SURVIVOR" if row.get("stage2_passed") else "rejected"
            lines.append(
                f"  {row['ticker']:<8} singularity={str(holo.get('singularity_type')):<22} "
                f"structural_break={str(holo.get('structural_break_alert')):<6} "
                f"km_bounce={str(support.get('km_bounce_probability')):<6} -> {verdict}"
            )

    lines.append("")
    lines.append(f"Survivors: {result['survivors'] or '(none)'}")
    return "\n".join(lines)


def _parse_cli_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m automation.auto_screener",
        description=(
            "Dislocation Hunter — Deep Value / Extreme Mean Reversion screener. "
            "Funnels a broad universe down to 1-2 candidates via topological "
            "dislocation, a holomorphic value-trap filter, and Kaplan-Meier "
            "support testing, then (unless --dry-run) hands survivors to the "
            "Systemic Oraculum (Gemini) for a macro-regime sanity check."
        ),
    )
    parser.add_argument(
        "--universe", nargs="+", default=None, metavar="TICKER",
        help="Tickers to scan (default: automation_config.json's 'universe').",
    )
    parser.add_argument(
        "--lookback-days", type=int, default=None,
        help="Lookback window for the cross-sectional funnel (default: config's lookback_days, 252).",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Run only the mathematical funnel (stages 1-2) — no Gemini calls, "
             "no journal writes, ignores the enabled/configured flags.",
    )
    parser.add_argument("--json", action="store_true", help="Print raw JSON instead of a human-readable report.")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = _parse_cli_args(argv)
    config = load_automation_config()
    universe = args.universe or list(config.get("universe") or [])
    lookback_days = args.lookback_days or int(config.get("lookback_days", 252))

    if args.dry_run:
        result = hunt(universe, lookback_days=lookback_days)
        print(json.dumps(result, indent=2) if args.json else _format_human_report(result))
        return 0

    run_config = dict(config)
    run_config["universe"] = universe
    run_config["lookback_days"] = lookback_days

    async def _run_and_drain() -> Dict[str, Any]:
        res = await run_auto_screening(config_override=run_config)
        # Drain any fire-and-forget background tasks (e.g. advisor_journal's
        # journal write) spawned during this run — otherwise asyncio.run()
        # tears this one-shot CLI's loop down before they get a chance to
        # execute. Safe ONLY because this is a fresh, dedicated loop owned
        # by this single CLI invocation (not the long-lived server loop the
        # scheduler reuses, where draining "all tasks" would be unsafe).
        pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        return res

    result = asyncio.run(_run_and_drain())
    print(json.dumps({k: v for k, v in result.items() if k != "responses"}, indent=2))
    for ticker, text in (result.get("responses") or {}).items():
        print(f"\n{'=' * 80}\nGEMINI RESPONSE — {ticker}\n{'=' * 80}\n{text}")
    return 0 if result.get("status") in ("ok", "disabled", "not_configured") else 1


if __name__ == "__main__":
    sys.exit(main())
