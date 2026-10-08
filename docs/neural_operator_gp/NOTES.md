# HG-GFNO + non-stationary GP (`nogp.v1`) — notes

- **Branch:** `feature/neural-operator-gp`, from `origin/claude/elfo-dss-v2` (4a7403a).
- **Code:** `backend/models/neural_operator_gp/`, `services/neural_operator_gp_service.py`, `routes/neural_operator_gp.py`.

**Status: descriptive / advisory.** Outputs describe the covariance structure of the universe under the physical measure P. They are not a trading signal. In this repository eleven backtests of other signal families (SDE, Fokker–Planck, HJB, TDA, holomorphic) came out as noise or without alpha.

The portfolio / Fast-Pulse integration is an **opt-in adapter that is not wired into the Elfo v2 cycle**. The epoch is frozen under protocol v3; wiring it requires protocol v4 and a new epoch.

## 1. Orca (Großmann, Selby, Vollmer 2026, arXiv:2607.27867)

**Sources.**
- arXiv:2607.27867 v1, submitted 30 Jul 2026, cs.AI. Read from `export.arxiv.org` once the domain was allowed.
- The full PDF, 10 pages including appendices A and B; it is identical to the PDF committed in the official repository.
- The official code, `https://github.com/gerritgr/orca`: README, `pyproject.toml`, and the notebooks `running_example.ipynb` and `exp2_tumor_growth.ipynb`.
- `exp1_data_efficiency.ipynb` was not read; appendix A describes it.

**Authors:** Gerrit Großmann, David A. Selby, Sebastian J. Vollmer (DFKI, Kaiserslautern).

### 1.1 Model class (paper, "Our Method: Orca")
A cyclic continuous-time causal model on $[0,T]$ is a tuple $(G,F_v,N_v)$.

- **Graph.** $G$ has nodes $V=\{1,\dots,n\}$ and directed edges. **Cycles are allowed.** $\mathrm{pa}(v)$ is given by the incoming edges and includes an implicit self-loop $v\in\mathrm{pa}(v)$.
- **Noise.** Each node has an exogenous noise input $N_v$. It is a stochastic process on $[0,T]$, sampled independently (Brownian motion "or similar stochastic processes"; random initial values can be added).
- **Mechanism.** Each node's value is a real function $x_v:[0,T]\to\mathbb R$ produced by a forward operator:

$$x_v(t)=F_v\big(H_v(t),N_v(t),t\big),\qquad H_v(t)=\{(u,t',x_u(t'))\mid u\in\mathrm{pa}(v),\ t'<t\}.$$

  - Parents are read **strictly before** $t$. This is the *temporal priority principle*, the "arrow of time".
  - The noise enters through its current value $N_v(t)$.
  - With an empty history, $F_v$ maps the noise alone, which defines the initial distribution.
- **Additive-noise special case.** $x_v(t)=F_v(H_v(t),t)+N_v(t)$ (eq. 4). The main method assumes it, because the noise can then be recovered as a residual.

### 1.2 Simulation and semantics
- **Forward sweep.** On a grid $0=t_0<\dots<t_J<T$, the noise is sampled first and then the grid is swept forward: $x_v(t_j)=F_v(H_v(t_j),N_v(t_j),t_j)$.
- **Cycles.** The sweep is well defined even when $G$ contains cycles, because unrolled in time the dependencies form a DAG.
- **Trajectories.** Each sweep gives piecewise-constant, right-continuous trajectories. The semantics is the weak limit of the grid-based distributions as the grid is refined.
- **Regularity.** Regularity assumptions on the mechanisms and the noise remain the modeller's responsibility.

### 1.3 Data, architecture, training
- **Data.** Irregular measurements of all nodes for a population of subjects; for simplicity, all nodes are measured at the same time points.
- **The causal graph $G$ is known and given as input. It is not learned.**
- **Architecture.** Each mechanism is a deep-set operator:

