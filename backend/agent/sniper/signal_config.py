"""
agent/sniper/signal_config.py — validated parameters of the simulated
intraday signals (agent/sniper_signals_config.json).
================================================================================
A file of its own, NOT a section of sniper_config.json: the frozen protocol
sniper_protocol_v1.json pins the SHA-256 of sniper_config.json and the live
process refuses any difference, so adding the signal parameters there would
invalidate the pre-registered protocol of the books BH/S0/S, which this
layer never touches. Every signal records signal_config_hash (SHA-256 of the
canonical JSON of the validated model): statistics are grouped by it.

Same conventions as agent/sniper/config.py: every field required, extra keys
rejected, frozen model. The direction rules and z* are declared hypotheses
(hypotheses_status = "uncalibrated"); changing them is a new version of
this file, recorded through its hash.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agent.config import canonical_json

SIGNAL_CONFIG_PATH = Path(__file__).resolve().parents[1] / \
    "sniper_signals_config.json"
SIGNAL_INTERVALS = ("5m", "15m")


class SignalConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    signals_version: Literal[1]
    hypotheses_status: Literal["uncalibrated", "calibrated"]
    interval_default: Literal["5m", "15m"]
    fine_interval: Literal["1m"]
    direction_rule: Literal["breakout_z", "reversion_z", "s0_filter"]
    z_star: float = Field(gt=0.0)
    k_tp: float = Field(gt=0.0)
    k_sl: float = Field(gt=0.0)
    h_max: int = Field(ge=1, le=78)
    h_min: int = Field(ge=1)
    profile_sessions: int = Field(ge=5, le=60)
    ewma_lambda: float = Field(gt=0.0, lt=1.0)
    ewma_init_sessions: int = Field(ge=1)
    ewma_max_sessions: int = Field(ge=1)
    stats_min_n: int = Field(ge=1)
    stats_exact_max_n: int = Field(ge=1)
    backfill_days: int = Field(ge=1, le=60)
    step_days: int = Field(ge=1, le=60)
    stale_after_bars: int = Field(ge=1)
    void_after_close_minutes: int = Field(ge=0)

    @model_validator(mode="after")
    def _cross(self) -> "SignalConfig":
        if self.h_min > self.h_max:
            raise ValueError("h_min must be <= h_max")
        if self.ewma_max_sessions < max(self.profile_sessions,
                                        self.ewma_init_sessions):
            raise ValueError("ewma_max_sessions must cover the profile "
                             "and the EWMA initialisation")
        return self


def load_signal_config(path: Optional[Path] = None) -> SignalConfig:
    raw = json.loads(Path(path or SIGNAL_CONFIG_PATH).read_text())
    return SignalConfig.model_validate(raw)


def signal_config_hash(cfg: SignalConfig) -> str:
    return hashlib.sha256(canonical_json(cfg).encode("utf-8")).hexdigest()
