"""
crypto/fees.py — fee schedule loader. UNKNOWN (None) is a first-class value.

`FeeBook.rate(exchange, market, symbol, role)` returns a float fraction or None.
None means "the user has not filled it in": callers must propagate it to
"fee: unknown" and leave every net figure empty — never fall back to a default.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

FEES_FILE = Path(__file__).resolve().parent / "fees.json"
ROLES = ("maker", "taker")


class FeeConfigError(ValueError):
    pass


def _check_rate(value: Any, where: str) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FeeConfigError(f"{where}: fee must be a number or null, got {value!r}")
    v = float(value)
    if not (-0.01 <= v <= 0.05):  # allow small rebates; a fee > 5 % is almost surely a unit mistake
        raise FeeConfigError(
            f"{where}: fee {v} is outside [-1 %, 5 %] — fractions of notional expected (0.001 = 0.1 %)"
        )
    return v


@dataclass(frozen=True)
class FeeBook:
    data: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path = FEES_FILE) -> "FeeBook":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        book = {k: v for k, v in raw.items() if not k.startswith("_")}
        for ex, markets in book.items():
            for mk, cfg in markets.items():
                for role in ROLES:
                    _check_rate(cfg.get(role), f"{ex}.{mk}.{role}")
                for sym, ov in (cfg.get("symbol_overrides") or {}).items():
                    for role in ROLES:
                        _check_rate(ov.get(role), f"{ex}.{mk}.symbol_overrides.{sym}.{role}")
        return cls(book)

    def rate(self, exchange: str, market: str, symbol: str, role: str) -> Optional[float]:
        if role not in ROLES:
            raise FeeConfigError(f"role must be one of {ROLES}")
        cfg = (self.data.get(exchange) or {}).get(market) or {}
        ov = (cfg.get("symbol_overrides") or {}).get(symbol) or {}
        if ov.get(role) is not None:
            return float(ov[role])
        v = cfg.get(role)
        return None if v is None else float(v)

    def known(self, exchange: str, market: str, symbol: str, roles=ROLES) -> bool:
        return all(self.rate(exchange, market, symbol, r) is not None for r in roles)

    def provenance(self, exchange: str, market: str) -> Dict[str, Any]:
        cfg = (self.data.get(exchange) or {}).get(market) or {}
        return {"source": cfg.get("source"), "as_of": cfg.get("as_of")}
