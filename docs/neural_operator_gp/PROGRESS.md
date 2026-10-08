# HG-GFNO + non-stationary GP — progress log

- **Branch:** `feature/neural-operator-gp`, from `origin/claude/elfo-dss-v2` (4a7403a).
- One dated line per phase; work resumes from the first phase not marked done.
- Decisions taken autonomously are marked **[decision]**, with their rationale.

- 2026-10-07 Phase 0, first attempt: **stopped**.
  - `download.pytorch.org` was unreachable (proxy 403).
  - The spec's §3.11 intraday formula was inconsistent. Monte Carlo counterexample with N = 107 and overnight share ω = 0.25: the nominal 5 % test fired with probability 2.9·10⁻⁵ and the mean p-value was 0.93; the consistent version gave uniform p-values.
  - Baseline: 35 passed.
- 2026-10-08 Phase 0: **done**.
  - **Domains.** The user allowed `download.pytorch.org` and arXiv (first reachability check passed); Yahoo is still blocked.
  - **torch.** `torch==2.14.1+cpu` was downloaded from `download.pytorch.org` (the index points to `download-r2.pytorch.org`, which is blocked), checked against its sha256 and installed locally. Then `gpytorch==1.15.2`, constrained to the CPU torch (it brings `linear_operator==0.6.1`).
  - **Incident (fixed).** A first `pip install gpytorch` pulled torch+cu130 and the CUDA stack from PyPI. It was uninstalled at once and the pip cache purged; no `nvidia-*`, `cuda-*` or `triton` package remains.
  - **`requirements-ml.txt`** added; `requirements.txt` unchanged.
  - **Orca.** Confirmed on arXiv (v1, 30 Jul 2026); appendices A and B read; summary in NOTES §1.
  - **User decisions recorded** in NOTES §2: test 17 with the c·tanh bound; §3.11 with a per-asset ω and the previous close as reference.
  - **Baseline** (with torch installed): 35 passed. Importing `agent.daemon`, `agent.cycle_v2` and `agent.pulse` does not load torch.
  - **[decision] Phase 6.** Real training cannot download prices: Yahoo endpoints return 403 and there is no `market_cache.db`. No substitute data will be passed off as real. `EVAL_PROTOCOL.json` will be committed as a pre-registration, and the one-shot evaluation stays pending until real data is available. The CLI will accept an optional local closes file, and the pipeline and benchmark will be run on a synthetic universe of the same size, clearly labelled.
- 2026-10-08 Phase 1: **done**.
  - **Modules.** `types.py` (params, exceptions, hash); `preprocessing.py` (added module: causal returns, EWMA σ̂, windows X, targets); `graph.py` (static kNN∪MST graph in numpy and `HybridGraphLaplacian` in torch, defined only when torch is present); `spectral.py` (Chebyshev recursion, eigh evaluation, GFT, bands); lazy `__init__`.
  - **Tests:** 20 passed. They cover 1–7, 9, 10 and 12, plus the filter/Laplacian parts of 11 and 13 (the HG-GFNO layer and the kernel are added in their phases), EWMA bit for bit, windows/targets, and kNN∪MST. flake8 clean.
  - **[decision] EWMA.** The EWMA is a recursion over dates, vectorised over assets, with exactly the operations of `ewma_standardize`. `scipy.signal.lfilter` uses FMA and differs by one ulp, and an axis-0 `np.mean` changes the summation order of the seed. Bit-for-bit equality is tested.
  - **[decision] γ.** γ is initialised to 0.01: the adaptive term then starts at about one static-edge weight per node for N ≈ 100.
  - **[decision] Causal standardisation of ln σ̂.** Expanding mean/sd from the first defined σ̂ up to t, applied to the whole window of t.
