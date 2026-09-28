# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

### Start everything
```bash
./start_app.sh          # creates venv, installs deps, starts backend (8000) + frontend (3000), opens browser
```

The script intentionally uses `/usr/bin/python3` (not a custom build) to guarantee `sqlite3` support — yfinance's cache and PaperBroker both require it. If the venv breaks, delete `./venv/` and re-run `start_app.sh`.

### Backend only
```bash
cd backend
../venv/bin/uvicorn server:app --reload --app-dir . --port 8000
```

### Frontend only
```bash
cd frontend && yarn start    # dev server on port 3000
cd frontend && yarn build    # production build
```

### Tests
```bash
# Run all tests
cd backend && ../venv/bin/pytest tests/ -v

# Single test file
cd backend && ../venv/bin/pytest tests/test_dislocation_hunter.py -v

# Single test
cd backend && ../venv/bin/pytest tests/test_dislocation_hunter.py::test_stage2_rejects_structural_break_value_trap -v
```

The top-level `backend/test_*_degenerato.py` files are degenerate-input edge-case tests for the geometry models; they live outside `tests/` deliberately.

### Dislocation Hunter CLI (dry-run, no Gemini)
```bash
cd backend && ../venv/bin/python -m automation.auto_screener --dry-run
cd backend && ../venv/bin/python -m automation.auto_screener --dry-run --json
cd backend && ../venv/bin/python -m automation.auto_screener --dry-run --universe AAPL MSFT NFLX
```

### Lint
```bash
cd backend && ../venv/bin/flake8 .
cd frontend && yarn eslint src/
```

---

## Architecture

### Monorepo layout
```
start_app.sh          # single entrypoint for full-stack dev
venv/                 # Python venv (managed by start_app.sh, DO NOT commit)
backend/
  server.py           # FastAPI app, router wiring, startup/shutdown hooks
  routes/             # FastAPI routers (thin HTTP layer, no business logic)
  services/           # Business logic and external integrations
  models/             # Pure math modules (stateless, no I/O)
  automation/         # Nightly Dislocation Hunter cron job
  alerts/             # APScheduler-based price alert engine
  journal/            # Trade journal and advisor outcome verification
  execution/          # PaperBroker (SQLite paper trading)
  backtesting/        # Walk-forward backtest engine
  utils/              # Shared helpers (market_fetch, peer_resolver, etc.)
  tests/              # pytest suite
  .env                # Required — see Environment section
frontend/
  src/                # React 19 + CRACO (not Vite/Next.js)
```

### Request flow: interactive analysis
`frontend` → `GET /api/*` → `routes/` router → `services/` or `models/` → yfinance / Gemini / IBKR

Routes are intentionally thin. All computation lives in `services/` or `models/`. Never put math or I/O directly in a route handler.

### Three background schedulers
`server.py` starts three independent APScheduler `BackgroundScheduler` instances at FastAPI startup. They are separate objects and must not share state:

| Scheduler | Module | Purpose |
|---|---|---|
| Alert engine | `alerts/alert_engine.py` | Price threshold alerts |
| Advisor verification | `journal/advisor_verification.py` | Checks Gemini prediction outcomes |
| Auto-screener | `automation/auto_screener.py` | Nightly Dislocation Hunter |

The auto-screener is **off by default** — it only starts if `automation_config.json` has `"enabled": true`. Call `start_auto_screener_scheduler()` unconditionally from `server.py`; the function itself checks the flag.

### Dislocation Hunter pipeline
`automation/auto_screener.py` → `services/dislocation_hunter.py`

**Stage 1 — Topological Dislocation** (chunked across `CHUNK_SIZE=750` tickers via `yf.download()`):
- Phase A: drawdown ≤ −15% (21-day rolling high) across all chunks; survivors' close series kept in memory
- Phase B: inline correlation-distance outlier z-scores on the drawdown survivors only (same geometry as M2, but Ripser/TDA skipped — not needed here); requires z ≥ 1.0

**Stage 2 — Value Trap + Asymmetric Entry** (per survivor, single-ticker OHLCV):
- Holomorphic singularity detector: rejects POLE / TOPOLOGICAL_BREAK / ESSENTIAL_SINGULARITY; keeps only REGULAR
- Kaplan-Meier support matrix: requires current price within 3% of a support level whose 10-day bounce probability > 80%

**Stage 3 — Systemic Oraculum**: each Stage-2 survivor goes to `services/quant_agent.py` (Gemini) for macro-regime sanity check.

