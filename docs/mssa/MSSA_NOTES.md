# M-SSA — Multichannel Singular Spectrum Analysis

Fourth non-stationary pillar of the engine (after wavelets, rough volatility and quantum dynamics). Version `mssa.v1`, branch `feature/mssa`.

**Status: descriptive / advisory.** No pre-registered predictive validation exists. Every other signal family of this engine tested so far (SDE / Fokker–Planck / HJB / TDA / holomorphic, eleven backtests) was noise or non-alpha. M-SSA outputs are context, not trading signals.

The Fast-Pulse / Governor integration is an **opt-in adapter**: a data contract plus pure functions. It is **not wired** into the Elfo v2 cycle. The epoch is frozen under protocol v3; wiring needs protocol v4 and a new epoch. A test guards the non-wiring: no file under `backend/agent/` mentions `mssa`, and importing the daemon does not load the package.

## 1. Layout

| File | Content |
|---|---|
| `backend/models/mssa/types.py` | Frozen typed contracts, exceptions, parameter hashing, presets |
| `backend/models/mssa/preprocessing.py` | Validation, transform, standardization *(added module)* |
| `backend/models/mssa/embedding.py` | Block trajectory matrix, Hankel weights |
| `backend/models/mssa/decomposition.py` | Thin SVD, lag covariance (validation only) |
| `backend/models/mssa/reconstruction.py` | FFT diagonal averaging, general Hankelization, w-correlation, channel shares |
| `backend/models/mssa/filterbank.py` | Projections `U_kᵀT` without materialising T |
| `backend/models/mssa/spectrum.py` | Frequencies, pairs, classification, AR(1) null, Monte Carlo SSA |
| `backend/models/mssa/breaks.py` | Causal structural-break statistics, robust z, alarm, EOD reference, ARL0 calibration |
| `backend/models/mssa/analysis.py` | Orchestrator `analyze()` / `run_mssa_analysis()` *(added module)* |
| `backend/models/mssa/features.py` | `mssa.v1` vector, LLM payload, EOD reference, pulse snapshot |
| `backend/services/mssa_service.py` | `MSSAPanel`, `MSSAService` (the only I/O: `fetch_aligned_closes` + `align_closes(0.90)`) |
| `backend/routes/mssa.py` | `GET /api/mssa/analysis` |

`models/mssa` imports only numpy, scipy, the standard library, `models.rough_volatility.regimes` and `models.allocation.features.Feature`.

## 2. Formalism

Indices are 0-based; `eps` is float64 machine epsilon.

### 2.1 Preprocessing

Input is a panel `P ∈ ℝ_{>0}^{N_raw×M}` with a strictly increasing time index.

Transforms:
- `log_price`: `y = ln P` (the default);
- `log_return`: `y(n) = ln P(n) − ln P(n−1)`;
- `level`: identity, used in tests.

Standardization:
- `zscore`: `x = (y − μ)/s` (the default);
- `scale`: `x = y/s`, with μ stored as 0;
- `demean`;
- `none`.

The statistics μ and s (ddof = 1) are computed on the analysis window only, which is the last `analysis_length` points of y. The inverse map is `y = μ + s·x`. M-SSA is not scale invariant: without standardization, the highest-variance channel dominates the ST-EOFs.

The model never interpolates. A non-finite value, `P ≤ 0` under a log transform, a non-monotone index, or a zero-variance channel under zscore or scale raises `MSSAInputError`. A variance counts as zero when `s ≤ 1e-12·max(1, max|y|)`. The service drops such channels instead, with a warning, and records them in `meta.dropped`. It applies the check on the analysis window.

### 2.2 Embedding (Broomhead–King, vertical stacking)

The window satisfies `2 ≤ L ≤ N−1`, with `K = N − L + 1`. If `L > N/2`, the analysis emits a warning.

- The Hankel block of channel m is `X⁽ᵐ⁾[i, j] = x_m(i+j)`.
- The trajectory matrix stacks the blocks vertically: `T = [X⁽¹⁾; …; X⁽ᴹ⁾] ∈ ℝ^{ML×K}`.
- Column j only uses `x(j..j+L−1)`.
- Construction: `sliding_window_view → transpose(1,2,0) → reshape(ML, K)`, which is one copy.
- The Hankel weights are `w_n = min(n+1, L, K, N−n)`, and `‖X⁽ᵐ⁾‖_F² = Σ_n w_n x_m(n)²`.

