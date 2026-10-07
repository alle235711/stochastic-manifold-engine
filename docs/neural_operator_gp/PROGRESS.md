# HG-GFNO + non-stationary GP — progress log

Branch `feature/neural-operator-gp` from `origin/claude/elfo-dss-v2` (4a7403a). One dated line per phase; resume from the first phase not marked done.

- 2026-10-07 Phase 0 — **STOPPED (not done)**.
  - **Done:**
    - required reading;
    - venv synced with `backend/requirements.txt`;
    - baseline `test_metric_graph_build test_rough_proxies test_agent_v2_pulse test_server_env_order`: 35 passed;
    - Orca read from the official repository's PDF and notebooks (`arxiv.org` blocked), summary in NOTES §1.
  - **Blocked:**
    - (a) §0.3 — `download.pytorch.org` is unreachable (proxy 403 from both curl and pip), so torch/gpytorch are not installed, and the PyPI CUDA wheel is forbidden;
    - (b) §0.5 — §3.11's $r_{t,k}$ from the open with an overnight-excluded $V_k$ is inconsistent with the close-to-close $\Sigma^{raw}$; counterexample and two consistent alternatives in NOTES §2;
    - (c) Phase 6 has no real data: Yahoo is unreachable (403) and there is no market cache.
  - **Resume:** Phase 0 from the torch/gpytorch installation step, once the index is reachable and the decision on §3.11 is taken.
