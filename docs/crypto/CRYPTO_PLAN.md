# Crypto research foundation — C0 plan (+ C1, §8; + C2, §9)

Status: C0 (measurement foundation), C1 (market-making theory, estimators, simulator; §8) and C2 (market making on
TradFi perpetuals around an external fair value; §9). Simulation and market data only. No real orders, no exchange
trading API, no Binance key; the only key in the package is the Alpaca MARKET-DATA pair of the equity recorder (§9).
Code: `backend/crypto/`, `backend/models/market_making/` (C1 pure maths), shared log `backend/research/registry.py`.
Tests: `backend/tests/test_crypto_*.py`. C1 theory: `docs/crypto/C1_THEORY.md`.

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
| Live recorder | `python -m crypto.record run` / `status` / `probe-ws` | hourly `*.ndjson.gz` + `_meta/events.jsonl` (gaps, heartbeat) |

Recorder storage: NDJSON + gzip per (market, kind, UTC hour), sync-flushed every 5 s, restart appends a gzip member.
Chosen over Parquet/zstd to add **no dependency** (`websockets==16.0` and `httpx==0.28.1` were already pinned in
`requirements.txt`). Measured on synthetic records through the real writer: trades ≈ 22 B, bookTicker ≈ 22 B,
10-level depth ≈ 117 B, mark ≈ 12 B per record. With *assumed* rates for the default list (spot BTC/ETH/SOL + USDⓈ-M BTC/ETH:
≈ 110 trades/s, ≈ 650 book updates/s, 5 depth/s) that is **≈ 1.5 GB/day (plausible range 0.7–3)**; bookTicker is ~80 % of it.
Replace the estimate with `status` (it prints measured GB/day after ~12 min). A disk guard stops writing below
`--min-free-gb` (default 5) and logs it; fewer symbols or `--spot-channels trades depth` are the levers.

## 7. Open items

1. **Fees:** `crypto/fees.json` is `null` except Binance USDⓈ-M (maker 0.0002 / taker 0.0005, user-provided in the C2
   brief, as_of 2026-11-11); fill the others (account tier, BNB discount) before any net figure appears for them.
2. **Unverified against official docs** (developers.binance.com was unreachable from the build sandbox; spot REST/WS and
   the public-data README *were* read from the official GitHub repos): USDⓈ-M REST weights/paths, USDⓈ-M WS payloads
   (`aggTrade`, `bookTicker`, `depthUpdate`, `markPriceUpdate`, `forceOrder`; the `fstream` URL re-routing is now handled,
   see §10, but its docs page was not read), `fundingRate` bulk columns, existence of liquidation history. Each is one parser function + fixture; first live minutes
   of `status` and `events probe` settle them.
3. **Holdout policy:** frozen at 2026-08-01 (growing, never rolling). Confirm, or choose a different freeze date, before
   the first run.
4. ~~Adverse-selection model and queue model for C1~~ → C1 (§8): depth-conditional markout, GLFT impact ξ, strict
   rule as lower bound and touch as upper bound (no queue model beyond the labelled `touch` sensitivity). Still open:
   latency distribution and clock-skew estimate from recorded data (the replay reports median rx − ex).
5. **"Less liquid" definition:** filters are configurable (min volume, min trades/day, stable-vs-stable list is hard-coded
   and needs maintenance); the scan must be repeated at different hours/days (spreads are intraday-seasonal).
6. **Capital** (default 1000 USDT) and **participation cap** (5 %) are placeholders; the feasibility flag is only a necessary
   condition (volume), not an achievability claim.
7. Listing study caveats: renames/migrations look like listings; entry ignores spread/slippage (costs shown separately).
8. Bybit/OKX adapters (interface and `fees.json` slots exist); Binance availability/regulatory status for the account holder.

## 8. C1 — passive market making: theory, estimators, simulator (path B)

Question: on less liquid pairs, does the spread captured by passive orders pay adverse selection, fees and inventory
risk? C1 builds the mathematics and the tools, validated on synthetic data with known truth; on real data the user
runs them (the build sandbox cannot reach Binance).

