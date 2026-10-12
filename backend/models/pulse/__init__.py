"""
models.pulse — Fast-Pulse, the intraday sentinel of the Elfo DSS v2
(blueprint v2 §3.2, ADR-03). Pure functions on numpy arrays; no I/O.

A separate family of estimators on 60-minute bars: the intraday variance
profile (profile), the standardised cumulative move and the event
classification (detectors), the multiple-look threshold z* and the systemic
breadth threshold B* (calibration). Daily quantities (sigma_hat_1, exit
levels) enter only as frozen references from the last completed EOD cycle.
"""

from .calibration import calibrate, calibration_version
from .detectors import (
    breadth, classify_bar, cumulative_z, exit_proximity,
)
from .profile import bar_returns, cumulative_profile, estimate_profile

__all__ = ["bar_returns", "breadth", "calibrate", "calibration_version",
           "classify_bar", "cumulative_profile", "cumulative_z",
           "estimate_profile", "exit_proximity"]