### 2.3 Covariance and decomposition

The Broomhead–King lag covariance is `C = TTᵀ/K`. The Vautard–Ghil Toeplitz estimator is not implemented; the payload records `covariance_estimator = "broomhead_king"`.

C is never eigendecomposed in production, because that would square the condition number. The production path is the thin SVD:
- `T = U diag(σ) Vᵀ` via `scipy.linalg.svd(gesdd)`, with a fallback to `gesvd`.

Derived quantities:
- `λ_k = σ_k²/K` are the eigenvalues of C.
- `Tᵀ U_k = σ_k V_k`.
- `tr C = ‖T‖_F²/K`.

Conventions:
- **Deterministic sign:** the entry of `U_k` with the largest modulus is positive; on a tie, the lowest index wins.
- **Numerical rank:** `#{σ_k > σ_1·max(ML,K)·eps}`.
- **Memory guard:** if `8·ML·K > max_bytes`, `MSSAResourceError` is raised.

### 2.4 Reconstruction

For a group I, let `T_I = Σ_{k∈I} σ_k U_k V_kᵀ`. It is diagonally averaged per block:

`x̃_m(n) = w_n⁻¹ Σ_{i+j=n} Y⁽ᵐ⁾[i,j]`.

**Production path: FFT convolution.** For a rank-one term, the anti-diagonal sums equal the convolution `U_k⁽ᵐ⁾ ∗ V_k`. All components are computed in batch with `rfft/irfft` at `n_fft = next_fast_len(N)`. For a group, the terms are summed in the frequency domain before the inverse transform. The code uses no `np.add.at` and no loop over anti-diagonals.

**General Hankelization** of an arbitrary Y (used for validation) uses a skew-stride view `W[m,i,j] = Z[m,i,i+j]` and takes the column sums of Z.

**Completeness:** `Σ_k RC_k = x` to machine precision. The reconstructed `noise` is `x − signal`, the exact complement by completeness. This avoids reconstructing the `d − |S|` noise components.

**w-correlation:**
- `⟨a,b⟩_w = Σ_m Σ_n w_n a_m(n) b_m(n)`;
- `ρ_w(i,j) = ⟨RC_i,RC_j⟩_w/(‖RC_i‖_w‖RC_j‖_w)`.

The payload's matrix covers the first `n_wcorr = 20` components. Pair detection uses adjacent w-correlations, computed in chunks.

**Closed forms** (V is orthonormal):
- `ζ_m = Σ_{k∈S} σ_k²‖U_k⁽ᵐ⁾‖²/‖X⁽ᵐ⁾‖_F² ∈ [0,1]`;
- `ℓ_m = M‖U_1⁽ᵐ⁾‖²`, whose mean over the channels is 1.

### 2.5 Spectral structure and Monte Carlo SSA

**Dominant frequency.** `f_k = argmax_{f∈[0,1/2]} Σ_m |DFT_{n_pad}(U_k⁽ᵐ⁾)(f)|²`, where `n_pad = next_fast_len(max(8L, 256))`. The period is `P_k = 1/f_k`, or ∞ when `f_k = 0`. Zero padding refines the grid but not the resolution, which stays `1/L`. Frequencies are computed for the first `n_classified` components: `mc_components + 1`, or `k + 1` under the energy heuristic. Beyond that, components are `noise` and their frequency is NaN.

**Pair `(k, k+1)`.** Pairing is greedy from k = 0 and never reuses an index. A pair forms when all of these hold:
- `(λ_k − λ_{k+1})/λ_k ≤ 0.20`;
- `|f_k − f_{k+1}| ≤ 1/L`;
- `ρ_w(k,k+1) ≥ 0.50`;
- `0 < f_k < 1/2`.

**Classification:**

| Kind | Rule |
|---|---|
| `trend` | Unpaired and in S, with `P_k > L` |
| `oscillatory` | Paired and in S |
| `signal_other` | The rest of S |
| `noise` | Not in S |

