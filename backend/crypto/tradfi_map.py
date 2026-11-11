"""Loader of crypto/tradfi_map.json (perpetual -> external underlying), compiled by the user (C2_THEORY §0)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

MAP_FILE = Path(__file__).resolve().parent / "tradfi_map.json"


class MapError(ValueError):
    pass


@dataclass(frozen=True)
class Underlying:
    perp: str
    symbol: str
    confirmed: bool
    note: str = ""


def load(path: Optional[Path] = None, market: str = "binance_usdm") -> Dict[str, Underlying]:
    raw = json.loads(Path(path or MAP_FILE).read_text(encoding="utf-8"))
    out: Dict[str, Underlying] = {}
    for perp, e in (raw.get(market) or {}).items():
        sym = e.get("underlying") if isinstance(e, dict) else None
        if not isinstance(sym, str) or not sym.strip():
            raise MapError(f"{perp}: 'underlying' must be a ticker string")
        out[perp.upper()] = Underlying(perp.upper(), sym.strip().upper(), bool(e.get("confirmed")), e.get("note", ""))
    return out


def resolve(perp: str, path: Optional[Path] = None, *, allow_unconfirmed: bool = False) -> Underlying:
    m = load(path)
    u = m.get(perp.upper())
    if u is None:
        raise MapError(f"{perp}: not in the TradFi map {path or MAP_FILE}; add it (compiled by you)")
    if not u.confirmed and not allow_unconfirmed:
        raise MapError(
            f"{perp} -> {u.symbol} is not confirmed in {path or MAP_FILE}: check the contract specification on "
            "Binance and set confirmed=true (or pass --allow-unconfirmed-map for an exploratory look)"
        )
    return u
