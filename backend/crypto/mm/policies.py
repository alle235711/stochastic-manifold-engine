"""
Quoting policies (C1 Phase 3). A policy sees ONLY what the simulator delivered to it, i.e. events with
timestamp < t − latency at decision time t (C1_THEORY §6.1); estimators re-check it (LookAheadError).

  null  never quotes (the reference "non quotare": R = 0 exactly)
  P0    joins the visible touch (best bid / best ask)
  P1    GLFT asymptotic quotes with parameters frozen on dev (calibration.json)
  P2    GLFT asymptotic quotes of the CURRENT causal estimates (zero-order adiabatic approximation, Thm 3.6)
  P3    (C2) quotes around the fair value F of the external underlying (FairValueFilter, C2_THEORY §1), half width
        delta0 + z·sd(F), linear inventory skew
  P3f   (C2) P3 with the non-quotation filter of C2_THEORY §3.3: no quotes outside the regular session, with a stale
        underlying or an uncertain X, and per side only if (edge vs F) − fee − adverse-selection allowance >= margin

Units inside the GLFT policies: depth and sigma in basis points of the mid, time in seconds, inventory in
order units (one order = `order_qty` base), gamma per (bp x order notional) of P&L.
Common rules: no bid at inventory >= Q units, no ask at <= −Q; nothing when the participation cap binds;
post-only (a bid is never at or above the visible ask, an ask never at or below the visible bid).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from models.market_making import quoting as qt
from models.market_making import fill_model as fm
from models.market_making.fill_model import EWExpIntensity, EWVolatility

from models.market_making.fairvalue import FairValueFilter, FVParams, PiecewiseConstant

from .events import Book, Gap, Mark, Trade, UQuote, UTrade

Quote = Tuple[Optional[int], Optional[int]]  # (bid ticks, ask ticks)


@dataclass(slots=True)
class View:
    t: int
    latency: int
    bid: float  # visible best bid / ask
    ask: float
    tick: float
    inv_units: int
    participation_ok: bool

    @property
    def mid(self) -> float:
        return 0.5 * (self.bid + self.ask)


class Policy:
    name = "base"
    never_quotes = False
    uses_underlying = False  # True: a new underlying observation may change the quotes
    last_fair = float("nan")  # fair value behind the current quotes (C2 policies), reported at each fill

    def observe_trade(self, tr: Trade) -> None:  # visible trade (ts < t − latency)
        pass

    def observe_book(self, bk: Book) -> None:
        pass

    def observe_gap(self, g: Gap) -> None:
        pass

    def observe_underlying(self, e) -> None:  # UQuote / UTrade of the external underlying
        pass

    def observe_mark(self, e: Mark) -> None:
        pass

    def wants_decision(self, t: int) -> bool:
        """True if the quotes may have changed for a reason other than book / inventory / gap (timers)."""
        return False

    def raw_quotes(self, v: View) -> Quote:
        raise NotImplementedError

    def decide(self, v: View, max_units: int) -> Quote:
        if not v.participation_ok or not (v.bid > 0 and v.ask > v.bid):
            return None, None
        b, a = self.raw_quotes(v)
        bid_t, ask_t = int(round(v.bid / v.tick)), int(round(v.ask / v.tick))
        if b is not None:
            b = min(b, ask_t - 1)  # post-only
        if a is not None:
            a = max(a, bid_t + 1)
        if v.inv_units >= max_units:
            b = None
        if v.inv_units <= -max_units:
            a = None
        return b, a


class NullPolicy(Policy):
    name = "null"
    never_quotes = True

    def decide(self, v: View, max_units: int) -> Quote:
        return None, None


class TouchPolicy(Policy):
    """P0: quote at the visible best bid and best ask (front of nothing: under the strict rule only sweeps that
    go THROUGH the touch fill it)."""

    name = "P0"

    def raw_quotes(self, v: View) -> Quote:
        return int(round(v.bid / v.tick)), int(round(v.ask / v.tick))


@dataclass(frozen=True)
class GLFTInputs:
    A_bid: float
    A_ask: float
    k: float  # per bp
    sigma: float  # bp / sqrt(s)
    gamma: float
    Q: int
    xi: float = 0.0  # bp


def glft_table(g: GLFTInputs) -> Tuple[list, list]:
    """Asymptotic GLFT quotes (bp) per inventory, as Python floats (the decision loop is scalar)."""
    p = qt.GLFTParams(A=g.A_bid, A_ask=g.A_ask, k=g.k, sigma=g.sigma, gamma=g.gamma, xi=g.xi)
    b, a = qt.asymptotic_quotes(p, g.Q)
    return [float(x) for x in b], [float(x) for x in a]


def _glft_prices(v: View, tables: Tuple[list, list], Q: int) -> Quote:
    q = int(max(-Q, min(Q, v.inv_units)))
    db, da = tables[0][q + Q], tables[1][q + Q]
    m = v.mid
    b = None if not math.isfinite(db) else int(math.floor(m * (1.0 - db * 1e-4) / v.tick + 1e-9))
    a = None if not math.isfinite(da) else int(math.ceil(m * (1.0 + da * 1e-4) / v.tick - 1e-9))
    return b, a


class FrozenGLFTPolicy(Policy):
    """P1: stationary GLFT, parameters frozen on dev."""

    name = "P1"

    def __init__(self, inputs: GLFTInputs):
        self.inputs = inputs
        self.tables = glft_table(inputs)

    def raw_quotes(self, v: View) -> Quote:
        return _glft_prices(v, self.tables, self.inputs.Q)


class AdaptiveGLFTPolicy(Policy):
    """
    P2: GLFT on causal online estimates — EW local likelihood per side (bandwidth h, threshold delta0, both frozen
    on dev) and EW realised variance of the visible mid. Quotes only once both sides have n_eff >= n_min.
    The quote table is refreshed at most every `refit_ns` (and only if a parameter moved by > `refit_tol`).
    """

    name = "P2"

    def __init__(
        self,
        *,
        gamma: float,
        Q: int,
        delta0_bps: float,
        h_s: float,
        h_vol_s: float,
        xi: float = 0.0,
        n_min: float = 20.0,
        refit_ns: int = 1_000_000_000,
        refit_tol: float = 0.02,
    ):
        self.gamma, self.Q, self.xi, self.n_min = gamma, Q, xi, n_min
        self.est = {
            1: EWExpIntensity(h_s, delta0_bps, name="P2 bid intensity"),
            -1: EWExpIntensity(h_s, delta0_bps, name="P2 ask intensity"),
        }
        self.vol = EWVolatility(h_vol_s, name="P2 volatility")
        self.mid: Optional[float] = None
        self._sw: Optional[list] = None  # current sweep [ts, aggr, extreme price, mid_before]
        self.tables: Optional[Tuple[list, list]] = None
        self.inputs: Optional[GLFTInputs] = None
        self._last_fit = -(10**30)
        self.refit_ns, self.refit_tol = refit_ns, refit_tol
        self.refits = 0
        self.degenerate_refits = 0

    # visible information
    def _flush(self) -> None:
        sw = self._sw
        if sw is None:
            return
        ts, aggr, ext, mid = sw
        depth = (mid - ext) / mid if aggr == -1 else (ext - mid) / mid
        side = 1 if aggr == -1 else -1  # taker sells hit bids
        self.est[side].add(ts, depth * 1e4)
        self._sw = None

    def observe_trade(self, tr: Trade) -> None:
        if self.mid is None:
            return
        sw = self._sw
        if sw is not None and sw[0] == tr.ts and sw[1] == tr.aggr:
            sw[2] = min(sw[2], tr.price) if tr.aggr == -1 else max(sw[2], tr.price)
            return
        self._flush()
        self._sw = [tr.ts, tr.aggr, tr.price, self.mid]

    def observe_book(self, bk: Book) -> None:
        self._flush()
        if not (bk.bid > 0 and bk.ask > bk.bid):
            return
        m = 0.5 * (bk.bid + bk.ask)
        if m != self.mid:
            self.vol.add(bk.ts, m)
            self.mid = m

    def observe_gap(self, g: Gap) -> None:
        self._flush()
        for e in self.est.values():
            e.skip(g.ts)
        self.vol.last_logm = None  # no return across a gap
        self.tables = None
        self._last_fit = -(10**30)

    # decision
    def _refresh(self, v: View) -> None:
        self._flush()
        fb = self.est[1].estimate(v.t, v.latency, with_ci=False)
        fa = self.est[-1].estimate(v.t, v.latency, with_ci=False)
        s2 = self.vol.estimate(v.t, v.latency)
        if fb is None or fa is None or s2 is None or min(fb.n_eff, fa.n_eff) < self.n_min:
            self.tables, self.inputs = None, None
            return
        if fb.degenerate or fa.degenerate:  # k not identifiable now: no quotes (no substitute value)
            self.tables, self.inputs = None, None
            self.degenerate_refits += 1
            return
        k = (fb.n + fa.n) / (fb.n / fb.k + fa.n / fa.k)  # pooled MLE of a common k
        A_bid, A_ask = fm.safe_A(fb.Lambda0, k, fb.delta0), fm.safe_A(fa.Lambda0, k, fa.delta0)
        if A_bid is None or A_ask is None:
            self.tables, self.inputs = None, None
            self.degenerate_refits += 1
            return
        new = GLFTInputs(
            A_bid=A_bid,
            A_ask=A_ask,
            k=k,
            sigma=math.sqrt(s2) * 1e4,
            gamma=self.gamma,
            Q=self.Q,
            xi=self.xi,
        )
        old = self.inputs
        if old is not None:
            rel = max(
                abs(new.A_bid / old.A_bid - 1),
                abs(new.A_ask / old.A_ask - 1),
                abs(new.k / old.k - 1),
                abs(new.sigma / old.sigma - 1),
            )
            if rel <= self.refit_tol:
                return
        self.inputs = new
        self.tables = glft_table(new)
        self.refits += 1

    def wants_decision(self, t: int) -> bool:
        return t - self._last_fit >= self.refit_ns

    def raw_quotes(self, v: View) -> Quote:
        if v.t - self._last_fit >= self.refit_ns:
            self._refresh(v)
            self._last_fit = v.t
        if self.tables is None:
            return None, None
        return _glft_prices(v, self.tables, self.Q)


# ── C2: quoting around an external fair value ──────────────────────────────────────────────────────
@dataclass(frozen=True)
class FVPolicyConfig:
    """Everything P3/P3f need, frozen on dev (C2 calibration.json) except the explicit replay knobs."""

    fv: FVParams
    r_perp: float  # observation variance of the perpetual log mid
    r_under: float  # mean observation variance of the underlying log mid (dev regression, C2_THEORY §3.1)
    under_hs2_ref: float = 0.0  # dev mean of the squared half spread; > 0 => r_i = r_under · hs_i^2 / ref (clipped)
    delta0_bps: float = 5.0
    z: float = 2.0
    skew_bps: float = 1.0  # per inventory unit (one order)
    max_under_spread_bps: float = 100.0
    perp_obs_min_dt_ns: int = 250_000_000
    use_under_trades: bool = False
    # P3f
    fee_bps: float = 0.0  # maker fee (0 if unknown: then the filter is on the GROSS edge and the report says so)
    c_as_bps: float = 0.0  # adverse-selection allowance vs F, frozen on dev
    min_edge_bps: float = 0.0
    max_age_s: float = 5.0
    max_sd_x_bps: float = 10.0
    require_session: bool = True


class FairValuePolicy(Policy):
    """P3: bid at F·(1 − (w + s q)), ask at F·(1 + (w − s q)), w = delta0 + z·sd(F) (bp), q = inventory units."""

    name = "P3"
    uses_underlying = True

    def __init__(self, cfg: FVPolicyConfig, regime: PiecewiseConstant):
        self.cfg = cfg
        self.filter = FairValueFilter(cfg.fv, regime, name=f"{self.name} fair value")
        self._last_perp = -(10**30)
        self._last_uq: Optional[Tuple[float, float]] = None
        self._last_hs2 = 0.0
        self.last_est = None
        self.skipped_wide = 0

    # visible information
    def observe_book(self, bk: Book) -> None:
        if not (bk.bid > 0 and bk.ask > bk.bid):
            return
        if bk.ts - self._last_perp < self.cfg.perp_obs_min_dt_ns:
            return
        self._last_perp = bk.ts
        self.filter.observe_perp(bk.ts, 0.5 * (math.log(bk.bid) + math.log(bk.ask)), self.cfg.r_perp)

    def observe_underlying(self, e) -> None:
        if isinstance(e, UQuote):
            if not (e.bid > 0 and e.ask > e.bid) or (e.bid, e.ask) == self._last_uq:
                return
            self._last_uq = (e.bid, e.ask)
            lb, la = math.log(e.bid), math.log(e.ask)
            hs = 0.5 * (la - lb)
            if hs * 1e4 > self.cfg.max_under_spread_bps:
                self.skipped_wide += 1
                return
            self._last_hs2 = hs * hs
            self.filter.observe_underlying(e.ts, 0.5 * (lb + la), self._r_under(hs * hs))
        elif isinstance(e, UTrade) and self.cfg.use_under_trades and e.price > 0:
            self.filter.observe_underlying(e.ts, math.log(e.price), self._r_under(self._last_hs2))

    def _r_under(self, hs2: float) -> float:
        ref = self.cfg.under_hs2_ref
        if ref <= 0:
            return self.cfg.r_under
        return self.cfg.r_under * min(4.0, max(0.25, hs2 / ref))

    def observe_mark(self, e: Mark) -> None:
        if e.fr == e.fr:
            self.filter.set_funding(e.ts, e.fr)

    def observe_gap(self, g: Gap) -> None:
        self._last_perp = -(10**30)

    # decision
    def raw_quotes(self, v: View) -> Quote:
        est = self.filter.estimate(v.t, v.latency)
        self.last_est = est
        if est is None:
            self.last_fair = float("nan")
            return None, None
        c = math.exp(est.F)
        self.last_fair = c
        w = self.cfg.delta0_bps + self.cfg.z * math.sqrt(est.var_F) * 1e4
        sk = self.cfg.skew_bps * v.inv_units
        b = int(math.floor(c * (1.0 - (w + sk) * 1e-4) / v.tick + 1e-9))
        a = int(math.ceil(c * (1.0 + (w - sk) * 1e-4) / v.tick - 1e-9))
        return b, a


class FilteredFairValuePolicy(FairValuePolicy):
    """P3f = P3 + the non-quotation filter (C2_THEORY §3.3, §3.5)."""

    name = "P3f"

    def __init__(self, cfg: FVPolicyConfig, regime: PiecewiseConstant):
        super().__init__(cfg, regime)
        self.blocked: Dict[str, int] = {"session": 0, "stale": 0, "uncertain": 0, "edge_bid": 0, "edge_ask": 0}

    def decide(self, v: View, max_units: int) -> Quote:
        b, a = super().decide(v, max_units)
        est = self.last_est
        if est is None or (b is None and a is None):
            return None, None
        cfg = self.cfg
        if cfg.require_session and est.regime == 0:
            self.blocked["session"] += 1
            return None, None
        if est.age_under_s > cfg.max_age_s:
            self.blocked["stale"] += 1
            return None, None
        if math.sqrt(est.var_x) * 1e4 > cfg.max_sd_x_bps:
            self.blocked["uncertain"] += 1
            return None, None
        c = self.last_fair
        cost = cfg.fee_bps + cfg.c_as_bps + cfg.min_edge_bps
        # per-side threshold shifted by the marginal inventory value (skew x q, C2_THEORY §3.3): the side that
        # reduces |q| may accept a smaller edge, the side that increases it needs a larger one
        sk = cfg.skew_bps * v.inv_units
        if b is not None and (c - b * v.tick) / (b * v.tick) * 1e4 < cost + sk:
            self.blocked["edge_bid"] += 1
            b = None
        if a is not None and (a * v.tick - c) / (a * v.tick) * 1e4 < cost - sk:
            self.blocked["edge_ask"] += 1
            a = None
        return b, a
