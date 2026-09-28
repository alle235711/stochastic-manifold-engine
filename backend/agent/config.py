"""
agent/config.py — validated configuration of the execution agent.
================================================================================
agent_config.json is the single source of the approved decisions. Every field
is required (no silent defaults) and extra keys are rejected, so the validated
model dumps back to exactly the file's content. config_hash() is the SHA-256
of that dump as canonical JSON (sorted keys, compact separators): it is
recorded in every cycle and is part of the epoch definition.

LLM URLs must point to 127.0.0.1 (local model only). Groups introduced for
completeness but not yet explicitly approved carry "pending_approval": true;
pending_parameters() lists them.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel, ConfigDict, Field, field_validator, model_validator,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
CONFIG_PATH = Path(__file__).resolve().parent / "agent_config.json"
LOCAL_HOST = "127.0.0.1"

_Fraction = Field(gt=0.0, le=1.0)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def check_local_url(url: str) -> str:
    """Reject any LLM URL whose host is not 127.0.0.1."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"LLM URL must be http(s), got {url!r}")
    if parsed.hostname != LOCAL_HOST:
        raise ValueError(f"LLM URL must point to {LOCAL_HOST}, got {url!r}")
    return url


class Storage(_Strict):
    ledger_db: str = Field(min_length=1)
    ledger_db_env: str = Field(min_length=1)
    features_db: str = Field(min_length=1)
    features_db_env: str = Field(min_length=1)
    replay_dir: str = Field(min_length=1)
    journal_mode: Literal["WAL"]


class LLM(_Strict):
    base_url: str
    native_url: str
    base_model: str = Field(min_length=1)
    quantization: str
    model: str = Field(min_length=1)
    num_ctx: int = Field(ge=1024)
    temperature: float = Field(ge=0.0, le=0.0)
    seed: int
    k: Literal[1]
    decoding: Literal["greedy"]
    max_tokens: int = Field(gt=0)
    connect_timeout_s: float = Field(gt=0.0)
    read_timeout_s: float = Field(gt=0.0)
    concurrency: Literal[1]
    pinned_fingerprint: Optional[str]
    reference_hardware: str

    _urls = field_validator("base_url", "native_url")(
        lambda cls, v: check_local_url(v))

    @model_validator(mode="after")
    def _tokens_fit(self) -> "LLM":
        if self.max_tokens >= self.num_ctx:
            raise ValueError("max_tokens must be < num_ctx")
        return self


class Stances(_Strict):
    EXIT: float = Field(ge=0.0, le=0.0)
    REDUCE: float = Field(gt=0.0, lt=1.0)
    HOLD: None
    ACCEPT: float = Field(ge=1.0, le=1.0)
    ADD: float = Field(gt=1.0, le=2.0)


class Authority(_Strict):
    stances: Stances
    gross_multipliers: Tuple[float, ...]

    @field_validator("gross_multipliers")
    @classmethod
    def _grid(cls, v: Tuple[float, ...]) -> Tuple[float, ...]:
        if list(v) != sorted(set(v)) or v[0] != 0.0 or v[-1] != 1.0:
            raise ValueError("gross_multipliers: sorted, unique, 0 ... 1")
        return v


class Universe(_Strict):
    source: str
    symbols: Tuple[str, ...]
    leverage: Dict[str, float]

    @model_validator(mode="after")
    def _symbols(self) -> "Universe":
        s = self.symbols
        if len(s) < 5 or len(set(s)) != len(s):
            raise ValueError("symbols: at least 5, unique")
        if any(x != x.upper() or not x for x in s):
            raise ValueError("symbols must be upper-case tickers")
        if not set(self.leverage) <= set(s) or any(
                v < 1.0 for v in self.leverage.values()):
            raise ValueError("leverage: known symbols, factors >= 1")
        return self


class Core(_Strict):
    method: Literal["inverse_volatility"]