**Theory** (`docs/crypto/C1_THEORY.md`, every result labelled DIMOSTRATO / DERIVATO FORMALMENTE / VERIFICATO
NUMERICAMENTE / CONGETTURA): exact P&L identity (spread + markout + residual inventory − fees − funding, any initial
inventory, day slicing); why the buy-and-hold comparison has no power below ~1 %/day on dev-sized samples; strict
rule = lower bound and touch = upper bound of the fill probability; exponential-intensity local likelihood (closed
form, causal O(1) recursions, exact/Kish intervals, predictive bandwidth); Hawkes inventory-variance factor
1/(1 − a + c)²; GLFT θ-form for any intensity; σ(t), A(t) ⇒ non-autonomous linear system (Jacobi matrix, discrete
harmonic oscillator in imaginary time); adiabatic theorem with proof (error O(ε), ε = ‖Ṡ‖/gap²; parity-aware gap);
first-order correction via the Doob generator, which also covers k(t) (where linearity breaks); adverse selection
(GLFT Prop. 5, depth-conditional markout, no-quote conditions); feasibility limit; statistical protocol. Verified on
the source: GLFT (arXiv:1105.3115) and Bacry–Mastromatteo–Muzy (arXiv:1502.04592). Not reachable, not used:
Avellaneda–Stoikov 2008, Cartea–Jaimungal(–Ricci).

**Fill rule as implemented** (`crypto/mm/simulator.py`): information with timestamp x reaches the policy at x + L + 1
(estimators raise `LookAheadError` otherwise); orders are live from decision + L, cancels effective at decision + L
(the old order can still fill meanwhile); a trade fills only if strictly through the price and strictly after the
order became live; whole order at its limit (mode `through`); `volume_through` (only the volume printed through) and
`touch` (front of queue) are labelled sensitivities; maker fee from `fees.json` (null ⇒ gross only); participation
cap per UTC day; a recorder gap cancels resting orders and is reported.

**Policies**: null (R ≡ 0), P0 join the touch, P1 GLFT frozen on dev, P2 GLFT on causal online estimates (zero-order
adiabatic). References: null and buy-and-hold of the same asset.

**Commands** (from `backend/`; `dates` lists the archive index only, no download):

    ../venv/bin/python -m crypto.mm dates --symbols XUSDT
    ../venv/bin/python -m crypto.mm calibrate --source bulk --symbols XUSDT --from 2026-06-01 --to 2026-06-03
    ../venv/bin/python -m crypto.mm replay --source bulk --symbols XUSDT --from 2026-06-04 --to 2026-06-07 \
        --calibration-dir data/crypto/mm/calibration

Outputs under `backend/data/crypto/mm/` (git-ignored): `calibration.json` (+ `.md`, frozen by sha256), per symbol
`report.md`, `daily.csv`, `markout.csv`, `summary.json`; one registry line per run.

**Holdout**: bulk windows must end before 2026-08-01 (checked before any download, rows re-checked). Recorded data are
all after it: `--source rec` needs `--rec-split FILE`, the frozen split PROPOSED in C1_THEORY §6.3 — not active,
no file in the repo; the user decides whether and how to split.

**Measured on synthetic data** (this sandbox): one day of 1.05 M events (918 k book updates, 131 k trades), 4 policies
× 3 latencies: replay ≈ 80 s, calibration ≈ 25 s, peak memory ≈ 250 MB (constant in the number of days).

**Open (C1)**: real-data runs (user); fee schedule; verification of the USDⓈ-M bulk CSV columns (first run shows them;
the parser fails loudly on a mismatch); latency distribution / clock skew from recorded data; Hawkes-aware quoting
(not solved); depth-dependent ξ(δ) in the quoting (possible in the θ-form with a numerical sup, not implemented);
whether to activate the recorded-data split.

## 9. C2 — market making on TradFi perpetuals around an external fair value (path B, trajectory 1)

Question: C1 on real data (SKLUSDT, Sept 2023, 2 days, maker 0.02 %) found no positive net for any policy, not even
with touch fills: the markout is −3.5…−5 bp immediately and flat from 1 s to 60 s (adverse selection), the captured
spread ≈ the fee. Hypothesis: the adverse selection is information we do not have. For USDⓈ-M perpetuals on US
stocks/ETFs (names guessed: SONYUSDT, MDBUSDT, CRMUSDT, ANETUSDT, GDXUSDT — NOT verified, see below) that
information is observable outside Binance during the US session; quoting around it may turn the markout favourable.
Target of the user: +1 %/day on 1000 USDT with the strict fill rule, i.e. (net bp per fill) × (turnover/capital) ≥ 100 bp.

