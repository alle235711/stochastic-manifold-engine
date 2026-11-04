# CURSOR PROMPT — Predictive Mathematics Engine
# Emergent Trading App · Senior Quant Implementation
# ============================================================
# PASTE THIS ENTIRE FILE AS CONTEXT TO CURSOR BEFORE STARTING
# ============================================================

## ROLE & MISSION

You are a Senior Quantitative Researcher and Applied Mathematician implementing a
**Unified Predictive Mathematics Engine** inside an existing FastAPI + React trading
application (Emergent Trading App).

The app already has 5 operational geometry/topology models:
- Convergence Score (`/api/convergence`)
- Sheaf Cohomology / Obstruction Index (`/api/sheaf/cohomology`)
- Persistent Homology / Clique Complex (`/api/tda/clique`) → `max_beta1`
- Affine Scheme (`/api/algebra/scheme`)
- Quantum Graph Spectrum (`/api/spectral/quantum-graph`) → `n_signal`, `lambda_max`

**These 5 models are READ-ONLY inputs. Do NOT modify their logic or API contracts.**

Your task: implement 4 new predictive modules that consume those outputs and produce
**forward-looking probability distributions and trading signals**.

---

## ARCHITECTURE OVERVIEW

```
GeometryEngine (5 existing models, read-only)
         ↓
  ParameterField Builder   [NEW — backend/models/parameter_field.py]
  μ(x,t), σ(x,t), λ(x,t) updated every market tick
         ↓
  ┌─────────────────────────────────────────────────────┐
  │ MODULE 1 · Fokker-Planck PDE Solver                 │
  │ MODULE 2 · Hamilton-Jacobi-Bellman Value Function   │
  │ MODULE 3 · Heat Kernel Graph Propagator             │
  │ MODULE 4 · Holomorphic Singularity Detector         │
  └─────────────────────────────────────────────────────┘
         ↓
  Unified Predictive Signal  [backend/routes/predict.py]
         ↓
  Risk Alert Engine  →  Paper Broker  →  Frontend
```

---

## IMPLEMENTATION PRIORITY

**Phase 1 (implement first):** Module 1 + ParameterField Builder
**Phase 2:** Module 2 (HJB)
**Phase 3:** Module 3 (Heat Kernel)
**Phase 4:** Module 4 (Holomorphic) — can mock frontend, real backend

---

## MODULE 0 — ParameterField Builder

**File:** `backend/models/parameter_field.py`

Build a live parameter field from geometry outputs.
Called before every PDE solve.

```python
"""
ParameterField: translates geometry model outputs into dynamic SDE/PDE parameters.

Inputs (from existing API responses, already cached in memory):
  - obstruction_index    : float [0,1]  from /api/sheaf/cohomology
  - convergence_score    : float [0,1]  from /api/convergence (stddev of 5 normalized signals)
  - max_beta1            : float ≥ 0    from /api/tda/clique   (persistent H1 cycles)
  - affine_discriminant  : float        from /api/algebra/scheme (Δ cusp/node)
  - lambda_max           : float        from /api/spectral/quantum-graph (RMT largest eigenvalue)
  - n_signal             : int          from /api/spectral/quantum-graph

Outputs:
  - mu(x, t)    : drift — mean-reversion if max_beta1 high (closed cycle detected)
  - sigma(x, t) : volatility — scales with convergence_score and obstruction_index
  - lambda_j(t) : jump intensity for Merton-Jump — directly maps obstruction_index
  - kappa(t)    : mean-reversion speed (Ornstein-Uhlenbeck term)
  - theta(t)    : long-run mean (from affine scheme cusp discriminant)

Mapping rules (calibrate these constants via walk-forward backtest later):
  lambda_j  = 2.5 * obstruction_index          # high obstruction = high jump risk
  sigma_base = 0.15 + 0.3 * convergence_score  # high convergence stddev = high vol
  kappa      = 1.0 + 2.0 * max_beta1           # strong H1 cycle = strong reversion
  theta      = current_price * (1 - 0.1 * affine_discriminant)
  mu(x,t)    = kappa * (theta - x)             # OU drift
  sigma(x,t) = sigma_base * (1 + 0.5 * lambda_max / n_signal)

IMPORTANT: all parameters must survive geometry_guard degraded mode.
If any geometry output is None or result.degraded=True, use safe fallbacks:
  lambda_j=0.05, sigma_base=0.20, kappa=1.0, theta=current_price, mu=0.0
"""
```