**Energy shares.** `η_trend`, `η_osc` and `η_other` sum to `η_signal`, and `η_noise = 1 − η_signal`.

**Null model `ar1`.**
- For `log_return` or `level`: one AR(1) per channel on y.
- For `log_price`: a random walk whose increments are AR(1) per channel. The AR(1) mean is the channel drift, so a deterministic linear drift belongs to the null.
- φ is estimated by Yule–Walker and clipped to `|φ| ≤ 0.99`; then `σ_ε² = γ_0(1−φ²)`.
- The innovation correlation R comes from the AR residuals. Its eigenvalues are clipped at `1e-10·tr R/M`, the matrix is rescaled to unit diagonal, and it is Cholesky-factored.
- The first innovation is divided by `√(1−φ²)`. This is marginally exact: the cross-channel covariance at t = 0 is not the stationary one, and the gap decays as `(φ_mφ_m')^t`.
- `lfilter` runs along time and is vectorised over surrogates; the only loop is over channels.
- Every surrogate goes through the same pipeline: its own standardization and the same L.
- There is one `SeedSequence` child per surrogate. Results are therefore bitwise identical for any batch size; this is tested.

**Decision (`mc_basis = "own"`).**
- Each surrogate's ordered eigenvalues come from its own decomposition: batched `eigvalsh` of the small-side Gram, divided by K.
- p-value: `p_k = (1 + #{λ_k⁽ˢ⁾ ≥ λ_k})/(1 + n_s)`.
- Fixed-sequence procedure at level α: k* is the index of the first k with `p_k > α`. This gives FWER ≤ α under the global null without Bonferroni.
- `1/(n_s+1) > α` raises `MSSAParamError`, because such a test could never reject.
- The signal set is `S = {0..k*−1}`, extended by the partner of any pair that k* splits.

**Diagnostic (never used for the decision).** Surrogates are projected on the data ST-EOFs through the FFT filter bank (§2.7) and given per-component p-values. Each surrogate is processed alone, which keeps the result bitwise invariant to the batch size.

**`cumulative_energy`.** The smallest r with `Σ_{k≤r} η_k ≥ threshold`. It is labelled as a heuristic in the payload.

**No Marchenko–Pastur or Gavish–Donoho thresholds on T.** The entries of a noise Hankel matrix are not independent, so those i.i.d. results do not apply. The repository uses Marchenko–Pastur only on correlation matrices.

### 2.6 Structural break (causal)

**Windows** at instant t, the last closed bar:
- test window `[t−N_T+1, t]`;
- base window: `N_B` bars ending at `t−N_T−g`, disjoint from the test window;
- constraints `N_T ≥ L` (`K_T ≥ 1` is allowed) and `N_B ≥ 2L`.

**Standardization.** Both windows use μ and s of the base window only. If a base channel has zero variance, every statistic at that instant is NaN and not identifiable.

**Subspace.** `U_r` are the top `r = break_rank` ST-EOFs of `T_B`. The rank r is fixed over the whole series.

**Statistics:**

| Statistic | Definition |
|---|---|
| `E_in` | `Σ_{k<r}σ_k²/Σσ²` |
| `E_out` | `‖U_rᵀT_T‖²/‖T_T‖²`; the residual `‖T_T‖² − ‖U_rᵀT_T‖²` is clipped to `[0, ‖T_T‖²]` |
| `S_t` | `(1−E_out)/(1−E_in)`, the scale-invariant Moskvina–Zhigljavsky normalisation; NaN if `1 − E_in < 1e-12` |
| `Δ_t` | `E_in − E_out` |
| `Δη_t` | `E_in(t) − E_in(t−h)`, with `h = break_stride`; NaN if `t−h` was not evaluated |
| `d_t` | `√(r − ‖U_aᵀU_b‖_F²)/√r ∈ [0,1]`, the projection distance (principal angles) |
| `ϱ_t` | `(‖T_T‖²/K_T)/(‖T_B‖²/K_B)` |
| `c_m` | Blockwise share of the explicit residual `(I − U_rU_rᵀ)T_T`, with `Σ c_m = 1` |