class Costs(_Strict):
    commission_eur: float = Field(ge=0.0)
    fx_symbol: str
    spread_floor_bps: float = Field(ge=0.0)
    cs_window: int = Field(ge=2)
    impact_y: float = Field(ge=0.0)
    fill: Literal["open_next_session"]
    initial_nav_usd: float = Field(gt=0.0)
    ledger_currency: Literal["USD"]
    min_trade_bps: float = Field(gt=0.0)


class Limits(_Strict):
    w_max: float = _Fraction
    cluster_budget: float = _Fraction
    gross_max: float = _Fraction
    sigma_star: float = Field(gt=0.0)
    turnover_max: float = Field(gt=0.0, le=2.0)
    dd_kill: float = Field(gt=0.0, lt=1.0)
    loss_day: float = Field(gt=0.0, lt=1.0)

    @model_validator(mode="after")
    def _nested(self) -> "Limits":
        if not self.w_max <= self.cluster_budget <= self.gross_max:
            raise ValueError("need w_max <= cluster_budget <= gross_max")
        return self


class Parameters(_Strict):
    h: int = Field(ge=1)
    tau_max: float = Field(ge=0.0, lt=1.0)
    s_ref: float = Field(gt=0.0)
    kappa_h: float = Field(ge=0.0)
    kappa_c: float = Field(ge=0.0)
    g_min: float = Field(ge=0.0, le=1.0)


class Schedule(_Strict):
    day_of_week: str
    hour: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)
    timezone: str
    coalesce: bool
    misfire_grace_time_s: int = Field(ge=0)
    max_instances: Literal[1]
    heartbeat_s: int = Field(gt=0)
    intraday_sentinel: Literal[False]

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown timezone {v!r}") from exc
        return v


class Anonymization(_Strict):
    enabled: Literal[True]
    live_and_replay: Literal[True]
    id_prefix: str = Field(min_length=1)
    id_width: int = Field(ge=2)
    per_epoch_seeded_permutation: Literal[True]
    hide_dates_names_prices: Literal[True]


class PendingDate(_Strict):
    value: date
    pending_approval: bool


class Protocol(_Strict):
    books: Tuple[Literal["C"], Literal["A"], Literal["B"]]
    primary_endpoint: str
    llm_training_cutoff: PendingDate


class AlarmThresholds(_Strict):
    window: int = Field(ge=2)
    z_in: Optional[float]
    m: Optional[int]
    z_out: Optional[float]
    status: str


class Features(_Strict):
    gap_z_enabled: bool
    gap_z_decision: str
    rv_alarm_source: Literal["H_vol", "H_ret", "H_vol_or_H_ret"]
    rough_vol_window: int = Field(ge=64)
    rough_vol_history_anchor: date
    alarm_thresholds: AlarmThresholds
    cluster_graph_lambda: float = Field(ge=0.0, le=100.0)
    gap_graph: Literal["service_defaults"]
    qd_crossing_pairs: Literal["ground_pair", "all_tracked_pairs"]
    qd_sensitivity: Literal[False]
    gate0_decisions: Dict[str, str]


class Exposure(_Strict):
    pending_approval: bool
    a: float = Field(ge=0.0)
    b: float = Field(ge=0.0)


class Haircuts(_Strict):
    pending_approval: bool
    rv_alarm: float = _Fraction
    nu_top_decile: float = _Fraction
    nu_window: int = Field(ge=21)
    nu_quantile: float = Field(gt=0.0, lt=1.0)
    lz_exp_high: float = _Fraction
    lz_exp_threshold: float = Field(gt=0.0)
    hf_energy: float = _Fraction
    hf_energy_z: float = Field(gt=0.0)
    hf_band: Tuple[int, int]
    hf_window: int = Field(ge=21)


class Liquidity(_Strict):
    pending_approval: bool
    cap_spread_ref_bps: float = Field(gt=0.0)
    participation_max: float = _Fraction


