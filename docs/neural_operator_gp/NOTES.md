# HG-GFNO + non-stationary GP (`nogp.v1`) — notes

Branch `feature/neural-operator-gp` from `origin/claude/elfo-dss-v2` (4a7403a).

**Status: Phase 0 stopped on two hard rules of the master prompt.** No model code exists yet.

1. **§0.3.** The PyTorch CPU index `download.pytorch.org` is not reachable from this sandbox.
   - `curl` and `pip` both get `CONNECT tunnel failed, response 403` from the egress proxy.
   - PyPI is reachable, but its Linux `torch` wheel pulls the multi-GB CUDA stack, which the prompt forbids.
2. **§0.5.** The intraday snapshot formula of §3.11 is inconsistent; see §2 below for the numerical counterexample.

A third obstacle does not stop Phase 0 but blocks Phase 6: there is **no real price data**.
- `query1.finance.yahoo.com` is rejected by the same proxy (403).
- No `backend/data/market_cache.db` exists in the checkout.

Every output of this module is meant to be **descriptive / advisory**, not a trading signal.

## 1. Orca (Großmann, Selby, Vollmer 2026, arXiv:2607.27867)

### Access
- `arxiv.org` is blocked by the egress proxy.
- The paper was read from the PDF committed in the official repository: `https://github.com/gerritgr/orca`, file `2026.Grossmann.OrcaNeuralOperatorsForCausalReasoningInContinuousTime.pdf`, fetched through `raw.githubusercontent.com`.
- The README and the notebooks `running_example.ipynb` and `exp2_tumor_growth.ipynb` were read the same way.
- `exp1_data_efficiency.ipynb` and the paper's appendix were **not** read.
- Authors: Gerrit Großmann, David A. Selby, Sebastian Vollmer (DFKI, Kaiserslautern).

### Model class
A cyclic continuous-time causal model on $[0,T]$ is a tuple $(G, F_v, N_v)$.
- **Graph.** $G$ has nodes $V=\{1,\dots,n\}$ and directed edges. Cycles are allowed. $\mathrm{pa}(v)$ is the set of incoming edges, with an implicit self-loop $v\in\mathrm{pa}(v)$.
- **Noise.** Each node has an exogenous noise input $N_v$, a stochastic process on $[0,T]$ sampled independently (Brownian motion "or similar").
- **Node values.**

$$x_v(t)=F_v\big(H_v(t),N_v(t),t\big),\qquad H_v(t)=\{(u,t',x_u(t'))\mid u\in\mathrm{pa}(v),\ t'<t\}.$$

Parents are read **strictly before** $t$: this is the temporal priority principle, the "arrow of time". The self-loop lets a node depend on its own past without instantaneous circularity.
- **Additive-noise special case:** $x_v(t)=F_v(H_v(t),t)+N_v(t)$ (eq. 4). The paper assumes it for the main method, because the noise can then be recovered as a residual.

### Simulation and semantics
- **Forward sweep.** On a time grid, sample the noise first, then sweep forward. Unrolled in time, the dependencies form a DAG even when $G$ has cycles.
- **Trajectories.** Each sweep gives piecewise-constant, right-continuous trajectories. The semantics is the weak limit as the grid is refined.
- **Regularity.** The paper notes that regularity assumptions on mechanisms and noise remain the modeller's responsibility.

### Data, architecture, training
- **Data.** Irregular measurements of all nodes for a population of subjects (for simplicity, measured at the same time points).
- **The graph $G$ is assumed known**, not learned.
- **Mechanism.** Each mechanism is a deep-set operator:

$$\hat x_{i,v}(t)=\rho_{\theta_2}\Big(t,\sum_{(i,u,t',x)\in S^i_v(t)} w_{t'}\,\phi_{\theta_1}(u,t',x)\Big),$$

  - $S^i_v(t)$ holds the parents' measurements strictly before $t$.
  - $w_{t'_k}=\tfrac12(t'_{k+1}-t'_{k-1})$ are quadrature weights, so the sum approximates $\int_0^t\phi(u,s,x_u(s))\,ds$ and the result does not depend on how densely the data are sampled.
  - The design is motivated by the DeepSets representation theorem and by MIONet.
- **Loss.** Subject-normalised MSE (eq. 5).
- **Running-example variant.** A "kernel operator" $I_i(t)=\int_0^t K_{\theta_1}(t-s)E_i(s)\,ds$ plus a head $\rho_{\theta_2}(A_i(t),t)$ (eq. 3).

### Interventions and counterfactuals
- **Interventions.** $\mathrm{do}(x_v(t)=e,\ t\in[t_1,t_2])$ replaces node $v$'s mechanism on that interval. The noise distribution is then pushed through the intervened model by forward sweeps, which gives dose–response curves, ATE and CATE.
- **Counterfactuals with additive noise.** The noise is the residual between observation and prediction; it is held fixed while re-simulating under the intervention.
- **Non-additive noise.** This case is only "sketched", under two assumptions:
  - a known noise model;
  - a score of compatibility between a noise trajectory and an observed trajectory, for example **monotonicity**, which turns the noise into a time-varying rank.
- **The coupling algorithm:**
  1. sample $K\ge M$ noise trajectories;
  2. fit the mechanism ignoring the latent noise, and use the residual trajectories as proxies;
  3. couple residuals and noise samples by optimal transport (the code uses Sinkhorn on rank trajectories, with `SINK_REG=0.02` and 400 iterations, then a hard one-to-one assignment), rejecting the unused samples;
  4. refit the mechanism with the coupled noise as an extra input.

  Counterfactuals then re-integrate the learned mechanism with the coupled noise held fixed. In `exp2_tumor_growth` this is a Gompertz model with a multiplicative sensitivity `softplus(b + w ε)`.

### Assumptions stated by the authors
For a causal interpretation:
- a correct and **causally sufficient** graph;
- mechanisms that stay invariant under the interventions;
- enough support for the parent histories and the intervention levels.

Individual counterfactuals also need a correctly specified noise model and an identifying assumption such as additivity or monotonicity.

### Experiments
All experiments are synthetic:
- the running example (age, exercise and health, with feedback H → E at delay Δ = 1);
- glucose–insulin convergence under resolution refinement;
- tumour growth with non-additive noise.

The authors call the individual counterfactuals "a diagnostic for the model class, not claims about any real trajectory".

### Limitations stated by the authors
- The graph is given, not learned.
- Causal sufficiency is assumed.
- Predictive fit does not certify a causal decomposition.
- The non-additive coupling is only sketched.
- The data model is idealised: noise-free and synchronous.
- Convergence is asymptotic.

### Code
- `pyproject.toml`: `causal-neural-operators` 0.1.0, `torch>=2.2`, CPU only.
- Three self-contained notebooks with fixed seeds.
- In the running example the exercise mechanism is known; health is learned by "blind", "kernel" and "universal" (deep-set) operators.
- Interventional curves use fresh noise draws (common random numbers). No abduction is used there.

### Preliminary mapping to this task (§3.10 c, to be completed in Phase 4)
- **What carries over.** The exported list `{source, target, lag ≥ 1, q_value, effect_size, attribution}` is a time-ordered *hypothetical* parent set. It is compatible with Orca's $\mathrm{pa}(v)$: cycles are allowed, and parents are read strictly in the past.
- **What is missing for an SCM:**
  - per-node mechanisms $F_v$ trained on parent histories;
  - a noise model $N_v$ and its inference (residual or OT coupling);
  - intervention semantics;
  - the assumptions of causal sufficiency and mechanism invariance.

  A Granger direction controlled only by a market factor provides none of these.

## 2. Spec issue: §3.11 intraday Mahalanobis (stop rule §0.5)

### What §3.11 says
- $r_{t,k}$ is the return **from the session open** to the close of bar $k$.
- $V_k$ is the cumulative intraday variance fraction from `models.pulse.profile`, **overnight excluded**, so $V_K=1$.
- Model: $r_{t,k}\sim\mathcal N(0,V_k\Sigma^{raw}_t)$.

### Why this is inconsistent
$\Sigma^{raw}_t=S(\bar K+\bar D)S$ is the covariance of the **close-to-close** return $r_{t+1}=\ln(P_{t+1}/P_t)$, because $y_{t+1}=r_{t+1}/\hat\sigma_t$.

Let the overnight share of the close-to-close variance be $\omega$. Then the open-to-close-of-bar-$k$ return has covariance $(1-\omega)V_k\Sigma^{raw}$, not $V_k\Sigma^{raw}$. Consequently $d^2_k\sim(1-\omega)\chi^2_N$, not $\chi^2_N$.

The repository's own Fast-Pulse is consistent:
- `models/pulse/profile.py`: bar 1 includes the overnight gap from $C_{t-1}$, so $V_k$ is a fraction of the close-to-close variance;
- `models/pulse/detectors.cumulative_z`: measures from $C_{t-1}$.

### Numerical counterexample
Reproduced by the script below; Monte Carlo with a random SPD $\Sigma$; the "exact" column is the closed form $P(\chi^2_N>q_{0.95}/(1-\omega))$.

| N | ω | k | spec $P(p\le 0.05)$ (exact) | spec mean p | KS p (spec) | consistent $V_k$: $P(p\le0.05)$, KS p |
|---|---|---|---|---|---|---|
| 1 | 0.15 | 7 | 0.0340 (3.35e-2) | 0.527 | 3e-295 | 0.0504, 0.07 |
| 1 | 0.25 | 7 | 0.0235 (2.36e-2) | 0.546 | 0 | 0.0500, 0.98 |
| 107 | 0.15 | 7 | 0.0014 (1.55e-3) | 0.797 | 0 | 0.0521, 0.10 |
| 107 | 0.25 | 7 | 0.0000 (2.89e-5) | 0.930 | 0 | 0.0500, 0.63 |
| 107 | 0.35 | 7 | 0.0000 (5.84e-8) | 0.986 | 0 | 0.0499, 0.34 |

With the universe of 107 assets and an overnight share of 25 %, the nominal 5 % test fires with probability 3·10⁻⁵, and p-values concentrate near 1. Test 28 (uniformity *under the model*) would still pass, because it never confronts the overnight gap.

```python
import numpy as np
from scipy import stats
rng = np.random.default_rng(20261007)
u = np.array([1.0, 1, 1, 1, 1, 1, 0.5]); U = np.cumsum(u / u.sum())   # V_k of the spec, V_K = 1
N, w, k = 107, 0.25, 7
A = rng.standard_normal((N, 3)); Sig = A @ A.T + np.diag(rng.uniform(0.5, 1.5, N))
r = (np.linalg.cholesky(Sig) @ rng.standard_normal((N, 20000))).T * np.sqrt((1 - w) * U[k - 1])
d2 = np.einsum("ij,ij->i", r @ np.linalg.inv(U[k - 1] * Sig), r)
print(np.mean(stats.chi2.sf(d2, N) <= 0.05), stats.chi2.sf(stats.chi2.isf(0.05, N) / (1 - w), N))
```

### Consistent alternatives (decision needed)
- **(A) Keep the open anchor.** Estimate the profile with `models.pulse.profile.estimate_profile` on $K+1$ segments: [overnight $C_{t-1}\to O_t$, $O_t\to P_1$, $P_1\to P_2$, …]. Use $V_k=\sum_{j=1}^{k}v_j$, which excludes the overnight share $v_0$, so $V_K=1-v_0$.
- **(B) Align with the existing Fast-Pulse.** Measure $r_{t,k}$ from $C_{t-1}$ and use `cumulative_profile` as it is, so $V_K=1$ and the same references, profile and bar conventions as the frozen pulse layer apply.

## 3. Plan (Phases 1–6, once unblocked)

1. **Phase 1.** `types.py`, `graph.py` (static kNN∪MST graph, `HybridGraphLaplacian`), `spectral.py` (Chebyshev path and the eigh/GFT analysis path). Tests 1–7, 9–13.
2. **Phase 2.** `kernels.py` (Paciorek–Schervish kernel, chunked by `max_bytes`) and `gp.py` (exact batched GP via gpytorch with forced Cholesky; heteroscedastic Titsias bound via Woodbury). Tests 14–20.
3. **Phase 3.** `layers.py` (HG-GFNO), `training.py` (60/20/20 split with embargo P, Adam, early stopping, 5-seed ensemble, determinism). Tests 21–23, then 8 and 24 (slow).
4. **Phase 4.** `evaluation.py` (out-of-sample log-likelihood, GMV, Ledoit–Wolf constant-correlation, MP, identity, Newey–West) and `directions.py` (batched latent Granger with BH; `jacrev` attribution). Tests 25–27.
5. **Phase 5.** `features.py` (EOD reference, intraday snapshot per the decision on §2), service, CLI, route, `server.py`. Tests 28–32.
6. **Phase 6.** `EVAL_PROTOCOL.json` commit → real training (requires price data) → one-shot out-of-sample evaluation → benchmark → docs → draft PR.

### Implementation choices already fixed (spec under-determined)
- **Causal standardisation of $\ln\hat\sigma$.** Expanding mean and standard deviation up to $t$ (inclusive), applied to the whole window.
- **$\hat\sigma$.** It comes from the EWMA recursion of `ewma_standardize`, which returns only $y$. The module re-derives $\hat\sigma$ with the same recursion and tests that $y$ matches `ewma_standardize` bit for bit.
- **2-D field in test 18.** $\ell^*(x)=0.05+0.45\,\mathrm{sigmoid}(8x_1)$, isotropic.
- **Granger latent.** Taken from the first ensemble seed, because latents are not identifiable across seeds.