**Theory** (`docs/crypto/C2_THEORY.md`, labelled DIMOSTRATO / DERIVATO / VERIFICATO NUMERICAMENTE / CONGETTURA):
latent log fair value X (random walk, calendar-dependent variance) and basis B (OU, regime-dependent, mean linear in
the funding rate), perpetual = X_{t−θ} + B_t; exact Kalman filter with irregular times in "lead time" u (state
(X_u, B_{u+θ}); exactness proved and checked against batch Gaussian conditioning); posterior variance after the close
(linear without observations, Riccati saturation with the perpetual alone); Hayashi–Yoshida contrast with the shift
of Hoffmann–Rosenbaum–Yoshida 2013 (read on arXiv:1303.4871) and its exact O(n log n) evaluation, noise leaves its
mean unchanged; expected markout vs F and the predictable variance (R²(τ) = θ/τ in the ideal case, β = −1 for any θ:
R², not β, separates lag from noise); P3/P3f; the 1 %/day condition as fills/day × net per fill with the flow and
participation caps; informed-taker model (gain per fill < 0 always, explicit Σ* above which not quoting is optimal,
time after the close T*); protocol and MDE per number of trading days. Not readable from the sandbox and therefore
NOT verified: Binance TradFi contract specs (map compiled by the user, `crypto/tradfi_map.json`, `confirmed: false`
until checked), Alpaca free-plan IEX inclusion / 30-symbol / one-connection limits and error codes (only the
official alpaca-py SDK source was read: URL, handshake, message keys).