---

## MODULE 1 — Fokker-Planck PDE Solver

**Files:**
- `backend/models/fokker_planck.py`
- `backend/routes/predict.py` → endpoint `/api/predict/fokker-planck`

### Mathematical Specification

Solve the **Fokker-Planck equation with geometry-conditioned coefficients**:

```
∂p/∂t = -∂/∂x [μ(x,t) · p(x,t)] + ½ · ∂²/∂x² [σ²(x,t) · p(x,t)]
       + λ_j · ∫ [p(x-y,t) · ν(y) - p(x,t)] dy     ← Merton jump term
```

Where:
- `p(x, t)` = probability density of price `x` at time `t`
- `μ(x,t)`, `σ(x,t)`, `λ_j` come from ParameterField Builder (Module 0)
- `ν(y)` = log-normal jump size distribution, `y ~ LogNormal(μ_j, σ_j²)`

**Numerical scheme:** Chang-Cooper finite difference (mass-conserving, positivity-preserving).

```python
"""
Implementation notes:

Grid:
  x_grid : np.linspace(price * 0.5, price * 1.5, N=500)  # spatial grid around current price
  t_grid : [0, dt, 2dt, ..., T]  where dt=1day, T=21days (short/medium/long via horizon)

Initial condition:
  p(x, 0) = Gaussian centered at current_price, std = sigma_base * current_price

Chang-Cooper scheme (DO NOT use naive upwind — it is not mass-conserving):
  For each time step:
    1. Compute flux F_i+½ = μ_{i+½} · p_i - ½ · ∂/∂x[σ²_{i+½} · p_i]
       using delta_i weighting: delta_i = 1/2 - (σ²_{i+½}/Δx) / (μ_{i+½} · Δx / σ²_{i+½} - 1)
       (clamped to [0,1] for stability)
    2. Implicit solve: (I - dt·L) p^{n+1} = p^n  where L is the Chang-Cooper operator
    3. Normalize: p = p / (sum(p) * dx)
    4. Add jump contribution via convolution with ν(y) kernel (use np.convolve or fftconvolve)

Jump kernel ν(y):
  Use μ_j = -0.02 (small downward bias), σ_j = 0.03
  Discretize on same x_grid

Outputs to return (JSON serializable):
  {
    "x_grid": [list of 500 price levels],
    "pdf_t1":  [pdf at t+1 day],
    "pdf_t5":  [pdf at t+5 days],
    "pdf_t21": [pdf at t+21 days],
    "expected_price_t1":  float,
    "expected_price_t5":  float,
    "expected_price_t21": float,
    "var_95_t5":   float,   # 5th percentile of p(x, t+5)
    "var_95_t21":  float,
    "prob_up_t5":  float,   # P(x > current_price | t+5)
    "prob_up_t21": float,
    "parameter_field": { mu, sigma, lambda_j, kappa, theta }  # for frontend debug
  }

Performance: target < 200ms. Use scipy.sparse for the tridiagonal system.
Cache result for 60 seconds per (ticker, horizon, geometry_snapshot_hash).
"""
```

**Frontend component:** `frontend/src/pages/quant/FokkerPlanckPage.jsx`
- Display probability density as area chart (Recharts) for t+1, t+5, t+21 (toggleable)
- Show `prob_up_t5` and `prob_up_t21` as gauge/badge
- Show `var_95_t5` as risk metric
- Respect existing BACKEND_CONTRACT pattern (result.degraded banner)

---

## MODULE 2 — Hamilton-Jacobi-Bellman Value Function

**Files:**
- `backend/models/hjb_solver.py`
- `backend/routes/predict.py` → endpoint `/api/predict/hjb`

### Mathematical Specification

Solve the **HJB equation** to find the optimal holding policy:

