"""
models/ceiling — the growth ceiling with side information and proportional transaction costs.

Theory, statements, proofs and their status labels: docs/research/CEILING_THEORY.md (section numbers below refer
to it). Lean 4 formalisation of the discrete base case: research/lean/Ceiling/.

  discrete.py        §2  horse race with side information and a cost per unit of rebalancing turnover: clipped
                         likelihood-ratio rule, ceiling Gamma(c), information–turnover function, carried bets
  nonstationary.py   §3  slowly varying laws: tracking cost Theta(eps^(2/3)), pooled vs local information
  bounds.py          §4–§5  one risky asset: exact duality on a finite support, pointwise threshold, Gaussian
                         form Lambda(k), leverage cap, concentrated signals, required rho, verdicts
  mi.py              §6  mutual information: KSG, Gaussian copula, block bootstrap / block permutation, local in time
  costs.py           §4.2  cost per unit of turnover: fees, spread, markout, OHLC proxies
  synthetic.py       processes with known information and known costs (verification)

Pure: numpy / scipy only, no I/O, no state outside explicit objects. `research/ceiling` does the I/O.
"""
