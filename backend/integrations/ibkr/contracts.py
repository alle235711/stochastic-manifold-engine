"""
integrations/ibkr/contracts.py — Yahoo-style symbols -> IBKR contracts for
the data-only consumers (capability probe, historical archive).
================================================================================
    AAPL, SPY         Stock(symbol, "SMART", "USD"), whatToShow TRADES
    BRK-B, BRK.B      Stock("BRK B", "SMART", "USD") (class shares)
    EURUSD=X          Forex("EURUSD"), whatToShow MIDPOINT (FX has no trades)
Anything else that Yahoo spells with an exchange or quote suffix (SWDA.MI,
0700.HK, BTC-USD, ^GSPC) is refused with ValueError: guessing an exchange
or a currency would silently fetch the wrong instrument.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_FX = re.compile(r"^([A-Z]{3})([A-Z]{3})=X$")
_CLASS_SHARE = re.compile(r"^([A-Z]{1,6})[.\-]([A-Z])$")
_PLAIN = re.compile(r"^[A-Z]{1,6}$")


@dataclass(frozen=True)
class ContractSpec:
    kind: str                 # "stock" | "forex"
    ib_symbol: str            # "AAPL", "BRK B", "EURUSD"
    what_to_show: str         # "TRADES" | "MIDPOINT"


def contract_spec(symbol: str) -> ContractSpec:
    s = (symbol or "").strip().upper()
    m = _FX.match(s)
    if m:
        return ContractSpec("forex", m.group(1) + m.group(2), "MIDPOINT")
    m = _CLASS_SHARE.match(s)
    if m:
        return ContractSpec("stock", f"{m.group(1)} {m.group(2)}", "TRADES")
    if _PLAIN.match(s):
        return ContractSpec("stock", s, "TRADES")
    raise ValueError(f"no IBKR contract mapping for {symbol!r} (only US "
                     "stocks/ETFs and FX pairs like EURUSD=X)")


def contract_for(symbol: str) -> Any:
    """ib_insync contract of a Yahoo-style symbol (see the module table)."""
    from ib_insync import Forex, Stock
    spec = contract_spec(symbol)
    if spec.kind == "forex":
        return Forex(spec.ib_symbol)
    return Stock(spec.ib_symbol, "SMART", "USD")