**Phase 1 — equity recorder** `crypto/record_equity/` (market data only): one Alpaca websocket (`wss://stream.data.
alpaca.markets/v2/iex`, JSON), trades + quotes (+ cancels/corrections/status as `corr`) of the map's underlyings,
same NDJSON.gz hourly layout and receive clock as `crypto.record` (`<root>/alpaca/iex/<kind>/<day>/...`, root
`data/crypto/rec_equity`), exchange time kept in ns (`exn`, exact RFC 3339 parse), gap log, disk guard, heartbeat,
`status`. Silence triggers a reconnect only inside an NYSE session; 401/402/405/409/410 are fatal (stop with the
reason), 406 waits 120 s. Keys `ALPACA_API_KEY_ID` / `ALPACA_API_SECRET_KEY` from the environment or `backend/.env`
(the Reader's variables), read only by `credentials.py`, scrubbed from every log line. **Both recorders must run on
the same machine** (one clock).

**Phase 3 — code.** Pure maths `models/market_making/fairvalue.py`; `crypto/mm/session_calendar.py` (NYSE sessions,
stdlib; holidays cross-checked against `agent/nyse.py`); events `UQuote`/`UTrade`/`Mark`; `sources.iter_rec_fv`
(perpetual + underlying + mark merged in timestamp order, split checked on every record of every stream);
policies P3 (quotes around F, half width δ0 + z·sd(F), linear skew) and P3f (+ no quotes outside the session, with a
stale underlying or an uncertain X, and per side only if planned edge ≥ fee + c_AS + margin ± skew·q);
`fv_calibrate.py` (3 streaming passes: HY lag + noise/variance; basis OU from lag-m autocovariances + funding slope;
filter over dev → adverse-selection allowance, depth table, predictability); `synthetic_fv.py` (lead-lag market with
known truth, arbitrageurs, negative control θ = 0); `fv_cli.py`. The perpetual's markout, the planned edge vs F and
the P3f blocking counts are in the report.

**Commands** (from `backend/`; recorded data only, split required):

    ../venv/bin/python -m crypto.record_equity run          # in tmux, next to `python -m crypto.record run`
    ../venv/bin/python -m crypto.record_equity status
    ../venv/bin/python -m crypto.mm fv-calibrate --symbols SONYUSDT --from 2026-11-16 --to 2026-11-19 \
        --rec-split crypto/mm/rec_split_c2.json
    ../venv/bin/python -m crypto.mm fv-replay --symbols SONYUSDT --from 2026-11-20 --to 2026-11-30 \
        --rec-split crypto/mm/rec_split_c2.json --calibration-dir data/crypto/mm/fv_calibration

**Split** (PROPOSED, not active; `docs/crypto/c2_rec_split.PROPOSED.json`): dev [2026-11-16, 2026-12-01) = 10 NYSE
sessions (calibrate on the first 4, exploratory replay on the other 6), holdout from 2026-12-01. The user commits the
file (frozen_at = commit time) before any run on recorded data.

**Measured on synthetic data** (this sandbox): one 6.5-h session (397 k events, 104 k of the underlying): calibration
13 s, replay 66 s with 12 agents, peak RSS 174 MB; θ recovered exactly on 12 seeds; P3 markout +1.6 bp vs P0 −1.5 bp at
θ = 2 s, both ≈ 0 at θ = 0. Equity files: ≈ 16 B per quote and 14 B per trade gzipped (measured through the writer).

**Open (C2)**: confirm the TradFi map; first live minutes of `record_equity status` settle the Alpaca plan questions
(a fatal 409/405 says so); real-data θ, R² and the depth table decide feasibility before any replay; IEX vs consolidated
quotes (Σ_in); whether the basis is stationary when the US market is closed; funding not in the replayed P&L; a
confirmatory path for the holdout does not exist (deliberate, as in C1).

## 10. Recorder: USDⓈ-M routing fix, per-channel accounting, `probe-ws` (2026-11-11)

**Bug (measured by the user on the laptop).** `crypto.record run --spot --usdm ...` received `usdm/book` (≈ 2500 msg/s) and
`usdm/depth` but never `usdm/trades`, `usdm/mark`, `usdm/liq`; spot trades worked. No error anywhere.

**Cause.** Binance now serves the futures websocket by traffic category. Read in the official SDK
(`binance-connector-python`, USDⓈ-M client 18.3.0 of 2026-11-06 + `binance_common/websocket.py`): connections go to
`wss://fstream.binance.com/{public|market|private}/stream`, streams are added with a `SUBSCRIBE` message, and the SDK
reconnects every 23 h. `public` = `bookTicker`, `depth`; `market` = `aggTrade`, `markPrice`, `forceOrder`, kline, ticker, …;
`private` = user data (never used). The old un-routed `/stream?streams=...` URL of the recorder still delivers the public
category and silently nothing else. The raw `@trade` stream does not exist on USDⓈ-M; `aggTrade` was already what the
recorder subscribed to, and the parser already matched its payload.

**Fix.**
- `crypto/adapters/binance.py`: `stream_route`, `ws_url(market, streams, route, subscribe)`, `subscribe_messages`,
  `parse_ws` (stream, channel, kind = data | unknown | ack | error | shutdown). Spot is unchanged (URL subscription).
- `crypto/record/runner.py`: usdm opens one connection per category (`usdm-public-0`, `usdm-market-0`; `build_plan` is shared with
  the probe). `--usdm-subscribe message` (default, what the SDK does) or `url` (streams in the URL: not verified on the routed
  paths); `--usdm-routing legacy` restores the old single URL (control experiment); `--usdm-ws-base` overrides the host.
- Accounting per channel: `received` (delivered by the server), `unrecognised`, `records` (written); `state.json` and `status`
  list **every requested channel, also with 0 messages**. A channel silent for `--silent-warn-min` (default 5) raises
  a `channel_silent` event + a stderr warning (and `channel_resumed`); `liq` is flagged `expected_quiet` because forceOrder is
  pushed only when a liquidation happens. Subscription errors and unrecognised messages are logged (sampled).
- `python -m crypto.record probe-ws --usdm SYM... --seconds 30 [--mode message|url|both] [--legacy] [--spot SYM...] [--json]`:
  same URLs/streams as the recorder, concurrently; per stream the count (0 printed) and the first raw message (truncated), every
  SUBSCRIBE reply/error, how a connection ended (close frames), and a verdict per mode. Exit 0 if some mode delivers every
  non-`liq` channel, 3 otherwise.
- `status`: per-channel GB/day (average over the period each channel's files cover; a floor if the recorder was down),
  disconnects per connection in the last 24 h.

**Disconnections** (5 in ~30 min, all `usdm-0`, each ≈ 1.9 s = 1 s back-off + reconnect, `ConnectionClosedError: no close frame
received or sent`). What is established:
1. `no close frame received or sent` means the TCP stream ended with no close handshake in either direction. A client keepalive
   timeout would read `sent 1011 (internal error) keepalive ping timeout; no close frame received` (checked on websockets 16.0).
   websockets keeps its defaults (ping every 20 s, 20 s timeout, `close_timeout` 10 s): compatible with Binance, which only needs a pong to
   *its* pings (answered by the library) and tolerates client pings; the SDK reconnects every 23 h, the recorder every 23.5 h.
2. Consumer load is not it: `handle_message` (parse + serialise + gzip write) costs ≈ 33 µs (≈ 30,000 msg/s on the build sandbox,
   slowest single message 2.4 ms) against ≈ 400 µs available at 2500 msg/s.
3. Only the usdm connection dropped while the spot one (same machine, same network) did not: the evidence points at the
   server/endpoint of the legacy URL (which was already serving only one of three categories), not at the laptop's network.
   **This is a hypothesis, not a measurement**: it is checked by comparing disconnects per connection after the routing fix
   (`status` prints them).
Changes made on the client side anyway: `max_queue` 16 → 4096 messages (a short stall of the consumer can no longer pause the socket
reads, which would also stop the pong replies), and every `disconnect` event now carries `exc_type`, `close_rcvd`/`close_sent`,
`conn_age_s`, `msgs_on_conn`, `handle_ms_max`, `since_last_rx_s`, `ping_rtt_s`, `route`. Gaps stay logged as before; nothing is
back-filled. If drops persist on the routed connections, those fields tell a server drop (`close_rcvd` 1006/None, short
`since_last_rx_s`) from a client stall (large `handle_ms_max`, `close_sent` 1011).

**Not verified** (developers.binance.com unreachable from the build sandbox; everything above was read in the official SDK, on
GitHub): the documentation page of the routed futures streams, whether `?streams=` works on the routed paths (hence `probe-ws`
tests both), the server ping interval of the futures streams (3 min / 10 min pong window is from memory of the older docs),
Binance's per-connection limits for the routed endpoints, the meaning of the `T` timestamp of an aggTrade (see C1_THEORY
Oss. 2.3-bis, which holds for any constituent). Nothing was run against Binance.

**Run it** (from `backend/`; the venv is `../venv`):
```
../venv/bin/python -m crypto.record probe-ws --usdm TERUSDT CYPHUSDT BOTUSDT BWETUSDT AGPUUSDT MDBUSDT SONYUSDT CRMUSDT ANETUSDT GDXUSDT BTCUSDT ETHUSDT --seconds 30 --legacy
```

## 11. F1 — funding-extreme event study turned into a portfolio study (2026-11-12)

Plan, verifications, conventions and limits: `docs/crypto/F1_FUNDING.md`; draft pre-registration `docs/crypto/F1_PROTOCOL.draft.json`
(not frozen; the holdout is not read). Commands: `python -m crypto.f1 build|report|portfolio|all` (from `backend/`). Same day: the
replay's partial-day rule now depends on the source (bulk: daily file read in full; rec: recorded gap or silence > N min at the
day boundaries).

