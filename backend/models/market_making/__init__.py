"""
models/market_making — pure mathematics of passive market making under the strict fill rule (crypto C1).

Theory, statements, proofs and their status labels: docs/crypto/C1_THEORY.md (section numbers below refer to it).

  pnl.py          §1  exact P&L identity (spread + markout + residual inventory − fees − funding), daily metrics
  fill_model.py   §2  trade-through rule, sweeps, exponential-intensity local likelihood (causal), bounds, Hawkes
  quoting.py      §3  GLFT: closed form, exact non-autonomous ODE, theta-form HJB by finite differences,
                      adiabatic approximation (zero and first order), spectral gap / epsilon
  markout.py      §4  markout curve with HAC / block-bootstrap errors, no-quote condition
  feasibility.py  §5  feasibility limit (required net capture per unit of turnover)
  stats.py        §6  Newey–West, circular block bootstrap, Benjamini–Hochberg, MDE

Pure: numpy / scipy only, no I/O, no state outside explicit objects. `crypto/mm` does the I/O.
"""

from .causal import LookAheadError

__all__ = ["LookAheadError"]