**Robust z.** `z_t = (S_t − med_W)/(1.4826·MAD_W)`, computed over the last W values strictly before t. It is NaN when fewer than `z_min_obs` values are finite, or when MAD = 0.

**Alarm.** `models.rough_volatility.regimes.detect_regimes` runs on `z⁺ = max(z, 0)`, keeping NaN. The alarm state is +1. The exit threshold is `z_out ∈ [0, z_in)`: a negative `z_out` could never be crossed on `z⁺`.

**Rolling computation.** The small-side Gram is built with batched `matmul` and solved with batched `eigh`. When the Gram is K × K, `U_r = T_B V_r Σ_r⁻¹`. If `λ_r/λ_1 < 1e-8`, that instant falls back to an SVD, which is recorded. Chunks are sized from `max_bytes`. Results are invariant to the chunking and causal bit for bit; both properties are tested.

**EOD / intraday.**
- `eod_reference` freezes four things: the median and MAD of the last W values of S, the raw k*, the pairs, and the parameter hashes.
- `pulse_snapshot` recomputes only the current window, using the frozen k*.
- It standardizes S with the frozen median and MAD.
- Its alarm is the entry rule: `z ≥ z_in` on the last m evaluations, spaced by `break_stride` as at EOD. The exit hysteresis needs the history, which lives at EOD.

`calibrate_break_alarm` estimates the ARL0 of the configured thresholds under the fitted null, using `regimes.arl0_estimate`. It returns numbers and never modifies a configuration.

### 2.7 FFT filter bank

`(U_kᵀT)_j = irfft(Σ_m rfft(x_m)·conj(rfft(U_k⁽ᵐ⁾)))[j]` for `j ≤ K−1`, with `n_fft ≥ N`, so there is no wrap-around. The channel sum is taken in the frequency domain.

### 2.8 Presets (uncalibrated)

| Preset | N | L | N_B | N_T | g | W | z_min_obs |
|---|---|---|---|---|---|---|---|
| `PRESET_DAILY` | 252 | 63 | 252 | 84 | 0 | 252 | 63 |
| `PRESET_H60` | 280 | 35 | 280 | 49 | 0 | 140 | 35 |

## 3. The `mssa.v1` vector

**Global fields** (13):
- `mssa_signal_share`, `mssa_trend_share`, `mssa_osc_share`, `mssa_noise_share`;
- `mssa_n_signal`, `mssa_leading_share`, `mssa_dominant_period_bars`;
- `mssa_break_s`, `mssa_break_z`, `mssa_break_alarm`;
- `mssa_delta_explained`, `mssa_subspace_dist`, `mssa_energy_ratio`.

**Per-asset fields** (3):
- `mssa_signal_share_i` (ζ);
- `mssa_mode1_loading_rel_i` (ℓ);
- `mssa_break_contrib_i` (c_m).

**Units.** Every quantity is a fraction, ratio, count, robust z, flag, or a period in bars. None is a price, level, date or ticker.

**Formats:**
- `to_array()`: NaN for None, plus a mask.
- `asset_matrix(tickers)`: the per-asset rows in a given order.
- `to_features()`: follows the `Feature` contract. A value is None exactly when its status is not `ok`. Every feature carries tag `mssa_risk_context`. This is a non-directional family, so by construction it can never support an ADD under rule P2.
- `to_llm_payload(id_by_ticker, asset_ids)`:
  - ids are checked with `fullmatch` against `A[0-9]{3}`, ASCII only;
  - rounding: 3 decimals for shares, 2 for S, z and ϱ, 1 for the period;
  - labels:
    - `structure`: weak below 0.2, moderate below 0.5;
    - `break`: alarm, elevated (z ≥ z_in) or normal;
  - asset rows can be emitted in chunks of 20 ids, as the Governor v2 sends them.

The label edges are declared and uncalibrated.

## 4. Caveats (returned in the payload)

