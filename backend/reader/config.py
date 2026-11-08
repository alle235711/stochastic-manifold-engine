"""Reader configuration (non-secret) and secrets (environment only).

* ``reader_config.json`` is validated by strict pydantic models
  (``extra="forbid"``, no type coercion). It holds NO secret.
* Secrets are read only from the process environment:
  ``ALPACA_API_KEY_ID``, ``ALPACA_API_SECRET_KEY`` and
  ``READER_EDGAR_USER_AGENT`` (not a secret, but personal; the environment
  value overrides ``edgar.user_agent``, which is ``null`` in the repo).
* A missing credential never raises: the source reports ``disabled`` with a
  reason and the other sources keep running.
* ``RedactingFilter`` scrubs every registered secret value from log records
  (message, args and traceback) as a second line of defence; secrets are
  never logged on purpose.
"""

from __future__ import annotations

import json
import logging
import os
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import List, Mapping, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field

BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = Path(__file__).resolve().with_name("reader_config.json")
DEFAULT_DB_PATH = BACKEND / "data" / "reader_news.db"

ENV_ALPACA_KEY = "ALPACA_API_KEY_ID"
ENV_ALPACA_SECRET = "ALPACA_API_SECRET_KEY"
ENV_EDGAR_UA = "READER_EDGAR_USER_AGENT"
ENV_GEMINI_KEY = "READER_GEMINI_API_KEY"
ENV_DB = "READER_NEWS_DB"
ENV_PRICES_DB = "READER_PRICES_DB"
ENV_SCORES_DB = "READER_SCORES_DB"
DEFAULT_PRICES_DB_PATH = BACKEND / "data" / "reader_prices.db"
DEFAULT_SCORES_DB_PATH = BACKEND / "data" / "reader_scores.db"
DEFAULT_HISTORY_DIR = BACKEND / "data" / "reader_history"
DEFAULT_EXPLORE_DIR = BACKEND / "data" / "reader_explore"
ENV_CONFIG = "READER_CONFIG"


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class AlpacaConfig(_Strict):
    enabled: bool = True
    stream_url: str = "wss://stream.data.alpaca.markets/v1beta1/news"
    rest_url: str = "https://data.alpaca.markets/v1beta1/news"
    rest_page_limit: int = Field(50, ge=1, le=50)
    rest_max_pages: int = Field(400, ge=1, le=10000)
    rest_timeout_s: float = Field(30.0, gt=0)
    rest_max_attempts: int = Field(4, ge=1, le=10)
    backoff_base_s: float = Field(1.0, gt=0)
    backoff_max_s: float = Field(60.0, gt=0)
    stable_after_s: float = Field(60.0, ge=0)
    auth_retry_s: float = Field(900.0, gt=0)
    alive_event_interval_s: float = Field(300.0, gt=0)
    backfill_overlap_s: float = Field(300.0, ge=0)
    max_backfill_lookback_hours: float = Field(72.0, gt=0)
    first_run_lookback_minutes: float = Field(60.0, ge=0)
    safety_poll_interval_s: float = Field(300.0, ge=0)  # 0 disables
    safety_poll_window_minutes: float = Field(20.0, gt=0)
    degraded_poll_interval_s: float = Field(60.0, gt=0)  # REST polling while the stream is unavailable


class EdgarConfig(_Strict):
    enabled: bool = True
    user_agent: Optional[str] = None
    feed_url: str = "https://www.sec.gov/cgi-bin/browse-edgar"
    tickers_url: str = "https://www.sec.gov/files/company_tickers.json"
    form_type: str = "8-K"
    page_size: int = Field(100, ge=10, le=100)
    max_pages: int = Field(5, ge=1, le=20)
    poll_interval_s: float = Field(60.0, ge=30.0)
    # SEC fair access: at most 10 requests per second. We stay at <= 4/s.
    min_request_interval_s: float = Field(0.25, ge=0.1)
    request_timeout_s: float = Field(30.0, gt=0)
    tickers_refresh_hours: float = Field(24.0, gt=0)
    backoff_max_s: float = Field(900.0, gt=0)


class UniverseFilterConfig(_Strict):
    """Design B.3 filters on the sessions <= d - 1 (values marked 'proposed' in the draft protocol)."""
    prev_close_usd_min: float = Field(5.0, ge=0)
    median_dollar_volume_20d_usd_min: float = Field(5_000_000.0, ge=0)
    median_half_spread_ar_20d_bps_max: float = Field(25.0, gt=0)
    min_history_sessions: int = Field(60, ge=1)


