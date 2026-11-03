# plan.md — Unified Predictive Mathematics Engine (Predictive Modules v1.0)

## 1) Objectives
- Deliver **Module 0–4** (ParameterField, Fokker‑Planck, HJB, Heat Kernel, Holomorphic) + **Unified Predict** endpoint in the existing FastAPI+React app.
- Keep the **5 geometry/topology models read‑only** (no logic/contract changes).
- Deliver a **numerically stable** PDE/solver stack and expose it through additive API routes + UI.
- Enforce constraints: BACKEND_CONTRACT, geometry degraded fallbacks, `resolve_peers(_safe)` + `anchor_in_labels`, no NaN/None propagation, caching (60s), performance targets.
- **Finalize product readiness** via end-to-end verification: confirm backend endpoints, UI routing, chart rendering, and console stability.

**Status update (current): DELIVERED ✅**
- All implementation work and the 5 user-requested finishing steps are complete.
- Full frontend E2E verification completed (see `/app/test_reports/iteration_5.json`).

---

## 2) Implementation Steps

### Phase 1 — Core Numerical POC (isolation; must pass before wiring)
**User stories**
1. As a quant dev, I can run a single local script to validate solver stability (no network).
2. As a quant dev, I can verify FP PDF stays nonnegative and integrates to ~1 at all snapshots.
3. As a quant dev, I can validate jump-diffusion doesn’t break mass conservation.
4. As a quant dev, I can ensure HJB produces only {SHORT, FLAT, LONG} with finite value/confidence.
5. As a quant dev, I can stress-test edge cases (zero vol, 3σ spike, degraded geometry) without crashes.

**1.1 Web research (best practices / formulas)**
- Chang–Cooper exponential fitting; finite-volume flux form; reflecting BCs.
- Crank–Nicolson tridiagonal assembly for advection–diffusion; stability/positivity safeguards.
- Merton jump term discretization via convolution and convex combination update.

**1.2 Implement pure math modules (no I/O)**
- `backend/models/parameter_field.py`
  - Deterministic mapping from geometry outputs → `{mu(x,t), sigma(x,t), lambda_j, kappa, theta}` with degraded fallbacks.
- `backend/models/fokker_planck.py`
  - Grid: `x ∈ [0.5p, 1.5p]`, `dt=1/252`, evolve to 21 trading days.
  - Chang‑Cooper flux + **Crank–Nicolson** time step.
  - Jump term: post‑CN convolution with lognormal kernel; enforce mass renorm.
  - Outputs: pdf snapshots t1/t5/t21, expectations, VaR(5%), prob_up.
- `backend/models/hjb_solver.py`
  - Backward solve; implicit diffusion term (stable), Hamiltonian max over a∈{-1,0,1} as source.
  - Output action at current price + grids + confidence.
- `backend/models/heat_kernel.py`
  - Normalized Laplacian from correlation graph; eigendecomp; heat evolution for t=[0.5,1,2,5].
- `backend/models/holomorphic.py`
  - Complex series from log(price) + i log(volume); rolling residue, winding number.
  - Möbius map to unit disk radius; classification logic.
  - Spectral zeta from provided eigenvalues; regime mapping.

**1.3 POC test runner (no network)**
- `backend/test_predict_degenerato.py`
  - Synthetic inputs: stable OU drift, constant sigma, and jump intensity cases.
  - Assertions:
    - FP: `min(pdf) >= -eps`, `abs(sum(pdf)*dx - 1) < tol`, finite moments, monotone CDF, sensible VaR.
    - HJB: finite grids, action in set, confidence ∈[0,1].
    - Heat kernel: finite outputs, diffusion smooths (variance decreases over t).
    - Holomorphic: finite residue series, stable for zero volume and spike.
  - Include degraded geometry test: ParameterField returns safe defaults; solvers run.

**Exit gate**: POC script passes locally; no NaNs; FP mass/positivity satisfied; stable under edge cases.

**Status: COMPLETE ✅**

---

### Phase 2 — V1 App Development (wire backend + minimal UI)
**User stories**
1. As a user, I can call `/api/predict/fokker-planck` and see PDF + risk metrics for AAPL.
2. As a user, I can request `/api/predict/hjb?gamma=…` and get an actionable LONG/FLAT/SHORT.
3. As a user, I can view cross‑asset propagation risk via `/api/predict/heat-kernel`.
4. As a user, I can see structural break alerts via `/api/predict/holomorphic`.
5. As a user, I can call `/api/predict/unified` and receive a single composite signal.

