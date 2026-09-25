# Quant Analysis Dashboard — PRD

## Original Problem Statement (IT)
Costruire un'app web di analisi quantitativa dei mercati orientata a diventare
una piattaforma SaaS di paper-trading + analisi rischio. React + Tailwind +
Recharts (frontend), Python + FastAPI (backend), yfinance + pandas + numpy.
Design dark-mode "Control Room Grid" con accenti verde acqua (#00E5C0).
Nessun dato mock per le serie storiche; mock visivi consentiti solo per il
portafoglio simulato.

## User Choices
- Period selector (1Y / 2Y / 5Y / MAX)
- Metriche: CAGR, Sharpe ratio, max drawdown, volatilità annualizzata
- Charting library: Recharts
- Style: dark mode, "verde acqua" (#00E5C0), terminal/Bloomberg aesthetic
- Asset classes: ETF (SWDA.MI), Crypto (BTC-USD), Forex (EURUSD=X), Stocks (AAPL)
- Auth: mocked sul frontend (localStorage)
- Paper trading: client-side simulation, saldo iniziale €50.000

## Architecture
```
Frontend (React 19, CRA + Craco)
  └─ /app/frontend/src
      ├─ App.js                       # routes + providers
      ├─ context/
      │   ├─ AuthContext.jsx          # mocked auth (localStorage)
      │   └─ TradingContext.jsx       # mode + sim balance + positions
      ├─ pages/
      │   ├─ Dashboard.jsx            # 4 asset tabs
      │   ├─ LoginPage.jsx
      │   ├─ SettingsPage.jsx         # watchlist + broker keys
      │   └─ PortfolioPage.jsx        # positions + capital trajectory
      ├─ components/
      │   ├─ layout/
      │   │   ├─ AppHeader.jsx        # nav + broker status + mode toggle + auth
      │   │   ├─ BrokerStatus.jsx
      │   │   └─ ModeToggle.jsx
      │   ├─ auth/ProtectedRoute.jsx
      │   ├─ quant/
      │   │   ├─ AssetTabs.jsx        # ETF / Crypto / Forex / Stocks
      │   │   ├─ AnalysisView.jsx     # chart + metrics + OrderTicket
      │   │   ├─ OrderTicket.jsx
      │   │   ├─ TickerSearch.jsx
      │   │   ├─ PeriodSelector.jsx
      │   │   ├─ MetricCard.jsx
      │   │   └─ PriceChart.jsx
      │   ├─ portfolio/
      │   │   ├─ PositionsTable.jsx
      │   │   └─ CapitalTrajectoryChart.jsx
      │   └─ settings/
      │       ├─ WatchlistSection.jsx
      │       └─ BrokerIntegrationSection.jsx
      └─ lib/
          ├─ api.js                   # axios client
          └─ format.js                # number formatters

Backend (FastAPI)
  └─ /app/backend
      ├─ server.py                    # market data routes + bootstrap
      ├─ routes/
      │   └─ user.py                  # watchlist + broker keys (Mongo)
      ├─ requirements.txt
      └─ tests/test_quant_api.py
```

### Backend endpoints
- `GET /api/health`
- `GET /api/market/data?ticker=&period=&risk_free_rate=`
- `GET /api/user/watchlist?user_id=`
- `POST /api/user/watchlist` `{user_id, ticker}`
- `DELETE /api/user/watchlist?user_id=&ticker=`
- `GET /api/user/broker-keys?user_id=` (masked)
- `POST /api/user/broker-keys` `{user_id, broker, api_key, api_secret}`
- `DELETE /api/user/broker-keys?user_id=`

### Frontend routes
- `/` — Markets dashboard (public)
- `/login` — sign in / sign up (mocked)
- `/portfolio` — paper-trading portfolio (public)
- `/settings` — watchlist + broker keys (protected)

## Implemented

### 2026-02 — Iteration 1 (MVP)
- ✅ FastAPI backend + `/api/market/data`
- ✅ Volatilità annualizzata, CAGR, Sharpe, Max drawdown
- ✅ Dashboard ETF (default SWDA.MI) con search, period, chart, 4 metric cards
- ✅ Terminal/Bloomberg dark theme (#00E5C0 accent)

### 2026-02 — Iteration 2 (Crypto)
- ✅ Tab system con AssetTabs + AnalysisView modulare
- ✅ Crypto view (default BTC-USD)

### 2026-05 — Iteration 3 (Forex/Stocks + Auth + Settings)
- ✅ Forex tab (EURUSD=X) e Stocks tab (AAPL)
- ✅ Mocked auth con AuthContext + ProtectedRoute (`/login`, `/settings`)
- ✅ Settings con Personal Watchlist (Mongo-backed CRUD per user_id)
- ✅ Settings con Broker Integration UI (Alpaca/IB/Binance — solo storage UI)
- ✅ Backend modularizzato: `routes/user.py` (motor + MongoDB)
- ✅ Backend pytest 17/17, frontend Playwright tutti passati

### 2026-05 — Iteration 4 (Trading UI)
- ✅ OrderTicket panel (Buy/Sell, Quantity, Order Type Market/Limit/Stop, Submit)
- ✅ Submit in modalità REAL → solo `console.log` (no broker connesso)
- ✅ Submit in modalità PAPER → muta TradingContext (balance + posizioni)
- ✅ Header Broker API · Disconnected (rosso pulsante)
- ✅ Real/Paper mode toggle (persistente in localStorage)
- ✅ Portfolio page con 4 summary tiles, tabella posizioni (5 seed), Capital Trajectory chart
- ✅ 44/44 frontend tests passati
- ✅ Reset simulation button (riporta balance a €50.000 e ripristina seeds)

## Core Constraints
- No mock data per le serie storiche — tutto da yfinance
- No algoritmi predittivi / GARCH / ML nel backend (solo metriche base)
- Italian UI copy + locale (it-IT, currency €)
- Production-ready code, modular, pronto per export Linux

## Prioritized Backlog

### P1 — short term
- Convertire l'auth mockata in JWT + bcrypt reale (integration_playbook_expert_v2)
- Rolling volatility (30d / 90d) sub-chart sul Markets view
- Compare multiple tickers overlay
- Log-scale toggle sul Recharts
- Persistere ultimo ticker selezionato in localStorage per tab

### P2 — medium term
- Order history tab (lista trade simulati con realized P&L)
- Realized P&L tracking + cost basis avanzato (FIFO/LIFO)
- VaR / CVaR historical & parametric
- Beta vs benchmark (^GSPC, ^STOXX50E)
- Export CSV / PNG
- Alert su soglie di volatilità (dal PRD originale)
- Lazy-mount delle tab content per silenziare i warning recharts hidden

### P3 — long term
- GARCH(1,1) (statsmodels / arch) — implementazione manuale in locale
- Regime detection (HMM)
- Factor decomposition (Fama-French)
- Real broker integration (Alpaca paper API → live API)
- Migliorare la curva equity con valutazione mark-to-market periodica

---

## Topological Quant Screener (exploratory, isolated)

**Status**: M0 ✅ + M1 ✅ + M2 ✅ + M3 ✅ + UI ✅ + Quant Agent ✅ (2026-02). All endpoints live and tested end-to-end.

### Mandate
- INFORMATIONAL ONLY. Does NOT feed any existing trading signal, HJB policy, or order execution.
- Default basket (hardcoded, overridable via `?basket=` query):
  `["PLTR","SOFI","MARA","RIOT","SOXL","TQQQ","SPY","AAPL","MSFT","GOOGL","AMZN","NVDA","META","TSLA","QQQ","IWM"]`
- yfinance live fetch with deterministic JSON / GBM-synthesized fallback (sandbox safe).

### Files
- `/app/backend/services/screener/__init__.py`
- `/app/backend/services/screener/basket.py`           — default basket + dual fetch path
- `/app/backend/services/screener/m0_validation.py`    — Tier A (data) + Tier B (math sanity)
- `/app/backend/services/screener/m1_persistence.py`   — persistence entropy, lifespans, top-k bars
- `/app/backend/services/screener/m2_ranking.py`       — eccentricity / mean / closeness / spectral centrality / composite outlier z
- `/app/backend/services/screener/m3_context.py`       — LLM-ready compact context + prompt block
- `/app/backend/services/screener/fallback_data.json`  — placeholder for cached real series
- `/app/backend/routes/screener.py`                    — `basket / m0 / m1 / m2 / full / m3`
- `/app/backend/tests/test_screener_m0.py`             — 7 pytest cases
- `/app/backend/tests/test_screener_m1_m2.py`          — 8 pytest cases
- `/app/backend/tests/test_screener_m3.py`             — 5 pytest cases  (total: 20 passing)
- `/app/emergent-trading-app-main/backend/services/quant_agent.py` — SYSTEM_INSTRUCTION extended with Module 3 briefing + `_safe_screener_block()` wiring inside `build_quant_context()`.

### M0 — Validation
- **Tier A (data quality)**: rows_sufficient, tickers_sufficient, no_nan, all_finite, strictly_positive, index_monotone_unique, log_returns_finite.
- **Tier B (math sanity)**:
  - Correlation-distance point cloud: `d_ij = sqrt(max(0, 2·(1-ρ_ij)))` on log-returns.
  - Persistent homology (Ripser, max_dim=1) on precomputed distance matrix → H0, H1.
  - Betti invariants: `β0(0) == n`, `β0(∞) == 1`, `β1 ≥ 0` (finite).
  - Stability check (Cohen-Steiner 2007): perturb log-returns by `ε ~ N(0, (1e-3·std)²)`, recompute H1, assert bottleneck distance ≤ 0.5.
- **Handoff payload** (for M1+): labels, distance_matrix, log_returns_shape, start/end dates.

### M1 — Persistence Features
- Per H_k: `n_features`, `n_finite_features`, `persistence_entropy` (Atienza-style), `amplitude` (total persistence), `lifespan_stats` (count/mean/std/max/sum), `top_k` longest-lived bars.
- Aggregates: `total_amplitude`, `total_entropy`, `h0_entropy`, `h1_entropy`.
- Refuses to run when M0 status != "ok" (`status="blocked_by_m0"`).

### M2 — Cross-sectional Ranking
- Per ticker: `eccentricity` (max distance), `mean_distance`, `closeness = 1/Σd`, `spectral_centrality` (Perron eigenvector of `S_ij = exp(-d²/σ²)`, σ = median off-diag), `outlier_score` = (z(ecc) + z(mean) − z(closeness)) / 3.
- Returns `ranked_by_outlier`, `ranked_by_centrality`, and a `summary` (most_outlier, most_central, score range).
- Empirical on default basket: most_outlier=AAPL, most_central=TQQQ (sanity-check OK).

### M3 — LLM Context Injection
- `build_screener_context(basket, lookback_days, primary_ticker)` → compact deterministic dict (M0 status, Betti, M1 aggregates+diagrams, M2 top-5 lists, optional primary_ticker_row).
- `format_screener_context_for_prompt()` → ready-to-inject prompt block with explicit delimiters.
- `SCREENER_SYSTEM_BRIEFING` appended verbatim to the agent's SYSTEM_INSTRUCTION.
- `QuantAgentService._safe_screener_block()` adds the screener context to `build_quant_context()` with graceful degradation on any failure (never blocks the agent).

### Endpoints
- `GET /api/screener/basket` → default basket.
- `GET /api/screener/m0?…&run_stability=` → full M0 diagnostic JSON.
- `GET /api/screener/m1?…&top_k=&max_dim=` → persistence features.
- `GET /api/screener/m2?…` → cross-sectional ranking.
- `GET /api/screener/m3?…&primary_ticker=&rendered=` → LLM context (+ prompt_block).
- `GET /api/screener/full?…` → M0 + M1 + M2 in a single payload.

### UI + Quant Agent (P1) ✅ DONE
- `/screener` page (`TopologicalScreenerPage.jsx`): basket editor, Betti+entropy metric tiles, Recharts persistence diagram (H₀/H₁ scatter), glassmorphism M2 ranking table, inline Quant Agent panel (Gemini `gemini-3.1-pro-preview` via `EMERGENT_LLM_KEY`).
- **Streaming SSE** for the agent response (`POST /api/quant-agent/stream`, `text/event-stream`). Frontend uses `fetch` + ReadableStream parser (`streamQuantAgentAnalyze` in `lib/api.js`). Tokens appear live in-place; a "Stop" button cancels via `AbortController`.
- **Preset prompts**: 4 quick-launch buttons under the textarea — Topological commentary, Compare to peer cluster, Explain outlier z, Describe regime. Clicking auto-fills the textarea and triggers the stream.
- Sidebar entry: `Topological Quant Screener` (badge `MODULE 3`).
- Files added/updated: `pages/quant/TopologicalScreenerPage.jsx`, `lib/api.js` (`streamQuantAgentAnalyze`), `services/quant_agent.py` (`analyze_stream` async generator), `routes/quant_agent.py` (`POST /stream` SSE endpoint), `App.js`, `config/navigation.js`.
- Backend agent canonical at `services/quant_agent.py` + `routes/quant_agent.py` (`GET /status`, `POST /analyze`, `POST /stream`). Auto-injects M3 screener block on every call. Duplicate at `/app/emergent-trading-app-main/backend/services/quant_agent.py` DELETED.
- `EMERGENT_LLM_KEY` added to `/app/backend/.env`.

### Future / Backlog
- Rolling temporal screener (slide window → time-series of persistence entropy).
- Basket-vs-basket comparison (Wasserstein/bottleneck distance between diagrams).
- Persistence landscapes (L_k functions) as a richer M1 vector for the LLM.

---

## Quant Sandbox — Regime-Switching + Backtest (P0) ✅ DONE

**Status**: 4-part architectural upgrade completed and tested (2026-02). Isolated from existing HJB/Fokker-Planck/screener pipelines.

### Backend modules
- `services/markov_engine.py` — Gaussian HMM regime detection (`hmmlearn`) on [log-return, 21d realized vol] features.
  - `fit_regime_hmm(close, n_states, n_seeds)` — multi-seed EM with vol-ascending state reindexing; graceful 1-state fallback on non-convergence.
  - `detect_current_regime(close, n_states)` → active state, transition matrix, posteriors, labels (`low_vol`/`mid_vol`/`high_vol`).
  - `regime_aware_gamma(γ_base, state_label)` — multiplier table (low=1×, mid=1.5×, high=2.5×).
- `services/backtester.py` — event-driven loop comparing 3 strategies:
  - Buy & Hold (benchmark)
  - Static HJB (closed-form Merton: π* = clip(μ/(γσ²), −1, 1) with fixed γ)
  - Regime-Aware HJB (same closed-form, γ_t = γ_base · m(s_t))
  - HMM trained on first `hmm_training_bars` (no look-ahead); OOS Viterbi labels for remaining bars.
  - 5 bps symmetric bid-ask spread on every position change.
  - Metrics: Total Return, CAGR, Ann. Vol, Sharpe (rf=4%), Sortino, Max Drawdown.

### Routes
- `POST /api/sandbox/backtest` → equity curves + per-strategy metrics + regime path + transition matrix.
- `POST /api/sandbox/regimes` → standalone HMM probe.

### Frontend
- `pages/quant/SandboxDashboardPage.jsx` (`/sandbox`): top control bar (ticker, dates, capital, γ, n_regimes), 4 summary tiles, Recharts `ComposedChart` (3 line strategies + step-area grey overlay for high-vol regime windows), glassmorphism comparison table (best-per-metric highlighted teal), inline Risk Manager agent panel with SSE streaming + 3 preset prompts.
- Sidebar entry: `Quant Sandbox` (badge `SANDBOX`).
- `lib/api.js`: `postSandboxBacktest`, `postQuantAgentAnalyze`/`streamQuantAgentAnalyze` accept `backtest` payload.

### Gemini Risk Manager RAG
- `services/quant_agent.py`: `SYSTEM_INSTRUCTION` extended with `_RISK_MANAGER_BRIEFING` (rigorous evaluation mandate, no forward signal derivation). `build_context()`, `analyze()`, `analyze_stream()` accept optional `backtest` arg; `_compact_backtest_block()` strips equity/position arrays to keep prompts lean.
- Routes `POST /api/quant-agent/analyze` and `POST /api/quant-agent/stream` accept `backtest` body field.

### Tests (30/30 pytest passing)
- `tests/test_markov_backtest.py` (10) — HMM regime separation, gamma scaling, Merton policy, max drawdown, full backtest payload, regime-aware drawdown reduction.
- Existing screener tests (20) still green — no regression.

### Empirical sanity (SPY · 2024-06 → 2026-06 · 501 bars):
- HMM converged, 2 regimes, 5% high-vol days.
- MDD ranking: Regime-Aware -13.91% (best) < Static -15.30% < Buy&Hold -18.76% — defensive value confirmed.
- B&H wins on raw return in trending tape (Sharpe 0.85); Risk Manager output flags this trade-off honestly.