class CoverageConfig(_Strict):
    """Thresholds of the per ticker x month coverage flags (slice R2).

    The design text in this checkout has no section B.5 and does not define Z1-Z3:
    these definitions are THIS slice's choice and live here so they can be changed
    without touching code:
      Z1  no item at all in the month (n_all == 0);
      Z2  sparse: 0 < n_all < ``sparse_below`` (fewer than about one item a week);
      Z3  break: n_all <= ``break_ratio`` x median of the same ticker's other months,
          only if that median >= ``break_min_median`` (a coverage discontinuity)."""
    sparse_below: int = Field(5, ge=1)
    break_ratio: float = Field(0.25, gt=0, lt=1)
    break_min_median: float = Field(8.0, gt=0)
    max_symbols_relevance: int = Field(3, ge=1)   # design B.1: items with at most 3 symbols
    source_field: str = "benzinga"               # item["source"] kept (task: benzinga only)


class HistoryConfig(_Strict):
    # News loader (Alpaca REST v1beta1). The free-plan limit is quoted as 200 requests/minute
    # (design V9, NOT verified against the documentation): the default stays well under it.
    requests_per_minute: float = Field(100.0, gt=0, le=190.0)
    chunk_hours: float = Field(24.0, gt=0, le=168.0)
    min_chunk_minutes: float = Field(30.0, gt=0)
    news_include_content: bool = False
    # Wikipedia needs a descriptive User-Agent; this is a generic client name, no personal data.
    http_user_agent: str = "quantdesk-reader-research/1.0 (personal research; python-httpx)"
    http_timeout_s: float = Field(30.0, gt=0)
    # Prices: ONE source for the whole study, chosen with ``prices probe`` BEFORE any trial.
    price_chunk_symbols: int = Field(100, ge=1, le=1000)
    alpaca_bars_url: str = "https://data.alpaca.markets/v2/stocks/bars"
    alpaca_actions_url: str = "https://data.alpaca.markets/v1/corporate-actions"
    alpaca_bars_feed: str = "sip"
    universe: UniverseFilterConfig = UniverseFilterConfig()
    coverage: CoverageConfig = CoverageConfig()


class GeminiScorerConfig(_Strict):
    model: str = "gemini-3.1-flash-lite"
    api_base: str = "https://generativelanguage.googleapis.com/v1beta"
    temperature: float = Field(0.0, ge=0.0, le=0.0)       # pre-registered: temperature 0
    batch_size: int = Field(25, ge=1, le=100)             # design D.1
    output_cap: int = Field(2048, ge=64, le=65536)   # generationConfig.maxOutputTokens
    # Free-tier defaults requested for slice R3; the paid project's real limits are read in AI Studio.
    requests_per_minute: int = Field(10, ge=1)
    requests_per_day: int = Field(250, ge=1)
    quota_day_timezone: str = "America/Los_Angeles"       # daily quota resets at midnight Pacific (to verify)
    request_timeout_s: float = Field(90.0, gt=0)
    max_transport_attempts: int = Field(3, ge=1, le=6)    # 429/5xx/timeouts only; never changes a value
    # Raw ``generationConfig.thinkingConfig`` passed as is (None = omit). The parameter name differs
    # between model generations (thinkingBudget / thinkingLevel): to verify with ``gemini-probe``.
    thinking_config: Optional[dict] = None
    summary_max_chars: int = Field(400, ge=0, le=5000)
    shuffle_seed: int = 20261218
    random_score_seed: int = 20261218


class ScorerConfig(_Strict):
    gemini: GeminiScorerConfig = GeminiScorerConfig()
    scores_db_path: Optional[str] = None   # None -> READER_SCORES_DB or backend/data/reader_scores.db
    lm_dictionary_path: Optional[str] = None  # user-provided file (see reader/lm_dictionary.py)


class ReaderConfig(_Strict):
    version: int = 1
    db_path: Optional[str] = None  # None -> READER_NEWS_DB or backend/data/reader_news.db
    log_level: str = "INFO"
    alpaca: AlpacaConfig = AlpacaConfig()
    edgar: EdgarConfig = EdgarConfig()
    history: HistoryConfig = HistoryConfig()
    scorer: ScorerConfig = ScorerConfig()