**2.1 Backend routes + wiring (minimal additive changes)**
- Add `backend/routes/predict.py` with endpoints:
  - `/api/predict/fokker-planck`
  - `/api/predict/hjb`
  - `/api/predict/heat-kernel`
  - `/api/predict/holomorphic`
  - `/api/predict/unified`
- Ensure responses follow `{status:"ok", module, ticker, result}` and include degraded flags where relevant.
- Register router in `backend/server.py`.

**2.2 Geometry consumption + guards**
- Fetch geometry via internal function calls.
- Always use `resolve_peers_safe`; after multi-asset fetch call `anchor_in_labels`.
- If any geometry snapshot is degraded/None → ParameterField safe fallbacks.

**2.3 Caching + performance**
- In-memory cache with TTL=60s.
- Use SciPy sparse/tridiagonal routines where appropriate.

**2.4 Frontend (MVP UI)**
- Add standalone predictive pages:
  - `/predict` (Predictive dashboard)
  - `/predict/fokker-planck`
  - `/predict/hjb`
  - `/predict/heat-kernel`
  - `/predict/holomorphic`
- Add `UnifiedSignalCard` and embed it into:
  - Master Dashboard (`/`)
  - Convergence page (`/convergence`)

**Exit gate**: Endpoints return valid JSON; UI routes render without console errors.

**Status: COMPLETE ✅**

---

### Phase 3 — Hardening + UX polish + end-to-end testing
**User stories**
1. As a user, I can switch horizon and see recalculated predictive outputs consistently.
2. As a user, I see clear degraded warnings when upstream geometry is unavailable.
3. As a user, I can compare unified signal vs module signals in one dashboard.
4. As a user, I can trust risk metrics (VaR/alerts) are stable across refreshes.
5. As a developer, I can run a fast local test suite without network flakiness.

**3.1 Dependency + integration finishing steps (user-requested)**
- Add `scipy>=1.11` to `backend/requirements.txt`.
- Add unified predictive summary card to Master Dashboard / Convergence Summary page **without removing standalone pages**.
- Add background cache pre-warmer for AAPL `/api/predict/unified` every 55 seconds.
- Wire `predictive_composite` into the Risk Alert Engine.

**Status: COMPLETE ✅**

**3.2 Frontend E2E testing (user-requested Step 4)**
- Validate ticker gate behavior and ensure deterministic bypass for automation:
  - Use `localStorage.setItem('quantdesk.ticker','AAPL')` + reload (preferred)
  - Or per-character typing with delay for React-controlled input
- Verify pages render and charts load (Recharts) for:
  - Master Dashboard (`/`) + Unified Predictive Signal card
  - Predictive dashboard (`/predict`)
  - `/predict/fokker-planck`
  - `/predict/hjb`
  - `/predict/heat-kernel`
  - `/predict/holomorphic`
  - Convergence (`/convergence`) + Unified Predictive Signal card
- Verify `/api/predict/*` network calls return HTTP 200 and there are no API crashes.
- Verify browser console has **0 React errors / 0 uncaught exceptions**.

**E2E result**
- Automated test report: `/app/test_reports/iteration_5.json`
- Passed: frontend rendering, Recharts visualizations, unified card placement, and all `/api/predict/*` calls (HTTP 200).
- Console: 0 errors / 0 uncaught exceptions.
- Only observation: LOW-priority console warning about optional WebSocket `wss://.../ws/market-stream/AAPL` failing due to environment ingress not upgrading WS; fallback behavior exists; unrelated to predictive engine.

**Status: COMPLETE ✅**

**3.3 Cleanup**
- Removed leftover `[TICKER-DEBUG]` console logs from `frontend/src/context/TickerContext.jsx` to keep console clean.

**Status: COMPLETE ✅**

---

## 3) Next Actions
**No further implementation required. Feature is delivered. ✅**

Optional (non-blocking) follow-ups:
1. If desired, address preview-environment WebSocket upgrade limitations for `/ws/market-stream/*` (not required for predictive engine).
2. Consider adding CI automation for the E2E flow (Playwright) using the localStorage ticker bypass.

---

## 4) Success Criteria
- **POC**: deterministic local test runner passes (mass conservation, positivity, finite outputs, edge cases). ✅
- **Backend**: all new endpoints conform to BACKEND_CONTRACT, respect guards, and run within target latency. ✅
- **Frontend**: predictive pages render and charts display; unified signal visible on Master Dashboard and Convergence page; degraded states handled. ✅
- **E2E verification**: `/api/predict/*` calls succeed (HTTP 200); 0 React errors / 0 uncaught exceptions; UI stable. ✅
- **No regressions**: existing geometry endpoints remain unchanged and still function. ✅
