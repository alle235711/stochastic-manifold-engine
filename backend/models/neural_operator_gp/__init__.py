r"""
models.neural_operator_gp — HG-GFNO encoder + Paciorek–Schervish GP (nogp.v1).
================================================================================
A hybrid graph Fourier neural operator (HG-GFNO) maps causal window
features of every asset to a latent $z_i(t)$; a non-stationary
Paciorek–Schervish kernel on the latent gives the cross-sectional
covariance $K_t$ of the next standardised returns. Descriptive / advisory
only (see ``docs/neural_operator_gp/NOTES.md``).

Importing this package never imports torch: the numpy modules
(``types``, ``preprocessing``, ``graph`` static part, ``evaluation``,
``directions`` Granger part, ``features``) work without the ML extra, and
the torch-backed names below are resolved lazily on first access.
"""

from __future__ import annotations

import importlib
from typing import Any

from .types import (ML_MISSING_REASON, NOGP_VERSION, NOGPDependencyError,
                    NOGPError, NOGPInputError, NOGPNumericalError,
                    NOGPParamError, NOGPParams, NOGPResourceError)

_LAZY = {
    "HybridGraphLaplacian": "graph",
    "ChebyshevGraphFilter": "spectral",
    "HGGFNO_Layer": "layers",
    "HGGFNOEncoder": "layers",
    "NonStationaryPaciorekKernel": "kernels",
}


def ml_available() -> bool:
    """True when torch and gpytorch can be imported."""
    try:
        importlib.import_module("torch")
        importlib.import_module("gpytorch")
    except ImportError:
        return False
    return True


def __getattr__(name: str) -> Any:
    mod = _LAZY.get(name)
    if mod is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    try:
        module = importlib.import_module(f"{__name__}.{mod}")
    except ImportError as exc:
        raise NOGPDependencyError(ML_MISSING_REASON) from exc
    return getattr(module, name)


__all__ = ["NOGP_VERSION", "NOGPParams", "NOGPError", "NOGPInputError",
           "NOGPParamError", "NOGPResourceError", "NOGPNumericalError",
           "NOGPDependencyError", "ML_MISSING_REASON", "ml_available",
           *_LAZY]