$$\hat x_{i,v}(t)=\rho_{\theta_2}\Big(t,\sum_{(i,u,t',x_{i,u}(t'))\in S^i_v(t)}w_{t'}\,\phi_{\theta_1}(u,t',x_{i,u}(t'))\Big)$$

  - $S^i_v(t)$ is the set of parent measurements taken strictly before $t$.
  - $w_{t'_k}=\tfrac12(t'_{k+1}-t'_{k-1})$ are quadrature weights, so the sum approximates $\int_0^t\phi(u,s,x_u(s))\,ds$.
  - This approximation makes the operator resolution-consistent.
  - The motivation is the DeepSets representation theorem and MIONet.
- **Loss.** Subject-normalised MSE (eq. 5).
- **Running example.** It also uses a fixed-kernel variant, $I_i(t)=\int_0^tK_{\theta_1}(t-s)E_i(s)\,ds$, $\hat H_i(t)=H_i(0)+I_i(t)+\rho_{\theta_2}(A_i(t),t)$ (eq. 3).

### 1.4 Interventions and counterfactuals
- **Intervention.** $\mathrm{do}(x_v(t)=e,\ t\in[t_1,t_2])$ replaces $v$'s mechanism on the interval and cuts its dependence on its parents.
- **Interventional distribution.** It is obtained by pushing the noise distribution through the intervened model with forward sweeps. This yields dose–response curves, the ATE, and the CATE (conditioning on covariates).
- **Counterfactuals under additive noise.** The noise is abducted as the residual between observation and prediction, then held fixed while re-simulating under the intervention.
- **Non-additive noise ("Learning Distributions over Functions"; appendix B).** This is only sketched. It assumes:
  - (i) a known noise model;
  - (ii) a compatibility score between a noise trajectory and an observed trajectory, for example **monotonicity**, which turns the noise into a time-varying rank (as in Matzkin 2003).
- **Algorithm for the non-additive case:**
  1. sample $K\ge M$ noise trajectories;
  2. fit while ignoring the noise, and keep the residual trajectories as proxies (not as noise);
  3. couple residuals and noise by optimal transport. The code ranks both at 13 time points, takes as cost the squared distance between rank trajectories, runs Sinkhorn (`SINK_REG = 0.02`, 400 iterations), and extracts a hard one-to-one assignment; the $K-M$ unused samples are rejected;
  4. refit the operator with the assigned noise as an input.

  A counterfactual then re-integrates the learned mechanism with the assigned noise held fixed. In experiment 2 this is a Gompertz ODE with `softplus(b + w ε)` sensitivity.

### 1.5 Stated assumptions and limitations
- **Causal reading.** It requires:
  - a correct and causally sufficient graph;
  - mechanisms that stay invariant under the interventions;
  - enough support for the parent histories and the intervention levels.
- **Individual counterfactuals.** They also need a correctly specified noise model and an identifying assumption (additivity or monotonicity).
- **Limitations listed by the authors:**
  - the graph is given, not learned;
  - causal sufficiency is assumed;
  - "predictive fit does not certify a causal decomposition";
  - the non-additive coupling is only sketched;
  - the data model is idealised (noise-free, synchronous);
  - validation is synthetic only;
  - convergence is asymptotic.
- **Experiments.** All three are synthetic:
  - the running example (age, exercise, health, with feedback H → E at delay Δ = 1);
  - glucose–insulin under resolution refinement;
  - tumour growth with non-additive noise.
- **Authors' framing.** Individual counterfactuals are "a diagnostic for the model class, not claims about any real trajectory".

### 1.6 Code
- `pyproject.toml`: `causal-neural-operators` 0.1.0, `torch>=2.2`, CPU only; three notebooks with fixed seeds.
- In the running example the exercise mechanism is known, and health is learned with three operators: "blind", "kernel" and "universal" (deep set).
- Interventional curves use fresh noise draws (common random numbers); that notebook does no abduction.

### 1.7 Mapping of the exported graph onto Orca (§3.10 c)
See §6.

## 2. Specification decisions (user-approved, 2026-10-08)

### 2.1 Test 17: bounded network output for Σ(z)
- **Bounding.** The raw outputs of the MLP $g$ that parametrise $L_\Sigma$ pass through $c\tanh(\cdot/c)$, with $c=10$, before the diagonal `softplus`. Hence:
  - diagonal entries lie in $(\mathrm{softplus}(-10),\mathrm{softplus}(10))$;
  - off-diagonal entries lie in $[-10,10]$;
  - $\|\Sigma\|_2\le\|L_\Sigma\|_F^2+\epsilon_\Sigma$ stays bounded.
- **Check.** Test 17 verifies $\lambda_{\min}(\Sigma)\ge\epsilon_\Sigma-8\,d\,u\,\|\Sigma\|_2$, where $u=2^{-53}$. It also requires the Cholesky factorisation of $\Sigma-\tfrac{\epsilon_\Sigma}{2}I$ to succeed on every test input, including extreme ones.

### 2.2 §3.11: overnight, per asset, referred to the previous close
The original §3.11 measured the return from the open, with a $V_k$ that excludes the overnight. That is inconsistent with the close-to-close $\Sigma^{raw}$; the Monte Carlo counterexample is in PROGRESS, Phase 0, first attempt. The approved model is:

$$r_{t,k}=\ln\!\big(C_{\text{bar }k}/C_{t-1}\big),\qquad \operatorname{Var}(r_{t,k})=D_k^{1/2}\,\Sigma^{raw}_t\,D_k^{1/2},$$

$$D_k=\mathrm{diag}\big(\hat\omega_i+(1-\hat\omega_i)\,V^{intra}_k\big).$$

- **Intraday profile.** $V^{intra}_k$ is the cumulative intraday profile with the overnight excluded. It is computed with `models.pulse.profile.bar_returns` anchored at the session open, then `estimate_profile` and `cumulative_profile`, so $V^{intra}_K=1$.
- **Overnight share.** $\hat\omega_i$ is the per-asset overnight share of the close-to-close variance. It is estimated **only** on past calibration sessions.
- **Consequence at the close.** At $k=K$, $D_K=I$, so $d^2_K$ is exactly the daily Mahalanobis distance.
- **Caveat.** For $k<K$, the correlation of the partial return is assumed equal to the close-to-close correlation.

## 3. Environment

**Requirements.** `backend/requirements-ml.txt` pins `torch==2.14.1+cpu` and `gpytorch==1.15.2`; `linear_operator==0.6.1` comes in as a dependency. `requirements.txt` is unchanged.

**How torch was installed in this sandbox.**
- The PyPI index `download.pytorch.org/whl/cpu` links every wheel to `download-r2.pytorch.org`, which the egress proxy rejects with a 403.
- The same file is served directly by `download.pytorch.org/whl/cpu/<wheel>`. It was downloaded from there, checked against the index's sha256 (`331fa474…5662`), and installed from the local file.
- gpytorch was then installed with a `torch==2.14.1+cpu` constraint.

**Incident, fixed.** On the first attempt the CPU wheel failed, and the following `pip install gpytorch` resolved torch from PyPI, pulling torch 2.14.1+cu130 with the nvidia-* / CUDA stack. That stack was uninstalled immediately, together with gpytorch and linear_operator, and the pip cache was purged. The final environment has no `nvidia-*`, `cuda-*` or `triton` package (verified with `pip freeze`).


## 4. Formalism (spec §3, as implemented)

Notation: $N$ assets, trading days $t$, float64 throughout.

**4.1 Data.** $r_{i,t}=\ln(P_{i,t}/P_{i,t-1})$; $y_{i,t}=r_{i,t}/\hat\sigma_{i,t-1}$ with the EWMA ($\lambda=0.94$, 20-day seed) of `ewma_standardize`, reproduced bit for bit and vectorised over assets. Node input $X_{i,t}\in\mathbb R^{2\times P}$, $P=21$: $y_{i,t-\ell}$ and $\ln\hat\sigma_{i,t-\ell}$, the latter standardised by its causal rolling mean and sd over 252 days ending at $t$. Target $y_{\cdot,t+1}$.

**4.2 Static graph.** On the 252 rows strictly before the first training sample: $\hat\rho$ → MP clip ($q=N/W$) → $d_{ij}=\sqrt{2(1-\rho_{ij})}$ → kNN ($k=5$, symmetric union) ∪ Kruskal MST → $w_{ij}=\exp(-d_{ij}^2/\tau^2)$, $\tau=\mathrm{median}_{\text{edges}}d$. Connectedness is asserted.

**4.3 Hybrid Laplacian.** $e_i(t)=\phi(X_{i,t})\in\mathbb R^8$, $\tilde A_{ij}=\mathrm{softplus}(\langle e_i,e_j\rangle/\sqrt8)$ for $i\ne j$, $\tilde A_{ii}=0$; $A(t)=A_s+\gamma\tilde A(t)$, $\gamma=\mathrm{softplus}(\gamma_{raw})$; $L(t)=I-D^{-1/2}AD^{-1/2}$ with the normalisation by the exactly symmetric outer product $D^{-1/2}\mathbf 1\mathbf 1^\top D^{-1/2}$. Then $L$ is symmetric with spectrum in $[0,2]$, $\lambda_1=0$ with eigenvector $\propto D^{1/2}\mathbf 1$, and $\gamma=0\Rightarrow L=L_s$ exactly. $\gamma_0=\overline{\deg}(A_s)/((N-1)\ln2)$ (PROGRESS, Phase 3).

**4.4 Filter.** $W(\lambda)=\sum_{k=0}^6\Theta_kT_k(\lambda-1)$. Training: $T_0X=X$, $T_1X=(L-I)X$, $T_{k+1}X=2(L-I)T_kX-T_{k-1}X$, $Y=\sum_kT_kX\,\Theta_k^\top$ (matrix–feature products only). Analysis: $L=U\Lambda U^\top$ (`eigh`, no gradient), $\hat Y_m=W(\lambda_m)\hat X_m$. The two coincide (test 9) and the spectral form is invariant to rotations inside degenerate eigenspaces (test 10). Bands: low $[0,\frac23)$, mid $[\frac23,\frac43)$, high $[\frac43,2]$.

**4.5 Encoder.** Lift (MLP on the flattened window, 32 channels) → 2 layers $X^{(l+1)}=\mathrm{GELU}(X^{(l)}W_{loc}+\mathcal K_{L(t)}(X^{(l)})+b)$ on the same $L(t)$ → $z_i(t)\in\mathbb R^4$. Permutation equivariant (test 11).

**4.6 Kernel.** With $S=\frac12(\Sigma(z)+\Sigma(z'))$,
$$k(z,z')=\sigma(z)\sigma(z')|\Sigma(z)|^{1/4}|\Sigma(z')|^{1/4}|S|^{-1/2}\exp\big(-(z-z')^\top S^{-1}(z-z')\big),$$
computed as $\sigma\sigma'\exp(\frac14\ln|\Sigma|+\frac14\ln|\Sigma'|-\frac12\ln|S|-q)$ with batched Cholesky of $S$ (unrolled over $d$), in row chunks sized by `max_bytes`; the diagonal is exactly $\sigma(z)^2$. $\Sigma(z)=L_\Sigma L_\Sigma^\top+10^{-6}I$, raw MLP output bounded by $10\tanh(\cdot/10)$ (§2.1), diagonal `softplus`; $\sigma(z)=\mathrm{softplus}(h(z))+10^{-6}$. The last layers start at zero, so training starts from a stationary RBF kernel ($\Sigma=2\ell_0^2I$). With $\Sigma\equiv2\ell^2I$ it equals $\sigma^2$·`RBFKernel(ℓ)` (test 14, $4\cdot10^{-16}$).

**4.7 GP.** $y_{\cdot,t+1}\mid Z_t\sim\mathcal N(0,K_t+\mathrm{diag}\,\psi_t)$, $\psi=\mathrm{softplus}(q(z))+10^{-4}$. Exact path ($N\le512$): gpytorch `MultivariateNormal.log_prob` with `max_cholesky_size(10**6)` and `fast_computations(False, False, False)`. SGPR: $\log\mathcal N(y\mid0,Q+D)-\frac12\sum_i(K_{ii}-Q_{ii})/\psi_i$, $Q=K_{nu}K_{uu}^{-1}K_{un}$, via Woodbury, $M=64$ shared inducing points (test 20: bound ≤ exact; equality when inducing = inputs; monotone under nesting).

**4.8 Training.** 60/20/20 split with embargo $P$ between blocks; loss $-\frac1{B_tN}\sum\log p$, $B_t=32$; Adam (lr $10^{-3}$, wd $10^{-4}$); ≤ 200 epochs, patience 20 on mean validation LL, best weights restored; 5 seeds, $\bar K=\frac15\sum_sK^{(s)}$, $\bar\psi$ likewise; `torch.manual_seed` and `use_deterministic_algorithms(True)` (test 23, bit for bit). The indices read by training and early stopping are recorded and tested to avoid the test block (test 22).

**4.9 Evaluation.** On the test block only: mean predictive LL of $y_{\cdot,t+1}$ and realised variance of the GMV portfolio $w\propto(\Sigma^{raw})^{-1}\mathbf 1$, $\Sigma^{raw}=S(\bar K+\bar D)S$, $S=\mathrm{diag}(\hat\sigma)$, on raw returns. Comparators: RBF head on the same latent; linear latent; 252-day Ledoit–Wolf to constant correlation (analytic, numpy, test 25); MP clip; identity. Best baseline per metric chosen on the validation block. Paired per-date differences, Newey–West (lag 5), one-sided t and p. Pre-registered in `EVAL_PROTOCOL.json`.

**4.10 Directions.** (a) Latent Granger on the test block: for every ordered pair, OLS of $y_{i,t+1}$ on $[1,z_i(t),z_i(t-1),\bar y_{\cdot,t}]$ vs the same plus $z_j(t),z_j(t-1)$; HAC Wald; BH at $q=0.10$ over $N(N-1)$; batched, no loop over pairs. Null calibration by pooled wild bootstrap (§5). (b) $I_{j\to i}=\|\partial z_i/\partial X_j\|_F$ with `jacrev` + `vmap`, mean over the test block (test 27). (c) Export of `{source, target, lag, max_lag, q_value, effect_size, attribution, kind}`.

**4.11 Adapter.** EOD reference and nogp.v1 vector (spec §3.11); intraday snapshot by the approved model of §2.2 with $D_k=1-(1-V_k)(1-\hat\omega)$ (algebraically $\hat\omega+(1-\hat\omega)V_k$, written so that $V_K=1$ gives $D=1$ exactly).

## 5. Implementation decisions and deviations from §3

The full log, with numbers, is in PROGRESS.md (lines **[decision]**). The main ones:

1. **Data loading** — one `fetch_ohlcv` per symbol, then `align_closes(0.90)`, instead of `fetch_aligned_closes` + `align_closes`: `fetch_aligned_closes` intersects dates with `dropna(how="any")` before the coverage rule, against the CLAUDE.md rule.
2. **Granger p-values** — wild bootstrap under the null (Rademacher multipliers on restricted residuals, fixed design, $B=20$, pooled over the $N(N-1)$ pairs), asymptotic $\chi^2$ reported alongside. In the real test-block geometry ($T\approx190$, 18 regressors, 8 restrictions) the $\chi^2$ reference rejects 24 % of true nulls at 5 % and 4 % at 0.1 %; the bootstrap has size 0.053 (SE 0.004).
3. **ln σ̂ standardisation** — rolling 252 days (causal), not expanding from the download start; cumulative sums centred on the first window (no rounding leak from the future).
4. **γ initialisation** — balanced degrees (0.01 froze γ through the softplus slope).
5. **ω̂ estimator** — each (asset, component) winsorised at its own 99.5 % quantile (a pooled cap biased ω̂ downward for large overnight shares).
6. **Checkpoint** — keyed by the sorted *requested* symbols and the params hash; stores the frozen training panel, which `evaluate` reads (Yahoo re-adjusts past closes after dividends).
7. **Test 26** — generator with exactly known pairwise nulls (VAR(1) on $(z,y)$); test 28 split into model claim and plug-in; test 30 with an import hook instead of `sys.modules['torch']=None` (with scipy 1.18.1 the latter breaks `from scipy.stats import chi2`, so no backend module importing scipy.stats can load); tests 8 and 24 with the §3.8 budget.
8. **Ordering** — test 24 implemented in Phase 4 (it needs Ledoit–Wolf).
9. **Point in time** — every panel is cut at `as_of`, loses an unclosed session (a row dated today counts as closed only after 16:15 New York), keeps its last `lookback` rows and only then passes the coverage rule; an analysis date inside the training panel is flagged `in_sample` and its Granger directions are withheld.
10. **One-shot guard** — `evaluate` needs the protocol (params hash and as_of must match) and records (data_sha256, model_hash) in `evaluations.jsonl`; `model_hash` ignores evaluation-only fields, so they cannot reopen a test block.
11. **SGPR in training** — the inducing points are a seeded subset of the initial latents of the training dates; `force_sgpr` forces the path. `static_graph` accepts $W\le N$ (MP clipping keeps the matrix positive definite), so universes above 252 assets reach the GP.

## 6. The exported graph and Orca

**What is exported.** A list of directed edges `source → target` (BH discoveries of the latent Granger test on the test block), each with `lag` = 1 (the earliest lag at which the source enters), `max_lag` = 2, `q_value`, `effect_size` (partial $R^2$), `attribution` (mean $\|\partial z_t/\partial X_s\|_F$) and `kind = "granger_predictive_direction"`. It is a time-ordered *hypothetical parent graph*: cycles are allowed, and parents are read strictly before the child's date.

**How it maps onto Orca (§1).** Orca takes the graph $G$ as given and learns, per node $v$, a mechanism $F_v(H_v(t),N_v(t),t)$ on the parents' history read strictly before $t$. The exported edges can be used directly as $\mathrm{pa}(v)$ (each asset is a node, plus the implicit self-loop that our restricted regression already contains), and the time ordering of the Granger regressors matches Orca's temporal-priority principle. Orca's deep-set operator would then replace our linear lag regressions as $F_v$.

**What is missing for a real SCM** (none of it is implemented, and nothing here is labelled causal):
- *Causal sufficiency.* The graph is from pairwise predictive tests with only a market factor as control. Common drivers outside the universe (rates, macro news, sectors not in $z$) are not controlled; with small $N$ a market factor that contains $1/N$ of each parent makes every other source "predictive" (PROGRESS, Phase 4).
- *Mechanisms.* No $F_v$ is learned; the GP models a conditional covariance, not a structural equation.
- *Exogenous noise.* No noise model, no abduction (additive residuals or the OT coupling of Orca's appendix B).
- *Interventions.* There is no `do()` and no interventional or counterfactual query; under the physical measure the data contain no interventions on prices.
- *Invariance.* Orca needs mechanisms that stay invariant under intervention; market mechanisms are non-stationary (that is precisely what Σ(z) models).
- *Graph validity.* Orca's guarantees assume a correct graph; ours is the output of a multiple-testing procedure with FDR 10 %.

## 7. Results and measurements

**7.1 Key tests** (numbers from the verification run; thresholds never relaxed).

| Test | Property | Result |
|---|---|---|
| 1–7, 9–13 | Laplacian, filter, GFT, gradcheck (also w.r.t. $L$ on a degenerate spectrum) | reached |
| 8 (slow) | regime change moves $\bar\lambda_2$ by > 4 HAC SE (lag $P-1=20$) | **not reached**: Δ = 0.0363, SE 0.0130, t = 2.78. The untrained model at the same seed gives t = 8.52 |
| 14–17, 19 | kernel = σ²·RBF, PSD, numpy reference, SPD Σ for extreme inputs, exact LL | reached |
| 18 | non-linear Σ(x) | (a), (c) reached in 1-D and 2-D; (b) 4/5 in 1-D (**not reached**), 5/5 in 2-D; (d) negative control **not reached** (CV 0.06–0.43; 2-D LPD 12–35 % below RBF) |
| 20 | SGPR bound ≤ exact, equality at inducing = inputs, monotone | reached; the SGPR path is also exercised in training |
| 21–23 | no look-ahead (bit for bit), embargo and test block untouched (indices and data read), determinism | reached |
| 24 (slow) | out-of-sample LL beats Ledoit–Wolf on a known PS-GP | reached: Δ = 1.90 per date, 5.6 HAC SE |
| 25–27 | LW analytic, Granger FDR/power/null, attribution = finite differences | reached: FDR 0.044 (SE 0.016), power 0.975, null P(any) = 0.100; size 0.053 in the real geometry (χ²: 0.242) |
| 28–32 | intraday p-values, LLM payload, degraded route/no torch, isolation, forbidden paths | reached |

**7.2 Synthetic dry-run** of the full CLI. These are not real data: 107 SYN### assets from a 3-factor + 11-sector GARCH(1,1) model with $t_5$ innovations, 1265 days, `as_of` 2026-09-30. A copy of the protocol with the same params hash was used; the checkpoint lives in the scratchpad and is not committed.

- **Training.** 15 fits in 2323 s on 2 threads. The 5 main seeds took 653 s and stopped early at epochs 28–39. There are 23,641 parameters, i.e. 0.39 per observation ($T\cdot N$).
- **Test block** (2026-01-08 – 09-29, 189 dates; best baseline on validation: Marchenko–Pastur for both metrics):

| | mean LL / date | GMV realised variance |
|---|---|---|
| model | −141.83 | 2.12e−5 |
| RBF head | −142.04 | 2.28e−5 |
| linear latent | −142.86 | 1.99e−5 |
| Ledoit–Wolf | −146.46 | 2.24e−5 |
| Marchenko–Pastur | −142.56 | 1.89e−5 |
| identity | −156.73 | 2.91e−5 |

- **Model vs MP.** LL: t = 2.57, p = 0.005. GMV: t = −2.11, p = 0.98, so the model is *worse* than MP.
- **Granger directions.** 0 BH discoveries with the bootstrap, against **1338 / 11,342 with $\chi^2$**. The DGP has no lead–lag, so all the $\chi^2$ discoveries are false; this is the empirical case for §5.2.
- **Status.** The pipeline runs end to end. These numbers say nothing about real markets.

**7.3 Real data.** Pending: the build environment's network policy denies `query1.finance.yahoo.com` / `query2.finance.yahoo.com`. The protocol is committed (sha256 `ae0c1362…f3452c`, PROGRESS). The run is
`train --symbols-file agent/universe_v2.csv --as-of 2026-09-30` → `evaluate` (it checks the protocol) → `analyze`.

**7.4 Benchmarks.** SYNTHETIC universe of 107 assets; 4-vCPU Xeon @ 2.8 GHz (not the spec's i7-1360P); 2 threads under the CLI policy. Final verification run:

| Case | Measured | Target |
|---|---|---|
| Training, 1 seed (1260 days, 567 training dates ≥ 500; §3.8 budget, early stop at epoch 41) | 202 s | ≤ 15 min |
| Peak RSS in training (subprocess, `getrusage`) | 783 MB | ≤ 3 GB |
| Analysis from a 5-seed checkpoint | 0.61–0.65 s | ≤ 5 s |
| Intraday snapshot (N = 107) | ≤ 0.038 s (median 0.028 s) | ≤ 0.2 s |

Before the kernel recomputation of the second review round, the same training took 160 s with 826 MB.

**7.5 Verification run.** `RUN_SLOW=1 pytest tests/test_neural_operators.py tests/test_neural_operator_gp_service.py tests/test_neural_operator_gp_benchmark.py -v -rs`:
- 73 tests: 70 passed, **0 skipped**;
- 3 failed, exactly the thresholds recorded as "non raggiunto": test 8, and test 18 for d = 1 and d = 2.

The full suite (`tests/`, the nogp files excluded) has 865 passed. Its only failures are the pre-existing ones (4 in `test_dislocation_hunter`, 1 in `test_markov_backtest`, the `test_quant_api` collection error).

## 8. Caveats (also in the API payload)

1. **Overfitting.** The parameter count is large relative to the data; the ratio of parameters to observations (T·N) is reported by training and by the API.
2. **Gaussian tails.** The Gaussian likelihood understates heavy tails, so Mahalanobis p-values are optimistic in the tails.
3. **Identifiability.** The latent $z$ is not identifiable (rotations, reparametrisations); its coordinates must not be interpreted, and Granger runs on the seed-0 latent only.
4. **Not causality.** Granger directions are predictive, not causal; the Orca SCM is not implemented (§6). The market factor controls confounding only in part, and its $1/N$ share of each parent creates spurious pairwise predictability when $N$ is small.
5. **Single split.** One pre-registered train/validation/test split.
6. **Physical measure.** Descriptive analysis under P, not a trading signal: in this repository eleven backtests of signal families were noise or non-alpha.
7. **Intraday.** For bars before the close, the correlation of the partial return is assumed equal to the close-to-close correlation. With $\hat\omega$ and $V_k$ estimated on 600 past sessions, KS with $n=3000$ detects the plug-in error at bars $k<K$ in 15 % of seeds (0 % at $k=K$). A scalar ω and per-asset ω give indistinguishable global p-values, because the mean of $d^2$ is preserved.
8. **Granger in small samples.** The HAC Wald is calibrated by bootstrap, not by $\chi^2$. The bootstrap reproduces heteroskedasticity, but not serial dependence of the errors under the null.
9. **Negative control of Σ(x).** On stationary data the learned lengthscale field is not constant (CV 0.06–0.43) and in 2-D it loses predictive density against RBF (test 18, "non raggiunto"). A non-constant Σ(z) on real data is therefore not, by itself, evidence of non-stationarity.
10. **Spectral gap and regimes.** The trained operator's $\lambda_2(t)$ moves at a regime change by less than 4 HAC SE (t = 2.78, test 8 "non raggiunto"), less than at initialisation (t = 8.52): training does not sharpen the graph's response to a structural break, so $\lambda_2(t)$ should not be read as a break detector.

## 10. References
Paciorek & Schervish (2006), Environmetrics 17; Gibbs (1997), PhD thesis; Titsias (2009), AISTATS; Bauer, van der Wilk & Rasmussen (2016), NeurIPS; Defferrard, Bresson & Vandergheynst (2016), NeurIPS; Hammond, Vandergheynst & Gribonval (2011), ACHA; Li et al. (2021), ICLR; Chung (1997), *Spectral Graph Theory*; Ledoit & Wolf (2004), J. Portfolio Manag.; Benjamini & Hochberg (1995), JRSS-B; Newey & West (1987), Econometrica; Engle & Colacito (2006), JBES; Gardner et al. (2018), NeurIPS; Davidson & Flachaire (2008), J. Econometrics (wild bootstrap); Großmann, Selby & Vollmer (2026), arXiv:2607.27867.
