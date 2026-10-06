# M-SSA — progress log

Branch `feature/mssa` from `claude/elfo-dss-v2` (contains 4a7403a). No push.

- 2026-10-07 Phase 0 — preflight: working tree clean; `feature/intraday-sniper` absent in this clone (not merged, not depended on); numpy 2.4.4, scipy 1.17.1, pandas 3.0.2 (venv with system site-packages); baseline `test_wavelet_core test_rough_regimes test_agent_v2_elfo test_agent_v2_pulse test_server_env_order`: 41 passed, 1 skipped.
- 2026-10-07 Phase 1 — types.py, embedding.py, decomposition.py; tests 1-4, 7 (+ params, window validation): 15 passed; flake8 clean.
- 2026-10-07 Phases 2-3 — preprocessing.py (added), reconstruction.py, filterbank.py, spectrum.py (classification + MC-SSA), analysis.py (orchestrator, added); tests 5, 6, 8, 9: 30 passed; flake8 clean. Note: MC data-basis diagnostic computed one series at a time for bitwise batch invariance. Observed power limitation of the fixed-sequence own-basis test (sinusoid ranked first under a log_price RW null: p_1 = 0.88, p_2 = 0.01 -> k* = 0), documented in MSSA_NOTES.
- 2026-10-07 Phase 4 — breaks.py (rolling causal S_t, E_in/E_out, Delta, Delta_eta, projection distance, scale ratio, channel blame, robust causal z, one-sided alarm via regimes.detect_regimes on z+, EOD reference, ARL0 calibration via regimes.arl0_estimate); test 10: 39 passed total; causality and chunking invariance hold bit for bit; flake8 clean.
- 2026-10-07 Phases 5-6 — features.py (mssa.v1 schema, MSSAFeatureVector, LLM payload, EOD reference, pulse snapshot), services/mssa_service.py (MSSAPanel, MSSAService), routes/mssa.py (GET /api/mssa/analysis, data 900 s / result 60 s caches), server.py wiring (2 lines); tests 11, 12 + test_mssa_service.py: 49 passed; non-wiring guard green; flake8 clean.
