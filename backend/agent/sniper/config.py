"""
agent/sniper/config.py — validated configuration of the Intraday Sniper.
================================================================================
agent/sniper_config.json is the single source of the sniper parameters. It
is NOT part of the Elfo v2 configuration: agent_config_v2.json and its
epoch hash are untouched (design S1). Same conventions as agent/config.py:
every field required, extra keys rejected, frozen models; sniper_config_hash
is the SHA-256 of the canonical JSON of the validated file and is recorded
with every session.

Times of day are New York; the decision window and flat_at are stored for a
regular session (close 16:00) and applied as offsets from the session open
and close, so early closes (13:00) shift them (design §4).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import time
from pathlib import Path
from typing import Literal, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, field_validator, \
    model_validator

from agent.config import BACKEND_DIR, canonical_json

SNIPER_CONFIG_PATH = Path(__file__).resolve().parents[1] / \
    "sniper_config.json"
INTERVAL_MINUTES = {"5m": 5, "15m": 15}
REGULAR_OPEN = time(9, 30)
REGULAR_CLOSE = time(16, 0)
_HHMM = re.compile(r"^\d{2}:\d{2}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _minutes(hhmm: str) -> int:
    if not _HHMM.match(hhmm):
        raise ValueError(f"time must be HH:MM, got {hhmm!r}")
    h, m = (int(x) for x in hhmm.split(":"))
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(f"invalid time {hhmm!r}")
    return h * 60 + m


class Instrument(_Strict):
    target_ticker: Optional[str]
    interval: Literal["15m", "5m"]
    fill_interval: Literal["5m"]
    lookback_sessions: int = Field(ge=5, le=40)
    peers: Optional[Tuple[str, ...]]
    max_peers: int = Field(ge=4, le=15)
    history_period: str = Field(pattern=r"^\d+d$")
    step_period: str = Field(pattern=r"^\d+d$")

    @field_validator("peers")
    @classmethod
    def _peers(cls, v):
        if v is not None and (len(set(v)) != len(v) or
                              any(x != x.upper() or not x for x in v)):
            raise ValueError("peers: unique upper-case tickers")
        return v

    @property
    def minutes(self) -> int:
        return INTERVAL_MINUTES[self.interval]

    @property
    def fill_minutes(self) -> int:
        return INTERVAL_MINUTES[self.fill_interval]

    @property
    def bars_per_session(self) -> int:
        """Bars of a regular session (09:30-16:00)."""
        return 390 // self.minutes

    @property
    def window_bars(self) -> int:
        """Returns in the feature window (lookback_sessions sessions)."""
        return self.lookback_sessions * self.bars_per_session


class Schedule(_Strict):
    timezone: Literal["America/New_York"]
    decision_window: Tuple[str, str]
    flat_at: str
    grace_minutes: int = Field(ge=0, le=10)
    max_decision_delay_s: int = Field(ge=0)
    misfire_grace_time_s: int = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> "Schedule":
        o = REGULAR_OPEN.hour * 60 + REGULAR_OPEN.minute
        c = REGULAR_CLOSE.hour * 60 + REGULAR_CLOSE.minute
        a, b = (_minutes(x) for x in self.decision_window)
        f = _minutes(self.flat_at)
        if not o < a <= b < f < c:
            raise ValueError("need 09:30 < decision start <= decision end "
                             "< flat_at < 16:00")
        return self

    @property
    def start_after_open_min(self) -> int:
        return _minutes(self.decision_window[0]) - (REGULAR_OPEN.hour * 60
                                                    + REGULAR_OPEN.minute)

    @property
    def end_before_close_min(self) -> int:
        return (REGULAR_CLOSE.hour * 60 + REGULAR_CLOSE.minute) - \
            _minutes(self.decision_window[1])

    @property
    def flat_before_close_min(self) -> int:
        return (REGULAR_CLOSE.hour * 60 + REGULAR_CLOSE.minute) - \
            _minutes(self.flat_at)


class Book(_Strict):
    nav_usd: float = Field(gt=0.0)
    position_frac: float = Field(gt=0.0, le=1.0)
    allow_short: Literal[False]          # the Ledger is long-only (S7)
    max_trades_per_session: int = Field(ge=2)
    daily_stop_pct: float = Field(gt=0.0, lt=100.0)


class Costs(_Strict):
    commission_eur: float = Field(ge=0.0)
    spread_bps: Optional[float] = Field(ge=0.0)
    spread_estimator: Literal["corwin_schultz_median"]
    spread_floor_bps: float = Field(ge=0.0)
    fx_symbol: str = Field(min_length=1)


class LLM(_Strict):
    prompt_file: str = Field(min_length=1)
    max_tokens: int = Field(gt=0, lt=8192)
    seed: int
    temperature: float = Field(ge=0.0, le=0.0)
    read_timeout_s: float = Field(gt=0.0)
    retries: Literal[0]
    pinned_fingerprint: Optional[str]


class Wavelet(_Strict):
    dj: float = Field(gt=0.0, le=0.5)
    n_ridges: int = Field(ge=1, le=3)
    kappa: float = Field(ge=0.0)


class QD(_Strict):
    calib_frac: float = Field(gt=0.0, lt=1.0)
    cs_window_sessions: int = Field(ge=1)
    t_gap_sessions: int = Field(ge=1)
    horizons_minutes: Tuple[int, ...]
    n_track: int = Field(ge=2)
    lambda_v: float = Field(ge=0.0)
    min_coverage: float = Field(gt=0.0, le=1.0)


class S0(_Strict):
    rule: Literal["regime_filter_v1"]
    q_shock: float = Field(gt=0.5, lt=1.0)
    q_gap: float = Field(gt=0.0, lt=0.5)
    confirm_bars: int = Field(ge=1)
    warmup_sessions: int = Field(ge=1)
    calibration_sessions: int = Field(ge=1)


class Storage(_Strict):
    db: str = Field(min_length=1)
    db_env: str = Field(min_length=1)
    replay_dir: str = Field(min_length=1)
    log_file: str = Field(min_length=1)
    busy_timeout_ms: int = Field(ge=100)


class GPU(_Strict):
    usd_per_hour: float = Field(ge=0.0)
    pod_hours_per_session: float = Field(ge=0.0)


class SniperConfig(_Strict):
    config_version: Literal[1]
    instrument: Instrument
    schedule: Schedule
    book: Book
    costs: Costs
    llm: LLM
    wavelet: Wavelet
    qd: QD
    s0: S0
    storage: Storage
    gpu: GPU

    @model_validator(mode="after")
    def _cross(self) -> "SniperConfig":
        m = self.instrument.minutes
        s = self.schedule
        for off in (s.start_after_open_min, s.end_before_close_min,
                    s.flat_before_close_min):
            if off % m:
                raise ValueError("decision window and flat_at must lie on "
                                 "the bar grid")
        if self.instrument.fill_minutes > m or m % \
                self.instrument.fill_minutes:
            raise ValueError("fill_interval must divide interval")
        if any(h % m or h <= 0 for h in self.qd.horizons_minutes):
            raise ValueError("qd horizons must be positive multiples of "
                             "the interval")
        return self


def load_sniper_config(path: Optional[Path] = None) -> SniperConfig:
    """Read and validate sniper_config.json (ValidationError if invalid)."""
    raw = json.loads(Path(path or SNIPER_CONFIG_PATH).read_text())
    return SniperConfig.model_validate(raw)


def sniper_config_hash(cfg: SniperConfig) -> str:
    """SHA-256 of the canonical JSON of the validated configuration."""
    return hashlib.sha256(canonical_json(cfg).encode("utf-8")).hexdigest()


def resolve_db_path(cfg: SniperConfig, override: Optional[str] = None
                    ) -> Path:
    """--db, else env AGENT_SNIPER_DB, else a path relative to backend/."""
    import os
    raw = override or os.environ.get(cfg.storage.db_env)
    if raw:
        return Path(raw).expanduser().resolve()
    return (BACKEND_DIR / cfg.storage.db).resolve()


def backend_path(relative: str) -> Path:
    p = Path(relative)
    return p if p.is_absolute() else (BACKEND_DIR / p).resolve()
