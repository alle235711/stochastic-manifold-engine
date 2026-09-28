"""
agent/epoch_v2.py — opening of the v2 epoch (GATE 2).
================================================================================
Creates the six books from cash (1,000,000 USD each, no position carried
over from v1) and the epoch row: its identity (epoch v2, model
fingerprint, prompt hashes, compiler version, config hash, protocol hash,
universe hash), the anonymous-id permutation seeded by the epoch id and the
prompt's trade-cost estimate (median round trip of a 5%-of-NAV trade from
the market data up to the last closed session). The first v2 cycle finds the
same identity and reuses the row; any change of identity is a new epoch.
Refuses to open an epoch on an unfrozen protocol.

    cd backend && ../venv/bin/python -m agent.epoch_v2 [--as-of DATE]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from agent.anonymize import id_mapping
from agent.config import AgentConfigV2, load_config_v2, resolve_storage_path
from agent.cycle import cost_bps_for_prompt
from agent.cycle_v2 import (
    DESCRIPTIONS, books_of, epoch_id_of, epoch_identity_v2,
)
from agent.ledger import Ledger
from agent.nyse import next_session, session_of
from agent.protocol import load_protocol_v2
from models.allocation import costs
from models.allocation.compiler import adv_usd, sigma1
from models.allocation.graph_features import cs_mean


def market_risk(cfg: AgentConfigV2, provider, as_of: str) -> Dict[str, Any]:
    """Spreads, sigma_hat_1 and ADV per ticker from the bars up to as_of."""
    bars = provider.bars(list(cfg.symbols), as_of)
    sp, s1, adv = [], [], []
    for t in cfg.symbols:
        f = bars[t]
        cs = cs_mean(f["High"], f["Low"], f["Close"], cfg.costs.cs_window)
        sp.append(costs.effective_spread(cs, cfg.costs.spread_floor_bps))
        s1.append(sigma1(f["Close"], cfg.computation.sigma1_window))
        adv.append(adv_usd(f["Close"], f["Volume"],
                           cfg.computation.adv_window))
    return {"spreads": sp, "sigma1": s1, "adv_usd": adv}


def open_epoch_v2(cfg: AgentConfigV2, ledger: Ledger, provider,
                  data_as_of: str, first_session: str) -> Dict[str, Any]:
    proto = load_protocol_v2(cfg)
    if not proto.get("frozen"):
        raise SystemExit("protocol v2 is not frozen: run the GATE 2 freeze")
    ident = epoch_identity_v2(cfg)
    eid = epoch_id_of(ident)
    symbols: List[str] = list(cfg.symbols)
    for b in books_of(cfg):
        ledger.create_book(b, cfg.costs.initial_nav_usd, first_session,
                           description=DESCRIPTIONS[b])
    created = ledger.epoch(eid) is None
    if created:
        risk = market_risk(cfg, provider, data_as_of)
        commission = costs.commission_usd(provider.eurusd(data_as_of),
                                          cfg.costs.commission_eur)
        seed = int(eid[:8], 16)
        ledger.open_epoch(
            eid, seed=seed, anonymization=id_mapping(
                symbols, seed, cfg.anonymization.id_prefix,
                cfg.anonymization.id_width),
            opened_as_of=first_session,
            model_fingerprint=ident["model_fingerprint"],
            prompt_hash=ident["prompt_assets_hash"],
            compiler_version=ident["compiler_version"],
            config_hash=ident["config_hash"],
            params={"cost_bps": cost_bps_for_prompt(
                cfg, risk, cfg.costs.initial_nav_usd, commission or 3.4),
                **ident, "opened_utc": datetime.now(timezone.utc)
                .isoformat(timespec="seconds"),
                "data_as_of": data_as_of})
    ep = ledger.epoch(eid)
    return {"epoch_id": eid, "created": created,
            "opened_as_of": ep["opened_as_of"],
            "identity": ident, "cost_bps": ep["params"]["cost_bps"],
            "books": [b["book"] for b in ledger.books()],
            "ledger": str(ledger.path)}


def main(argv: Optional[List[str]] = None) -> int:
    from agent.data.market_cache import CacheProvider, MarketCache
    ap = argparse.ArgumentParser(description="open the v2 epoch")
    ap.add_argument("--as-of", default=None,
                    help="last closed session of the data (default: now)")
    args = ap.parse_args(argv)
    cfg = load_config_v2()
    data_as_of = args.as_of or str(session_of(datetime.now(timezone.utc)))
    cache = MarketCache(resolve_storage_path(
        cfg.storage.market_cache_db, cfg.storage.market_cache_db_env),
        readonly=True)
    ledger = Ledger(resolve_storage_path(cfg.storage.ledger_db,
                                         cfg.storage.ledger_db_env))
    try:
        out = open_epoch_v2(cfg, ledger, CacheProvider(cache,
                                                       list(cfg.symbols)),
                            data_as_of, str(next_session(data_as_of)))
    finally:
        ledger.close()
        cache.close()
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
