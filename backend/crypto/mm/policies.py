"""
Quoting policies (C1 Phase 3). A policy sees ONLY what the simulator delivered to it, i.e. events with
timestamp < t − latency at decision time t (C1_THEORY §6.1); estimators re-check it (LookAheadError).

  null  never quotes (the reference "non quotare": R = 0 exactly)
  P0    joins the visible touch (best bid / best ask)
  P1    GLFT asymptotic quotes with parameters frozen on dev (calibration.json)
  P2    GLFT asymptotic quotes of the CURRENT causal estimates (zero-order adiabatic approximation, Thm 3.6)

Units inside the GLFT policies: depth and sigma in basis points of the mid, time in seconds, inventory in
order units (one order = `order_qty` base), gamma per (bp x order notional) of P&L.
Common rules: no bid at inventory >= Q units, no ask at <= −Q; nothing when the participation cap binds;
post-only (a bid is never at or above the visible ask, an ask never at or below the visible bid).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Tuple

from models.market_making import quoting as qt
from models.market_making import fill_model as fm
from models.market_making.fill_model import EWExpIntensity, EWVolatility

from .events import Book, Gap, Trade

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

    def observe_trade(self, tr: Trade) -> None:  # visible trade (ts < t − latency)
        pass

    def observe_book(self, bk: Book) -> None:
        pass

    def observe_gap(self, g: Gap) -> None:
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