```
-∂V/∂t = max_{a ∈ {-1,0,1}} [ a · μ(x,t) · x - ½ · γ · a² · σ²(x,t) · x² ] + ½ · σ²(x,t) · x² · ∂²V/∂x²
```

Where:
- `V(x, t)` = value function (expected risk-adjusted return from state `x` at time `t`)
- `a ∈ {-1, 0, +1}` = action: short, flat, long
- `γ` = risk aversion parameter (user-configurable, default 2.0)
- Terminal condition: `V(x, T) = 0` (no terminal reward, pure holding value)

```python
"""
Implementation notes:

Solve BACKWARD in time from T to 0 (standard HJB approach).

Grid: same x_grid as Fokker-Planck (reuse if cached).

At each time step, backward Euler:
  For each grid point x_i:
    1. Compute H(x_i, V_x, V_xx) = max over a in {-1, 0, 1} of:
         a * mu(x_i, t) * x_i - 0.5 * gamma * a^2 * sigma^2(x_i,t) * x_i^2
    2. Update: V^{n-1}_i = V^n_i + dt * (H_i + 0.5 * sigma^2 * x_i^2 * V^n_{xx,i})
    3. Extract optimal action: a*(x_i, t) = argmax of the Hamiltonian above

Optimal policy extraction:
  For current price x_now: look up a*(x_now, t=0) → this is the signal
  Map: a*=+1 → "LONG", a*=0 → "FLAT", a*=-1 → "SHORT"

Outputs:
  {
    "optimal_action": "LONG" | "FLAT" | "SHORT",
    "value_at_current_price": float,
    "value_grid": [list],      # V(x, t=0) over x_grid — for visualization
    "policy_grid": [list],     # a*(x, t=0) ∈ {-1, 0, 1} over x_grid
    "risk_aversion_used": float,
    "confidence": float        # |V(x_now, 0)| normalized to [0,1]
  }

The `optimal_action` field feeds directly into the Risk Alert Engine.
"""
```

**Frontend:** add HJB signal badge on Convergence Summary page (reuse existing synthesis layout).

---

## MODULE 3 — Heat Kernel Graph Propagator

**Files:**
- `backend/models/heat_kernel.py`
- `backend/routes/predict.py` → endpoint `/api/predict/heat-kernel`

### Mathematical Specification

Propagate **geometric information across the peer basket graph** using the heat equation on graphs:

```
∂u/∂t = -L · u(t)     →     u(t) = exp(-t · L) · u(0)
```

Where:
- `L` = normalized graph Laplacian of the peer basket correlation graph
- `u(0)` = initial "heat" vector: `u_i(0) = obstruction_index_i` for each asset `i` in basket
- `exp(-t·L)` = heat kernel matrix, computed via eigendecomposition of L

```python
"""
Implementation notes:

Step 1 — Build correlation graph:
  Use existing peer basket (from peer_resolver): AAPL + peers (MU, AVGO, SOXX, TSM, META, NVDA, QCOM)
  Fetch 60-day log-return correlation matrix via fetch_aligned_closes
  Threshold correlations: edge (i,j) exists if |corr(i,j)| > 0.4
  Edge weight w_ij = |corr(i,j)|

Step 2 — Compute normalized Laplacian:
  D = diagonal degree matrix, D_ii = sum_j w_ij
  L = I - D^{-1/2} · W · D^{-1/2}

Step 3 — Heat kernel via eigendecomposition:
  L = Q · Λ · Q^T    (scipy.linalg.eigh, L is symmetric)
  K(t) = Q · exp(-t·Λ) · Q^T    where t = diffusion_time parameter

Step 4 — Initialize heat:
  For anchor ticker (e.g. AAPL): u_anchor = obstruction_index from cohomology
  For peer i: u_i = obstruction_index_i (fetch via /api/sheaf/cohomology?ticker=i)
  If peer obstruction unavailable: u_i = 0.5 (neutral)

Step 5 — Propagate:
  u(t) = K(t) · u(0)
  Diffusion times: t_values = [0.5, 1.0, 2.0, 5.0]  (in abstract time units)

Step 6 — Interpret:
  high u_i(t) at peer j = "geometric stress is propagating toward j"
  lead_lag_signal: if u_anchor > u_peer initially but converges fast → anchor leads peer

Outputs:
  {
    "diffusion_times": [0.5, 1.0, 2.0, 5.0],
    "heat_evolution": {
      "AAPL": [u_AAPL(t) for t in diffusion_times],
      "NVDA":  [...],
      ...
    },
    "lead_lag_ranking": [{"ticker": "NVDA", "lag_estimate_days": 2.3, "direction": "FOLLOWS"}, ...],
    "cross_asset_risk_score": float  # mean heat at t=5.0 — systemic stress indicator
  }

IMPORTANT: always use resolve_peers / resolve_peers_safe. Never hardcode macro tickers.
Always call anchor_in_labels(sym, labels) after multi-asset fetch.
"""
```