1. Outputs are descriptive and advisory, not trading signals.
2. The Gaussian AR(1) null ignores volatility clustering.
3. The test is a parametric bootstrap whose parameters are estimated from the same data.
4. Under partial nulls the fixed-sequence test controls the FWER only approximately.
5. The data-basis diagnostic is liberal on the leading components (Allen & Smith 1996).
6. With `log_price`, trend components are often not significant against the random-walk null; this is expected.
7. 60-minute bars embed the overnight gaps as if they were equispaced, so periods are in bars, not hours.
8. The frequency resolution is `1/L`; periods longer than L are classified as trend.
9. Every threshold is uncalibrated.

## 5. Known limitation: power of the fixed-sequence test

The specified decision tests the ordered eigenvalues in sequence and stops at the first non-significant one. When the strongest structure in the data is *not* exceptional relative to the null's **first** eigenvalue, the procedure stops at k = 1. It then misses later significant components.

Reproducible example (`log_price`, M = 3, N = 300, L = 60): a random walk plus a sinusoid of period 20 with amplitude 0.08 in log price.
- The sinusoid pair is components (0, 1).
- `p_1 = 0.88`, because the random-walk surrogates' leading eigenvalue is often larger, while `p_2 = 0.01`.
- The procedure returns k* = 0, so S is empty.

This is a property of the specified procedure, not a coding error. FWER control holds: the measured false-positive rate is 0.035 for log_return and 0.040 for log_price over 200 null replications, at α = 0.05.

Alternatives such as a step-down test on all components, or a test of pair energy, would be a change of specification; see §8.

## 6. Decisions and deviations

All of the following are additive or follow from a review finding. None simplifies the algorithm.

- **Added modules:** `preprocessing.py` and `analysis.py`, which keep `types.py` and `__init__.py` free of logic.
- **Added parameters:**
  - `analysis_length` (the static window; the break series uses the full history);
  - `n_wcorr` (20);
  - `mc_data_diagnostic` (True);
  - `phi_max` (0.99);
  - `signal_rank_override` on `analyze()`, used by the snapshot's frozen k*.
- **`E_out` and channel blame** come from the materialised test trajectory: a small `ML × K_T` batched `matmul`, together with the explicit residual. That residual is needed for `c_m` without cancellation. The filter bank computes the same `U_rᵀT_T`; it is tested for the data's `Tᵀ U_k` and used for the Monte Carlo diagnostic.
- **Break test window:** it only needs `K_T ≥ 1`, consistent with `N_T ≥ L`. The analysis embedding keeps `2 ≤ L ≤ N−1`.
- **`z_out ≥ 0`** is enforced, because the alarm runs on `z⁺`.
- **Route:** `L ≤ 84`, the daily preset's `N_T`. The parameter `analysis_length` (default 252) is exposed. `transform` accepts only `log_price` and `log_return`.
- **A failing break stage** (for example, a rank larger than the base trajectory allows) degrades only the break block: `meta.breaks_error`, a warning, and break features marked `unavailable`. The static analysis is kept.
- **The Monte Carlo data-basis diagnostic** is computed one series at a time. Batching it changed results at the rounding level, through the einsum path and FFT grouping, and broke bitwise invariance.

## 7. Validation and benchmark

The tests are `backend/tests/test_mssa.py` (spec groups 1–12 plus regressions from the review), `backend/tests/test_mssa_service.py` (route, panel, LLM payload, pulse snapshot, non-wiring) and `backend/tests/test_mssa_benchmark.py` (marker `slow`).

An independent read-only review checked the code against its own naive implementations. Maximum errors:
- reconstruction: 2e-15;
- decomposition: 3e-15;
- break statistics: 2e-12, over 8 configurations covering both Gram branches, gap > 0, strides 1 to 5, all standardizations, and multi-chunk runs.

Its six confirmed defects were fixed, each with a regression test.

Benchmark with `RUN_SLOW=1` and a single BLAS thread, measured in the cloud container (2 vCPU). It has not yet been re-measured on the lab's i7-1360P.

| Case | Target | Measured | Peak traced memory |
|---|---|---|---|
| Static analysis, M = 107, N = 504, L = 63, 199 surrogates | ≤ 30 s | 8.51 s | 134 MiB |
| Break series, 500 daily evaluations, M = 107 | ≤ 30 s | 8.32 s | 115 MiB |
| `pulse_snapshot` H60, M = 107 | ≤ 5 s | 0.13 s | 47 MiB |

