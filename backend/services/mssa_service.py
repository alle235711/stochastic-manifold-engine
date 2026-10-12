"""
services.mssa_service — typed service layer for the M-SSA analysis.
================================================================================
The only I/O is ``MSSAService.load_daily_panel`` (yfinance through
utils.market_fetch.fetch_aligned_closes, then the coverage rule
utils.align.align_closes(min_coverage=0.90)). Everything else delegates to
the pure package models.mssa. No global state, no import from agent.*:
the Fast-Pulse / Governor integration is an opt-in adapter (the EOD
reference and the pulse snapshot below) that the Elfo v2 cycle does NOT
call — wiring it needs a new protocol version and epoch.

Degraded results (bad tickers, short history, memory budget) are returned
as a payload, never raised to the route.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import (Any, Callable, Dict, List, Mapping, Optional, Sequence,
                    Tuple, Union)

import numpy as np
import pandas as pd

from models.mssa import (MSSA_SCHEMA_VERSION, MSSABreakParams,
                         MSSABreakReference, MSSAError, MSSAFeatureVector,
                         MSSAInputError, MSSAParams, MSSAPulseSnapshot,
                         MSSAResult, analyze, eod_reference,
                         feature_vector_from_result, pulse_snapshot)
from models.mssa.preprocessing import (standard_stats, transform_panel,
                                       zero_variance_channels)
from models.mssa.types import (FloatArray, coerce_break_params,
                               coerce_params, json_safe)
from utils.align import align_closes
from utils.market_fetch import fetch_aligned_closes

logger = logging.getLogger("quant.mssa")

ParamsLike = Union[MSSAParams, Mapping[str, Any], None]
BreakLike = Union[MSSABreakParams, Mapping[str, Any], None]
Fetcher = Callable[..., Tuple[pd.DataFrame, List[str], int]]


def _transformed_dates(index: pd.DatetimeIndex, transform: str
                       ) -> List[str]:
    """ISO dates of the FULL transformed series (log_return drops the
    first bar); ``breaks.eval_idx`` indexes this list."""
    idx = index[1:] if transform == "log_return" else index
    return [str(d) for d in idx.strftime("%Y-%m-%d")]


def _reconstruction_payload(res: MSSAResult) -> Dict[str, Any]:
    """Grouped reconstructions on the analysis window, (M, N) each, in
    transformed units. The noise is omitted: it is y - signal by
    construction (completeness of the decomposition)."""
    tu = res.reconstruction.to_transform_units()
    return json_safe({
        "units": res.params.transform, "channels": list(res.channels),
        "y": res.preprocessed.y.T, "trend": tu["trend"],
        "oscillatory": tu["oscillatory"], "signal": tu["signal"]})


def _degraded(reason: str) -> Dict[str, Any]:
    return {"status": "degraded", "reason": reason, "warnings": [reason],
            "spectrum": None, "energy": None, "monte_carlo": None,
            "breaks": None, "features": None, "caveats": []}


@dataclass(frozen=True, slots=True)
class MSSAPanel:
    """A validated (time x channel) price panel."""

    values: FloatArray
    channels: Tuple[str, ...]
    index: pd.DatetimeIndex
    dropped: Tuple[str, ...] = field(default_factory=tuple)
    warnings: Tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        v = np.ascontiguousarray(self.values, dtype=np.float64)
        if v.ndim != 2 or v.shape[1] != len(self.channels):
            raise MSSAInputError("values must be (N, len(channels))")
        if len(self.index) != v.shape[0]:
            raise MSSAInputError("index length does not match the rows")
        v.setflags(write=False)
        object.__setattr__(self, "values", v)

    @property
    def n_obs(self) -> int:
        return int(self.values.shape[0])

    @classmethod
    def from_frame(cls, df: pd.DataFrame, transform: str = "log_price",
                   min_coverage: float = 0.90,
                   requested: Optional[Sequence[str]] = None
                   ) -> "MSSAPanel":
        """Coverage rule + alignment, then drop channels the pure model
        would reject (non-positive prices under a log transform, zero
        variance). The index must already be strictly increasing."""
        if not isinstance(df.index, pd.DatetimeIndex):
            raise MSSAInputError("the panel index must be a DatetimeIndex")
        if not df.index.is_monotonic_increasing or not df.index.is_unique:
            raise MSSAInputError("the panel index must be strictly "
                                 "increasing")
        cols0 = [str(c) for c in (requested if requested is not None
                                  else df.columns)]
        al = align_closes(df.astype(float), min_coverage=min_coverage)
        warnings: List[str] = []
        keep: List[str] = []
        for c in al.columns:
            col = al[c].to_numpy(dtype=np.float64)
            if transform in ("log_price", "log_return") and np.any(col <= 0):
                warnings.append(f"{c}: non-positive price, dropped")
                continue
            y = transform_panel(col, transform)[:, 0] \
                if col.size >= 2 else col
            sd = np.array([np.std(y, ddof=1)]) if y.size >= 2 else \
                np.array([0.0])
            if bool(zero_variance_channels(y.reshape(-1, 1), sd,
                                           "zscore")[0]):
                warnings.append(f"{c}: zero variance, dropped")
                continue
            keep.append(str(c))
        al = al[keep] if keep else al.iloc[:, :0]
        dropped = tuple(c for c in cols0 if c not in keep)
        return cls(values=al.to_numpy(dtype=np.float64),
                   channels=tuple(keep),
                   index=pd.DatetimeIndex(al.index), dropped=dropped,
                   warnings=tuple(warnings))


class MSSAService:
    """Facade over models.mssa with the market-data I/O."""

    def __init__(self, fetcher: Fetcher = fetch_aligned_closes) -> None:
        self._fetch = fetcher

    # ------------------------------------------------------------ data --

    def load_daily_panel(self, symbols: Sequence[str], lookback_days: int,
                         as_of_date: Optional[str] = None,
                         transform: str = "log_price") -> MSSAPanel:
        syms = [s.strip().upper() for s in symbols if s and s.strip()]
        df, _labels, _days = self._fetch(syms, lookback_days,
                                         as_of_date=as_of_date)
        return MSSAPanel.from_frame(df, transform=transform,
                                    requested=syms)

    # ------------------------------------------------------- analysis --

    def prepare_panel(self, panel: MSSAPanel,
                      params: ParamsLike = None) -> MSSAPanel:
        """Drop channels with zero variance inside the ANALYSIS window
        (the model's own rule), e.g. a ticker suspended only recently."""
        p = coerce_params(params)
        if len(panel.channels) == 0:
            return panel
        y = transform_panel(panel.values, p.transform)
        if p.analysis_length is not None and p.analysis_length <= len(y):
            y = y[-p.analysis_length:]
        _mu, s = standard_stats(y, p.standardize)
        zero = zero_variance_channels(y, s, p.standardize)
        if not np.any(zero):
            return panel
        keep = np.flatnonzero(~zero)
        gone = [panel.channels[i] for i in np.flatnonzero(zero)]
        return MSSAPanel(
            values=panel.values[:, keep],
            channels=tuple(panel.channels[i] for i in keep),
            index=panel.index, dropped=panel.dropped + tuple(gone),
            warnings=panel.warnings + tuple(
                f"{c}: zero variance in the analysis window, dropped"
                for c in gone))

    def analyze_panel(self, panel: MSSAPanel, params: ParamsLike = None,
                      break_params: BreakLike = None) -> MSSAResult:
        p = coerce_params(params)
        panel = self.prepare_panel(panel, p)
        if len(panel.channels) == 0:
            raise MSSAInputError("no channel survived the panel checks")
        return analyze(panel.values, p, panel.channels,
                       coerce_break_params(break_params),
                       index=panel.index.asi8)

    def feature_vector(self, result: MSSAResult) -> MSSAFeatureVector:
        return feature_vector_from_result(result)

    def run_for_symbols(self, symbols: Sequence[str], lookback_days: int,
                        as_of_date: Optional[str] = None,
                        params: ParamsLike = None,
                        break_params: BreakLike = None,
                        max_components: int = 50,
                        max_breaks: int = 252,
                        panel: Optional[MSSAPanel] = None,
                        include_reconstruction: bool = False
                        ) -> Dict[str, Any]:
        """Full payload (analysis + feature vector) or a degraded one.

        ``meta.dates`` lists the dates of the full transformed series
        (``breaks.eval_idx`` indexes it; the analysis window is its last
        ``dimensions.N`` entries). ``include_reconstruction`` adds the
        trend / oscillatory / signal reconstructions and the observed y
        on the analysis window, in transformed units."""
        try:
            p = coerce_params(params)
            bp = coerce_break_params(break_params)
            if panel is None:
                panel = self.load_daily_panel(symbols, lookback_days,
                                              as_of_date, p.transform)
            panel = self.prepare_panel(panel, p)
            res = self.analyze_panel(panel, p, bp)
        except (MSSAError, ValueError) as exc:
            logger.debug("[mssa] degraded: %s", exc)
            return _degraded(str(exc))
        out = res.to_dict(max_components=max_components,
                          max_breaks=max_breaks)
        out["features"] = self.feature_vector(res).to_dict()
        out["meta"]["dropped"] = list(panel.dropped)
        out["meta"]["as_of_date"] = as_of_date
        out["meta"]["first_date"] = str(panel.index[0].date())
        out["meta"]["last_date"] = str(panel.index[-1].date())
        out["meta"]["dates"] = _transformed_dates(panel.index, p.transform)
        if include_reconstruction:
            out["reconstruction"] = _reconstruction_payload(res)
        out["warnings"] = list(panel.warnings) + out["warnings"]
        return out

    # --------------------------------------------- Fast-Pulse adapter --

    def eod_break_reference(self, panel_h60: MSSAPanel,
                            params: ParamsLike, break_params: BreakLike
                            ) -> MSSABreakReference:
        """EOD: freeze median / MAD of S, k* and pairs on the H60 history."""
        _res, ref = eod_reference(panel_h60.values, coerce_params(params),
                                  coerce_break_params(break_params),
                                  panel_h60.channels,
                                  panel_h60.index.asi8)
        return ref

    def pulse_snapshot(self, panel_h60: MSSAPanel,
                       reference: MSSABreakReference, params: ParamsLike,
                       break_params: BreakLike) -> MSSAPulseSnapshot:
        """Intraday: last closed bar only, against the frozen reference."""
        ts = panel_h60.index[-1]
        ts = ts.tz_localize("UTC") if ts.tzinfo is None else \
            ts.tz_convert("UTC")
        return pulse_snapshot(panel_h60.values, coerce_params(params),
                              coerce_break_params(break_params), reference,
                              panel_h60.channels, panel_h60.index.asi8,
                              bar_end_utc=ts.isoformat())


__all__ = ["MSSAPanel", "MSSAService", "MSSA_SCHEMA_VERSION"]