**Universe loading** (`automation/config.py`): if `backend/automation/universe_global.csv` (with a `ticker` column) exists, it overrides the `universe` array in `automation_config.json`. The fallback chain is: CSV → JSON array → 69-ticker `DEFAULT_SCREENING_UNIVERSE`.

**Sparse-column alignment**: `_align_closes(df, min_coverage=0.90)` must be called before `dropna(how='any')` wherever closes from a global universe are assembled. It drops tickers below 90% of the reference (longest) column length before aligning — otherwise a single HK/IPO stock collapses the entire date intersection.

### Gemini / Quant Agent
`services/quant_agent.py` is the **single canonical Gemini service** for the entire backend. Do not create a second one. It:
- Uses `google-generativeai` with `gemini-2.5-flash` (free tier; billing not enabled — do not switch to Pro models)
- Automatically injects the full Systemic Oraculum context (all geometry models) into every advisor call
- Streams responses via `advisor_stream()` as async events `{type: "delta", text: ...}`
- Writes predictions to `journal/entries.json` via `services/advisor_journal.py` (fire-and-forget `asyncio.create_task`)

The fire-and-forget journal write is intentional for the live SSE endpoint. In the CLI (`auto_screener.py main()`), the pending tasks are drained explicitly before the event loop closes.

### Market data: hybrid feed
`services/market_data.py` — `MarketDataRouter`:
- **Historical**: yfinance (Yahoo Finance) for OHLCV snapshots, screener closes, model calibration
- **Live ticks**: IBKR via `ib_insync` (TWS on `127.0.0.1:7497`). Falls back silently to Yahoo Finance if IBKR is unreachable — the WebSocket stream never crashes
- `last_price(ticker)` is used by PaperBroker to mark P&L

### Screener stack (interactive UI, separate from Dislocation Hunter)
`services/screener/` runs on a fixed ~16-ticker basket defined in `basket.py::DEFAULT_BASKET`:
- **M0**: Data quality validation + Ripser TDA (H0/H1 Betti numbers + persistence stability)
- **M2**: Cross-sectional correlation-distance outlier ranking (eccentricity, mean-distance, closeness z-composite)

The Dislocation Hunter *does not* use the M0/M2 stack for Stage 1 — it inlines the geometry math directly to avoid double-fetching and Ripser overhead over 12k tickers.

### Math models (`models/`)
All pure functions: `run_*(...)` → `Dict`. No state, no I/O, no DB. The route handlers call them via `asyncio.to_thread()` since they are CPU-bound. Validated signal families (SDE/Fokker-Planck/HJB/TDA/holomorphic) have been tested across eleven backtests and found to be **noise or non-alpha** — they are used as advisory context, not signals.

### Metric-graph Schrödinger operator (`models/metric_graph/`)
Pure package (`core`/`secular`/`fem`/`eigensolver`/`potential`/`graph`/`observables`) computing the spectrum of H = −d²/dx² + V on the correlation metric graph with Kirchhoff–Neumann vertices: build the graph (MP-clipped correlation → distance → MST + ⌈N/5⌉ extra edges → contraction of sub-δ edges), put a Corwin–Schultz illiquidity potential V ∝ 1/D scaled by Λ, solve by P1 FEM + Richardson, and report topology (β₁), spectrum, per-mode localization/IPR/nodal surplus and heat trace. `secular.py` is the exact bond-scattering reference the FEM is validated against. `services/metric_graph_service.py` does the OHLCV fetch/alignment (`load_metric_graph_inputs` + `run_metric_graph_analysis`).

Exposed via **`GET /api/spectral/metric-graph`** (`routes/spectral.py`, distinct from the existing `/spectral/quantum-graph`). Purpose: descriptive — the ground state's L² mass is a *model hypothesis* about where systemic fragility concentrates, not a trading signal. Two caches: **data 900 s** keyed by `(sorted symbols, lookback_days)` so moving Λ never re-downloads; **result 60 s** keyed by every solve parameter. Params: `ticker`, `symbols` (5–50, overrides the peer basket), `n_peers` [5,50], `Lambda` (alias, [0,100]; 0 ⇒ V≡0 reference), `m` [0,200] (None ⇒ ⌈N/5⌉), `k` [2,50], `lookback_days` [90,1260], `mp_clip`, `potential_mode` (`linear`|`edge_constant`). Frontend: `/spectral/metric-graph` → `MetricGraphPage`.

