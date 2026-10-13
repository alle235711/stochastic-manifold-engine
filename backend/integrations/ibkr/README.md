# IBKR options-flow integration

Connects to a local TWS / IB Gateway instance (`ib_insync`) to (a) build a
forward-accumulating daily option-chain snapshot history (Job B) and (b)
fetch IBKR's historical implied-volatility series for a rigorous backtest
(Test A). Entirely separate from the rest of the app — nothing here is
imported by `server.py` or any existing route.

## Connection / clientId scheme

- `connection.ibkr_settings()` is the single reader of `IBKR_HOST` /
  `IBKR_PORT` / `IBKR_CONNECT_TIMEOUT` (environment, then `backend/.env`;
  default `127.0.0.1:7497`, the live TWS is 7496). Every connection is
  **read only** (`readonly=False` raises).
- Each consumer has its **own** clientId from `client_ids.py` so they can
  run concurrently (see `docs/ibkr/IBKR_SETUP.md` for the full registry):
  - `chain_recorder.py` → clientId **51**
  - `iv_history.py` → clientId **52**
- All connections go through `connection.connect_ibkr()`, a context manager
  that **guarantees `ib.disconnect()` runs even on exceptions**. This isn't
  cosmetic: killing an `ib_insync` script externally (e.g. a shell
  `timeout`) without a clean disconnect can leave the TCP socket half-closed
  and stick TWS's internal connection table — at one point during
  development this caused TWS to refuse *all* new API connections (even
  brand-new clientIds) until TWS itself was fully restarted. Don't bypass
  the context manager.
- `with_retry()` in `connection.py` retries with exponential backoff on
  pacing-violation / transient error codes (162, 420, 1100–1102, 504).

## Running manually

```bash
cd backend/integrations/ibkr
python3 chain_recorder.py   # one option-chain snapshot for all 15 names
python3 iv_history.py       # historical IV/realized-vol fetch (slow, run once)
```

Both are idempotent / cache-aware:
- `chain_recorder.py` skips any underlying that already has a row for
  today's date in `data/chain_snapshots.csv`.
- `iv_history.py` overwrites `data/iv_history.csv` wholesale on each run
  (it's a full historical re-fetch, not incremental) — re-run only when you
  actually need fresh data, since each run is ~15 names × 2 series × a few
  seconds of mandatory pacing sleep.

## Scheduling the recorder (default OFF)

`chain_recorder.py` exposes `start_scheduler()` / `stop_scheduler()`
(APScheduler `BackgroundScheduler`, mirrors
`backend/automation/auto_screener.py`'s pattern) but **this is never
imported or called from `server.py`**. To opt in:

1. Create `ibkr_config.json` next to this README:
   ```json
   {"enabled": true, "schedule_hour": 22, "schedule_minute": 30}
   ```
   (default schedule mirrors `auto_screener.py`'s convention: ~30 min after
   US market close, local machine timezone, currently Europe/Rome.)
2. Call `start_scheduler()` yourself from wherever you want it to live
   (e.g. a separate small daemon script, or manually wire it into
   `server.py`'s startup if you decide you want that — deliberately left
   out of this change).

## Data files

- `data/chain_snapshots.csv` — one row per (underlying, date): total call/put
  OI, put/call OI & volume ratios, ATM IV, 25-delta risk reversal (skew), a
  simplified net-gamma proxy. See `chain_recorder.py`'s `aggregate()` for
  exact formulas — in particular the gamma proxy uses the standard
  simplified "dealer gamma" convention (`Σcall_gamma·OI − Σput_gamma·OI`,
  scaled by spot²) and is a **convention, not a measured fact** — true
  dealer positioning isn't observable from public OI.
- `data/iv_history.csv` — daily `(ticker, date, iv, realized_vol)`, IBKR's
  underlying-level historical implied-vol and historical-vol series.

## Known limitations (found via the Step-0 probe before building this)

- **Job B is currently BLOCKED by a missing market-data subscription on this
  IBKR account.** `reqMktData` (needed for live/delayed quotes — spot price
  AND every per-contract OI/IV/greeks read) fails with Error 10089 / Error
  354 ("non è presente un abbonamento ai dati di mercato richiesti") for
  both the underlying stock and individual option contracts. This is an
  IBKR account-level setting (Account → Market Data Subscriptions — likely
  needs a US equities snapshot/streaming bundle plus the OPRA options
  bundle), not something fixable in code. `reqHistoricalData` (used by
  `iv_history.py` and as `chain_recorder.py`'s spot-price fallback) is
  **unaffected** — historical and live/delayed data are governed by
  separate IBKR permissions. The code here is bug-fixed and ready to run
  the moment the subscription is added; it has not yet produced a real
  snapshot.
- Two real bugs found and fixed while probing, worth knowing if you extend
  this: (1) `reqSecDefOptParams` can return multiple chain entries on the
  same `exchange="SMART"` with *different* `tradingClass` values (e.g. SPY
  also has a near-empty "2SPY" weekly product, 1 expiry/1 strike) — must
  filter on `tradingClass == symbol` too, not just exchange. (2)
  `reqMktData(snapshot=True, genericTickList=...)` is rejected outright in
  this account ("snapshot subscription not applicable to generic ticks") —
  OI/IV/greeks require streaming mode (`snapshot=False` + explicit
  `cancelMktData()` after reading).
- **Term structure and 25-delta skew are NOT available historically** at
  the underlying level — `OPTION_IMPLIED_VOLATILITY` returns one blended IV
  number per day per underlying, not per-expiry/per-strike. Job B's daily
  snapshot *does* capture both forward from today; testing them historically
  would require per-contract historical pulls across years × many
  strikes/expiries, which is both a depth question and almost certainly a
  pacing-budget problem at this universe size — out of scope for Test A.
- Contract selection in `chain_recorder.py` is intentionally bounded
  (nearest 2 expiries, ±20% moneyness, capped at 60 contracts/underlying) —
  not the full chain. Sufficient for the aggregate metrics it computes, not
  intended as a complete options dataset.
