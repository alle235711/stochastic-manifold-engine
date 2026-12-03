"""
research/datakit/hyperliquid_archive — deterministic reconstruction of the Hyperliquid mark-price bracket (research
only).

Question served: how far down can the MARK price (the price margin and liquidations use) of the H5 book's positions have
been during the 2025-10-09 → 13 stress, and for how long, using only public data dated before the validation window
(2026-01-01, line 1 of docs/research/track_b_hl_01/registry.jsonl)?

Sub-modules (run from `backend/`, `python -m research.datakit.hyperliquid_archive.<name>`):
    guard      the date guard `assert_pre_validation_timestamp` (no flag, no environment variable turns it off)
    hl_client  rate-limited, read-only client of the Hyperliquid `info` endpoint (weights, 429 back-off, atomic writes)
    symbols    HL coin -> Binance / OKX / Bybit symbol rules (`symbol_map.json`, `unmapped_hl_native.json`)
    cex        public CEX 1-minute sources (data.binance.vision, OKX history-candles, Bybit MT4 klines)
    fetch      CLI of the acquisition (meta, HL candles/funding, CEX candles); resumable
    ingest     CLI that validates and de-duplicates the data already on the user's machine (`ingest`, `verify`)
    markmath   pure maths (irregular-step EMA, weighted median, the mark scenarios)
    derive     CLI that builds outputs A–E, the quality report and the MANIFEST

Nothing here sends an order or touches an account; the only HTTP POST is the whitelisted read-only `info` query in
`hl_client.HLClient._post`. Every read of a derived parquet goes through `research.datakit.loader`.
"""

SCHEMA = 1
DATASET = "hl_mark_bracket_v1"
