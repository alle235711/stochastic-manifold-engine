"""
research/datakit/hyperliquid_archive/symbols.py — Hyperliquid coin -> external perpetual symbols (pure rules, no I/O).

Hyperliquid quotes the memecoins that trade in tiny units as `k<NAME>` = price of 1000 units (kPEPE, kBONK, kSHIB,
kFLOKI,
kLUNC, kDOGS, kNEIRO, ...). Binance USDⓈ-M and Bybit list the same contract as `1000<NAME>USDT` (Bybit: `SHIB1000USDT`),
at the SAME price scale; OKX lists `<NAME>-USDT-SWAP` quoted per ONE unit, so its prices are multiplied by 1000
(`okx_scale`).

`CANDIDATES_OVERRIDES` lists the historical ticker changes known before any download; a candidate list is tried in order
for
each (coin, day) and the symbol that answered is recorded. Availability of every symbol on every day is NOT assumed: a
missing
file (HTTP 404) is recorded, and a coin whose files are all missing is written to `unmapped_hl_native.json`.

Weights of the external perpetual mid prices in the Hyperliquid mark (docs, robust price indices): Binance 3, OKX 2,
Bybit 2,
Gate 1, MEXC 1. Only the first three are reconstructed here; Gate and MEXC are declared absent in every output.
"""

from __future__ import annotations

import re
from typing import Dict, List, Tuple

C3_WEIGHTS: Dict[str, int] = {"binance": 3, "okx": 2, "bybit": 2, "gate": 1, "mexc": 1}
RECONSTRUCTED_SOURCES = ("binance", "okx", "bybit")
K_PREFIX = re.compile(r"^k([A-Z0-9]+)$")

# historical renamings (HL coin -> ordered Binance candidates); everything else follows the plain rules
CANDIDATES_OVERRIDES: Dict[str, List[str]] = {
    "MATIC": ["MATICUSDT", "POLUSDT"],
    "POL": ["POLUSDT", "MATICUSDT"],
    "FTM": ["FTMUSDT", "SUSDT"],
    "RNDR": ["RNDRUSDT", "RENDERUSDT"],
    "RENDER": ["RENDERUSDT", "RNDRUSDT"],
    "FXS": ["FXSUSDT", "FRAXUSDT"],
    "AI16Z": ["AI16ZUSDT", "ELIZAOSUSDT"],
    "BEAMX": ["BEAMXUSDT", "1000BEAMXUSDT"],
    "TURBO": ["TURBOUSDT", "1000TURBOUSDT"],
    "MOG": ["MOGUSDT", "1000MOGUSDT"],
}
OKX_OVERRIDES: Dict[str, str] = {"MATIC": "MATIC-USDT-SWAP", "RNDR": "RENDER-USDT-SWAP", "FTM": "FTM-USDT-SWAP"}


def is_k_coin(coin: str) -> bool:
    return bool(K_PREFIX.match(coin))


def binance_candidates(coin: str) -> List[str]:
    """Ordered Binance USDⓈ-M symbols to try for an HL coin."""
    if coin in CANDIDATES_OVERRIDES:
        return list(CANDIDATES_OVERRIDES[coin])
    m = K_PREFIX.match(coin)
    if m:
        return [f"1000{m.group(1)}USDT"]
    return [f"{coin}USDT"]


def okx_inst(coin: str) -> Tuple[str, float]:
    """(instId, price multiplier to the Hyperliquid unit) for the OKX perpetual swap."""
    if coin in OKX_OVERRIDES:
        return OKX_OVERRIDES[coin], 1.0
    m = K_PREFIX.match(coin)
    if m:
        return f"{m.group(1)}-USDT-SWAP", 1000.0
    return f"{coin}-USDT-SWAP", 1.0


def bybit_symbol(coin: str) -> Tuple[str, float]:
    """(linear symbol, price multiplier to the Hyperliquid unit); the price scale of `1000<NAME>USDT` equals HL's
    `k<NAME>`."""
    m = K_PREFIX.match(coin)
    if m:
        name = m.group(1)
        return (f"{name}1000USDT" if name == "SHIB" else f"1000{name}USDT"), 1.0
    c = binance_candidates(coin)[0]
    return c, 1.0


def build_symbol_map(coins: List[str]) -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for coin in sorted(set(coins)):
        okx, okx_scale = okx_inst(coin)
        byb, byb_scale = bybit_symbol(coin)
        out[coin] = {
            "binance": binance_candidates(coin),
            "okx": okx,
            "okx_scale": okx_scale,
            "bybit": byb,
            "bybit_scale": byb_scale,
            "k_prefixed": is_k_coin(coin),
        }
    return out


def renormalised_weights(available: List[str]) -> Dict[str, float]:
    """Weights of the available reconstructed sources, renormalised to sum 1 (the raw weights stay in C3_WEIGHTS)."""
    tot = sum(C3_WEIGHTS[s] for s in available)
    return {s: C3_WEIGHTS[s] / tot for s in available} if tot else {}