class Operations(_Strict):
    pending_approval: bool
    dd_warn: float = Field(gt=0.0, lt=1.0)
    l_qd: int = Field(ge=1)
    gap_z_ref_step: int = Field(ge=1)
    gap_z_ref_lookback: int = Field(ge=1)
    gap_z_ref_points: int = Field(ge=2)
    gap_z_ref_exclude_current: bool

    @model_validator(mode="after")
    def _ref_grid(self) -> "Operations":
        if self.gap_z_ref_lookback // self.gap_z_ref_step != \
                self.gap_z_ref_points:
            raise ValueError("gap_z_ref_points != lookback // step")
        return self


class Labels(_Strict):
    pending_approval: bool
    mode_stress_elevated: float = Field(gt=0.0, lt=1.0)
    mode_stress_high: float = Field(gt=0.0, le=1.0)
    illiq_mid_bps: float = Field(gt=0.0)
    illiq_high_bps: float = Field(gt=0.0)
    lz_exp_high: float = Field(gt=0.0)
    gap_z_high: float = Field(gt=0.0)

    @model_validator(mode="after")
    def _ordered(self) -> "Labels":
        if not (self.mode_stress_elevated < self.mode_stress_high
                and self.illiq_mid_bps <= self.illiq_high_bps):
            raise ValueError("label thresholds must be increasing")
        return self


class Computation(_Strict):
    pending_approval: bool
    cluster_k_min: int = Field(ge=2)
    cluster_k_max: int = Field(ge=2)
    cluster_k_rule: Literal["eigengap"]
    vol_target_annualization: int = Field(gt=0)
    sigma1_window: int = Field(ge=2)
    sigma1_ddof: Literal[1]
    adv_window: int = Field(ge=1)
    adv_definition: str

    @model_validator(mode="after")
    def _k(self) -> "Computation":
        if self.cluster_k_min > self.cluster_k_max:
            raise ValueError("cluster_k_min > cluster_k_max")
        return self


class AgentConfig(_Strict):
    config_version: Literal[1]
    enabled: bool
    storage: Storage
    llm: LLM
    authority: Authority
    universe: Universe
    core: Core
    direction: Literal["long_only"]
    costs: Costs
    limits: Limits
    parameters: Parameters
    schedule: Schedule
    anonymization: Anonymization
    prompt_memory: Literal["book_state_only"]
    protocol: Protocol
    features: Features
    exposure: Exposure
    haircuts: Haircuts
    liquidity: Liquidity
    operations: Operations
    labels: Labels
    computation: Computation

    @model_validator(mode="after")
    def _cross(self) -> "AgentConfig":
        if self.operations.dd_warn >= self.limits.dd_kill:
            raise ValueError("dd_warn must be < dd_kill")
        return self


def load_config(path: Optional[Path] = None) -> AgentConfig:
    """Read and validate agent_config.json (ValidationError if invalid)."""
    raw = json.loads(Path(path or CONFIG_PATH).read_text())
    return AgentConfig.model_validate(raw)


def canonical_json(obj: Any) -> str:
    if isinstance(obj, BaseModel):
        obj = obj.model_dump(mode="json")
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def config_hash(cfg: Any) -> str:
    """SHA-256 of the canonical JSON of the (validated) configuration."""
    return hashlib.sha256(canonical_json(cfg).encode("utf-8")).hexdigest()


def pending_parameters(cfg: AgentConfig) -> List[Dict[str, Any]]:
    """Every group / value flagged pending_approval: true, with its path."""
    out: List[Dict[str, Any]] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            if node.get("pending_approval") is True:
                out.append({"path": path, "values": {
                    k: v for k, v in node.items()
                    if k != "pending_approval"}})
                return
            for k, v in node.items():
                walk(v, f"{path}.{k}" if path else k)

    walk(cfg.model_dump(mode="json"), "")
    return out


def resolve_storage_path(relative: str, env_var: str) -> Path:
    """Env override, else a path relative to backend/."""
    import os
    override = os.environ.get(env_var)
    if override:
        return Path(override).expanduser().resolve()
    return (BACKEND_DIR / relative).resolve()
