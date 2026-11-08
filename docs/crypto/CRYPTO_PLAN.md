# Crypto research foundation — C0 plan

Status: C0 (measurement foundation). Simulation and public market data only. No real orders, no exchange API keys.
Code: `backend/crypto/`, shared log `backend/research/registry.py`. Tests: `backend/tests/test_crypto_*.py`.

## 1. Objective and the one identity

Find the highest **net** daily return achievable on small capital, measured honestly. Everything reduces to

    net %/day  =  daily turnover (multiples of capital)  ×  net capture per unit of turnover

Worked example for a passive market maker (see `crypto.scan`): median spread s, maker fee f, a round trip earns
`s − 2f` of notional and turns over 2× notional, so capture per unit of turnover is `c = s/2 − f`. Reaching 1 %/day
needs `0.01 / c` × capital of turnover per day (s = 20 bps, f = 2 bps ⇒ c = 8 bps ⇒ 12.5× capital/day). The scan
reports this against a participation cap (default 5 % of the pair's 24 h volume). The number it cannot give — and the
whole point of C1 — is what survives **adverse selection**.

No success threshold exists. "edge = 0 ± X" and "nothing is feasible" are valid outcomes of C0.

## 2. Paths

**B (main) — passive market making on less liquid spot pairs.** Earn the spread; later skew quotes by order-flow
imbalance / Hawkes intensity. C0 builds only the *opportunity map* (`crypto.scan`: spread distribution, volume, trades/day,
tick size, top-of-book notional, required turnover, feasibility flag) and the *data* (`crypto.record`) the C1 fill
simulation will replay. Adverse selection, queue position, inventory risk are explicitly **not** modelled in C0 and every
net figure is labelled an upper bound.

**D (parallel) — event-driven.** `crypto.events` on Binance public bulk history: (i) new spot listings (first-minute
entry, +1 h / +24 h / +7 d, excursions, excess vs BTC), (ii) perpetual funding extremes (top/bottom 1 % and 5 % of the
symbol's own history, expanding window by default, +8 h / +24 h, funding carry shown separately). Liquidation cascades:
no bulk history is assumed (README lists none; `events probe` checks the bucket); they come from the recorder, whose
`forceOrder` feed is throttled (≤ 1 snapshot per symbol per second), so recorded liquidations are a lower bound.

## 3. NON-NEGOTIABLE fill rule for any future market-making simulation

1. A resting limit order fills **only if a real trade prints strictly through its price**: our BUY at `p` fills on a trade
   with price `< p`; our SELL at `p` fills on a trade with price `> p`. Strictly better for the aggressor than our price.
2. **Never on touch.** A trade at exactly `p` (or the quote merely reaching `p`) is not a fill: queue position is unknown
   and assuming the front of the queue is how market-making backtests lie.
3. When the rule fires the whole order fills at its own limit price `p` (a print through `p` implies the book side was
   swept past `p`). No price improvement, no partials invented.
4. **Full fees** on every fill (maker fee from `crypto/fees.json`; unknown fee ⇒ no simulation, not a default).
5. **Latency:** an order placed at `t` is live at `t + L_place`; a cancel decided at `t` is effective at `t + L_cancel`,
   and a print through the price inside that window still fills us. Decisions at `t` use only data with receive time ≤ `t`
   (both exchange and receive timestamps are recorded; clock skew is measured, not assumed away). `L` is a configured
   parameter (placeholder 200 ms) and every result must be shown at three latencies (e.g. 50 / 200 / 1000 ms).
6. Our orders do not move the market; inventory is marked to mid; sizes stay far below the displayed depth. This rule
   under-fills (no touch fills) but also ignores competition for the same prints — it is a sanity bound, not a forecast.
   The only real test is a tiny live probe, which is a separate decision outside C0 (no orders exist anywhere in this code).

## 4. Invariants

- Public endpoints only; no API key, signature or account endpoint; no order method in the adapter interface.
  `tests/test_crypto_no_orders.py` enforces this by AST (imports, HTTP write verbs, forbidden endpoint/key strings, env secrets).
- `backend/crypto` and `backend/research` import nothing from `agent/`, `services/`, `models/`, `execution/`, `reader/`,
  `integrations/`. The Reader study (paused) and the Elfo v4 epoch (config, prompts, `models/allocation`, `models/pulse`,
  protocol v4 files and their DBs) are untouched by this branch.
- Unknown is not zero: null fee ⇒ "unknown", excluded from every net figure; an incomplete forward window is NaN, never filled.

## 5. Holdout and trial registry

- **Holdout (hard guard, `crypto/holdout.py`).** The most recent 3 calendar months of any historical dataset are never read
  by exploratory code. Definition: first day of the month containing (today − 3 months) ⇒ with today = 2026-11-08, data from
  **2026-08-01** on. Calendar-aligned (a monthly bulk file is allowed or refused whole). `crypto/holdout_freeze.json` pins
  2026-08-01 so the boundary cannot roll forward and silently turn holdout months into exploratory data; the effective start
  is `min(rolling, frozen)` — a freeze can only tighten. Enforced three times: month filter before any download, window check
  in loaders, re-check of every parsed timestamp. There is no confirmatory access path in C0; adding one is a deliberate
  code change, in a later commit, with a pre-registered protocol.
- **Registry (`research/registry.py`).** Every scan and every event-study run appends one line to
  `backend/research/registry_data/trials.jsonl` (timestamp, git commit + dirty flag, config hash, dataset window, study,
  metrics, label exploratory/confirmatory). Append-only by construction (no update/delete API, `O_APPEND` + flock) and
  hash-chained so an edit, deletion or reorder is detected (`python -m research.registry verify`). Evidence is quoted
  together with the number of registry lines behind it. All C0 runs are `exploratory`.

## 6. What C0 delivers (commands in the PR description)

| Piece | Command | Output |
|---|---|---|
| Opportunity map | `python -m crypto.scan` | `data/crypto/scan/<ts>/scan.csv, scan.md, meta.json` |
| Archive probe | `python -m crypto.events probe` | which datasets exist (fundingRate? liquidations?) |
| Listings study | `python -m crypto.events listings` | report.md, listings_events.csv, summary.json |
| Funding study | `python -m crypto.events funding` | report.md, funding_events.csv, summary.json |
| Live recorder | `python -m crypto.record run` / `status` | hourly `*.ndjson.gz` + `_meta/events.jsonl` (gaps, heartbeat) |

Recorder storage: NDJSON + gzip per (market, kind, UTC hour), sync-flushed every 5 s, restart appends a gzip member.
Chosen over Parquet/zstd to add **no dependency** (`websockets==16.0` and `httpx==0.28.1` were already pinned in
`requirements.txt`). Measured on synthetic records through the real writer: trades ≈ 22 B, bookTicker ≈ 22 B,
10-level depth ≈ 117 B, mark ≈ 12 B per record. With *assumed* rates for the default list (spot BTC/ETH/SOL + USDⓈ-M BTC/ETH:
≈ 110 trades/s, ≈ 650 book updates/s, 5 depth/s) that is **≈ 1.5 GB/day (plausible range 0.7–3)**; bookTicker is ~80 % of it.
Replace the estimate with `status` (it prints measured GB/day after ~12 min). A disk guard stops writing below
`--min-free-gb` (default 5) and logs it; fewer symbols or `--spot-channels trades depth` are the levers.

## 7. Open items

1. **Fees:** `crypto/fees.json` is all `null`; fill maker/taker (account tier, BNB discount) before any net figure appears.
2. **Unverified against official docs** (developers.binance.com was unreachable from the build sandbox; spot REST/WS and
   the public-data README *were* read from the official GitHub repos): USDⓈ-M REST weights/paths, USDⓈ-M WS payloads
   (`aggTrade`, `bookTicker`, `depthUpdate`, `markPriceUpdate`, `forceOrder`) and the possible `fstream` URL re-routing,
   `fundingRate` bulk columns, existence of liquidation history. Each is one parser function + fixture; first live minutes
   of `status` and `events probe` settle them.
3. **Holdout policy:** frozen at 2026-08-01 (growing, never rolling). Confirm, or choose a different freeze date, before
   the first run.
4. **Adverse-selection model and queue model** for C1; latency distribution and clock-skew estimate from recorded data.
5. **"Less liquid" definition:** filters are configurable (min volume, min trades/day, stable-vs-stable list is hard-coded
   and needs maintenance); the scan must be repeated at different hours/days (spreads are intraday-seasonal).
6. **Capital** (default 1000 USDT) and **participation cap** (5 %) are placeholders; the feasibility flag is only a necessary
   condition (volume), not an achievability claim.
7. Listing study caveats: renames/migrations look like listings; entry ignores spread/slippage (costs shown separately).
8. Bybit/OKX adapters (interface and `fees.json` slots exist); Binance availability/regulatory status for the account holder.
