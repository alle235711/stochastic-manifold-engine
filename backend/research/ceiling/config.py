"""
Configuration of the map (hashed into every registry line) and the pure helpers that turn the target into nats.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from typing import Optional, Tuple

HORIZONS_S: Tuple[int, ...] = (1, 10, 60, 600, 3600, 14400, 86400)
FAMILIES: Tuple[str, ...] = ("price", "book", "flow", "funding", "underlying", "all")
SECONDS_PER_DAY = 86400
SLOW_FROM_S = 3600  # bulk source: horizons >= this use hourly klines + funding months, below it the event streams


class ConfigError(ValueError):
    pass


def target_log_growth(per_day: float, *, arith_sd: Optional[float] = None, max_loss: float = 0.5) -> float:
    """
    Log-capital growth per day that the objective "+per_day per day" requires, in nats.

    arith_sd is None  -> compounding reading: ln(1 + per_day) (0.00995 for 1 %).
    arith_sd = s      -> arithmetic-mean reading with daily standard deviation <= s and a largest one-day loss
                         <= max_loss: for R >= −max_loss, ln(1 + R) >= R − R^2 / (2 (1 − max_loss)), hence
                         E ln(1 + R) >= m − (s^2 + m^2) / (2 (1 − max_loss)) with m = per_day. A strategy
                         reaching mean m with these bounds has at least this log growth, so a ceiling below it
                         excludes the target (the bound is a NECESSARY condition on the log growth).
    """
    if per_day <= 0:
        raise ConfigError("the target must be positive")
    if arith_sd is None:
        return math.log1p(per_day)
    if arith_sd < 0 or not 0.0 <= max_loss < 1.0:
        raise ConfigError("arith_sd >= 0 and 0 <= max_loss < 1 required")
    return per_day - (arith_sd**2 + per_day**2) / (2.0 * (1.0 - max_loss))


@dataclass(frozen=True)
class MapConfig:
    horizons_s: Tuple[int, ...] = HORIZONS_S
    families: Tuple[str, ...] = FAMILIES
    target_per_day: float = 0.01
    arith_sd: Optional[float] = None
    max_loss: float = 0.5
    k: int = 5
    max_samples: int = 40_000
    min_samples: int = 1_000
    n_perm: int = 49
    alpha: float = 0.05
    kappa_v: float = 1.0  # sub-Gaussian proxy v = kappa_v sigma^2 of the period return (Prop. 4.4)
    slack_a: float = 1.0  # largest net gain per period assumed by the rigorous Gaussian form (Prop. 4.6)
    max_features: int = 3  # coordinates kept when a family has more (linear projection, refitted in the test)
    ewma_halflife_bars: float = 20.0
    warmup_bars: int = 30
    underlying_stale_s: float = 60.0
    seed: int = 20261112
    extra: dict = field(default_factory=dict)

    def validate(self) -> None:
        for h in self.horizons_s:
            if h <= 0 or SECONDS_PER_DAY % h != 0:
                raise ConfigError(f"horizon {h} s must divide a day (1, 10, 60, 600, 3600, 14400, 86400 ...)")
        bad = [f for f in self.families if f not in FAMILIES]
        if bad:
            raise ConfigError(f"unknown families {bad}; choose among {FAMILIES}")
        if self.k < 1 or self.max_samples < 2 * self.min_samples or self.n_perm < 0:
            raise ConfigError("need k >= 1, max_samples >= 2 * min_samples, n_perm >= 0")
        target_log_growth(self.target_per_day, arith_sd=self.arith_sd, max_loss=self.max_loss)

    @property
    def target_log(self) -> float:
        return target_log_growth(self.target_per_day, arith_sd=self.arith_sd, max_loss=self.max_loss)

    def as_dict(self) -> dict:
        return json.loads(json.dumps(asdict(self), sort_keys=True, default=list))

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.as_dict(), sort_keys=True).encode()).hexdigest()
