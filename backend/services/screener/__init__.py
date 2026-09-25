"""
services.screener — Topological Quant Screener (exploratory, isolated module).

This package implements the Topological Quant Screener as a strictly
INFORMATIONAL module. It does NOT feed into any existing trading signal,
HJB policy, or order execution logic.

Modules:
    M0  — Validation (data-quality + math sanity / Betti / stability)
    M1  — Persistence diagrams + topological features (TBD)
    M2  — Cross-sectional ranking (TBD)
    M3  — LLM context injection for the Gemini quant agent (TBD)
"""

from services.screener.basket import (
    DEFAULT_BASKET,
    fetch_basket_closes,
    load_fallback_basket,
)
from services.screener.m0_validation import run_m0_validation
from services.screener.m0_tier_c import run_tier_c_validation
from services.screener.m1_persistence import run_m1_persistence
from services.screener.m2_ranking import run_m2_ranking
from services.screener.m3_context import (
    SCREENER_SYSTEM_BRIEFING,
    build_screener_context,
    format_screener_context_for_prompt,
)

__all__ = [
    "DEFAULT_BASKET",
    "fetch_basket_closes",
    "load_fallback_basket",
    "run_m0_validation",
    "run_tier_c_validation",
    "run_m1_persistence",
    "run_m2_ranking",
    "SCREENER_SYSTEM_BRIEFING",
    "build_screener_context",
    "format_screener_context_for_prompt",
]