## 12. Il tetto della crescita con costi di transazione (2026-11-12)

Teoria, formalizzazione Lean, stimatori e mappa: `docs/research/CEILING_THEORY.md` (§1–§8), `research/lean/Ceiling/`
(README con i comandi), `backend/models/ceiling/`, `backend/research/ceiling/`. Per un'attività, un orizzonte (1 s … 1 g)
e una famiglia di osservazioni (prezzo, book, flusso, funding, sottostante) la mappa stima l'informazione per periodo, il
costo per unità di turnover e dà un verdetto ESCLUSO / NON ESCLUSO / NON DETERMINABILE contro +1 %/giorno. Comando:
`python -m research.ceiling map --source bulk|rec ...` (da `backend/`); `plan` mostra cosa leggerebbe senza scaricare nulla.
Stesse regole di C0–C2: dati pubblici, nessuna chiave, nessun ordine, holdout `crypto/holdout.py` mai letto, split congelato
per i dati registrati, una riga nel registro per esecuzione.

## 13. Thinbook — funding of thin Kraken Futures perpetuals hedged on Hyperliquid (2026-11-14)

Study, pre-registered rules, results and audit: `docs/crypto/THINBOOK.md` (Italian); code `backend/crypto/thinbook/`; registry
`docs/crypto/thinbook/registry_thinbook.jsonl`; frozen dataset `thinbook_v1/` in `quantdesk-data`. The fill rule of §3 is used in
its volume variant (a print strictly through the price fills its own quantity), plus a "phantom arbitrageur" and a hedge on a
second venue. Outcome: gates G1 and G2 pass, G3 fails (+0.095 %/day on capital, threshold 0.10 %): **closed**. Lesson for any
later simulator: a rule that fills a quote from an EXTERNAL price alone (the phantom arbitrageur) is not pessimistic when the
venue trades away from that price on the other side of the quote — it must also look at the venue's own market.
