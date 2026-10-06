"""
models.mssa — Multichannel Singular Spectrum Analysis (pure, no I/O).
================================================================================
Fourth non-stationary pillar of the engine: block trajectory (Hankel)
embedding of a multichannel series, thin SVD (Broomhead–King lag
covariance), Monte Carlo SSA against an AR(1) / random-walk-AR(1) null,
trend / oscillation / noise grouping with FFT diagonal averaging, a causal
structural-break indicator on the explained energy of the leading
ST-EOFs, and a versioned dimensionless feature vector for Fast-Pulse and
the Governor LLM (opt-in adapter, not wired into the Elfo v2 cycle).

Formalism, caveats and decisions: docs/mssa/MSSA_NOTES.md.
"""

from .analysis import analyze, run_mssa_analysis
from .breaks import (break_reference, break_series, calibrate_break_alarm,
                     robust_z)
from .features import (MSSA_ASSET_SCHEMA, MSSA_FEATURE_TAG,
                       MSSA_GLOBAL_SCHEMA, MSSA_SCHEMA_VERSION,
                       MSSAFeatureVector, MSSAPulseSnapshot, eod_reference,
                       feature_vector_from_result, pulse_snapshot)
from .types import (MSSA_VERSION, PRESET_DAILY, PRESET_H60, BreakSeries,
                    ComponentSpectrum, MonteCarloTest, MSSABreakParams,
                    MSSABreakReference, MSSADecomposition, MSSAError,
                    MSSAInputError, MSSAParamError, MSSAParams, MSSAPreset,
                    MSSAReconstruction, MSSAResourceError, MSSAResult)

__all__ = [
    "MSSA_VERSION", "MSSA_SCHEMA_VERSION", "MSSA_GLOBAL_SCHEMA",
    "MSSA_ASSET_SCHEMA", "MSSA_FEATURE_TAG", "PRESET_DAILY", "PRESET_H60",
    "analyze", "run_mssa_analysis", "break_series", "break_reference",
    "calibrate_break_alarm", "robust_z", "eod_reference", "pulse_snapshot",
    "feature_vector_from_result", "MSSAParams", "MSSABreakParams",
    "MSSAPreset", "MSSAResult", "MSSADecomposition", "ComponentSpectrum",
    "MonteCarloTest", "MSSAReconstruction", "BreakSeries",
    "MSSABreakReference", "MSSAFeatureVector", "MSSAPulseSnapshot",
    "MSSAError", "MSSAInputError", "MSSAParamError", "MSSAResourceError",
]
