"""
Collector of one (symbol, horizon): turns the bars of every day into observations WITHOUT holding more than a few
multiples of `max_samples` rows.

Fine horizons (>= 1000 bars per day: 1 s, 10 s, 60 s): the features are built day by day (the first `warmup_bars`
bars of every day are dropped: a few seconds of 86 400), the rows kept by a global stride, the counts taken before
the thinning. Coarse horizons (10 min and above): the bars are concatenated (missing days become NaN rows, so a
return never spans a missing day) and the features are built once at the end.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np

from . import features as F
from .cells import CellInput
from .config import MapConfig

PER_DAY_MIN_BARS = 1000
ALL_COLUMNS = tuple(dict.fromkeys(c for f in F.ALL_FAMILIES for c in F.FAMILY_FEATURES[f]))
MIN_FAMILY_ROWS = 50


class Collector:
    def __init__(self, symbol: str, h: int, cfg: MapConfig, expected_bars: int, fee_taker: Optional[float]):
        self.symbol, self.h, self.cfg, self.fee = symbol, int(h), cfg, fee_taker
        self.bars_per_day = 86_400 // self.h
        self.per_day = self.bars_per_day >= PER_DAY_MIN_BARS
        self.stride = max(1, int(math.ceil(max(expected_bars, 1) / (4.0 * cfg.max_samples))))
        self.n_valid: Dict[str, int] = {f: 0 for f in F.ALL_FAMILIES}
        self.n_base = 0
        self.days_with_data = 0
        self.hs_sum = 0.0
        self.hs_n = 0
        self.counter = 0
        self._rows: Dict[str, List[np.ndarray]] = {c: [] for c in (*ALL_COLUMNS, "ys", "y", "sigma")}
        self._bars: List[Dict[str, np.ndarray]] = []
        self._last_day: Optional[int] = None
        self._finished = False
        self.cols: Dict[str, np.ndarray] = {}

    # ── input ────────────────────────────────────────────────────────────────────────────────────────
    def add_day(self, day_start_ns: int, bars: Dict[str, np.ndarray]) -> None:
        if self.per_day:
            self._ingest(F.feature_bank(bars, halflife=self.cfg.ewma_halflife_bars, warmup=self.cfg.warmup_bars))
            return
        day = day_start_ns // (86_400 * 10**9)
        if self._last_day is not None and day > self._last_day + 1:
            self._bars.append(self._nan_bars(int(day - self._last_day - 1) * self.bars_per_day))
        self._bars.append(bars)
        self._last_day = day

    def add_series(self, bars: Dict[str, np.ndarray]) -> None:
        """A contiguous series of h-bars (klines path): features built at `finish`."""
        self._bars.append(bars)

    @staticmethod
    def _nan_bars(n: int) -> Dict[str, np.ndarray]:
        out: Dict[str, np.ndarray] = {}
        for k in ("mid_end", "half_spread", "imb_tw", "imb_end", "micro_end", "fr_end", "prem_end", "u_end"):
            out[k] = np.full(n, np.nan)
        for k in ("buy_q", "sell_q", "n_trd"):
            out[k] = np.zeros(n)
        out["gap"] = np.ones(n)
        return out

    def finish(self) -> None:
        if self._finished:
            return
        if self._bars:
            keys = self._bars[0].keys()
            cat = {k: np.concatenate([b[k] for b in self._bars]) for k in keys}
            self._bars = []
            self._ingest(F.feature_bank(cat, halflife=self.cfg.ewma_halflife_bars, warmup=self.cfg.warmup_bars))
        self.cols = {k: (np.concatenate(v) if v else np.zeros(0)) for k, v in self._rows.items()}
        self._rows = {}
        self._finished = True

    # ── internals ────────────────────────────────────────────────────────────────────────────────────
    def _ingest(self, bank: Dict[str, np.ndarray]) -> None:
        base = bank["valid_base"]
        if not base.any():
            return
        for fam in F.ALL_FAMILIES:
            self.n_valid[fam] += int(F.family_matrix(bank, fam)[2].sum())
        self.n_base += int(base.sum())
        self.days_with_data += 1 if self.per_day else 0
        hs = bank["hs"][base]
        fin = np.isfinite(hs)
        self.hs_sum += float(hs[fin].sum())
        self.hs_n += int(fin.sum())
        rows = np.flatnonzero(base)
        keep = rows[(self.counter + np.arange(rows.size)) % self.stride == 0]
        self.counter += rows.size
        for c in self._rows:
            self._rows[c].append(bank[c][keep])

    # ── output ───────────────────────────────────────────────────────────────────────────────────────
    def n_days(self) -> float:
        if self.per_day:
            return float(self.days_with_data)
        return float(self.n_base) / float(self.bars_per_day) if self.n_base else 0.0

    def half_spread(self) -> Optional[float]:
        return self.hs_sum / self.hs_n if self.hs_n else None

    def sigma_h(self) -> float:
        y = self.cols.get("y", np.zeros(0))
        y = y[np.isfinite(y)]
        return float(y.std(ddof=1)) if y.size > 2 else float("nan")

    def available_families(self) -> List[str]:
        return [f for f in F.ALL_FAMILIES if self.n_valid[f] >= MIN_FAMILY_ROWS]

    def cell(self, family: str, *, unavailable: str = "") -> CellInput:
        if not self._finished:
            self.finish()
        names: tuple = ()
        ci = CellInput(self.symbol, self.h, family, fee_taker=self.fee, sigma_h=self.sigma_h(),
                       half_spread=self.half_spread(), n_days=self.n_days())
        avail = self.available_families()
        if family == "all":
            # only families observed in (almost) every usable period: a family seen in part of the day (the underlying
            # during the NYSE session) would shrink the periods that `all` covers and understate the daily bound
            fams = [f for f in avail if self.n_valid[f] >= 0.9 * max(self.n_base, 1)]
            dropped = [f for f in avail if f not in fams]
            if dropped:
                ci.note = f"'all' esclude le famiglie a copertura parziale: {', '.join(dropped)}"
        else:
            fams = [family]
        if family != "all" and family not in avail:
            ci.available, ci.unavailable_reason = False, unavailable or f"nessuna osservazione valida per '{family}'"
            return ci
        if family == "all" and not fams:
            ci.available, ci.unavailable_reason = False, "nessuna famiglia disponibile"
            return ci
        pairs = [(f"{f}.{c}" if family == "all" else c, c) for f in fams for c in F.FAMILY_FEATURES[f]]
        pairs = [(nm, c) for nm, c in pairs if np.isfinite(self.cols[c]).any()]  # columns never observed are dropped
        fams_seen = {f for f in fams if np.isfinite(self.cols[F.REQUIRED[f]]).any()}
        pairs = [(nm, c) for nm, c in pairs if any(c in F.FAMILY_FEATURES[f] and f in fams_seen for f in fams)]
        if not pairs:
            ci.available, ci.unavailable_reason = False, unavailable or f"nessuna osservazione valida per '{family}'"
            return ci
        names = tuple(nm for nm, _ in pairs)
        X = np.column_stack([self.cols[c] for _, c in pairs])
        ok = np.isfinite(X).all(axis=1) & np.isfinite(self.cols["ys"]) if X.size else np.zeros(0, dtype=bool)
        ci.X, ci.ys, ci.names = X[ok], self.cols["ys"][ok], names
        if family == "all":
            ci.n_valid = int(ok.sum()) * self.stride
        else:
            ci.n_valid = self.n_valid[family]
        ci.extra["stride"] = self.stride
        return ci
