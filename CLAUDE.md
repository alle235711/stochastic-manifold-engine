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
`frontend/src/config/navigation.js` holds a single `NAV_ITEMS` registry and two views over it: `pipelineNavigation` (FASE 1–4, default) and `academicNavigation` (mathematical domains). The Sidebar switch persists the choice in `localStorage["quantdesk.navMode"]`. `navigation.test.js` enforces that each view lists every room exactly once and that every path is routed in `App.js` — add new rooms to `NAV_ITEMS`, both views and `App.js`.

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

### Research direction (decision of 2026-11-13; no code in `backend/`)
`docs/research/DIRECTION.md`: the directions considered, the one chosen, the ones discarded, the plan and the full prompt for the next session. Quick checks on real data (scripts, outputs and their own hash-chained registry `registry_direction.jsonl`) are in `docs/research/direction/`; nothing dated on or after 2026-08-01 is parsed (public endpoints without a date filter are cut at read time).
- **F1 is closed as a route to +1 %/day**: on `explore_v1` discovery the carry is priced (the more negative the funding, the lower the next-24 h price, slope about −1); hedged gross +0.57 % per event (t = 2.3) only for the own-quantile definition; Kelly bound of the daily book 0.14 %/day at zero cost.
- **Access (secondary sources, to be confirmed on the user's account)**: Binance stopped EEA services on 2026-07-01; MiFID-regulated perpetuals exist for EEA retail clients (Kraken, OKX X-Perps, Coinbase); ESMA's statement of 2026-02-24 (perpetuals as CFDs, 2:1 on crypto) is an open regulatory risk.
- **Chosen**: hedged passive liquidity provision on the thin perpetuals of Kraken Futures, with the venue-specific funding as income (hourly funding = average premium / 8, so a premium inside a wide spread becomes ~1 %/day). Measured: median |funding| 0.62 %/day for perps trading 1e3–1e4 USD/day, daily autocorrelation 0.4–0.55, median correlation 0.2 with the same coin's funding on Hyperliquid, +0.66 % of funding differential per 3-day trade on 32 coins (one pre-declared rule, funding only); crossing the spread costs 0.13–0.53 % per side, so the taker version is a mirage. The next session measures the passive version with the strict trade-through fill rule on Kraken's public historical prints (package to be created: `backend/crypto/thinbook/`; nothing exists yet).

### Local verification: smoke tool and setup guide
- **`backend/scripts/smoke_rooms.py`** (standard library only; run from `backend/` against a running backend): calls, read-only, the endpoints the frontend uses room by room (catalogue in `build_catalogue`, derived from `frontend/src/lib/api.js` and `NAV_ITEMS`) and writes `backend/data/smoke_report_<date>.md` (git-ignored) with HTTP status, time, `status`/`degraded`/`not_implemented`, NaN/Infinity (invalid JSON) and a class per endpoint: `OK`, `DEGRADED` (reason), `LENTO` (> 30 s), `SOLO-LOCALE` (Yahoo/TWS/Ollama/Gemini/torch unreachable, or HTTP 200 with synthetic/empty fallback data), `ERRORE`. Options: `--base`, `--ticker`, `--timeout`, `--with-gemini` (only `POST /quant-agent/systemic-analysis` without backtest), `--heavy`, `--only room,room`, `--with-journal-writes`. Never called: mutations (`/execute`, `/paper/*`, `/agent/halt`, review-queue actions, `/sniper/activate|deactivate`, journal/alerts/user writes), SSE/LLM streams (the advisor stream writes `journal/entries.json`) and `/api/convergence` (see above). Offline tests of the classification: `tests/test_smoke_rooms.py`.
- **`docs/ops/LOCAL_SETUP.md`**: step-by-step Ubuntu guide (clone/checkout, `start_app.sh`, `requirements-ml.txt`, the `@emergentbase/visual-edits` yarn caveat, `.env` key names, smoke run and how to read the report, IBKR/TWS read-only setup and the probe).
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
