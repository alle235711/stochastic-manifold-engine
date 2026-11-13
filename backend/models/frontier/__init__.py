"""
models/frontier — the discovery frontier: what an edge is worth to someone who must first find it, prove it and
move it to an instrument they can trade.

Theory, statements, proofs and their status labels: docs/research/DISCOVERY_FRONTIER.md (section numbers below refer
to it). Lean 4 formalisation of the finite core: research/lean/Ceiling/Ceiling/Discovery.lean.

  evidence.py   §2, §6  growth <= learnable information D = KL(mixture || null) (Thm 2.1), testing lower bounds
                        (Bretagnolle–Huber, Pinsker), Gaussian required information / power, deflated-Sharpe
                        benchmark, effective breadth tr(R^-1 R_z), evidence carried by one P&L stream
  needle.py     §3      one real edge among K candidates: (G − log K)^+ <= D <= E log(1 + e^(l − log K)) (Thm 3.1),
                        Gaussian closed bounds, the exact lottery family, Monte Carlo of the exact value
  learning.py   §4–§5   Bayesian learner with a cost per bet: dead zone, tuition C1, false-discovery loss L0,
                        first-trade probabilities (Thm 4.2–4.4), unknown sign, decaying edge, a discrete simulator
  transfer.py   §7      signal observed on instrument A, executed on B: exact decomposition, transfer through a
                        common factor (eta^2_B = rho^2 eta^2_F), soft-threshold growth, a synthetic two-leg market

Pure: standard-library maths, numpy and scipy only; no I/O, no state. Synthetic experiments verify the mathematics
(tests/test_frontier_*.py); none of them is market evidence.
"""