**Frontend:** add heatmap visualization on Sheaf Cohomology page showing heat propagation per asset over diffusion time.

---

## MODULE 4 — Holomorphic Singularity Detector

**Files:**
- `backend/models/holomorphic.py`
- `backend/routes/predict.py` → endpoint `/api/predict/holomorphic`

### Mathematical Specification

Treat the market as a complex-valued function and detect structural singularities:

```
f(z_k) = P_k + i · V_k     (price + i·volume, discretized time series)
```

**Residue computation via discrete contour integration:**

For a rolling window of size W (default 21 bars):

```
Res[f; z_k] ≈ (1/2πi) · ∮_C f(z) dz  ≈  Σ_{j} f(z_j) · Δz_j / (2πi)
```

Use rectangular contour in the complex P+iV plane.

```python
"""
Implementation notes:

Step 1 — Build complex series:
  z_k = log(P_k / P_0) + i · log(V_k / V_mean)   (log-normalized: more stationary)
  Use 252-day history, rolling window W=21

Step 2 — Winding number & residue per window:
  For each rolling window [k-W, k]:
    Construct discrete contour: z_k values as vertices
    Compute discrete contour integral: I = sum( f[j+1] * (z[j+1] - z[j]) ) for j in window
    residue_k = abs(I) / (2*pi)    # modulus of residue
    winding_number_k = round( Im(I) / (2*pi) )  # integer topological invariant

Step 3 — Möbius transformation (conformal map to unit disk):
  Choose z_center = mean of current window
  Apply: w_k = (z_k - z_center) / (1 - conj(z_center) * z_k)
  This maps the price-volume trajectory onto the unit disk D
  Compute: disk_radius_k = mean(|w_k|)  # how "spread out" the trajectory is in D
  Cusp detection: disk_radius_k → 1 signals trajectory approaching boundary = singularity

Step 4 — Singularity classification:
  if winding_number != 0: type = "TOPOLOGICAL_BREAK"
  elif residue > threshold (default 0.15): type = "POLE" (price spike incoming)
  elif disk_radius > 0.85: type = "ESSENTIAL_SINGULARITY" (chaotic regime)
  else: type = "REGULAR"

Step 5 — Spectral Zeta function (from existing Quantum Graph eigenvalues):
  Given eigenvalues {λ_1, ..., λ_n} from /api/spectral/quantum-graph:
  ζ(s) = Σ_i λ_i^{-s}  for s = 2 (computationally safe)
  ζ_score = ζ(2) normalized by ζ_Wigner(2) of a random GOE matrix (same size)
  ζ_score > 1.5 → market MORE structured than random → trend-following regime
  ζ_score < 0.7 → market LESS structured than random → mean-reversion regime

Outputs:
  {
    "residue_series": [float, ...],           # rolling residues (252 values)
    "current_residue": float,
    "winding_number": int,
    "singularity_type": "REGULAR" | "POLE" | "TOPOLOGICAL_BREAK" | "ESSENTIAL_SINGULARITY",
    "singularity_probability": float,         # normalized residue → [0,1]
    "disk_radius": float,                     # Möbius map spreading
    "zeta_score": float,
    "regime": "TRENDING" | "MEAN_REVERTING" | "CHAOTIC",
    "structural_break_alert": bool            # True if singularity_type != "REGULAR"
  }

Frontend: mock UI acceptable for Phase 4. Show residue_series as sparkline,
singularity_type as colored badge, regime as tag on Quantum Graph page.
"""
```

