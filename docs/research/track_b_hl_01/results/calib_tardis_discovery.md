# Tardis free Hyperliquid samples: availability check (2026-11-28)

Status: **blocked, nothing downloaded.** Free samples exist by policy, but every download request from this sandbox
returns HTTP 429 `code 277 "This account has reached its data transfer limit."`, `retryAfterSeconds` ~2.36e6 (~27 days).

Evidence
- `GET https://api.tardis.dev/v1/exchanges/hyperliquid`: id `hyperliquid`, availableSince 2024-10-29, 865 dataset symbols (perpetual + spot `@N`); BTC/ETH: dataTypes trades, incremental_book_L2, quotes, book_snapshot_5, book_snapshot_25, derivative_ticker, book_ticker; HYPE since 2024-12-05. Symbols are plain (`BTC`, not `BTC-PERP`: that gives 400 code 300).
- Policy (docs.tardis.dev/historical-data-details/hyperliquid): "Historical CSV datasets for the first day of each month are available to download without a Data API key."
- 2025-03-02 -> 400 code 10: "For unauthorized requests, only historical CSV market datasets for the first day of each month are available".
- 2025-03-01 trades/quotes BTC and ETH -> 429 code 277 (the quota is apparently shared by this egress IP; HEAD requests show 404, which is not informative).
- Not verified: licence text of the samples; price of paid access (tardis.dev landing page shows unlabelled tiers $350 / $450 / $700 per month; not confirmed which covers Hyperliquid quotes+trades).

Delivered: `backend/crypto/hlb/calib.py` (pure functions incl. date guard, half-spread, latency move, first-beyond-print, sweep and beyond-level notional summaries) and `backend/tests/test_hlb_tardis.py`. No downloader written; no JSON produced (no data).
Retry from another IP/after the quota resets; request URLs: `https://datasets.tardis.dev/v1/hyperliquid/<trades|quotes>/<YYYY>/<MM>/01/<SYM>.csv.gz`.