The memory limit is `max_bytes = 128 MiB` (below `compute.worker_mem_mib = 300`), and the peak target is ≤ 1.5·`max_bytes`.

**BLAS threads.** The code never sets BLAS threads, through environment variables or a thread pool. In the Elfo compute workers, the policy of `agent/compute/engine.py` applies: one thread.

**Complexity:**

| Operation | Cost |
|---|---|
| Embedding | O(MLK) |
| SVD | O(ML·K·min(ML,K)) |
| Reconstruction | O(M·r·N log N) |
| Monte Carlo, own basis | O(n_s·ML·K·min(ML,K)) |
| Monte Carlo, data-basis diagnostic | O(n_s·M·N log N + n_s·M·F·r) |
| Rolling breaks | O(n_t·ML·K_B·min(ML,K_B)) |

## 8. Open decisions

1. Calibrate the break thresholds by ARL0 (`calibrate_break_alarm`), and pre-register the target ARL0.
2. Calibrate the N/L presets for daily and H60 bars.
3. Decide whether to keep the fixed-sequence decision or move to a more powerful FWER-controlling procedure (§5).
4. Wire the vector into Fast-Pulse and the Governor: needs protocol v4, a new epoch, and glossary entries.
5. ~~Decide whether to add a frontend room~~ — done on `feature/mssa-ui`: room `/mssa` (`pages/quant/MssaPage.jsx`), see §10.

## 9. References

- Broomhead, D. S. & King, G. P. (1986). Extracting qualitative dynamics from experimental data. *Physica D* 20, 217–236.
- Vautard, R. & Ghil, M. (1989). Singular spectrum analysis in nonlinear dynamics, with applications to paleoclimatic time series. *Physica D* 35, 395–424.
- Plaut, G. & Vautard, R. (1994). Spells of low-frequency oscillations and weather regimes in the Northern Hemisphere. *J. Atmos. Sci.* 51, 210–236.
- Allen, M. R. & Smith, L. A. (1996). Monte Carlo SSA: detecting irregular oscillations in the presence of colored noise. *J. Climate* 9, 3373–3404.
- Allen, M. R. & Robertson, A. W. (1996). Distinguishing modulated oscillations from coloured noise in multivariate datasets. *Climate Dynamics* 12, 775–784.
- Golyandina, N., Nekrutkin, V. & Zhigljavsky, A. (2001). *Analysis of Time Series Structure: SSA and Related Techniques*. Chapman & Hall/CRC.
- Moskvina, V. & Zhigljavsky, A. (2003). An algorithm based on singular spectrum analysis for change-point detection. *Comm. Statist. Simulation Comput.* 32, 319–352.
- Golyandina, N., Korobeynikov, A., Shlemov, A. & Usevich, K. (2015). Multivariate and 2D extensions of singular spectrum analysis with the Rssa package. *J. Statistical Software* 67(2).

## 10. Frontend room `/mssa`

Branch `feature/mssa-ui`. Additive payload fields, service and route only (`models/mssa` untouched):

- `meta.dates`: ISO `YYYY-MM-DD` dates of the full transformed series, computed on the panel after `prepare_panel` (`panel.index` under `log_price`, `panel.index[1:]` under `log_return`). `breaks.eval_idx` indexes it; the analysis window is its last `dimensions.N` dates.
- `reconstruction` (only with `include_reconstruction=true`, which is part of the result-cache key): `{units, channels, y, trend, oscillatory, signal}`, each (M, N) on the analysis window in transformed units. `y` is `preprocessed.y.T`; the others come from `MSSAReconstruction.to_transform_units()`. The noise is not sent: `y − signal = s·noise` by completeness (tested to 1e-10).

The page (`pages/quant/MssaPage.jsx`) only reshapes the payload through the pure helpers of `lib/mssa.js`; it recomputes no statistic (the cumulative share is the running sum of the reported `energy_share`, the displayed noise is `y − signal`). Screenshots of the room on a synthetic basket (real router, service and model; synthetic prices, because the sandbox has no Yahoo access): `docs/mssa/img/`.