---

## UNIFIED PREDICT ENDPOINT

**File:** `backend/routes/predict.py`

```python
# GET /api/predict/unified?ticker=AAPL&horizon=medium&gamma=2.0
# Returns all 4 module outputs + synthesized trading signal

# Synthesis logic:
# 1. fokker_planck.prob_up_t5  (weight 0.30)
# 2. hjb.optimal_action mapped to {-1, 0, +1} (weight 0.35)
# 3. heat_kernel.cross_asset_risk_score inverted (weight 0.15)
# 4. holomorphic.singularity_probability inverted (weight 0.20)

# composite_score = weighted sum → clipped to [-1, +1]
# signal = "STRONG_LONG" if > 0.6
#        = "LONG"        if > 0.2
#        = "FLAT"        if in [-0.2, 0.2]
#        = "SHORT"       if < -0.2
#        = "STRONG_SHORT" if < -0.6

# Feed composite_score and signal into existing Risk Alert Engine
# as additional metric named "predictive_composite"
```

---

## GENERAL CONSTRAINTS (DO NOT VIOLATE)

1. **BACKEND CONTRACT**: never break JSON response shape of existing endpoints.
   New endpoints follow: `{ status: "ok", module: "...", ticker: "SPY", result: { ... } }`

2. **Anchor guard**: always call `anchor_in_labels(sym, labels)` after multi-asset fetch.

3. **Peer basket**: use `resolve_peers` / `resolve_peers_safe`. No hardcoded macro tickers.

4. **Geometry guard**: if upstream geometry output is degraded, use safe fallbacks in ParameterField.
   Never propagate NaN or None into PDE solvers.

5. **Sheaf friction**: use daily mean of β-hedged residual, not cumulative sum. Apply `tanh` for OI.

6. **Performance targets**:
   - `/api/predict/fokker-planck` : < 200ms (use scipy.sparse + caching)
   - `/api/predict/hjb`           : < 300ms
   - `/api/predict/heat-kernel`   : < 150ms
   - `/api/predict/holomorphic`   : < 100ms
   - `/api/predict/unified`       : < 500ms total (parallel async calls)

7. **Dependencies to add** to `backend/requirements.txt`:
   ```
   scipy>=1.11
   numpy>=1.24      # likely already present
   ```
   No new external API calls. All data via existing services.

8. **Tests**: add `backend/test_predict_degenerato.py` (stress test with synthetic data, no network).
   Test each module with degraded inputs, edge cases (zero volume, price spike 3σ).

9. **Commit/PR**: only on explicit user request.

---

## SUGGESTED IMPLEMENTATION ORDER FOR CURSOR

```
1. backend/models/parameter_field.py          ← foundation, everything depends on this
2. backend/models/fokker_planck.py            ← highest predictive value, reuses SDE infra
3. backend/routes/predict.py                  ← wire fokker-planck first, stub others
4. frontend/src/pages/quant/FokkerPlanckPage.jsx
5. backend/models/hjb_solver.py
6. backend/models/heat_kernel.py
7. backend/models/holomorphic.py
8. backend/test_predict_degenerato.py
9. /api/predict/unified (synthesis layer)
10. Frontend components for modules 2, 3, 4
```

---

## MATHEMATICAL REFERENCES (for Cursor context)

- Chang-Cooper scheme: Chang & Cooper (1970), J. Comput. Phys. 6(1)
- HJB for portfolio: Merton (1969), Review of Economics and Statistics
- Heat kernel on graphs: Chung (1997), Spectral Graph Theory, Ch. 10
- Holomorphic market functions: Ilinski (2001), Physics of Finance, Ch. 3-4
- Spectral Zeta + RMT: Mehta (2004), Random Matrices, Ch. 1
- Fokker-Planck + jumps: Cont & Tankov (2004), Financial Modelling with Jump Processes

---
*Generated for Emergent Trading App — Predictive Mathematics Engine v1.0*
*Senior Quant Researcher specification — ready for Cursor Composer*
