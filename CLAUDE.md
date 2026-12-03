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
  scripts/            # operational tools (smoke_rooms.py)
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
- **Live ticks**: IBKR via `ib_insync`, read-only (`integrations.ibkr.connection`, clientId 17 from the registry). Only with a real-time IBKR subscription (`services/ibkr_capabilities.py`); otherwise — the default, no probe file means delayed — the instant price and the stream come from Yahoo and IBKR delayed quotes are only the reserve. A run-time 10089/354 switches to delayed without raising. Every quote/tick carries `source` and `delayed`. Falls back silently to Yahoo Finance if IBKR is unreachable — the WebSocket stream never crashes
- `last_price(ticker)` is used by PaperBroker to mark P&L

### Screener stack (interactive UI, separate from Dislocation Hunter)
`services/screener/` runs on a fixed ~16-ticker basket defined in `basket.py::DEFAULT_BASKET`:
- **M0**: Data quality validation + Ripser TDA (H0/H1 Betti numbers + persistence stability)
- **M2**: Cross-sectional correlation-distance outlier ranking (eccentricity, mean-distance, closeness z-composite)

The Dislocation Hunter *does not* use the M0/M2 stack for Stage 1 — it inlines the geometry math directly to avoid double-fetching and Ripser overhead over 12k tickers.

### Non-stationary / PDE / regime endpoints (thin GET routers)
Shared helpers in `routes/_common.py` (TTL cache, symbol validation → 422). Envelope: `{status, module, ticker, result}`; degraded service payloads pass through inside `result`.

| Endpoint | Router | Service (unchanged math) |
|---|---|---|
| `GET /api/wavelet/cwt` | `routes/wavelet.py` | `wavelet_service.run_wavelet_for_ticker` |
| `GET /api/rough-volatility/analysis` | `routes/rough_volatility.py` | `rough_volatility_service.run_rough_volatility_for_ticker` |
| `GET /api/quantum-dynamics/evolve` | `routes/quantum_dynamics.py` | `quantum_dynamics_service.run_quantum_dynamics_analysis` (basket via `resolve_peers_safe`) |
| `GET /api/pde/surface` | `routes/pde.py` | `pde_surface_service.fp_density_surface` — one `solve_fokker_planck` per horizon d = 1…n_days, resampled on a common grid |
| `GET /api/regime/detect` | `routes/regime.py` | `regime_detection_service.detect_regime` — Gaussian HMM (`markov_engine`) + M0/M1 persistence; Wasserstein drift and Naive Bayes are declared `not_implemented` |
| `GET /api/mssa/analysis` | `routes/mssa.py` | `services/mssa_service.MSSAService` → pure `models/mssa` (M-SSA; see below) |
| `GET /api/neural-operator-gp/analysis` | `routes/neural_operator_gp.py` | `neural_operator_gp_service.NeuralOperatorGPService.analyze` — inference only from a CLI-trained checkpoint (HG-GFNO + Paciorek–Schervish GP, `nogp.v1`); `degraded` without torch/gpytorch or without a checkpoint, and nothing is downloaded then |

### Convergence and Sandbox (thin routers, rooms `convergence` and `sandbox`)

| Endpoint | Router | Service / model | Frontend room |
|---|---|---|---|
| `GET /api/convergence?ticker&days&horizon` | `routes/convergence.py` | `models.convergence.compute_convergence` (5-model synthesis, descriptive only) | `/convergence` (`ConvergencePage`) |
| `POST /api/sandbox/backtest` | `routes/sandbox.py` | `services.backtester.run_backtest` / `result_to_payload` — 3-strategy backtest, pure computation (Yahoo download + math) | `/sandbox` (`SandboxDashboardPage`) |
| `POST /api/sandbox/regimes` | `routes/sandbox.py` | `services.markov_engine.detect_current_regime` — HMM probe; **no caller in the frontend** | — |

Warning: `GET /api/convergence` is not side-effect free. When it detects an extreme it calls `alerts.alert_engine.check_auto_thresholds`, which **appends an entry to `journal/entries.json`** (6 h cooldown per ticker) and updates the alert config. Do not poll it from scripts; `scripts/smoke_rooms.py` skips it unless `--with-journal-writes`.

### HG-GFNO + non-stationary GP (`models/neural_operator_gp/`, `nogp.v1`)
Descriptive covariance model of a universe (default `agent/universe_v2.csv`): hybrid graph Laplacian $L(t)=I-D^{-1/2}(A_s+\gamma\tilde A(t))D^{-1/2}$ (static kNN∪MST correlation graph + learned adaptive part), Chebyshev graph filter layers (HG-GFNO) → latent $z_i(t)\in\mathbb R^4$ → cross-sectional GP $y_{t+1}\sim\mathcal N(0,K_t+\mathrm{diag}\,\psi_t)$ with a Paciorek–Schervish non-stationary kernel (exact for N ≤ 512, Titsias SGPR beyond). Spec, decisions and results: `docs/neural_operator_gp/` (`NOTES.md`, `PROGRESS.md`, pre-registered `EVAL_PROTOCOL.json`).

- **Optional ML extra.** torch/gpytorch live in `backend/requirements-ml.txt` (CPU wheels, exact versions; never the PyPI CUDA wheel); `requirements.txt` is unchanged. Every torch import is lazy: the app starts without the extra and the route answers `degraded` with reason `"torch/gpytorch not installed (backend/requirements-ml.txt)"`. `features.py`, `evaluation.py`, `directions.py` (Granger part) and the static graph are numpy only.
- **Training is CLI only** (from `backend/`): `../venv/bin/python -m services.neural_operator_gp_service train --symbols-file agent/universe_v2.csv --as-of YYYY-MM-DD [--closes-csv FILE]`, then `evaluate` (one shot: refused if `eval_report.json` exists; reads the frozen panel stored in the checkpoint) and `analyze`. Checkpoints in `backend/data/neural_operator_gp/<key>/` (gitignored), key = sha256 of (version, sorted requested symbols, params hash). Only the CLI calls `torch.set_num_threads` (`NOGP_THREADS`, default physical cores − 2).
- **Not wired.** `features.py` is an opt-in adapter (EOD reference, intraday Mahalanobis snapshot with per-asset overnight shares, nogp.v1 `Feature`s tagged `nogp_risk_context`, anonymous LLM payload). Nothing in `backend/agent/` imports it (test 31); wiring needs protocol v4 and a new epoch.
- **Directions are predictive.** `granger_predictive_direction` (latent Granger, HAC Wald calibrated by a pooled wild bootstrap, BH q = 0.10) and `operator_attribution`; no SCM, nothing is labelled causal.
- **Tests.** `tests/test_neural_operators.py`, `tests/test_neural_operator_gp_service.py`, benchmarks `tests/test_neural_operator_gp_benchmark.py` (slow tests need `RUN_SLOW=1`).
- **Frontend.** `/neural-operators` → `pages/quant/NeuralOperatorsPage.jsx` (NAV_ITEMS `neural-operators`, badge RICERCA, academic `spectral`, pipeline FASE 2); client `lib/api.js::fetchNeuralOperatorGP`; pure reshaping helpers `lib/neuralOperators.js` (its docstring lists the payload fields present and the ones not exported: adjacency, σ(z)/Σ(z), mid/high band history, eval_report → shown as "non presente nel payload"); fixture `lib/__fixtures__/nogpPayload.js`. Fixed disclaimer and negative-control banner; the date slider and the asset sort are local (no refetch). Integration log: `docs/integration/PROGRESS.md`.

### Frontend navigation (dual mode)
`frontend/src/config/navigation.js` holds a single `NAV_ITEMS` registry and two views over it: `pipelineNavigation` (FASE 1–4, default) and `academicNavigation` (mathematical domains). The Sidebar switch persists the choice in `localStorage["quantdesk.navMode"]`. `navigation.test.js` enforces that each view lists every room exactly once and that every path is routed in `App.js` — add new rooms to `NAV_ITEMS`, both views and `App.js`. The "Informazioni" room (`/about`, `pages/AboutPage.jsx`, Account section, also linked from the `AppShell` footer) states what the project is, that nothing is ever sent as a real order, and links the repo; it reuses `AcademicDisclaimer`. The page shell loads no third-party script: `public/index.html` has no analytics, tracking or platform badge (the only external hosts at run time are Google Fonts from `src/index.css` and the repo link); identity assets are `public/favicon.svg`, `icon-192.png`, `icon-512.png`, `apple-touch-icon.png`, `manifest.json`. Test ids live in `src/constants/testIds/` (`about.js`, `auth.js`).

### Math models (`models/`)
All pure functions: `run_*(...)` → `Dict`. No state, no I/O, no DB. The route handlers call them via `asyncio.to_thread()` since they are CPU-bound. Validated signal families (SDE/Fokker-Planck/HJB/TDA/holomorphic) have been tested across eleven backtests and found to be **noise or non-alpha** — they are used as advisory context, not signals.

### Metric-graph Schrödinger operator (`models/metric_graph/`)
Pure package (`core`/`secular`/`fem`/`eigensolver`/`potential`/`graph`/`observables`) computing the spectrum of H = −d²/dx² + V on the correlation metric graph with Kirchhoff–Neumann vertices: build the graph (MP-clipped correlation → distance → MST + ⌈N/5⌉ extra edges → contraction of sub-δ edges), put a Corwin–Schultz illiquidity potential V ∝ 1/D scaled by Λ, solve by P1 FEM + Richardson, and report topology (β₁), spectrum, per-mode localization/IPR/nodal surplus and heat trace. `secular.py` is the exact bond-scattering reference the FEM is validated against. `services/metric_graph_service.py` does the OHLCV fetch/alignment (`load_metric_graph_inputs` + `run_metric_graph_analysis`).

Exposed via **`GET /api/spectral/metric-graph`** (`routes/spectral.py`, distinct from the existing `/spectral/quantum-graph`). Purpose: descriptive — the ground state's L² mass is a *model hypothesis* about where systemic fragility concentrates, not a trading signal. Two caches: **data 900 s** keyed by `(sorted symbols, lookback_days)` so moving Λ never re-downloads; **result 60 s** keyed by every solve parameter. Params: `ticker`, `symbols` (5–50, overrides the peer basket), `n_peers` [5,50], `Lambda` (alias, [0,100]; 0 ⇒ V≡0 reference), `m` [0,200] (None ⇒ ⌈N/5⌉), `k` [2,50], `lookback_days` [90,1260], `mp_clip`, `potential_mode` (`linear`|`edge_constant`). Frontend: `/spectral/metric-graph` → `MetricGraphPage`.

### M-SSA (`models/mssa/`)
Multichannel Singular Spectrum Analysis, the fourth non-stationary pillar (`mssa.v1`). Pure package: Broomhead–King block trajectory `T ∈ ℝ^{ML×K}` → thin SVD (gesdd, deterministic signs) → Monte Carlo SSA against an AR(1) / random-walk-AR(1) null (own-basis ordered eigenvalues, fixed-sequence at α; data-basis projection via the FFT filter bank as diagnostic only) → trend / oscillatory pairs / noise grouping with FFT diagonal averaging and w-correlation → causal structural-break series on base vs test windows (`S_t = (1−E_out)/(1−E_in)`, robust causal z, one-sided alarm reusing `rough_volatility.regimes`). `services/mssa_service.py` (`MSSAPanel`, `MSSAService`) is the only I/O; `GET /api/mssa/analysis` caches data 900 s / result 60 s. The `mssa.v1` feature vector (`models/mssa/features.py`: `to_array`, `to_features` tagged `mssa_risk_context`, anonymous `to_llm_payload`, `eod_reference` / `pulse_snapshot`) is an **opt-in adapter NOT wired into Elfo v2** (frozen epoch; wiring = protocol v4 + new epoch; `test_adapter_not_wired_into_epoch_v2` guards it). Descriptive only, thresholds uncalibrated. Formalism, caveats, deviations, benchmark: `docs/mssa/MSSA_NOTES.md`. Benchmark tests: `RUN_SLOW=1 ../venv/bin/pytest tests/test_mssa_benchmark.py -s`.