### Journal
- **Entries**: append-only JSON at `backend/journal/entries.json`
- **Advisor verification**: `journal/advisor_verification.py` runs on a schedule; checks Gemini prediction outcomes against actual prices
- `journal_store.py::JUNK_RESPONSE_MIN_LENGTH = 50` guards against short test probes being logged as real predictions

### PaperBroker
SQLite at `backend/data/paper_broker.db`. All mutations guarded by `threading.Lock`. The live fill price comes from `MarketDataRouter.get_quote()`.

### Execution Agent (Elfo)
A daemon that manages **simulated** portfolios only (paper trading; it never imports `ib_insync` order APIs or `execution.PaperBroker`). Blueprint, reports and progress log: `docs/agent/`.

- **Separate process, not a fourth scheduler.** `python -m agent.daemon` runs its own `BlockingScheduler` (Mon–Fri 17:30 America/New_York). `server.py` only mounts the read-only router `/api/agent` (`routes/agent.py`); the one mutation is `POST /api/agent/halt` with `{"book": ..., "confirm": "HALT"}`. Re-arming a book is CLI only.
- **Local LLM, not Gemini.** `services/local_llm.py` talks to Ollama on loopback (`elfo-qwen2.5-14b`, derived from `backend/agent/llm/Modelfile.elfo`). `services/quant_agent.py` remains the only Gemini service.
- **Own databases.** Ledger `backend/data/agent_ledger.db` (`AGENT_LEDGER_DB`) and feature store `backend/data/agent_features.db` (`AGENT_FEATURES_DB`), both SQLite WAL, separate from `paper_broker.db` (the ledger refuses that path).
- **Layout.** Pure math in `models/allocation/` (cost model, feature compiler, allocator, risk gate); orchestration and I/O in `agent/` (config, ledger, cycle, governor, prompt, daemon); the frozen prompt is `agent/prompts/elfo_system_v1.md` and the pre-registered protocol `agent/protocol/elfo_protocol_v1.json`. `agent/agent_config.json` is the single source of the approved parameters (`"enabled": false` by default).
- **Commands** (from `backend/`): `../venv/bin/python -m agent.daemon [--once --as-of DATE] [--rearm BOOK] [--repin-model]`; `../venv/bin/python -m agent.llm.setup --create --pin`; `../venv/bin/python -m agent.eval.runner --backend mock|ollama`; `./start_app.sh --with-agent` starts it with the app; systemd user unit in `deploy/systemd/quantdesk-agent.service` (see `docs/agent/operations.md`).
- **Replay and report** (from `backend/`): `../venv/bin/python -m agent.replay snapshot|features|books|smoke` (two separable, resumable passes over a frozen, content-addressed snapshot; pass 2 reads cached features only; per-run ledger in `backend/data/replay/<run_id>.db`) and `../venv/bin/python -m agent.report --ledger PATH` (pre-registered endpoints, per epoch). Rough volatility is run once per ticker and truncated (causal, D8).
- **Frontend.** `/agent` → `pages/quant/AgentMonitorPage.jsx` (read-only, polls `/api/agent/*` every 60 s; per-book halt needs `HALT` typed by hand). Pure helpers in `lib/agentMonitor.js`. The craco Jest config maps the `@/` alias so tests can import `components/ui`.
- **Env.** `AGENT_LEDGER_DB`, `AGENT_FEATURES_DB`, `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_NATIVE_URL`, `LOCAL_LLM_MODEL`; tests marked `ollama` need `RUN_OLLAMA=1`.

---

## Environment (`backend/.env`)

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Google Generative AI key |
| `GEMINI_MODEL` | Default: `gemini-2.5-flash` |
| `IBKR_ENABLED` | `true`/`false` |
| `IBKR_HOST` / `IBKR_PORT` | TWS address (`127.0.0.1:7497`) |
| `IBKR_CLIENT_ID` | Main app uses **17**; paper-trading jobs use 51/52; reserve **53+** for new IBKR consumers |
| `EMAIL_SENDER` / `EMAIL_PASSWORD` / `EMAIL_RECIPIENT` | Gmail SMTP alert; use an App Password, not the account password |
| `MONGO_URL` / `DB_NAME` | MongoDB (watchlist/user data); can be blank to disable |
| `CORS_ORIGINS` | Comma-separated, default `*` |

`server.py` loads `.env` from `backend/.env` at startup via `load_dotenv(ROOT_DIR / ".env")`. `auto_screener.py` also calls `load_dotenv()` at module level for standalone CLI use.
