"""
services.advisor_journal — best-effort parsing + auto-logging for the Quant
Advisor's empirical validation journal.

Every advisor_stream() call gets logged here (fire-and-forget, see
quant_agent.py), both INTERESSANTE and DA SCARTARE verdicts — without the
discarded calls as a control group there is no way to tell whether the
verdict actually discriminates good setups from bad ones (see
journal.journal_store.compute_advisor_stats).

All parsing here is best-effort string/regex matching over Gemini's free-text
response. Nothing here ever raises into the advisor stream: log_prediction()
swallows and logs any failure internally.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Optional, Tuple

from journal import journal_store
from journal.journal_store import DEFAULT_ADVISOR_HORIZON_DAYS, is_junk_response

logger = logging.getLogger("quant.advisor.journal")

VERDICT_INTERESSANTE = "INTERESSANTE"
VERDICT_SCARTARE = "DA SCARTARE"
VERDICT_UNSTRUCTURED = "non_strutturato"

_EUR_NUMBER_RE = re.compile(r"(\d{1,6}(?:[.,]\d{1,4})?)\s*(?:€|EUR)", re.IGNORECASE)

_LEVEL_KEYWORDS = {
    "entry_price": (r"entry", r"limite di acquisto", r"prezzo di ingresso", r"ingresso", r"limit buy"),
    "take_profit": (r"take[\s-]?profit", r"target"),
    "invalidation_level": (r"invalidazion\w*", r"stop[\s-]?loss"),
}

# How many characters after a keyword match to scan for a EUR-denominated
# number. Tight enough to avoid grabbing an unrelated figure mentioned later
# in the same paragraph.
_LEVEL_SEARCH_WINDOW = 80


def _parse_verdict(response_text: str) -> str:
    """
    Best-effort verdict extraction. Looks only at the first few lines (the
    system instruction asks Gemini for a 'VERDETTO: ...' line up front) so a
    later paragraph that merely discusses the concepts doesn't false-match.
    DA SCARTARE is checked first since it's the more specific phrase.
    """
    head = "\n".join((response_text or "").strip().splitlines()[:5]).upper()
    if VERDICT_SCARTARE in head:
        return VERDICT_SCARTARE
    if VERDICT_INTERESSANTE in head:
        return VERDICT_INTERESSANTE
    return VERDICT_UNSTRUCTURED


def _extract_level(text: str, keywords: Tuple[str, ...]) -> Optional[float]:
    for kw in keywords:
        for m in re.finditer(kw, text, re.IGNORECASE):
            window = text[m.end(): m.end() + _LEVEL_SEARCH_WINDOW]
            num_match = _EUR_NUMBER_RE.search(window)
            if num_match:
                raw = num_match.group(1).replace(",", ".")
                try:
                    return float(raw)
                except ValueError:
                    continue
    return None


def _parse_operational_levels(text: str) -> Dict[str, Optional[float]]:
    return {
        "entry_price": _extract_level(text, _LEVEL_KEYWORDS["entry_price"]),
        "take_profit": _extract_level(text, _LEVEL_KEYWORDS["take_profit"]),
        "invalidation_level": _extract_level(text, _LEVEL_KEYWORDS["invalidation_level"]),
    }


def _best_sandbox_strategy(
    sandbox_backtest: Optional[Dict[str, Any]],
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Returns (status, best_strategy_name, its return_concentration_flag)."""
    if not sandbox_backtest:
        return None, None, None
    status = sandbox_backtest.get("status")
    if status != "ok":
        return status, None, None

    strategies = sandbox_backtest.get("strategies") or {}
    best_name, best_return = None, None
    for name, s in strategies.items():
        ret = (s.get("metrics") or {}).get("total_return")
        if ret is None:
            continue
        if best_return is None or ret > best_return:
            best_return, best_name = ret, name
    if best_name is None:
        return status, None, None

    flag = (strategies[best_name].get("concentration") or {}).get("return_concentration_flag")
    return status, best_name, flag


def log_prediction(
    ticker: str,
    query: Optional[str],
    context: Dict[str, Any],
    response_text: str,
    include_rd_models: bool,
    cohort_id: Optional[str] = None,
) -> None:
    """
    Sync, best-effort, never raises. Intended to run via
    asyncio.to_thread(...) inside a fire-and-forget asyncio.create_task(...)
    from advisor_stream(), so a slow/failing journal write can never add
    latency to or break the user-facing stream.

    `cohort_id` is None for interactive calls; automation/auto_screener.py
    passes its run timestamp through advisor_stream()'s own cohort_id param.
    """
    try:
        verdict = _parse_verdict(response_text)
        if verdict == VERDICT_UNSTRUCTURED:
            logger.warning(
                "[advisor-journal] unstructured verdict for %s — no INTERESSANTE/"
                "DA SCARTARE found in the first lines of the response", ticker,
            )

        if is_junk_response(verdict, response_text):
            logger.warning(
                "[advisor-journal] response for %s looks non-genuine (unstructured "
                "and only %d chars) — not logging as advisor_prediction",
                ticker, len((response_text or "").strip()),
            )
            return

        levels: Dict[str, Optional[float]] = {
            "entry_price": None, "take_profit": None, "invalidation_level": None,
        }
        if verdict == VERDICT_INTERESSANTE:
            levels = _parse_operational_levels(response_text)

        predictive = context.get("predictive") or {}
        sandbox = context.get("sandbox_backtest") or {}
        sb_status, sb_best_strategy, sb_concentration = _best_sandbox_strategy(sandbox)

        journal_store.create_advisor_prediction_entry(
            ticker=ticker,
            query=query or "default",
            price_at_creation=predictive.get("current_price"),
            response_text=response_text,
            verdict=verdict,
            entry_price=levels["entry_price"],
            take_profit=levels["take_profit"],
            invalidation_level=levels["invalidation_level"],
            horizon_days=DEFAULT_ADVISOR_HORIZON_DAYS,
            composite_score=predictive.get("composite_score"),
            signal=predictive.get("signal"),
            dispersion_score=predictive.get("dispersion_score"),
            dispersion_label=predictive.get("dispersion_label"),
            sandbox_backtest_status=sb_status,
            sandbox_backtest_best_strategy=sb_best_strategy,
            sandbox_backtest_concentration_flag=sb_concentration,
            include_rd_models=include_rd_models,
            cohort_id=cohort_id,
        )
    except Exception:
        logger.exception("[advisor-journal] failed to log prediction entry for %s", ticker)