Frontend room **`/mssa`** → `pages/quant/MssaPage.jsx` (NAV_ITEMS `mssa`, pipeline FASE 2 and academic "Dinamica Non-Stazionaria", after `quantum-dynamics`). Client `lib/api.js::fetchMssaAnalysis` (always `include_reconstruction=true`); pure reshaping helpers in `lib/mssa.js` (no statistic recomputed, non-finite → null), shared synthetic payload `lib/__fixtures__/mssaPayload.js`, tests `lib/mssa.test.js` + `pages/quant/MssaPage.test.jsx`. The payload carries `meta.dates` (ISO dates of the full transformed series, `panel.index[1:]` under `log_return`; `breaks.eval_idx` indexes it, the analysis window is its last `dimensions.N` entries) and, with `include_reconstruction=true` (part of the result-cache key), `reconstruction = {units, channels, y, trend, oscillatory, signal}`, each (M, N) on the analysis window in transformed units (noise = y − signal, not sent). The reconstruction channel switch is local (no refetch); every other control refetches once. The status row carries the structural-break badge (`lib/mssa.js::breakBadge`: ALLARME / ELEVATO / NORMALE / N/D, thresholds uncalibrated); the "Rango del segnale ↔ energia spiegata" panel plots the cumulative `spectrum.energy_share` with markers on k* and max(S)+1 (`rankMarkers`); α is a select whose default sends no `alpha`. There is deliberately no Holding Time control: it belongs to Wildi's M-SSA (Smooth Sign Accuracy), a different method not implemented here.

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
- **Frontend.** The v1 monitor page was replaced by the v2 one (next section); the v1 read-only routes `/api/agent/{status,books,decisions,llm-calls}` remain. Pure helpers in `lib/agentMonitor.js` (HALT confirmation reused by v2). The craco Jest config maps the `@/` alias so tests can import `components/ui`.
- **Env.** `AGENT_LEDGER_DB`, `AGENT_FEATURES_DB`, `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_NATIVE_URL`, `LOCAL_LLM_MODEL`; tests marked `ollama` need `RUN_OLLAMA=1`.

