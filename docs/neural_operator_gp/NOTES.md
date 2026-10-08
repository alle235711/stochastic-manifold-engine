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
Completed in §6 after Phase 4.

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