@dataclass(frozen=True)
class Secrets:
    alpaca_key_id: Optional[str] = None
    alpaca_secret: Optional[str] = None
    edgar_user_agent: Optional[str] = None
    # Read here ONLY so that it can be scrubbed from logs; the Gemini service itself reads
    # READER_GEMINI_API_KEY from the environment at call time and never stores it.
    gemini_key: Optional[str] = None

    def __repr__(self) -> str:  # never show a value
        def flag(v: Optional[str]) -> str:
            return "set" if v else "unset"
        return (f"Secrets(alpaca_key_id={flag(self.alpaca_key_id)}, "
                f"alpaca_secret={flag(self.alpaca_secret)}, "
                f"edgar_user_agent={flag(self.edgar_user_agent)}, gemini_key={flag(self.gemini_key)})")

    __str__ = __repr__

    def redactable(self) -> List[str]:
        """Values to scrub from logs. The EDGAR user agent is included: it is
        personal contact data and has no reason to be in a log."""
        return [v for v in (self.alpaca_key_id, self.alpaca_secret,
                            self.edgar_user_agent, self.gemini_key) if v]


def _clean(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    return value or None


def load_config(path: Optional[Path] = None,
                environ: Optional[Mapping[str, str]] = None) -> ReaderConfig:
    env = os.environ if environ is None else environ
    p = Path(path or env.get(ENV_CONFIG) or DEFAULT_CONFIG_PATH)
    return ReaderConfig.model_validate(json.loads(p.read_text(encoding="utf-8")))


def load_secrets(cfg: ReaderConfig,
                 environ: Optional[Mapping[str, str]] = None) -> Secrets:
    env = os.environ if environ is None else environ
    return Secrets(alpaca_key_id=_clean(env.get(ENV_ALPACA_KEY)),
                   alpaca_secret=_clean(env.get(ENV_ALPACA_SECRET)),
                   edgar_user_agent=_clean(env.get(ENV_EDGAR_UA))
                   or _clean(cfg.edgar.user_agent),
                   gemini_key=_clean(env.get(ENV_GEMINI_KEY)))


def resolve_db_path(cfg: ReaderConfig,
                    environ: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if environ is None else environ
    raw = _clean(env.get(ENV_DB)) or _clean(cfg.db_path)
    return Path(raw) if raw else DEFAULT_DB_PATH


def resolve_prices_db_path(environ: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if environ is None else environ
    raw = _clean(env.get(ENV_PRICES_DB))
    return Path(raw) if raw else DEFAULT_PRICES_DB_PATH


def resolve_scores_db_path(cfg: ReaderConfig,
                           environ: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if environ is None else environ
    raw = _clean(env.get(ENV_SCORES_DB)) or _clean(cfg.scorer.scores_db_path)
    return Path(raw) if raw else DEFAULT_SCORES_DB_PATH


def source_status(cfg: ReaderConfig, secrets: Secrets) -> dict:
    """Per-source ``(enabled, reason)`` computed from config + credentials."""
    out = {}
    if not cfg.alpaca.enabled:
        out["alpaca_news"] = (False, "disabled in config")
    elif not (secrets.alpaca_key_id and secrets.alpaca_secret):
        out["alpaca_news"] = (False, f"{ENV_ALPACA_KEY} / {ENV_ALPACA_SECRET} not set")
    else:
        out["alpaca_news"] = (True, "ok")
    if not cfg.edgar.enabled:
        out["sec_edgar_8k"] = (False, "disabled in config")
    elif not secrets.edgar_user_agent:
        out["sec_edgar_8k"] = (False, f"user agent not set ({ENV_EDGAR_UA}; edgar.user_agent is null)")
    else:
        out["sec_edgar_8k"] = (True, "ok")
    return out


class RedactingFilter(logging.Filter):
    """Replace every registered secret value in a record by ``***``."""

    def __init__(self, values: List[str]):
        super().__init__()
        # longest first so a secret containing another is fully removed
        self._values: Tuple[str, ...] = tuple(sorted({v for v in values if v}, key=len, reverse=True))

    def scrub(self, text: str) -> str:
        for v in self._values:
            if v in text:
                text = text.replace(v, "***")
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._values:
            return True
        record.msg = self.scrub(record.getMessage())
        record.args = ()
        if record.exc_info:
            record.exc_text = self.scrub("".join(traceback.format_exception(*record.exc_info)))
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = self.scrub(record.exc_text)
        return True


_BASE_FACTORY = logging.getLogRecordFactory()


def install_redaction(secrets: Secrets) -> RedactingFilter:
    """Scrub secrets from EVERY log record of the process.

    Installed as the log-record factory (not as a logger or handler filter) so
    it covers all loggers and all handlers, including ones added later.
    Idempotent: a second call replaces the first."""
    flt = RedactingFilter(secrets.redactable())

    def factory(*args, **kwargs):
        record = _BASE_FACTORY(*args, **kwargs)
        flt.filter(record)
        return record

    logging.setLogRecordFactory(factory)
    return flt


def uninstall_redaction() -> None:
    logging.setLogRecordFactory(_BASE_FACTORY)
