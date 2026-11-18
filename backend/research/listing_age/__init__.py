"""
research/listing_age — explore_x2 study: short recently listed perpetuals, long liquid established ones, net of
funding and taker costs (simulation / measurement only; public data; no orders, no keys).

Report: docs/research/EXPLORE_X2.md. Registry (own hash chain): docs/research/explore_x2/registry_explore_x2.jsonl.
Pure modules: rules (the pre-registration), panel (hourly bars -> daily panel), book (weights, P&L, legs),
stats (Newey-West, block bootstrap, growth). I/O: data (explore_v1 through research.datakit.loader only).
"""