### Elfo DSS v2 (decision support, human in the loop)
The v2 epoch of the Execution Agent: a decision-support system on **simulated** portfolios (no real orders, no personalised recommendations; the disclaimer is fixed in the UI and in the Advisor's system prompt). Spec: `ELFO_DSS_V2_TASK.md`; reports, protocol draft and progress log: `docs/agent_v2/`.

Stato: **protocollo v4 pronto, epoca non avviata.** `agent/agent_config_v2.json` punta a `agent/protocol/elfo_protocol_v4.json` (v3 resta intatto e superato), ha `"enabled": true` e un blocco `hardening`; `pinned_fingerprint` è `null` nel repo e va fissato in locale prima del primo ciclo (`python -m agent.daemon --v2 --repin-model`; senza pin il demone v4 si rifiuta di partire). Il demone va avviato a mano (`python -m agent.daemon --v2`) e **lo stato di esecuzione non è tracciato nel repo** (nessun ledger committato; non si sa se la v3 abbia mai girato). Calendario target: `as_of` 2026-11-16 → 2026-12-17, 23 sessioni NYSE. Procedura locale (archiviare la v3, pin, apertura epoca, controllo demone, report): `docs/agent_v2/EPOCH_V4_RUNBOOK.md`; design e domande aperte: `docs/agent_v2/PROTOCOL_V4_DESIGN.md`. Il tag `elfo-dss-v2.0` (2026-09-29) indica la chiusura del lavoro di sviluppo della v2, non un servizio in produzione.

- **Separate daemon, two clocks, one direction.** `python -m agent.daemon --v2` (config `agent/agent_config_v2.json`, `"enabled": true` since 2026-09-30; CPU-only inference of the 14B model: `llm.read_timeout_s` and `compute.task_timeout_s` = 1800 s; `start_app.sh --with-agent` starts the **v1** daemon, run the v2 one explicitly) runs one `BlockingScheduler` with a `ThreadPoolExecutor(2)`: EOD Mon–Fri 17:30 New York (`agent/cycle_v2.py`, market-cache refresh + cycle under a filelock), EOD recovery Mon–Fri 19:00 (re-runs the EOD only for a session with no cycle record at all; `noop_stale` is final), Fast-Pulse Mon–Fri 10:33–15:33 (`agent/pulse.py`; misfire grace ≤ 3000 s; refuses `now > session_close + grace` and never scores the bar ending at the close), weekly pulse calibration Saturday 10:00, heartbeat; every job is guarded. The EOD session is `nyse.session_of(now, grace)`, the latest session whose close + `pulse.grace_minutes` has passed (half days included); an explicit `--as-of` not yet closed returns `session_not_closed` without writing. `stop` (SIGTERM) is checked between cycle steps and before every Elfo LLM call; anti look-ahead guards raise `LookAheadError` (not `assert`). Daily math (models, Compiler, Allocator, Elfo, Risk Gate, books) uses daily bars only; the intraday layer reads frozen EOD references and writes only its own tables, the review queue and shadow book X. `server.py` schedulers are untouched.
- **Books** (1,000,000 USD each, v2 ledger `data/agent_ledger_v2.db`): C core, A signals + risk + exits, B = A modulated by the Elfo v2 (primary endpoint B − A), A0 = A without exits, X = B + intraday protective exits (shadow), H = B with the analyst's review choices (deadline 09:00 NY of the next session).
- **Compute.** `agent/compute/engine.py`: T0 prep → T1 per-ticker models in a spawn `ProcessPoolExecutor` (chunks of 5, per-task timeout, `BrokenProcessPool` isolation, workers read OHLCV from the market cache) → T2 cross-sectional in the parent → T3 Compiler; content-addressed cache `data/agent_compute_cache.db`. Market data: `agent/data/market_cache.py` (`data/market_cache.db`, daily + 60m, closed-bar rule, re-adjustment detection).
- **Pure math** stays in `models/allocation/` (`exits.py`, `waterfall.py`, `run_gate_v2` in `risk_gate.py`) and `models/pulse/`.
- **Elfo v2.** Two prompts (`agent/prompts/elfo_global_v2.md`, `elfo_assets_v2.md`, v1 text verbatim + documented diff): one global call (regime, gross multiplier), then chunks of 20 anonymous ids (`run_governor_v2`); assets in protective exit or cooldown are deterministic overrides. Frozen protocol `agent/protocol/elfo_protocol_v4.json` (supersedes v3, which is byte-identical and untouched, as is v2; `amendment_log` in the file); the epoch config hash (`epoch_config_hash`) excludes only `enabled`, and the `hardening` block only when it is null (a null block reproduces the v3 hash and the v3 behaviour bit for bit).
- **Invariants (tests):** N1 pulse neutrality, N2 Advisor neutrality, N3 analyst neutrality (only H changes), N4 P=1 vs P=4 identical features, F1 waterfall sums (1e-12), F2 Advisor context = persisted records. Explanations read the persisted decision waterfall, never a recomputation.
- **Advisor bridge.** `services/elfo_context.py` builds a read-only (SQLite `mode=ro`) context from the persisted records; `QuantAgentService.elfo_explain_stream()` is an additional mode of the **single Gemini service** (additions only), SSE `context/delta/grounding/done`, never writes `journal/entries.json`; grounding validator marks unverified numbers; audit keeps metadata and hashes only (`data/agent_advisor_audit.jsonl`).
- **API.** Read-only `GET /api/agent/v2/{overview,universe,nav}`, `/api/agent/{review-queue,assets/{t}/explain,pulse,exits,meta}`; mutations: `POST /api/agent/review-queue/{id}/action` and `POST /api/agent/halt` (`"epoch": "v2"`); `POST /api/quant-agent/elfo-ask` (SSE).
- **Frontend.** `/agent` → `pages/quant/AgentMonitorPage.jsx` (v2) with `components/agent/*`; glossary single source `lib/agentGlossary.json` (read by the backend too); thresholds only from `/api/agent/meta`.
- **Commands** (from `backend/`): `../venv/bin/python -m agent.data.market_cache refresh --h60`; `../venv/bin/python -m agent.daemon --v2 [--once --as-of DATE] [--pulse-once] [--calibrate DATE] [--rearm BOOK]`; `../venv/bin/python -m agent.epoch_v2 --as-of DATE`; `../venv/bin/python -m agent.eval.runner_v2 --backend mock|ollama`; `../venv/bin/python -m agent.replay_v2 snapshot|run|trial`; `../venv/bin/python -m agent.report_v2 --ledger PATH`; systemd user unit `deploy/systemd/quantdesk-agent-v2.service`. Tests marked `slow` need `RUN_SLOW=1`; `test_quant_api` is an integration test against a running backend and is skipped unless `REACT_APP_BACKEND_URL` is set, so the full suite runs without `--continue-on-collection-errors`.
- **Env.** `AGENT_V2_LEDGER_DB`, `AGENT_V2_FEATURES_DB`, `AGENT_V2_INTRADAY_DB`, `AGENT_V2_REVIEW_DB`, `AGENT_V2_COMPUTE_CACHE_DB`, `AGENT_MARKET_CACHE_DB`, plus the v1 `LOCAL_LLM_*` variables and `GEMINI_API_KEY` for the Advisor.

### Elfo protocol v4 (hardening + measurement layer; epoch not started)
Spec, choices and open questions: `docs/agent_v2/PROTOCOL_V4_DESIGN.md`; local procedure: `docs/agent_v2/EPOCH_V4_RUNBOOK.md`; tests `tests/test_agent_v2_protocol_v4.py`, `tests/test_measure_v4.py`. The scope is research and knowledge only; **no success threshold exists** ("edge = 0 ± X" is a valid result).

- **Hardening** (`agent_config_v2.json: hardening`, `config.HardeningV4`; null ⇒ v3 semantics). V4-1 pin: `--v2 --repin-model` (writes the Ollama digest + version into the config, starts nothing) and refusal to run unpinned (`daemon.fingerprint_guard_v2`). V4-2 the pulse refuses an EOD reference older than 1 session (`pulse_runs.status = stale_reference`: no events, no review items, no fills on X). V4-3 `noop_stale` is retried (`cycle_v2.final_statuses`, the 19:00 recovery) the same evening only; `cycles.detail.attempt` / `recovered_after_stale_attempts`. V4-4 a pulse bar with coverage < 0.95 is discarded (`partial_discarded`, never `done`, scored again at the next pulse). `pulse_min_bar_coverage` and the reference age are **uncalibrated choices** (open questions). Job failures (incl. `LookAheadError`) go to `<ledger>.incidents.jsonl`. Untouched: `models/allocation`, `models/pulse`, prompts, `LookAheadError` guards, SIGTERM handling; the M-SSA and non-stationary GP adapters are still not wired.
- **Measurement** (`agent/measure_v4.py`, called by `report_v2` for protocol ≥ 4): per epoch and book the per-session mean of B−A (primary `P1`, unchanged from v3) and the other contrasts, net and gross of costs, with Newey–West HAC SE (lag floor(4(T/100)^(2/9))), studentized circular block-bootstrap CI (seed 20261116), T and MDE = (z₀.₉₇₅ + z₀.₈₀)·SE_HAC; decomposition by waterfall step (persisted rows, never recomputed); Spearman IC of persisted scores vs forward returns (h = 1, 21); one Benjamini–Hochberg family (q = 0.10) over the secondary endpoints, each labelled confirmatory/exploratory in the protocol; operational reliability (sessions, `noop_stale`, partial bars, incidents, LLM timeouts/invalid, hash and fingerprint identity, deterministic ledger digest: `python -m agent.measure_v4 reproduce --a L1 --b L2`). Rule: T < 60 ⇒ descriptive (no discovery flag, always T and MDE); no stopping or modification of the epoch from intermediate results.
- **Report** (from `backend/`): `../venv/bin/python -m agent.report_v2 --ledger PATH [--intraday PATH] [--market-cache PATH]`; `../venv/bin/python -m agent.measure_v4 report --ledger PATH`.
- **S-TIMING** (pre-epoch amendment 2026-11-05, measurement only): `agent/measure_timing_v4.py` measures each book against an equal-weight buy-and-hold with the exact decomposition EXPOSURE + SELECTION + TIMING (+ descriptive EXECUTION and COSTS, reconciled with the ledger NAV); inferential endpoint = TIMING only (family `TM:{B,A,A0,C,X,H}`, own BH q = 0.10); report section + `timing_assets.csv`; spec in `PROTOCOL_V4_DESIGN.md`, protocol key `timing_family`. The protocol file hash enters the epoch identity (`epoch_id`), so pull before `agent.epoch_v2`.

### Intraday Sniper (shadow books on one ticker)
Simulated intraday books decided at every closed 15m bar from the non-stationary models; **outside the Elfo v2 epoch** (own config, database, process; `epoch_config_hash` unchanged). Design, replay report: `docs/sniper/`.

- **Layout.** `agent/sniper/` (`config`, `clock`, `store`, `data`, `features`, `rules`, `governor`, `books`, `calibrate`, `daemon`, `replay`, `report`, `protocol`); config `agent/sniper_config.json` (strict pydantic, not part of `agent_config_v2.json`); prompt `agent/prompts/sniper_prompt.md`; frozen protocol `agent/protocol/sniper_protocol_v1.json` (hashes of config and prompt; any change is a new version, the live process refuses a mismatch).
- **Books** (10,000 USD each, ids `<kind>:<TICKER>`, agent `Ledger` on `data/agent_sniper.db`): BH long 09:30 → flat 15:45; S0 rule `regime_filter_v1` (exit on wavelet shock or quantum-dynamics gap collapse, re-entry after 2 clear bars; thresholds = feature quantiles of a separate calibration window, frozen with the Corwin–Schultz spread); S = `elfo-qwen2.5-14b` on the same anonymous payload (long/flat, no retry, invalid/no answer → keep position); `S0_opt`/`S_opt` followers with the optimistic fill (sensitivity).
- **Execution.** Decide at bar_end + grace; **causal fill** at the Open of the first 5m bar after the decision ± half spread; commission 2.95 EUR × EURUSD; daily stop 2% and 6 orders per session (S, S0); forced flat at 15:45, no overnight (a crash is closed at the next step).
- **Features.** Adapters only, `models/` unchanged: within-session returns (no overnight gap), CWT latest COI-valid values **with their age in bars** (shock 3, band 2–8 11, ridge ≈34), QD on target + peers (rolling window, `align_closes`). yfinance 15m/5m: `period="60d"` = 60 sessions (start/end only 60 calendar days).
- **Commands** (from `backend/`): `../venv/bin/python -m agent.daemon --sniper AAPL [--no-llm] [--once --at "YYYY-MM-DD HH:MM"] [--db PATH]`; `../venv/bin/python -m agent.sniper.replay --ticker AAPL --from D --to D [--backend none|ollama] [--offline] [--peers A,B]`; `../venv/bin/python -m agent.sniper.report --db PATH`; `../venv/bin/python -m agent.sniper.calibrate --ticker AAPL`; `../venv/bin/python -m agent.sniper.protocol --check`. `--no-llm` never builds the LLM client; full mode needs Ollama on 127.0.0.1:11434 (SSH tunnel to the GPU pod).
- **Env.** `AGENT_SNIPER_DB` (default `data/agent_sniper.db`), replays in `data/sniper_replay/`, log `.logs/agent_sniper.log`, plus `LOCAL_LLM_*`.

### Intraday Sniper — simulated signals (Entry / TP / SL) and control panel
A signal layer inside the Sniper loop, **no real orders** (IBKR is used for historical data only; `tests/test_sniper_no_orders.py` forbids the `ib_insync` order APIs by AST). Spec and decisions: `docs/sniper/SIGNALS.md`, `docs/sniper/PROGRESS_UI.md`; replay: `docs/sniper/REPORT_SIGNALS.md`.

- **Layout.** Pure math `agent/sniper/levels.py` (intraday profile over 20 sessions, EWMA Σ̂ frozen at the open, score z, rules `breakout_z`/`reversion_z`/`s0_filter`, levels, null probabilities: closed-form P∞ and the Cox–Miller series for Pᵀ) and `agent/sniper/outcomes.py` (first touch: gap → Open, both barriers → `ambiguous` resolved SL, time exit at bar k+H; exact Poisson-binomial TP test, HAC mean test, n < 30 → insufficient). Orchestration `agent/sniper/signals.py`, own tables `agent/sniper/signal_store.py` (`signal_bars`, `signal_calibration`, `signals`, `signal_outcomes`, `runner_state` in `agent_sniper.db`). Parameters in **`agent/sniper_signals_config.json`** (not in `sniper_config.json`: the frozen sniper protocol v1 pins that file's hash).
- **Neutrality.** `--interval 5m|15m` is the signal interval only; the books keep their 15m grid and protocol. The job fires every Δ, the books' step only at their original cron instants and always first; the signal layer writes only its tables (reads `fx`, `decisions`). `tests/test_sniper_neutrality.py` compares every books/Sniper table with signals on vs off.
- **Data.** `services/intraday_bars.py`: `IbkrBarSource` (only with `IBKR_ENABLED=true`, own clientId `IBKR_SNIPER_CLIENT_ID` = 53, `reqHistoricalData(useRTH=True, whatToShow="TRADES", formatDate=2)`, one request per bar) → `YahooBarSource` (5m/15m 60 days, 1m 7 days) via `FallbackBarSource` (records `disabled`/`unreachable`/`no_permissions`/`error`/`delayed`, never raises; in session — first closed bar to close + 30 min — an IBKR answer ~15 min stale, or a `delayed` capability, falls back to Yahoo with reason `delayed`). `MarketDataRouter.intraday_bars` is the only addition to `services/market_data.py`.
- **Process.** `services/sniper_supervisor.py` starts `python -m agent.daemon --sniper T --interval Δ --backend none` (own session, log `.logs/sniper_<T>.log`, pidfile `backend/data/sniper/runner.json` under a filelock), stops it (SIGTERM, 30 s, SIGKILL), recognises it only through `/proc/<pid>/cmdline`, adopts it at backend startup (`server.py` calls `adopt_sniper_runner()`; an orphan pidfile → `crashed`). One ticker at a time; Linux only.
- **API** (`routes/sniper.py`, reads via `services/sniper_query.py` in SQLite `mode=ro`): `GET /api/sniper/{status,signals,stats,bars,log}`, `POST /api/sniper/{activate,deactivate}`; every response carries the fixed `disclaimer` and no NaN; `/log` is loopback-only.
- **Frontend.** `/sniper` → `pages/quant/IntradaySniperPage.jsx` + `components/sniper/*`, helpers `lib/sniper.js`; fixed disclaimer, polling 15 s on / 60 s off, paused on a hidden tab.
- **Commands** (from `backend/`): `../venv/bin/python -m agent.daemon --sniper AAPL --interval 5m --backend none`; `../venv/bin/python -m agent.sniper.replay --ticker AAPL --from D --to D --signals 5m [--signal-config F]` (writes `<db>_signals.md`). Elfo v2 ledger compatibility check: `PYTHONPATH=tests/plugins ../venv/bin/pytest "tests/test_agent_v2_daemon.py::test_eod_end_to_end_and_filelock" -q -s -p ledger_dump_plugin` (sorted-dump SHA-256, compare base and branch).

### IBKR data layer (free plan, read only)
Every IBKR connection is **read only and data only** (`tests/test_ibkr_readonly.py`, `tests/test_ibkr_no_orders.py` scan every module importing `ib_insync`). Setup, measured facts (no subscription: 10089 on type 1, delayed quotes and ~15-minute-late recent history), commands: `docs/ibkr/IBKR_SETUP.md`; decisions: `docs/ibkr/PROGRESS.md`.
- **Connection.** `integrations/ibkr/connection.py`: `ibkr_settings()`, `connect_ibkr(client_id)` (sync context manager) and `connect_ibkr_async(client_id)`; `readonly=False` raises. clientIds: `integrations/ibkr/client_ids.py`. Contracts: `integrations/ibkr/contracts.py` (US stocks, `EURUSD=X` → Forex MIDPOINT; other suffixes refused).
- **Probe.** `python -m integrations.ibkr.probe [--ticker AAPL] [--json]` (clientId 59) → `data/ibkr_capabilities.json`: quotes realtime/delayed (10089/354), delayed quotes, daily/5m history, latency of the last 1-min bar (≤ 120 s realtime, 600–1500 s delayed, else/closed unknown), account masked (`U****8370`); exit 2 if TWS is unreachable. Read by `services/ibkr_capabilities.py` (TTL, `IBKR_REALTIME`).
- **Archive.** `agent/data/ibkr_archive.py` (not used by Elfo v2: feeding IBKR to the Elfo cache is protocol v4): `python -m agent.data.ibkr_archive pull --tickers AAPL --interval 1m|5m|15m|1h|1d --from D --to D [--no-rth]`, `status`, `export --ticker T --interval I --csv P`. Backward pagination (1 D / 1 W / 2 W / 1 M / 1 Y blocks, UTC endDateTime, formatDate=2, head timestamp), resumable, idempotent, closed bars only, pacing 50 req / 10 min. IBKR TRADES are split-adjusted, not dividend-adjusted: never mix with Yahoo in one series. `ibkr_fetcher` follows the `yf.download` contract; Sniper replay `--data-source yahoo|ibkr` (default yahoo, unchanged).

### Reader archiver (slice R1, news -> returns study; read only)
`backend/reader/` is independent of `agent/` (no import from it; `tests/test_reader_boundaries.py`) and has no order API. `python -m reader.archiver run|backfill --from D --to D|status|check` (from `backend/`) archives live news losslessly into SQLite WAL `READER_NEWS_DB` (default `backend/data/reader_news.db`, git-ignored): Alpaca News (Benzinga) WebSocket + REST gap backfill on every (re)connect + REST safety poll, and SEC EDGAR 8-K polling (disabled while no user agent). Append-only tables (`news_raw`, `news_revisions`, `connection_events`, `gaps`; triggers abort UPDATE/DELETE), `source_timestamp` vs `receive_timestamp` both UTC, idempotent on `(source, source_id)`. Non-secret config `reader/reader_config.json` (strict pydantic); secrets only from the environment (`ALPACA_API_KEY_ID`, `ALPACA_API_SECRET_KEY`, `READER_EDGAR_USER_AGENT`), scrubbed from logs and event details; a source without credentials reports `disabled` and the others keep running. Unit `deploy/systemd/reader-archiver.service`; VPS setup, gap checks and the daily `check`: `docs/reader/OPERATIONS.md`. Alpaca/EDGAR endpoints and schemas follow the documented API but were not re-read against the official pages (parsers isolated: `parse_alpaca_item`, `parse_edgar_feed`). Tests: `tests/test_reader_*.py` (no network).

### Reader slices R2 + R3 + exploratory trial E0 (history, scorers, first IC; research only, no orders)
Runbook with the exact commands, quotas and the list of what is NOT verified: `docs/reader/R2_R3_E0.md`. Branch `feat/reader-r2-r3`; the draft protocol is untouched; Elfo (`agent/`, `models/allocation|pulse`, protocol v4) is untouched.
- **R2** `python -m reader.history news|universe|prices|coverage|status` (`reader/history/`): REST news loader into the R1 store (origin `historical_rest`: its `receive_timestamp` is the download time, never a latency; store schema v2 migrates a v1 DB in place; `history_progress` makes the load resumable), universe snapshots (current constituents unless a point-in-time CSV is given: always `survivorship_bias: true`), daily OHLCV with Open (ONE price source per database, `yfinance` or `alpaca`, never mixed), Abdi–Ranaldo spread, B.3 filters, coverage with the flags Z1–Z3 (defined by that slice: the design text has no §B.5). `reader/filters.py` (relevance, price-move regex, OSA de-dup) and `reader/timing.py` (A.3 auction assignment).
- **R3** `QuantAgentService.score_headlines` is an **additional mode of the single Gemini service** (additions only, other modes pinned by hash in `tests/test_reader_gemini_mode.py`): REST `generateContent`, key only from `READER_GEMINI_API_KEY` at call time, temperature 0, JSON, retries only transport errors. Model/prompt/limits come from the caller. `reader/scorers.py` (Gemini batches of 25, Loughran–McDonald from a user-provided file, seeded random control, Qwen interface only), `reader/prompts/reader_score_v1.md` (hashed), `reader/score_store.py` (`data/reader_scores.db`, append-only, first record wins, `modelVersion` events), `reader/ratelimit.py` (persisted RPM/RPD). `reader/` may import `services.quant_agent` only in `scorers.py` (lazy; pinned in `tests/test_reader_boundaries.py`).
- **E0** `python -m reader.explore e0 [--plan-only]` and `gemini-probe`: development window only (`research/holdout_guard.py` reads the windows from the draft protocol, fails closed, has no override, counts the exit dates), daily Spearman IC at h = 1 and 5 via `agent.measure_v4`, fixed-seed sample if the Gemini requests exceed two days of quota, one line per evaluation in the append-only `data/research/trials.jsonl` (`research/trial_log.py`, hash chain, label `exploratory`, trial #0). T ≈ 22 sessions ⇒ descriptive.

### Crypto research foundation C0 (simulation / measurement only; public data, no keys, no orders)
`backend/crypto/` (independent of `agent/`, `services/`, `execution/`, `reader/`, and of `models/` except the pure `models.market_making`; `tests/test_crypto_no_orders.py` enforces public-data-only and no order/key strings by AST) + `backend/research/registry.py` (generic append-only, hash-chained JSONL trial registry, default `backend/research/registry_data/trials.jsonl`; `python -m research.registry verify`). Plan, fill rule, holdout, open items: `docs/crypto/CRYPTO_PLAN.md`.
- **Adapters** `crypto/adapters/` (`ExchangeAdapter`, `BinanceAdapter` spot + USDⓈ-M; one pure parser per message type; unknown fields ignored, malformed → `ParseError`); REST via `crypto/http.py` (weight limiter, 429 back-off, 418 abort, GET only). Provenance of what was/was not verified against official docs: docstring of `adapters/binance.py`.
- **Commands** (from `backend/`): `../venv/bin/python -m crypto.scan` (path B opportunity map: spread p25/median/p75 from REST bookTicker, volume, trades/day, required turnover for the target %/day, participation feasibility; **adverse selection NOT included**), `-m crypto.events probe|listings|funding` (path D, bulk history from data.binance.vision, cluster-bootstrap CIs, costs separate), `-m crypto.record run|status|probe-ws` (public websockets → hourly NDJSON.gz under `backend/data/crypto/rec`, gap log, disk-budget guard; USDⓈ-M streams are routed by category — `/public` bookTicker+depth, `/market` aggTrade+markPrice+forceOrder — with SUBSCRIBE messages, one connection per category; `status` lists every requested channel with its message count, 0 included, and warns on a silent one; `probe-ws --usdm SYM… --seconds 30` shows per stream what the live socket delivers; details `docs/crypto/CRYPTO_PLAN.md` §10; with usdm trades being `aggTrade` prints, see C1_THEORY Oss. 2.3-bis). Outputs under `backend/data/crypto/` (git-ignored); every run appends to the registry.
- **Fees** `crypto/fees.json`: all `null` = unknown ⇒ "fee: unknown", excluded from every net figure, never defaulted.
- **Holdout** `crypto/holdout.py` + `holdout_freeze.json`: data from 2026-08-01 on is never read by exploratory code (month filter before download, window check, parsed-timestamp re-check); no confirmatory path in C0.
- **Fill rule for any market-making sim (non-negotiable):** fill only if a real trade prints strictly through our price, never on touch, full fees, explicit latency.

### Crypto C1 — non-stationary market making (path B; theory, estimators, simulator; no orders)
Theory with proofs and status labels (DIMOSTRATO / DERIVATO FORMALMENTE / VERIFICATO NUMERICAMENTE / CONGETTURA): `docs/crypto/C1_THEORY.md` (P&L identity, fill model under the strict rule, GLFT with σ(t), A(t), k(t), imaginary-time adiabatic theorem, adverse selection, feasibility, protocol). Plan and commands: `docs/crypto/CRYPTO_PLAN.md` §8.
- **Pure maths** `backend/models/market_making/` (numpy/scipy only, no I/O; purity enforced by `test_crypto_no_orders.py`): `pnl.py` (exact identity, daily metrics vs buy-and-hold), `fill_model.py` (trade-through rule, sweeps, causal EW local likelihood with `LookAheadError`, bandwidth by predictive likelihood, Hawkes), `quoting.py` (GLFT closed form, exact non-autonomous ODE, θ-form HJB finite differences with a numerical sup, adiabatic zero/first order), `markout.py`, `feasibility.py`, `stats.py` (NW, block bootstrap, BH, MDE), `causal.py`.
- **I/O + CLI** `backend/crypto/mm/` (from `backend/`): `../venv/bin/python -m crypto.mm dates --symbols S…` (archive index only, usable days before the holdout), `-m crypto.mm calibrate --source bulk|rec --symbols S… --from D --to D [--out DIR]` then `-m crypto.mm replay … --calibration-dir DIR [--policies null P0 P1 P2] [--latency-ms 50 200 1000] [--fill-mode through|volume_through|touch]`. Sources stream (constant memory): recorder files (rx clock, gaps) and USDⓈ-M bulk daily `bookTicker` + `trades`/`aggTrades` (columns NOT VERIFIED on the official docs; header-driven, explicit errors), downloaded with `BulkClient.fetch_to_file`. Outputs `calibration.json` (frozen by sha256; replay refuses a modified one or an overlapping window), `report.md`, `daily.csv`, `markout.csv`, `summary.json`; every run appends to the research registry.
- **Holdout / recorded data.** Bulk: the whole window is checked before any download, every row re-checked. Recorded data are all after 2026-08-01: `--source rec` refuses to run without `--rec-split FILE` (proposed frozen split, `crypto/mm/rec_split.py`; no such file exists in the repo — the user decides).
- **Tests** `tests/test_crypto_mm_*.py`; slow benchmarks `RUN_SLOW=1 ../venv/bin/pytest tests/test_crypto_mm_benchmark.py -s` (one synthetic 1.05M-event day, 12 agents: ~80 s, peak ~250 MB).

### Crypto C2 — TradFi perpetuals around an external fair value (path B; theory, recorder, estimators, simulator; no orders)
Theory with proofs and status labels: `docs/crypto/C2_THEORY.md` (state-space fair value X + OU basis B with the perpetual lagging by θ, exact irregular-time Kalman filter in lead time, posterior variance after the close, Hayashi–Yoshida contrast with the HRY 2013 shift, expected markout and predictable variance, P3/P3f, the 1 %/day condition, informed-taker no-quote bound, protocol/MDE). Plan and commands: `docs/crypto/CRYPTO_PLAN.md` §9.
- **Equity recorder** `backend/crypto/record_equity/` (Alpaca stock MARKET DATA only, JSON websocket `v2/iex`): `../venv/bin/python -m crypto.record_equity run [--map FILE | --symbols S…] [--feed iex]` / `status`; files `data/crypto/rec_equity/alpaca/<feed>/{trades,quotes,corr}/<day>/*.ndjson.gz` (rx ns + exchange `exn` ns), same writer, gap log and disk guard as `crypto.record`; run it on the SAME host as the Binance recorder (one clock). Keys `ALPACA_API_KEY_ID` / `ALPACA_API_SECRET_KEY` (environment or `backend/.env`) read only by `credentials.py`; `tests/test_crypto_no_orders.py` pins that exemption, market-data host only, no HTTP client, no trading host/path, data channels only. Free-plan limits (IEX, 30 symbols, 1 connection) and error codes are NOT verified (sandbox could not reach docs.alpaca.markets; the alpaca-py SDK source was read).
- **TradFi map** `backend/crypto/tradfi_map.json` (perpetual → underlying) is compiled by the user; shipped entries are name-based guesses with `confirmed: false`, refused by `fv-calibrate`/`fv-replay` unless confirmed (or `--allow-unconfirmed-map`). Binance TradFi specs NOT verified.
- **Code**: pure `models/market_making/fairvalue.py`; `crypto/mm/session_calendar.py` (NYSE sessions, stdlib), events `UQuote`/`UTrade`/`Mark`, `sources.iter_rec_fv`, policies `P3`/`P3f` in `crypto/mm/policies.py`, `fv_calibrate.py`, `fv_cli.py` (`python -m crypto.mm fv-calibrate|fv-replay … --rec-split FILE`, recorded data only), `synthetic_fv.py`. Registry studies `crypto_mm_c2_calibrate` / `crypto_mm_c2_replay`.
- **Fees**: `crypto/fees.json` now carries Binance USDⓈ-M maker 0.0002 / taker 0.0005 (user-provided); every other entry stays null.
- **Split**: proposed only (`docs/crypto/c2_rec_split.PROPOSED.json`, not read by code); the user commits the real file before any run on recorded data.
- **Tests** `tests/test_crypto_fairvalue.py`, `test_crypto_mm_fv.py`, `test_crypto_record_equity.py` (local websocket server, proxy=None); slow `RUN_SLOW=1 ../venv/bin/pytest tests/test_crypto_mm_fv_benchmark.py -s` (one 6.5-h synthetic session: ~80 s, peak ~175 MB).

### Crypto F1 — funding-extreme as a portfolio strategy (research; simulation / measurement only; no orders)
`backend/crypto/f1/` (same boundaries as C0–C2: public data, independent of `agent/`, `services/`, `execution/`, `reader/` and of `models/` except `models.market_making`, enforced by `tests/test_crypto_no_orders.py`). Study, conventions, verifications and what is NOT verified: `docs/crypto/F1_FUNDING.md`; draft pre-registration `docs/crypto/F1_PROTOCOL.draft.json` (not frozen, nothing run on the holdout; `crypto.f1` has no confirmatory path).
- **Pipeline** (from `backend/`): `../venv/bin/python -m crypto.f1 build|report|portfolio|all` — `build` → `f1_events.csv` (event × pct × tail, horizons 8/24/72 h) + `f1_store.npz` (hourly Open perp/spot + funding) + survivorship; `report` → legs, robustness slices, spread-cost nets, delta-neutral; `portfolio` → daily NAV simulation. Reuses the bulk cache of `crypto.events funding`; only the spot 1 h klines are new downloads. Every stage appends to the research registry (one row per portfolio configuration, label `exploratory`).
- **Modules** (pure unless noted): `carry.py` (`FundingSeries`: real settlements in (entry, exit], second-normalised times, gap flag), `spread.py` (Corwin–Schultz / Abdi–Ranaldo proxies from the 24 closed 1 h bars before the entry), `build.py` (enriched events of one symbol), `robustness.py`, `deltaneutral.py`, `portfolio.py` (hourly accounting, weights NAV/max(n, K), trims, participation cap), `report.py` / `portfolio_report.py` (markdown), `data.py` (I/O: bulk → grids, survivorship, store), `__main__.py`.
- **Archive timestamps and per-symbol errors.** Every reader of data.binance.vision goes through ONE normaliser in `crypto/bulk.py` (`normalize_epoch_ms` for whole files, `EpochNs` for streamed day files; used by `bulk` klines/funding, `crypto/mm/sources` bookTicker/trades/aggTrades and `research/ceiling/sources`): the unit (ms / µs / ns) is recognised per file by magnitude (spot is µs from 2025-01-01, USDⓈ-M stays ms), anything implausible or a file mixing units raises `BulkTimestampError` naming file and value. In `build_all` a data error of one symbol (`BulkError`, off-grid klines, bad/malformed zip) never stops the others: `status = error:<code>` + `stage` + `reason` (perp lost) or `spot_state = error:<code>` + `spot_error` (spot leg lost, perp kept); counts by reason in the log, `meta.json`, `f1_symbols.csv` and `report.md`. Spot klines older than the first perp bar (minus 24 h) are not loaded: the archive has genuine off-grid spot bars in 2018-02 (BTC/ETH/BNB/LTC/NEO: grid shifted by 28 min 15.787 s) that F1 never reads. `HoldoutViolation` is never swallowed. Tests: `tests/test_crypto_bulk_timestamps.py`.
- **Conventions**: an order sent at T acts after the funding snapshot at T (entry-instant settlement excluded, exit-instant included; sub-second jitter of `calc_time` removed — `crypto.events.carry_long` and `funding_symbol_events` use the same normalisation). Costs: perp taker 2×fee + the spread proxy; unknown fees (`fees.json` null) ⇒ no net figure (delta-neutral net needs the spot fee; borrow rate is an explicit parameter, never assumed). Events without a spread proxy / volume are excluded and counted, never filled.
- **`crypto/mm` day completeness** (`SimConfig.day_completeness`, set from `--source`): bulk = daily file read in full ⇒ complete; rec = partial only with a recorded gap or a silence > `--partial-silence-min` (15) at the start/end of the day; default `tail_1s` is the old rule; the Days table shows the reason for every day. `fv-replay` still uses the old rule.
- **Tests**: `tests/test_crypto_f1_*.py` (helpers `tests/crypto_f1_helpers.py`), `tests/test_crypto_mm_day_completeness.py`.

---

### Growth ceiling with transaction costs (research; theory, Lean, estimators, map; simulation / measurement only; no orders)
Question: what is the highest log-growth a causal strategy can reach when the information is `I(X;Y)` and every unit of turnover costs `c`, and how much turnover is NECESSARY to extract a given information? Theory with proofs and status labels (DIMOSTRATO / DIMOSTRATO IN LEAN / DERIVATO FORMALMENTE / VERIFICATO NUMERICAMENTE / CONGETTURA), literature survey (what was read on arXiv and what was not), operational corollary for +1 %/day: `docs/research/CEILING_THEORY.md`. Central result (discrete base case): net growth `= g_0 + J − cT`, ceiling `Γ(c) = max_J [J − c·𝒯(J)]` with the information–turnover function 𝒯, `I − cT_K ≤ Γ ≤ I − cT_K + c²/8`, and not trading is optimal iff `c ≥` the oscillation of every likelihood ratio; the naive "`g* ≤ I − c𝒯(I)`" is false (Oss. 2.6).
- **Lean 4** `research/lean/Ceiling/` (Lean 4.35.0, Mathlib v4.35.0 pinned in `lake-manifest.json`; 8 files, ~1700 lines, **no `sorry`**, `Audit.lean` prints the axioms of every main theorem: `propext, Classical.choice, Quot.sound`). Pinsker is proved from scratch (not in Mathlib at that version). Commands in its README (`lake exe cache get`, `lake build`); `.lake/` is git-ignored. Formalised: §2 of the theory (decomposition, Kelly, 𝒯 monotone/convex, ceiling, bounds, duality, sharp no-trade, pathwise Pinsker–Huber for carried bets); NOT formalised: Thm 2.5(v), Cor. 2.7, Thm 2.8, Thm 2.9(a)–(c), Lemma 2.11, §3–§5.
- **Pure maths** `backend/models/ceiling/` (numpy/scipy only, no I/O; `tests/test_ceiling_boundaries.py`): `discrete.py` (clipped likelihood-ratio rule, Γ(c), information–turnover curve, carried bets), `nonstationary.py` (tracking cost Θ(ε^{2/3}), pooled vs local information), `bounds.py` (one asset: exact finite-support optimum with dual certificate, pointwise threshold, Gaussian form Λ(k), leverage cap, `required_rho`, `verdict`), `mi.py` (KSG on normal scores + Theiler window, Gaussian-copula lower bound, plug-in/Miller–Madow, intervals from contiguous batches, block-shift permutation test, local-in-time, Lepski window, projection refitted in the permutations), `costs.py` (taker = fee + half spread, passive = fee − depth − markout, OHLC proxies, informed adverse selection), `synthetic.py` (known information and costs).
- **Map** `backend/research/ceiling/` — `python -m research.ceiling map --source bulk|rec --symbols S… --from D --to D [--slow-from D --slow-to D] [--rec-split F --underlying SYM]` (from `backend/`) and `plan` (what would be read; no download). Per symbol × horizon (1 s … 1 d) × family (price, book, flow, funding, underlying, all): Î with interval, ĉ, ceiling, verdict ESCLUSO / NON ESCLUSO / NON DETERMINABILE (MDE and the information required reported). One pass over the events into 1-second bars (`bars.py`; missing days, recorder gaps and the tail after the last event are gaps, never stale prices), features and the standardised next-bar label (`features.py`, no look-ahead), per-horizon collectors with a stride (`collect.py`; counts taken before thinning), cells (`cells.py`: KSG on the upper side to exclude, Gaussian copula + permutation test on the lower side to not exclude; flags `scale_only`, `riduzione-sospetta`), I/O (`sources.py`: holdout checked before any read, recorded data need the frozen split). Bulk: events for horizons < 1 h (book only up to 2024-03), hourly klines (taker-buy volume) + funding months for ≥ 1 h. Outputs `report.md`, `map.csv`, `meta.json` under `data/crypto/ceiling/<ts>/` (git-ignored) and one `ceiling_map` line in the research registry. Measured on synthetic data: 3.7 M events, 24 cells, 109 s, 280 MB peak RSS (constant in the number of days). The objective is the COMPOUND log growth `ln 1.01` by default; `--arith-sd/--max-loss` give the arithmetic reading (CEILING_THEORY Oss. 5.7). Cost exclusions assume the Gaussian shape H-G (`--kappa-v`) and, without `--passive-cost-bps SYM=BPS` (measured net passive cost from a C1/C2 replay), concern strategies that pay the taker cost; information exclusions are model-free; NON ESCLUSO is only a necessary condition.
- **Tests** `tests/test_ceiling_{discrete,bounds,nonstationary,mi,costs,synthetic,map,boundaries}.py`; slow ones (`RUN_SLOW=1`): 300-replication coverage table of the intervals (`test_ceiling_mi.py`), throughput/memory of the map (`test_ceiling_map.py`).

### Discovery frontier (research; theory, Lean, pure maths, test specifications; no data test run, no orders)
Follows the growth ceiling. Question: what is an edge worth to someone who must first find it among `K` candidates, prove it with `T` days of dependent data, learn it while paying costs, and execute it on another instrument? Theory with proofs, status labels, literature survey (what was read and what was not), adversarial self-checks, falsifiable predictions and executable test specifications for `explore_v1`: `docs/research/DISCOVERY_FRONTIER.md`. One currency (nats): the frictionless oracle's log-wealth is the log-likelihood ratio against "no edge"; growth of any learner and errors of any test are bounded by the same learnable information `D = G − I(θ; data)`; with `K` orthogonal candidates `D ≈ E(ℓ − log K)^+`; with a cost per bet equal to the fraction `κ` of the gross edge, nothing is traded before the log-likelihood ratio reaches `log K + logit κ − logit p0`; carry does not transfer between instruments, price information transfers with `η²_B = ρ² η²_F`.
- **Pure maths** `backend/models/frontier/` (numpy/scipy only, no I/O; `tests/test_frontier_boundaries.py`): `evidence.py` (information budget, testing lower bounds, Gaussian `required_information` / `power` / `min_provable_sharpe`, deflated-Sharpe benchmark, breadth `tr(R⁻¹R_z)`, design effect, `design_gate`), `needle.py` (Thm 3.1 bounds, Gaussian closed forms, lottery family, Monte Carlo), `learning.py` (Bayesian learner with a cost per bet: dead zone, tuition, false-discovery loss, first-trade laws, `K` candidates, unknown sign, decaying edge, discrete simulators), `transfer.py` (exact decomposition, factor transfer, synthetic two-leg market).
- **Lean 4** `research/lean/Ceiling/Ceiling/Discovery.lean` (same project and pins as the ceiling; no `sorry`; `Audit.lean` prints the axioms): `discovery_frontier`, `growth_le_kl`, `kl_mix_identity`, `learnable_ge_uniform`, `needle_upper_core`, `bretagnolle_huber`, `test_error_ge_exp`, `kl_ge_binary_test`, `null_prob_le_of_lr_ge`, `needle_threshold`, `soft_threshold_bound`. NOT formalised: the Gaussian bounds, the Green-function integrals, the first-passage laws, §5–§7.
- **Tables and calibration** `docs/research/frontier/`: `make_tables.py` → `tables.txt` (synthetic, fixed seeds; `cd backend && PYTHONPATH=. python ../docs/research/frontier/make_tables.py`); `calibration_discovery_{markets,events,basis}.py` + JSON (discovery window only, ancillary magnitudes only — volatility, correlation, perp–spot basis, event counts and clustering; **no post-event return was read**). The calibration scripts read the dataset only through `research.datakit.loader` (next section; `DATAKIT_ROOT` = the `explore_v1` folder).
- **Bridge to data** (§8 of the document): predictions P1–P5 and specifications S1–S5; S1 (paired perp/spot decomposition of the F1 events, market-hedged spot endpoint) is the one to run first. None was executed here; validation needs a frozen registry trial and the a-priori gate `evidence.design_gate`.
- **Tests** `tests/test_frontier_{evidence,needle,learning,transfer,boundaries}.py` (76 tests, about 45 s, synthetic only).

### Datakit — frozen exploratory dataset `explore_v1` (mechanical export; public data; no returns, no strategies)
`backend/research/datakit/` (`layout.py` constants, `export.py` writer, `loader.py` the ONLY reader), tests `tests/test_datakit.py`, extra `backend/requirements-datakit.txt` (pyarrow; the tests skip without it). Notes, decisions and what is not verified: `docs/datakit/EXPLORE_V1.md`.
- **Export** (from `backend/`): `../venv/bin/python -m research.datakit.export --phase A|B|all` — USDⓈ-M USDT perpetuals of data.binance.vision with ≥ 4320 hourly klines in 2020-01-01 ≤ t < 2026-08-01, delisted included: 1h perp klines (12 columns), 1h spot twin klines, fundingRate with the interval (phase A); open interest / long-short metrics aggregated to 1 h for the top 60 by discovery-period median daily quote volume (phase B, only if A is closed). Parquet zstd, float64, split by symbol and year (< 90 MB), `universe.csv`, `MANIFEST.json` (sha256, rows, first/last ts, source keys, gaps, duplicates, discards with reason). Output `backend/data/datakit/out/explore_v1` (git-ignored), delivered to the `quantdesk-data` repo as `explore_v1/` (never overwritten; a new version is a new folder). Resumable; download failures are retried, never recorded as discards.
- **Holdout.** Nothing dated on/after 2026-08-01 is downloaded (monthly ≤ 2026-07, daily < 2026-08-01, decided before any request) or read; `HoldoutViolation` (`crypto/holdout.py`) is never caught. Timestamps only through `crypto.bulk.normalize_epoch_ms`.
- **Loader.** `research.datakit.loader.load(kind, symbols=None, period="discovery", trial_id=None)`; kinds `klines_perp|klines_spot|funding|metrics|universe`. `discovery` = 2020 ≤ t < 2025; `validation` = 2025-01-01 ≤ t < 2026-08-01 only with the `entry_hash` of a registry entry whose `config` has `"frozen": true` (typed errors `ValidationTrialRequired` / `ValidationTrialInvalid`); every validation access is appended to `research/registry.py` (study `datakit_validation_access`) before any row is returned. Files are verified against the manifest sha256 (`IntegrityError`).

### Hyperliquid mark-price bracket — `research/datakit/hyperliquid_archive/` (dataset `quantdesk-data/hl_mark_bracket_v1`; research only, no orders)
Deterministic reconstruction of the Hyperliquid MARK price bracket for the H5 book (Track B) from public data dated BEFORE the validation start 2026-01-01 (line 1 of `docs/research/track_b_hl_01/registry.jsonl`). Run from `backend/`: `python -m research.datakit.hyperliquid_archive.{fetch,ingest,derive,h5_days}`; step-by-step in Italian in its `README.md`; no verdict on H5 is expressed there.
- **Guard.** `guard.assert_pre_validation_timestamp(ts_ms)` (limit read from registry line 1, `ValidationStartMismatch` if it is not 2026-01-01; no flag, no env var) is called before every request, at every parse and in the loader; `PreValidationViolation` is a `HoldoutViolation` and is never caught (AST test). The package never reads a parquet: derived data go through `research.datakit.loader.load_hl_archive` / `load_registered_table` (the single-reader test `tests/test_datakit.py::test_loader_is_the_only_reader...` still fails on `main` for 9 older files — see the PR; `tests/test_hl_archive_boundaries.py` pins that this package adds none).
- **Sources.** HL `info` (`hl_client.py`: documented weights, budget 1000/1200 per minute, ≥ 1.15 s spacing, 429 back-off with seeded jitter, the one `.post(` of the package); Binance Vision klines + index + mark 1m, OKX `history-candles`, Bybit MT4 monthly 1m (stamped UTC+3, converted). Raw data under `backend/data/crypto/hyperliquid_archive/raw` (git-ignored, resumable); `h5_days.csv` = the 2724 registered (coin, day) H5 positions.
- **Maths** (`markmath.py`, `grid.py`; pure): mark = median(C1, C2, C3); C1/C2 are unobservable at 1 minute, so four scenarios oriented for longs, ordered `mark_pess_bar ≤ mark_pess_sync ≤ mark_mid ≤ mark_opt`; the `premium` of `fundingHistory` is an HOURLY AVERAGE used only as an integral constraint (never `perp/(1+premium)`); EMA with α(Δt)=1−e^{−Δt/150}; C3 = weighted median of Binance 3 / OKX 2 / Bybit 2 renormalised over the sources present (Gate, MEXC absent); carry at most 3 minutes with the nested flags `valid_g0 ⊆ valid_g1 ⊆ valid_g3`.
- **Tests** `tests/test_hl_archive_{guard,client,symbols,markmath,grid,derive,ingest,boundaries}.py` (offline; a loopback mock server for 429).

### Research direction (decision of 2026-11-13; no code in `backend/`)
`docs/research/DIRECTION.md`: the directions considered, the one chosen, the ones discarded, the plan and the full prompt for the next session. Quick checks on real data (scripts, outputs and their own hash-chained registry `registry_direction.jsonl`) are in `docs/research/direction/`; nothing dated on or after 2026-08-01 is parsed (public endpoints without a date filter are cut at read time).
- **F1 is closed as a route to +1 %/day**: on `explore_v1` discovery the carry is priced (the more negative the funding, the lower the next-24 h price, slope about −1); hedged gross +0.57 % per event (t = 2.3) only for the own-quantile definition; Kelly bound of the daily book 0.14 %/day at zero cost.
- **Access (secondary sources, to be confirmed on the user's account)**: Binance stopped EEA services on 2026-07-01; MiFID-regulated perpetuals exist for EEA retail clients (Kraken, OKX X-Perps, Coinbase); ESMA's statement of 2026-02-24 (perpetuals as CFDs, 2:1 on crypto) is an open regulatory risk.
- **Chosen**: hedged passive liquidity provision on the thin perpetuals of Kraken Futures, with the venue-specific funding as income (hourly funding = average premium / 8, so a premium inside a wide spread becomes ~1 %/day). Measured: median |funding| 0.62 %/day for perps trading 1e3–1e4 USD/day, daily autocorrelation 0.4–0.55, median correlation 0.2 with the same coin's funding on Hyperliquid, +0.66 % of funding differential per 3-day trade on 32 coins (one pre-declared rule, funding only); crossing the spread costs 0.13–0.53 % per side, so the taker version is a mirage. The passive version was measured on Kraken's public historical prints in the next section (`backend/crypto/thinbook/`): **closed** (gate G3 failed; the funding is the price of adverse selection).

### Research direction 2 (decision of 2026-11-14; no code in `backend/`)
`docs/research/DIRECTION_2.md`: second direction after the thinbook closure — directions considered and discarded (prediction markets excluded: Polymarket and Kalshi blacklisted by ADM since 2026-07-27), the chosen one, the plan with gates and the full prompt for the next session. Quick checks, outputs and their own hash-chained registry `registry_direction2.jsonl` are in `docs/research/direction_2/` (Binance data 2022–2024 only; nothing dated on or after 2026-08-01 read).
- **Mechanism (forced vs informed flow):** on liquid Binance USDⓈ-M perpetuals a large 5-minute move with a collapsing open interest (positions closed) reverts more than one with a rising open interest (positions opened): F > S in 64/64 pre-registered cells, primary F − S = +0.090 % [+0.026, +0.156]; but the primary form is +0.057 % per event, below a taker round trip (rule K1 failed).
- **Chosen (A′, post hoc, to be confirmed first):** buy liquidation crashes (≥ 4 % in 15 minutes with open interest falling) on liquid perps, taker on Kraken Futures; in sample +0.90 % per cascade-bar after 4 h (t = 3.4, 0.27 cascades/day). The next session starts with a one-shot confirmatory test on untouched data (Binance 2021-06 → 2021-12 and 2025-01 → 2026-07); if it fails the direction is closed.
- Verified: Kraken Futures `analytics/<S>/liquidation-volume` (5 min) = sum of the quantities (coins) of the `Liquidation` + `PartialLiquidation` taker prints, bucket stamped by its open.

### Research direction 3 (decision of 2026-11-16; no code in `backend/`)
`docs/research/DIRECTION_3.md`: third direction after the forced-flow closure — eight quick checks (each pre-registered before its data; scripts, outputs, the announcement tables and their own hash-chained registry `registry_direction3.jsonl`, 15 lines, in `docs/research/direction_3/`), the directions considered and discarded, the chosen one, the plan with gates and the full prompt for the next session (written for Opus 5.5 with Sonnet subagents). Nothing dated on or after 2026-08-01 read (announcement rows and Kraken funding rows past the cut-off are dropped in the parser and only counted).
- **Seven nulls.** TradFi (stock / ETF) perpetuals, Kraken vs Binance, Feb–Jul 2026: cross-venue convergence gross +0.085 % per trade vs 0.20 % cost (KQ1); the off-hours perpetual is an unbiased forecast of the reopening (slope 1.03 [0.92, 1.14], KQ2); no end-of-day continuation (KQ3); **the makers of Kraken's TradFi perpetuals earn 0.0 bp [−1.9, +2.3] against the external price** (market orders pay 21 bp and liquidations 49 bp, IoC takers take 8 bp back; KQ4), so "C2 on an operating venue" is closed too; deep quotes < 1 USD/day (KQ6). Cross-sectional hourly reversal on `explore_v1` discovery: Sharpe 1.6 at ZERO cost, negative from 1 bp (KQ5). Launch of a new Binance perpetual as a scheduled event: nothing after the first minute (KQ7).
- **One non-zero number (KQ8, passes narrowly).** When Binance announces a new perpetual for a coin that already has spot (103 events, announcements before 2023-12-20), spot rises +5.9 % in five minutes; the move happens 1–3 s after `releaseDate`. Buying at the HIGH of the 1-second bar that opens 3 s after and selling at the LOW after 300 s: +0.99 % gross per event [+0.21, +1.77] (2023: +1.08 % [+0.04, +2.11]); zero at 30 s. Lottery-like: 74 % of the total from 5 days.
- **Chosen:** reaction to listing announcements with a few-seconds program. The announcements from 2024-01-01 to 2026-07-31 were NOT looked at (event list fixed from titles and archive file names only: `confirmation_events_metadata.csv`): the next session starts with a one-shot confirmation there (FL ∪ SL, 86 events; power about one in two for a true 1 % effect); if it fails the direction is closed and §9 recommends changing the question rather than a sixth direction. Open practical risks: the public announcement list is CloudFront-cached (responses up to 44 s old seen), and only 11 of 122 events have a Kraken perpetual.

### Research: which advantage is buildable (2026-11-17; no code in `backend/` except one test)
`docs/research/ADVANTAGES.md`: speed, cost, information and other categories (balance sheet, smallness, rule anomalies, subsidies, access, horizon), each with concrete forms for this user, cost to build, upper bound on net return, falsifying measurement and verdict; the grid hours × budget × capital; what is not verified. Unifying statement (Prop. 1, identity under free entry): net rent = gap to the marginal competitor in speed/information + gap in cost, times accessible capacity, minus fixed costs.
- **Verdicts:** speed (announcements: a ≤ 3 s channel is inaccessible, venue coverage ≈ 0.1 ⇒ ≤ 0.04 %/day; races: 0), cost (fee floor vs speed handicap: Lighter standard 0/0 with 300 ms; ≤ 0 on Kraken/Hyperliquid), information (measured zero for market data; text/news = Reader E0, not determinable): **not buildable**. Only positive buildable return: funding carry on BTC/ETH, ≈ 0.03 %/day gross on capital at 2:1. +1 %/day: no cell of the grid.
- **Sources** (`docs/research/advantages/sources/*.md`): every external fact with URL, quote and VERIFIED / NOT VERIFIED (ESMA statement 2026-02-24 on perps as CFDs and the 2:1 crypto cap, Italian tax 33 % spot / 26 % derivatives, Kraken/Hyperliquid/Lighter/OKX fees, API limits, VPS/data prices).
- **Measurement** (exploratory, pre-registered, own registry `docs/research/advantages/registry_advantages.jsonl`, 2 lines): `carry_magnitude.py` (explore_v1 discovery funding only via the datakit loader): BTC 0.039 %/day, ETH 0.048, equal-weight 0.038. `bounds.py`: arithmetic of every bound (no data).
- **User script:** `docs/research/advantages/latency_probe.py` (stdlib only; public endpoints; SNTP offset, TCP/TLS/TTFB per venue host, public trade-stream lag quantiles; timing metadata only, never prices; `run [--quick] [--label] [--out]`, `targets`); tests `backend/tests/test_advantages_latency_probe.py` (18, offline).

### Crypto annreact — reaction to Binance listing announcements, one-shot confirmation C1 (research; measurement only; no orders)
`backend/crypto/annreact/` (same boundaries as forcedflow: public data, GET / HEAD only on data.binance.vision, no import from `agent/`, `services/`, `execution/`, `reader/`, `models/`, `crypto.thinbook`, `crypto.forcedflow`; `tests/test_crypto_no_orders.py`, `tests/test_crypto_annreact.py`, `tests/test_crypto_annwatch.py`). Report, numbers, deflation checks, what is NOT verified: `docs/crypto/ANNOUNCEMENTS.md`; follows `docs/research/DIRECTION_3.md` §6. Registry (own hash chain, committed): `docs/crypto/annreact/registry_annreact.jsonl` — line 1 pre-registration (pushed before any confirmation price), 2 E0, 3 amendment 1 (before C1), 4 E0 (passes), 5–6 `C1.start` / `C1` (confirmatory), 7 G2, 8–11 post-hoc diagnostics. Results: `docs/crypto/annreact/results/`.
- **Outcome (2026-11-16): C1 passes at exchange timestamps; not shown to be tradeable by the user.** Rule R_ann (entry at the HIGH of the first traded 1-second bar in [s0+3, s0+8) s, exit at the LOW of the first bar in [s0+300, s0+305) s; FL ∪ SL, 85 events with an outcome of 86, 73 days, announcements 2024-01-01 … 2026-07-31): mean **+3.74 %** per event, one-sided 95 % lower bound +1.62 % (SE 1.28 %, t = 2.92); FL +3.39 %, SL +4.39 %. A lottery: median −0.80 %, ten events make 96 % of the total; 2024 +2.26 %, 2025 +8.30 %, **2026 −1.06 %** (13 events). G2 (1000 USDT, one position at a time, cost 0.20 %): +0.25 %/day compound at f = 1 (max drawdown 28 %), at Binance prices. Post hoc (declared): only 4 of 85 entries precede the market's own reaction; taker side is not the issue (+3.58 % with right-side prints); but the 5-second worst right-side print rule (rule G1 of DIRECTION_3) gives **+1.21 % [−0.76, +3.20]** (2026: −2.93 %): each second of entry-time uncertainty costs about 0.5 %, at 30 s the capture is zero. Report-only families: AD −0.30 %; DL (delistings, short side) +9.77 % at 3 s and +6.56 % [+4.05, +8.64] at 30 s on 22–23 days (a lead, first look, no shortable venue identified).
- **Not run** (declared in the pre-registration, 80-minute session): H2 entry filter, G1 Kraken execution, second-model audit. **`annwatch`** (`crypto/annreact/annwatch.py`; one live probe on 2026-11-17, ANNOUNCEMENTS.md §11.2): `python -m crypto.annreact.annwatch run [--interval 5.0] [--out DIR]` / `summary` / `probe [--seconds 120]` — polls the public announcement list (GET; only `pageSize` ∈ {1, 2, 3, 5, 10, 15, 20, 50} is accepted, others → 400; each value is a CloudFront copy living ~120 s; ~120 requests in 2 min → 429), asking each turn for the key whose copy expires first; baseline with pageSize 50, an old article scrolling into a page is not new; appends one JSON line per NEW announcement (local first-seen time, `releaseDate`, latency, family label, `age` / `x-cache`; no title, no price) to `backend/data/crypto/annwatch/annwatch.jsonl` (git-ignored); waits 60 s / 120 s after a 403/418/429, stops at the third in a row or after five 400; `summary` gives the latency quantiles, the CDN age share and the verdict (p90 ≤ 5 s to go on, > 30 s closed). Derived (not field-measured): with 8 keys × 120 s TTL no polling schedule reaches p90 ≤ 5 s (floor: mean 7.5 s, p90 13.5 s; simulation `docs/crypto/annreact/annwatch_cdn_sim.py`). Post-delivery check of the ten events that make 96 % of C1 (`docs/crypto/annreact/posthoc_top10.py`): none was listed at t0 on Kraken perpetuals, Hyperliquid or OKX EEA (instrument metadata only); the four perpetual ones entered at the +15 % price band. Next step: the user runs it for 4–8 weeks before anything else; `docs/crypto/annreact/FINAL_PROTOCOL.draft.json` is a DRAFT of a forward paper-trading verification (never run; the holdout since 2026-08-01 is untouched and too small: about 65 events are needed).
- **Modules.** Pure: `rules.py` (THE pre-registration, `AMENDMENT_1`, gates), `capture.py` (1-second bars from prints, `first_bar`, `capture`), `stats.py` (day-cluster bootstrap identical to the exploration one, `gate_c1`), `parsers.py` (aggTrades zip, units via `crypto.bulk`), `portfolio.py` (G2). I/O: `data.py` (daily files around each event, `.CHECKSUM` verified, cut at read to [t0 − 180 s, t0 + 20 min), no file of 2026-08-01 or later requested, `HoldoutViolation` never caught), `study.py` (gates: `confirm` is one-shot and checks the pinned events hash and E0), `__main__.py`.
- **CLI** (from `backend/`): `python -m crypto.annreact prereg|fetch explore|primary|AD,DL|equiv|confirm|portfolio|posthoc|posthoc-onset|posthoc-sides|posthoc-split|report`. Per-event bars under `backend/data/crypto/annreact/` (git-ignored). Sandbox needs `pip install scipy httpx pyarrow pytest`.
- **Conventions verified.** Spot `1s` klines == 1-second bars built from spot aggTrades (E0b, after cutting the window by the label of the second); archive `is_buyer_maker` true = the taker sold; USDⓈ-M perpetuals often jump to about +15 % in the first seconds (price band).

### Crypto forced flow — liquidation crashes, confirmation then pessimistic Kraken execution (research; simulation / measurement only; no orders)
`backend/crypto/forcedflow/` (same boundaries as C0–thinbook: public data, GET only, no import from `agent/`, `services/`, `execution/`, `reader/`, `crypto.thinbook` or `models/`; `tests/test_crypto_no_orders.py` and `tests/test_crypto_forcedflow_boundaries.py`). Study, rules, audit, results: `docs/crypto/FORCED_FLOW.md`; follows `docs/research/DIRECTION_2.md` §6. Registry (own hash chain, committed): `docs/crypto/forcedflow/registry_forcedflow.jsonl` — line 1 pre-registration (pushed before any confirmation download), line 2 amendment 1 (audit fixes + sha256 of the event set, before C1), lines 3–4 `C1.start` / `C1` (confirmatory). Results: `docs/crypto/forcedflow/results/c1_confirm.json`.
- **Outcome (2026-11-14): direction A′ closed at C1.** Rule R★ (r15 ≤ −4 %, z15 ≤ −4, zOI15 ≤ −2 with V1's declustering) on the 40 primary perps, Binance 2021-06…12 + 2025-01…2026-07: mean per event-bar (entry 5 min after, exit 4 h) **−0.04 %** (87 bars, SE 0.51 %, 90 % CI [−0.92, +0.79]; in sample +0.90 %); all four C1 conditions fail; pre-registered label "not confirmed (power)" (MDE 1.28 %). Broad universe 2025–26 +0.21 % [−0.29, +0.68] gross (578 bars). G1–G3 not evaluated (stop rule). Coverage: Binance 5-minute `metrics` exist only from 2021-12-01 for 39 of 40 symbols.
- **Modules.** Pure: `rules.py` (THE pre-registration + `AMENDMENT_1`), `events.py` (port of V1 `events_for_symbol`, equivalence test on a 2022-06 fixture `tests/fixtures/forcedflow/v1_equiv_2022_06.parquet`), `stats.py` (day-cluster bootstrap per event-bar, best-days removal, MDE, Newey–West), `execution.py` (G1 trade-candle price; G2 worst eligible print in [T_dec+L, +60 s] with the amendment-1 size rule: ≥ N USD of taker-side prints, Assignment/Unwind excluded, 30-min exit fallback), `portfolio.py` (G3: 1000 USDT, f × NAV over ≤ 3 coins, 5 × NAV cap, IM max(tier, 10 %), MM = IM/2, liquidation at the worst minute price + penalty), `parsers_binance.py`, `parsers_kraken.py`. I/O: `binance.py` (data.binance.vision metrics + 5m klines, .CHECKSUM, cut at parse), `kraken.py` (GET-only `futures.kraken.com`: 1m trade/mark candles, executions in event windows, analytics, funding, instruments; `KrakenStore`), `export_ffkraken.py`, `study.py` (gates; each step refuses unless the previous gate passed; `confirm` is one-shot and checks the pinned event-set hash).
- **CLI** (from `backend/`): `python -m crypto.forcedflow fetch|events|confirm|transfer|replay|portfolio|all`; `python -m crypto.forcedflow.binance download --universe primary|broad | status`; `python -m crypto.forcedflow.kraken meta|events --events-csv F|labelcheck|status`. Caches under `backend/data/crypto/forcedflow/` (git-ignored).
- **Verified conventions.** Kraken `liquidation-volume` 5-minute bucket = sum of the quantities of Liquidation + PartialLiquidation taker prints, labelled by its OPEN (5 random days, 1440/1440); Kraken 1-minute trade candles include volume-0 placeholders (dropped); Kraken public funding history starts 2025-11-11 23:00 UTC.
- **Datasets** in `quantdesk-data`: `ffkraken_v1/` (Kraken data around the 2025–26 events, original windows) and `ffkraken_v2/` (with the amendment-1 windows); frozen, MANIFEST with sha256. No Kraken number entered a result.
- **Tests** `tests/test_crypto_forcedflow_{events,replay,study,binance,kraken,boundaries}.py` (no network; sentinel rows, truncation invariance of the events, hand-built round trip and liquidation to the cent, size rule).

### Crypto thinbook — funding of thin Kraken perpetuals hedged on Hyperliquid (research; simulation / measurement only; no orders)
`backend/crypto/thinbook/` (same boundaries as C0–F1: public data, independent of `agent/`, `services/`, `execution/`, `reader/` and of `models/` except `models.market_making`; enforced by `tests/test_crypto_no_orders.py` and `tests/test_crypto_thinbook_boundaries.py`). Study, pre-registered rules, results, audit and what is NOT verified: `docs/crypto/THINBOOK.md`. Registry of this study (own hash chain, committed): `docs/crypto/thinbook/registry_thinbook.jsonl` — line 1 is the pre-registration (written before any print was downloaded), lines 2–3 the two amendments (before any result), then one row per evaluated configuration and the post-hoc diagnosis (27 rows). Result files: `docs/crypto/thinbook/results/`.
- **Question / outcome.** A passive quote on the side that receives the Kraken − Hyperliquid funding differential, hedged fill by fill on the same coin: net % per day on 1000 USDT in the pessimistic case. **Result (2026-11-14, exploratory window only): direction closed.** G1 passes (+0.44 %/day held on 65 perpetuals), G2 passes formally in the 6 cells (+0.34…+0.42 % per round trip), **G3 fails** (+0.095 ± 0.016 %/day on capital at leverage 5 with the pre-selected cell δ = 0.05 % / 100 USD, threshold 0.10 %; no liquidation; +0.20 % with 250 USD, reported only). Post-hoc diagnosis (declared as such): outside the "degenerate" hours (Kraken rate ≥ 0.1 %/h with sign opposite to the mark premium, ~0.3 % of symbol-hours, half of them BRETT) the net per round trip is +0.03 % [−0.07, +0.15]: funding (+0.59 %) is the price of adverse selection (−0.50 %) plus the hedge (−0.19 %); 94 % of the net comes from 159 round trips in those hours, entered through phantom-arbitrageur fills (87 % of the entry notional) that real prints do not support. Whether a position can be opened there at the Kraken book is NOT determinable without order-book data. No final-verification protocol was drafted; phase 5 was not run.
- **Pipeline** (from `backend/`): `../venv/bin/python -m crypto.thinbook fetch --stage meta|funding|daily|candles|hl|prints|all` (public GET on `futures.kraken.com`; Hyperliquid `/info` is read-only but uses POST: the ONE allowed `.post(` of the `crypto` tree is `net.hyperliquid_info`, with a whitelist of read-only `type`s pinned in `test_crypto_no_orders.py`), `map` (universe + carry map, gate G1), `replay [--sensitivities --delta D --size S]` (the 6 cells δ × size on the real prints, gate G2), `portfolio --delta D --size S [--sensitivities]` (two-venue NAV at leverage 2/3/5, gate G3), `all` (stops at a failed gate). Outputs under `backend/data/crypto/thinbook/` (git-ignored).
- **Holdout.** Window 2025-11-11 ≤ t < 2026-08-01. The endpoints have no reliable date filter: every parser (`parsers.py`, pure) drops rows ≥ the cut-off inside its loop, before they enter an array, and only counts them; every store loader re-checks (`HoldoutViolation` is never caught). No order book or current ticker is ever requested.
- **Modules.** Pure: `rules.py` (THE pre-registration: every constant of universe, signal, quoting, fill, phantom arbitrageur, hedge, funding, exit, portfolio, gates), `universe.py`, `panel.py` (hour/minute grids, causal signal), `fills.py` (the fill rule as state-independent candidate events), `replay.py` (state machine FLAT/OPEN/EXIT on the hour, P&L identity, funding of both legs, two-venue portfolio with margins, liquidation, transfers), `carry.py`, `analysis.py`, `stats.py`. I/O: `net.py`, `parsers.py` (pure), `store.py`, `fetch.py`, `fetch_cli.py`, `export.py`, `data.py`, `__main__.py`.
- **Conventions** (verified on data, see THINBOOK §3): Kraken chart candle `time` = open; the Kraken rate stamped T is the mean premium of [T−1h, T) / 8, known at T and applied to [T, T+1h) (timing A; B is a sensitivity); absolute rate = relative × index; Hyperliquid row stamped T is paid at T, `fundingRate = (premium + clip(0.01 % − premium, ±0.05 %)) / 8`. Executions whose maker type is not `Post`/`Limit` (`Assignment`, `Unwind`) are not book prints and fill nothing.
- **Fill rule** (project rule, volume variant): a resting order is filled only by real prints STRICTLY through its price, for the print's quantity, at our price, after a latency; plus the phantom arbitrageur (index beyond the quote by > 0.10 % ⇒ full fill) and a hedge at the worst index of the fill minute. Never on touch. **Known flaw (THINBOOK §5.4):** the phantom rule looks at the index only, so it grants fills when the perpetual trades far from the index on the other side of our quote; any reuse must condition it on the venue's own market.
- **Dataset** `thinbook_v1/` in `quantdesk-data` (frozen, never overwritten; `MANIFEST.json` with sha256/rows/first-last ts): Kraken instruments, hourly funding of every perpetual, 1 d trade candles, 1 m index and mark candles and every public execution of the 66 candidates, Hyperliquid funding and 1 h / 4 h candles. `python -m crypto.thinbook` reads it through `store.py` (root `backend/data/crypto/thinbook/v1`, or `--root`).
- **Tests** `tests/test_crypto_thinbook_{data,replay,boundaries}.py` (no network; a hand-built round trip to 1e-9, strict fill rule and latency, truncation-invariance = no look-ahead, portfolio accounting, audit fixes).

### ETF scanner, multi-venue (Steps 1–3; research, simulated signals, no orders)
`backend/etf_scanner/` (new package; imports `services.intraday_bars`, `agent.data.market_cache`, `agent.sniper.levels`,
`services.ticker_lookup`, `research.*` read-only; modifies none of them). Venues `.DE` XETRA, `.MI` Borsa Italiana,
`.L` LSE (GBX/GBP/USD from the catalogue), `.PA`/`.AS` Euronext, NYSE/NASDAQ (no suffix) on exchange_calendars
(`backend/requirements-etf.txt`; XETRA/MIL are CLOSED on Dec 24/31). `MultiVenueYahooSource` (a `BarSource`): daily
adjusted / raw with dividends, 5m/15m on the venue session with `minutes_to_close`. Catalogue
`etf_scanner/data/etf_catalogue.csv` (98 listings / 72 funds after the ISIN de-dup, ISIN-checked), `universe.build_universe` (leveraged filter,
quote-type check with cache `backend/data/etf_scanner/`, ISIN and exposure de-dup). `signals.py`: trend metrics and the
k-session sharp-drop rules (dividend-corrected, EWMA-σ). Study: pre-registered daily rebound calibration
(`python -m etf_scanner.study_daily prereg|amend|freeze|run`, registry `docs/research/etf_rebound/registry.jsonl`,
holdout guard with explicit windows, cutoff 2026-08-01): **null** (`docs/research/ETF_REBOUND_CALIBRATION.md`);
panels `quantdesk-data/etf_rebound_v1/`. Progress: `docs/etf_scanner/PROGRESS.md`. Tests `tests/test_etf_scanner_*.py`.
- **Step 2.** `bars.py` data-quality guard (flat O=H=L=C / zero-volume bars blanked on daily, dropped on intraday;
  same-ISIN close coherence ±1.5 %; on by default in `MultiVenueYahooSource`, opt-in in the normalisers so the frozen
  panels stay reproducible). `hitting.py` (pure first passage of `P_tp = E·(1+δ)`: gap → fill at the open, touch →
  P_tp, invalid bar → censored, conservative MAE). Study `python -m etf_scanner.study_hitting_time prereg|amend|run`
  (rules `study_rules.HT_*`, own registry `docs/research/etf_hitting_time/registry.jsonl`, frozen etf_rebound_v1
  panels, last exit ≤ 2026-07-31): **null** — UCITS k=3, δ=0.5 %: 93.8 % filled within 20 sessions vs 90.8 % baseline,
  policy +0.10 % [−0.71; +0.75] gross, −0.40 % at 50 bp (`docs/research/ETF_HITTING_TIME_CALIBRATION.md`).
  Live tools (informative, paper only): `preclose_scanner.py` (T−25..T−5 per venue with exchange_calendars half
  days/DST, provisional dd_k ≥ 4 %, regular trend at t−k, near the session low, target price·1.005), `storage.py`
  (SQLite `backend/data/etf_scanner.db`, env `ETF_SCANNER_DB`, git-ignored: `monthly_history`,
  `intraday_bars_archive`, `scanner_signals` PRE_CLOSE_TRIGGERED → TP_FILLED | EXPIRED | CENSORED, append-only
  `signal_events`), `runner.py` (`python -m backend.etf_scanner.runner scan|loop|track|record|monthly|export-monthly|
  signals|status`; notifiers stdout/JSONL/opt-in Gmail via `EMAIL_*`, no import from `automation/` or `alerts/`).
  The live tools read post-2026-08-01 data by construction: any study on what they store needs its own prereg.
- **Step 3.** Exit levels `P_peak` (max of the k sessions before the drop), `P_entry` (pre-close price),
  `P_tp = P_peak·(1−0.005)`, `P_sl = P_entry·(1−0.01)` (`hitting.barrier_levels`); `hitting.double_barrier` /
  `double_barrier_path` (gap decides at the open; a bar touching both = SL conservative + optimistic column;
  `stop_mode="close"` = Close ≤ P_sl, exit at the close; censoring; dividends). `scanner_signals` schema 2
  (`PRAGMA user_version`; a schema-0 table is renamed `scanner_signals_v1`), states PRE_CLOSE_TRIGGERED → TP_FILLED |
  SL_HIT | EXPIRED | CENSORED; the runner's `target price·1.005` is gone. In-sample map
  `explore_rebound_drivers.py` (study `etf_peak_recovery`, own registry `docs/research/etf_peak_recovery/`, 1728 rows,
  no pass/fail, K cumulative 1835; report `docs/research/ETF_PEAK_RECOVERY_EXPLORATION.md`; one-shot, refused once
  the hashed code/catalogue change). Catalogue expanded (defense, small caps, EM, sector UCITS; US benchmarks ITA,
  XBI, KRE, XOP, IJR, VWO, FXI, IGV; ZPRR.DE left out because IWM holds the Russell 2000 key). API (read only,
  SQLite `mode=ro` via `etf_scanner/query.py`, fixed disclaimer, no NaN): `GET /api/etf-scanner/{status,signals,
  outcomes,monthly[?format=csv],universe}` (`routes/etf_scanner.py`, smoke room `etf-scanner`). Frontend
  `/etf-scanner` → `pages/quant/EtfScannerPage.jsx` (NAV_ITEMS `etf-scanner`, FASE 4 / Sintesi & Segnali), helpers
  `lib/etfScanner.js`, fixture `lib/__fixtures__/etfScannerPayload.js`, test ids `constants/testIds/etfScanner.js`.
- **Step 4 (live scanner at ~1,000 ETF; no backtest gate).** Log and deviations: `docs/etf_scanner/PROGRESS.md`.
  The live scanner always lists every ETF satisfying the filter. `bars.py`, `hitting.py`, `signals.py`, `venues.py`
  stay byte-identical (closed studies hash them): the scanner passes its own values to `hitting.barrier_levels` /
  `double_barrier_path`.
  - `params.py`: the live defaults in one place (TP `P_peak·(1−0.005)`, stop **3 % on the close**, Stage-1
    ≥ 2.5 % from `P_peak`, trend params = `signals.is_regular_trend` defaults, benchmarks `SWDA.MI` / `SPY`, universe
    thresholds). In-sample candidates, not validated; changing one is a new registered trial (Track B rule 2).
  - Universe: `python -m etf_scanner.runner build-universe` (`build_universe.py`, `financedatabase` from
    `requirements-etf.txt`; excludes leveraged / inverse / single-asset ETN-ETC / money-market, ISIN de-dup, batch
    Yahoo verification with a resumable cache in `backend/data/etf_scanner/universe_cache/`) →
    `etf_scanner/data/universe_1000.csv` (+ `.audit.csv`, `.meta.json`; a shortfall below 1,000 is reported, never
    padded). `universe.active_catalogue_path()`: explicit path → env `ETF_SCANNER_UNIVERSE` → `universe_1000.csv` →
    the hand catalogue (`DEFAULT_CATALOGUE`, which the studies still use). `batch_fetch.BackoffFetcher`: per-symbol
    429 retry with exponential pause. Committed build of 2026-12-03: 1,200 listings (UE 496 / US 704; XETRA 374,
    NYSE 577), full Stage 1 on live Yahoo in ~90 s; the verification cache is git-ignored (rebuild ≈ 45 min).
  - Two stages: `prefilter.py` (Stage 1, one raw daily download per venue, once per target session: regular trend and
    drawdown ≥ 2.5 % from the dividend-corrected peak; every row keeps a reason) → `twostage.TwoStageScanner` (Stage 2
    = `PreCloseScanner` on the candidates only; idiosyncratic label = benchmark k-session drop < 2 %, `NULL` when not
    evaluable, never blocks unless `--idiosyncratic-only`). Runner: `stage1`, `scan` (`--no-prefilter` = old path),
    `loop` (Stage 1 once per UTC day), `--stop-pct` (alias `--sl-pct`), `--stop-mode close|intrabar`.
  - Storage schema 3 (additive): `scanner_signals` + `stop_pct`, `idiosyncratic_flag`, `benchmark`,
    `market_drawdown`, `universe_size`; tables `scan_runs`, `stage1_candidates`; rows of schema 2 keep their 1 %
    intraday stop. API: `status` adds `universe` and `stages`; `GET /api/etf-scanner/candidates`; `venue` / `sector`
    filters on `signals`, `outcomes`, `candidates`, `universe`. Frontend: universe tile, venue / sector filters,
    two-stage panel, candidates, «Isolato» column.
  - Tests: `tests/test_etf_scanner_{batch_fetch,build_universe,twostage,params}.py` (+ extended `_api`, `_preclose`,
    `_runner`); frontend `lib/etfScanner.test.js`, `pages/quant/EtfScannerPage.test.jsx`.

### Local verification: smoke tool and setup guide
- **`backend/scripts/smoke_rooms.py`** (standard library only; run from `backend/` against a running backend): calls, read-only, the endpoints the frontend uses room by room (catalogue in `build_catalogue`, derived from `frontend/src/lib/api.js` and `NAV_ITEMS`) and writes `backend/data/smoke_report_<date>.md` (git-ignored) with HTTP status, time, `status`/`degraded`/`not_implemented`, NaN/Infinity (invalid JSON) and a class per endpoint: `OK`, `DEGRADED` (reason), `LENTO` (> 30 s), `SOLO-LOCALE` (Yahoo/TWS/Ollama/Gemini/torch unreachable, or HTTP 200 with synthetic/empty fallback data), `ERRORE`. Options: `--base`, `--ticker`, `--timeout`, `--with-gemini` (only `POST /quant-agent/systemic-analysis` without backtest), `--heavy`, `--only room,room`, `--with-journal-writes`. Never called: mutations (`/execute`, `/paper/*`, `/agent/halt`, review-queue actions, `/sniper/activate|deactivate`, journal/alerts/user writes), SSE/LLM streams (the advisor stream writes `journal/entries.json`) and `/api/convergence` (see above). Offline tests of the classification: `tests/test_smoke_rooms.py`.
- **`docs/ops/LOCAL_SETUP.md`**: step-by-step Ubuntu guide (clone/checkout, `start_app.sh`, `requirements-ml.txt`, `yarn install` (public registry only, no third-party hosts), `.env` key names, smoke run and how to read the report, IBKR/TWS read-only setup and the probe).
- Cleanup log of 2026-11 (what was removed, with proof): `docs/review/CLEANUP_2026-11.md`; audit: `docs/review/AUDIT_2026-11-03.md` (on branch `review/audit-2026-11-03`).

## Environment (`backend/.env`)

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Google Generative AI key |
| `GEMINI_MODEL` | Default: `gemini-2.5-flash` |
| `IBKR_ENABLED` | `true`/`false` |
| `IBKR_HOST` / `IBKR_PORT` | TWS address; default `127.0.0.1:7497` (paper), **7496** for the live TWS. Read only by `integrations/ibkr/connection.py` (with `IBKR_CONNECT_TIMEOUT`, default 4 s) |
| `IBKR_CLIENT_ID` | clientIds come from the registry `integrations/ibkr/client_ids.py`: app **17** (`IBKR_CLIENT_ID`), chain_recorder 51, iv_history 52, Sniper 53, outcome_tracker **54** (`IBKR_OUTCOME_CLIENT_ID`; was 53), archive 55, probe 59; every id overridable, collisions refused |
| `IBKR_SNIPER_CLIENT_ID` | Intraday Sniper signal bars (historical data only), default **53** |
| `IBKR_CHAIN_RECORDER_CLIENT_ID` / `IBKR_IV_HISTORY_CLIENT_ID` / `IBKR_ARCHIVE_CLIENT_ID` / `IBKR_PROBE_CLIENT_ID` | overrides of the registry ids 51 / 52 / 55 / 59 (they never need to change) |
| `IBKR_TICK_WAIT` | seconds to wait for a live tick in `MarketDataRouter` (default 1.5) |
| `IBKR_OUTCOME_CLIENT_ID` | outcome tracker, default **54** |
| `IBKR_REALTIME` | `auto` (default: the probe file decides; no file ⇒ delayed) / `true` / `false` |
| `IBKR_MARKET_DATA_TYPE` | `auto` (default: 1 when real-time, else 3) or 1..4 |
| `IBKR_CAPABILITIES_FILE` / `IBKR_ARCHIVE_DB` | probe result (`data/ibkr_capabilities.json`) and historical archive (`data/ibkr_bars.db`), both git-ignored |
| `EMAIL_SENDER` / `EMAIL_PASSWORD` / `EMAIL_RECIPIENT` | Gmail SMTP alert; use an App Password, not the account password |
| `MONGO_URL` / `DB_NAME` | MongoDB (watchlist/user data); can be blank to disable |
| `CORS_ORIGINS` | Comma-separated, default `*` |

`server.py` loads `.env` from `backend/.env` via `load_dotenv(ROOT_DIR / ".env")` **before any project import** (`services.market_data` reads `IBKR_*` at import time; `tests/test_server_env_order.py` guards the order). `auto_screener.py` also calls `load_dotenv()` at module level for standalone CLI use.

---

## Governance della ricerca: due binari (dal 2026-11-28)

Per tutto ciò che riguarda Track B, questa sezione prevale su qualunque testo precedente di
CLAUDE.md o di docs/ che la contraddica.

### Track A — deliverable accademico
Carry del funding coperto su BTC/ETH (Sharpe stimato ~5, ~+9–11 %/anno lordo), pronto per la
misura in avanti su carta con protocollo congelato. Le sessioni di Track B non ne modificano
codice, protocollo o registro. Track A non è un motivo per chiudere filoni di Track B.

### Track B — crescita del capitale retail (1000 €)
Obiettivo dichiarato dall'utente: ×2/anno (~+80–120 %/anno) con Kelly frazionario e drawdown
controllato, sfruttando l'assenza di vincoli di capacity a size retail su micro-inefficienze e
microstruttura di Hyperliquid.
Venue: Hyperliquid primaria. Kraken SEE solo per gambe spot o di copertura a turnover
bassissimo, mai intraday né alta frequenza. Non disponibili oggi: IBKR Pro (login TWS rotto),
Fineco (senza API), Binance (solo app, senza API).

### Regole vincolanti per Track B
1. CEILING_THEORY, DISCOVERY_FRONTIER, X2_2027, X2_2027_GRID (Browne sull'S&P 500) e qualunque
   limite teorico asintotico o su indici passivi non sono argomenti ammessi per scartare o
   scoraggiare un'ipotesi empirica ad alto turnover. Un'ipotesi si chiude solo con i dati.
2. Sui dati anteriori al 2026-08-01, un segnale lordo statisticamente reale ma eroso dai costi
   non chiude il filone: apre un ciclo di ottimizzazione su esecuzione maker, scelta della venue
   (Hyperliquid) e filtro di regime. Ogni giro del ciclo è una prova nuova: si scrive nel registro
   con hash prima di essere valutato e conta nel numero totale di prove.
3. Filoni chiusi, da non ripetere nemmeno con un altro nome: market making puro (quotare i due
   lati per lo spread senza segnale), carry F1, libri sottili Kraken, funding all'istante esatto
   di pagamento, offerte di riacquisto odd-lot, rimbalzo dopo cattive notizie, short sulle nuove
   quotazioni, calendario FDA, ultima mezz'ora dell'indice. La regola 2 non li riapre.
4. Filoni con segnale documentato ma bloccati in passato dalla venue o dall'esecuzione,
   riapribili solo se adattati a Hyperliquid con esecuzione maker: dislocazioni post-liquidazione
   / riallineamento mark–index; spillover su Hyperliquid degli annunci pubblici di quotazione
   Binance.

### Protocollo di validazione (invariato)
Pre-registrazione prima di toccare i dati di test, registro con catena di hash, conferma a colpo
unico. I dati dal 2026-08-01 non si leggono fino al test finale. Audit di un secondo modello, in
un'altra sessione, prima di promuovere qualunque risultato.

### Errata post-audit (2026-12-02)
Fonte: `docs/research/track_b_hl_01/AUDIT.md` (audit di un secondo modello su `TRACK_B_HL_01.md`,
PR #53 unita a `main`; registro dell'audit `docs/research/track_b_hl_01/audit/registry_audit.jsonl`).
Il corpo dei documenti dello studio non è stato riscritto: le correzioni sono blocchi di errata.
1. **Track A.** Track A è il carry del funding coperto su BTC/ETH (sezione sopra), **non** il protocollo
   in avanti di `X2_2027`. `TRACK_B_HL_01.md` §1 (iii) e la prima riga del registro dello studio
   (`scope.track_a`) lo leggono male. Nessun effetto sul lavoro (AUDIT.md §0.1), ma quella riga è
   immutabile: nelle pre-registrazioni successive va citata come errata.
2. **Regola DSR.** La regola registrata dello studio (V = varianza fra le stime osservate delle 68 celle
   della riga 2, N = 122 / 127) è sostituita, per il reporting, dalla formula corretta di AUDIT.md §2:
   V = 1/(T−1) (o l'errore standard HAC), calcolata alla lunghezza della serie del candidato, e un N_eff
   con metodo fissato prima. Con la regola registrata C1 dà 1,8e-06 (stampato 0,000); con la formula
   corretta a N = 127 dà 0,850 (a) / 0,882 (b) e supera 0,95 se e solo se N_eff ≤ 46 (a) / 58 (b)
   (N_eff 7,70 col rapporto di partecipazione, ONC 2, N implicito 32 col nullo Monte Carlo).
   - Il DSR si riporta come **statistica con banda su N_eff** (nell'audit: 2, 7,7, 32, 127) e non è mai,
     da solo, criterio di scarto di un'ipotesi Track B. Il cancello è la convalida one-shot
     (protocollo di validazione, sotto).
   - La correzione è **post hoc**: è stata adottata dopo aver visto il primo risultato (il DSR 0,000 della
     regola registrata). Nel registro dell'audit le varianti (a)–(c) sono registrate in A0, prima di ogni
     numero dell'audit; le scelte fatte dopo aver visto un numero sono dichiarate nelle righe B1 (forchetta
     del mark del 2025-10-10, punto 3) e D0 (diagnostiche del DSR calcolate prima di registrarle).
