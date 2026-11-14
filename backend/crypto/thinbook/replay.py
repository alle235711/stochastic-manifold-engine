# flake8: noqa: E501
"""
crypto/thinbook/replay.py — phases 3 and 4: the execution replay and the two-venue portfolio (pure; no I/O).

One state machine per symbol (`SymbolSim`), driven hour by hour by `run`; decisions happen only on the hour, fills
inside the hour come from the state-independent candidate events of fills.py. With `port=None` every symbol is
independent and capital is unlimited (gate G2); with a `PortfolioConfig` the same machines share two margin
accounts (gate G3).

States. FLAT; OPEN (entry quoting on/off, position possibly partial); EXIT (passive exit quoted, taker at the
deadline). Every Kraken fill is hedged in its fill minute for the same coin quantity, so the hedge position is
always −q.

Accounting of a fill (qk = signed Kraken coin quantity, sell < 0; p, F0, F*, π, h as in rules.IDENTITY):
    quoted margin  qk (F0 − p)      adverse selection  qk (F* − F0)      hedge basis  qk F* π
    hedge cost     qk (h − F*) − basis                 Kraken fee  |qk| p fee
and the cash of the two venues moves by −qk p − fee (Kraken) and +qk h (hedge). The sum of the terms of a round
trip plus the funding of the two legs equals its cash result exactly (`residual`, tested).

Funding. Kraken accrues −q × a per hour pro rata in time; a position increase counts from the END of its fill
minute, a decrease from the START. Hyperliquid charges −q_hedge... i.e. (−q) × O × f at each hourly stamp on the
hedge position held just before the stamp's minute (exact), O = last index close before the stamp.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from . import rules as R
from .fills import PHANTOM, SideEvents, build_events
from .panel import HOUR_MS, MIN_MS, SymbolPanel, ffill, hourly_from_minutes

FLAT, OPEN, EXIT = 0, 1, 2
TERMS = ("margin_in", "margin_out", "adverse_in", "adverse_out", "basis", "hedge_cost", "fee_k", "fund_k", "fund_h")
_RR = R.ReplayRule()
_SR = R.SignalRule()


@dataclass(frozen=True)
class ReplayConfig:
    delta: float = 0.0010
    size_usd: float = 100.0
    latency_s: float = _RR.latency_s
    phantom: float = _RR.phantom_threshold
    whole_order: bool = False
    funding_timing: str = "A"  # "A": the rate stamped T applies to [T, T+1h); "B": to [T−1h, T)
    kraken_maker_fee: float = _RR.kraken_maker_fee
    kraken_taker_fee: float = _RR.kraken_taker_fee
    hedge_fee: float = _RR.hedge_taker_fee
    hedge_half_spread: float = _RR.hedge_half_spread
    theta_in: float = _SR.theta_in_per_day
    theta_out: float = _SR.theta_out_per_day
    max_days: float = _SR.max_days
    exit_deadline_hours: int = int(_RR.exit_deadline_hours)

    def label(self) -> str:
        extra = []
        if self.latency_s != _RR.latency_s:
            extra.append(f"L{self.latency_s:g}s")
        if self.phantom != _RR.phantom_threshold:
            extra.append(f"phi{self.phantom * 1e4:g}bp")
        if self.whole_order:
            extra.append("whole")
        if self.funding_timing != "A":
            extra.append("timing" + self.funding_timing)
        if self.hedge_half_spread != _RR.hedge_half_spread:
            extra.append(f"hs{self.hedge_half_spread * 1e4:g}bp")
        if self.kraken_maker_fee != _RR.kraken_maker_fee:
            extra.append(f"kfee{self.kraken_maker_fee * 1e4:g}bp")
        return f"d{self.delta * 1e4:g}bp_S{self.size_usd:g}" + ("_" + "_".join(extra) if extra else "")


@dataclass(frozen=True)
class PortfolioConfig:
    capital: float = R.PortfolioRule().capital_usdt
    leverage: float = 5.0
    conversion_cost: float = R.PortfolioRule().conversion_cost
    transfer_fixed: float = R.PortfolioRule().transfer_fixed_usd
    transfer_delay_hours: int = int(R.PortfolioRule().transfer_delay_hours)
    rebalance_trigger: float = 0.40
    sender_keep_mm: float = 1.5
    min_transfer: float = 10.0  # do not move dust (the fixed cost would dominate)


class SymbolSim:
    """State machine of one symbol. All times are grid indices: hour slot k (0..nh), minute m (0..nm−1)."""

    def __init__(self, pan: SymbolPanel, cfg: ReplayConfig, events: Optional[Sequence[SideEvents]] = None):
        self.symbol, self.cfg, self.start_ms = pan.symbol, cfg, pan.start_ms
        self.im, self.mm, self.hl_lev = pan.initial_margin, pan.maintenance_margin, pan.hl_max_leverage
        nh, nm = pan.n_hours, pan.n_minutes
        self.nh, self.nm = nh, nm
        self.s = pan.s
        ic_ff, mc_ff = ffill(pan.ic), ffill(pan.mc)
        # slot k = the decision instant T_k; its "exit minute" is 60k (the last minute of the window for k = nh)
        mx = np.arange(nh + 1) * 60
        mx[nh] = nm - 1
        self.mx = mx
        prev = np.maximum(mx - 1, 0)
        self.f0_h = ic_ff[prev].copy()  # last index close known at the slot
        self.f0_h[0] = np.nan
        mark = mc_ff[prev].copy()
        mark[0] = np.nan
        self.mark_h = np.where(np.isfinite(mark), mark, self.f0_h)
        self.ih_x = np.where(np.isfinite(pan.ih[mx]), pan.ih[mx], self.f0_h)
        self.il_x = np.where(np.isfinite(pan.il[mx]), pan.il[mx], self.f0_h)
        hm = hourly_from_minutes(pan.mc, pan.mh, pan.ml)
        hi = hourly_from_minutes(pan.ic, pan.ih, pan.il)
        self.mh_hr, self.ml_hr, self.ih_hr, self.il_hr = hm["high"], hm["low"], hi["high"], hi["low"]
        pih0 = np.where(np.isfinite(pan.pih), pan.pih, 0.0)
        self.pi_b = np.concatenate((pih0, pih0[-1:]))  # premium of the hour that ends at the slot (marks)
        from .panel import premium_at_hour_end

        pe = premium_at_hour_end(pan.pih)
        self.pi_x = np.where(np.isfinite(pe), pe, 0.0)[np.minimum(mx // 60, nh - 1)]  # premium for a hedge at mx[k]
        # funding: Kraken absolute rate of hour k under the timing assumption; Hyperliquid payment per coin at stamp j
        ak = np.where(np.isfinite(pan.ak), pan.ak, 0.0)
        self.n_missing_ak = int(np.sum(~np.isfinite(pan.ak)))
        self.ak_eff = ak if cfg.funding_timing == "A" else np.concatenate((ak[1:], [0.0]))
        self.cum_a = np.concatenate(([0.0], np.cumsum(self.ak_eff)))
        hp = self.f0_h[:nh] * pan.fh
        self.cum_h = np.cumsum(np.where(np.isfinite(hp), hp, 0.0))
        self.n_missing_fh = int(np.sum(~np.isfinite(pan.fh)))
        self.n_non_book_prints = int(pan.n_non_book_prints)
        # last taker print on each side before every slot
        t_slot = pan.start_ms + mx.astype(np.int64) * MIN_MS
        self.last_buy = self._last_print(pan, +1, t_slot)
        self.last_sell = self._last_print(pan, -1, t_slot)
        q75 = pan.taker_mark_q75()
        self.q75 = q75 if np.isfinite(q75) else 0.0
        self.ask, self.bid = events if events is not None else build_events(
            pan, delta=cfg.delta, latency_s=cfg.latency_s, phantom=cfg.phantom
        )
        self.lat_ms = int(round(cfg.latency_s * 1000))
        # state
        self.mode, self.dir, self.q = FLAT, 0, 0.0
        self.entry_on = False
        self.filled_usd = 0.0
        self.deadline_k = -1
        self.no_entry_k = -1  # slot of the last taker exit: a new entry is possible from the next hour only
        self.entry_on_fresh = False
        self.exit_reason = ""
        self.last_b, self.last_stamp = 0, 0
        self.cash_k = self.cash_h = 0.0
        self.tot = dict.fromkeys(TERMS, 0.0)
        self.rt: Dict[str, Any] = {}
        self.round_trips: List[Dict[str, Any]] = []
        self.episodes: List[Dict[str, Any]] = []
        self._ep: Optional[Dict[str, Any]] = None

    @staticmethod
    def _last_print(pan: SymbolPanel, side: int, t_slot: np.ndarray) -> np.ndarray:
        sel = pan.p_side == side
        t, px = pan.p_ts[sel], pan.p_price[sel]
        i = np.searchsorted(t, t_slot, side="left") - 1
        return np.where(i >= 0, px[np.maximum(i, 0)] if px.size else np.nan, np.nan)

    # ── funding ──────────────────────────────────────────────────────────────────────────────────────────────
    def _cum_a_at(self, b: int) -> float:
        k, r = divmod(b, 60)
        return float(self.cum_a[k] + (r / 60.0) * self.ak_eff[k]) if r else float(self.cum_a[k])

    def _accrue_k(self, b: int) -> None:
        if b <= self.last_b:
            return
        if self.q != 0.0:
            amt = -self.q * (self._cum_a_at(b) - self._cum_a_at(self.last_b))
            self._add("fund_k", amt)
            self.cash_k += amt
        self.last_b = b

    def _accrue_h(self, j: int) -> None:
        j = min(j, self.nh - 1)
        if j <= self.last_stamp:
            return
        if self.q != 0.0:
            paid = (-self.q) * float(self.cum_h[j] - self.cum_h[self.last_stamp])  # hedge position = −q
            self._add("fund_h", paid)
            self.cash_h -= paid
        self.last_stamp = j

    def accrue(self, k: int) -> None:
        """Bring both funding legs up to the slot k (before any decision or fill of that slot)."""
        self._accrue_h(k)
        self._accrue_k(int(self.mx[k]))  # for k = nh this is the START of the last minute (the window-end exit)

    # ── bookkeeping ──────────────────────────────────────────────────────────────────────────────────────────
    def _add(self, term: str, v: float) -> None:
        self.tot[term] += v
        if self.rt:
            self.rt[term] += v

    def _fill(self, qk: float, p: float, f0: float, fstar: float, pi: float, m: int, fee_rate: float, t_ms: int,
              phantom: bool = False, taker: bool = False, through: bool = False) -> None:
        q_old = self.q
        entry = abs(q_old + qk) > abs(q_old)
        # funding with the old position: Hyperliquid stamps up to the fill minute; Kraken to the minute's end
        # (increase) or start (decrease)
        self._accrue_h(m // 60)
        self._accrue_k(max(m + 1 if entry else m, self.last_b))
        if not self.rt:
            self.rt = dict.fromkeys(TERMS, 0.0)
            self.rt.update(symbol=self.symbol, dir=int(np.sign(qk)), t_first=int(t_ms), entry_usd=0.0, exit_usd=0.0,
                           n_entry=0, n_exit=0, phantom_in_usd=0.0, phantom_out_usd=0.0, taker_out_usd=0.0,
                           through_usd=0.0, cash=0.0)
        c = self.cfg.hedge_fee + self.cfg.hedge_half_spread
        h = fstar * (1.0 + pi) * ((1.0 + c) if qk < 0 else (1.0 - c))
        basis = qk * fstar * pi
        fee = abs(qk) * p * fee_rate
        sfx = "_in" if entry else "_out"
        self._add("margin" + sfx, qk * (f0 - p))
        self._add("adverse" + sfx, qk * (fstar - f0))
        self._add("basis", basis)
        self._add("hedge_cost", qk * (h - fstar) - basis)
        self._add("fee_k", -fee)
        self.cash_k += -qk * p - fee
        self.cash_h += qk * h
        self.rt["cash"] += qk * (h - p) - fee
        usd = abs(qk) * p
        self.rt["through_usd"] += usd if through else 0.0
        if entry:
            self.rt["entry_usd"] += usd
            self.rt["n_entry"] += 1
            self.rt["phantom_in_usd"] += usd if phantom else 0.0
            self.filled_usd += usd
            if self._ep is not None and self._ep["t_any"] is None:
                self._ep["t_any"] = int(t_ms)
        else:
            self.rt["exit_usd"] += usd
            self.rt["n_exit"] += 1
            self.rt["phantom_out_usd"] += usd if phantom else 0.0
            self.rt["taker_out_usd"] += usd if taker else 0.0
        self.q = q_old + qk
        if not entry and abs(self.q) <= 1e-12 * max(abs(q_old), 1.0):
            self.q = 0.0
            self._finish(t_ms)

    def _finish(self, t_ms: int) -> None:
        rt = self.rt
        fund = rt["fund_k"] - rt["fund_h"]
        rt["net"] = sum(rt[t] for t in TERMS if t not in ("fund_k", "fund_h")) + fund
        rt["residual"] = rt["cash"] + fund - rt["net"]
        rt["t_flat"] = int(t_ms)
        rt["hours"] = (t_ms - rt["t_first"]) / HOUR_MS
        rt["exit_reason"] = self.exit_reason
        self.round_trips.append(rt)
        self.rt = {}
        self.mode, self.dir, self.entry_on, self.filled_usd, self.deadline_k = FLAT, 0, False, 0.0, -1

    def _close_episode(self, t_ms: int, full: bool) -> None:
        if self._ep is None:
            return
        ep = self._ep
        ep["t_end"], ep["full"] = int(t_ms), bool(full)
        self.episodes.append(ep)
        self._ep = None

    # ── decisions on the hour ────────────────────────────────────────────────────────────────────────────────
    def taker_exit(self, k: int, reason: str, worst_hour: bool = False) -> None:
        """Close the whole position as a taker in the exit minute of slot k.

        `worst_hour` (liquidations): both legs are closed at the worst prices of the hour k−1, the prices that
        triggered the check, not at the prices the market came back to."""
        if self.q == 0.0:
            return
        qk = -self.q
        mark, f0 = float(self.mark_h[k]), float(self.f0_h[k])
        if qk > 0:  # buy to close a short: the last taker Buy print or the mark, whichever is higher
            cands = [self.last_buy[k], mark] + ([self.mh_hr[k - 1]] if worst_hour and k >= 1 else [])
            base = np.nanmax(cands) if np.isfinite(cands).any() else f0
            fstar = float(self.il_x[k])
            if worst_hour and k >= 1 and np.isfinite(self.il_hr[k - 1]):
                fstar = min(fstar, float(self.il_hr[k - 1])) if np.isfinite(fstar) else float(self.il_hr[k - 1])
            p = base * (1.0 + self.q75)
        else:
            cands = [self.last_sell[k], mark] + ([self.ml_hr[k - 1]] if worst_hour and k >= 1 else [])
            base = np.nanmin(cands) if np.isfinite(cands).any() else f0
            fstar = float(self.ih_x[k])
            if worst_hour and k >= 1 and np.isfinite(self.ih_hr[k - 1]):
                fstar = max(fstar, float(self.ih_hr[k - 1])) if np.isfinite(fstar) else float(self.ih_hr[k - 1])
            p = base * (1.0 - self.q75)
        if not np.isfinite(f0):
            f0 = p
        if not np.isfinite(fstar):
            fstar = f0
        self.exit_reason = reason
        self.no_entry_k = k
        self._close_episode(self.start_ms + k * HOUR_MS, False)
        t_ms = self.start_ms + int(self.mx[k]) * MIN_MS
        self._fill(qk, float(p), f0, fstar, float(self.pi_x[k]), int(self.mx[k]), self.cfg.kraken_taker_fee, t_ms,
                   taker=True)

    def decide(self, k: int) -> None:
        """Deadline and exit trigger at slot k (k < nh); uses s[k] only."""
        cfg = self.cfg
        if self.mode == EXIT and k >= self.deadline_k:
            self.taker_exit(k, self.exit_reason)
        if self.mode != OPEN:
            return
        carry = -self.dir * self.s[k]
        t_ms = self.start_ms + k * HOUR_MS
        if self.q != 0.0:
            too_old = (t_ms - self.rt["t_first"]) >= cfg.max_days * 24 * HOUR_MS
            if carry < cfg.theta_out or too_old:
                self.mode, self.entry_on = EXIT, False
                self.deadline_k = k + cfg.exit_deadline_hours
                self.exit_reason = "max_days" if (too_old and not carry < cfg.theta_out) else "carry"
                self._close_episode(t_ms, False)
        elif not (carry >= cfg.theta_in):
            self.mode, self.dir, self.entry_on = FLAT, 0, False
            self._close_episode(t_ms, False)

    def entry_request(self, k: int) -> float:
        """|s_T| if a flat symbol wants to start quoting at slot k, else 0."""
        if self.mode != FLAT or k == self.no_entry_k:
            return 0.0
        s = self.s[k]
        return float(abs(s)) if np.isfinite(s) and abs(s) >= self.cfg.theta_in else 0.0

    def start_entry(self, k: int) -> None:
        self.mode, self.dir, self.filled_usd = OPEN, (-1 if self.s[k] > 0 else 1), 0.0
        self.entry_on_fresh = True  # granted at this slot by `room`: not asked twice in the same hour
        self._ep = {"symbol": self.symbol, "t_start": self.start_ms + k * HOUR_MS + self.lat_ms, "t_any": None,
                    "t_end": None, "full": False}

    def wants_top_up(self, k: int) -> bool:
        """An OPEN symbol that would quote its entry at slot k (carry and remaining size), capacity aside."""
        if self.mode != OPEN:
            return False
        carry = -self.dir * self.s[k]
        return bool(carry >= self.cfg.theta_in) and self.filled_usd < self.cfg.size_usd * (1.0 - 1e-9)

    def refresh_entry(self, k: int, allowed: bool = True) -> None:
        """Entry quoting on/off for the hour; `allowed` is the capacity grant (rules: "start (or continue)")."""
        if self.mode != OPEN:
            self.entry_on = False
            return
        on = self.wants_top_up(k) and allowed
        if self.entry_on and not on:
            self._close_episode(self.start_ms + k * HOUR_MS, False)
        self.entry_on = on
        if not on and self.q == 0.0:  # nothing filled and no quote: the reservation is released
            self._close_episode(self.start_ms + k * HOUR_MS, False)
            self.mode, self.dir = FLAT, 0

    # ── fills inside the hour ────────────────────────────────────────────────────────────────────────────────
    def run_hour(self, k: int) -> None:
        if self.mode == OPEN and self.entry_on:
            self._consume(k, entry=True)
        elif self.mode == EXIT:
            self._consume(k, entry=False)

    def _consume(self, k: int, entry: bool) -> None:
        cfg = self.cfg
        lo = self.start_ms + k * HOUR_MS + self.lat_ms
        hi = lo + HOUR_MS
        if entry:
            sell = self.dir < 0
        else:
            sell = self.q > 0
            hi = min(hi, self.start_ms + self.deadline_k * HOUR_MS)
        ev = self.ask if sell else self.bid
        i0, i1 = np.searchsorted(ev.t, lo, side="left"), np.searchsorted(ev.t, hi, side="left")
        sign = -1.0 if sell else 1.0
        size = cfg.size_usd
        for i in range(i0, i1):
            p = float(ev.p[i])
            if entry:
                rem = (size - self.filled_usd) / p
                if size - self.filled_usd <= size * 1e-9:
                    break
            else:
                rem = abs(self.q)
                if rem == 0.0:
                    break
            ph = ev.kind[i] == PHANTOM
            fq = rem if (ph or cfg.whole_order) else min(rem, float(ev.qty[i]))
            self._fill(sign * fq, p, float(ev.f0[i]), float(ev.fstar[i]), float(ev.pi[i]), int(ev.m[i]),
                       cfg.kraken_maker_fee, int(ev.t[i]), phantom=bool(ph),
                       through=bool(ev.through[i]) if ev.through is not None else False)
            if entry and self.filled_usd >= size * (1.0 - 1e-9):
                self.entry_on = False
                self._close_episode(int(ev.t[i]), True)
                break
            if not entry and self.mode == FLAT:
                break

    # ── marks ────────────────────────────────────────────────────────────────────────────────────────────────
    def marks(self, k: int, worst: bool = False):
        """(Kraken mark, hedge mark) at slot k; `worst`: the worst prices of the hour k−1 for this position."""
        pi = float(self.pi_b[k])
        mk, hk = float(self.mark_h[k]), float(self.f0_h[k]) * (1.0 + pi)
        if worst and k >= 1 and self.q != 0.0:
            a = self.mh_hr[k - 1] if self.q < 0 else self.ml_hr[k - 1]
            b = (self.il_hr[k - 1] if self.q < 0 else self.ih_hr[k - 1]) * (1.0 + pi)  # hedge is long when q < 0
            mk = float(a) if np.isfinite(a) else mk
            hk = float(b) if np.isfinite(b) else hk
        return mk, hk


@dataclass
class PortfolioState:
    cfg: PortfolioConfig
    adj_k: float = 0.0
    adj_h: float = 0.0
    transit: List[List[float]] = field(default_factory=list)  # [arrival slot, venue (0 = Kraken, 1 = hedge), net amount]
    nav: List[float] = field(default_factory=list)
    eq_k: List[float] = field(default_factory=list)
    eq_h: List[float] = field(default_factory=list)
    gross: List[float] = field(default_factory=list)
    liquidations: List[Dict[str, Any]] = field(default_factory=list)
    transfers: List[Dict[str, Any]] = field(default_factory=list)
    conversion_paid: float = 0.0
    transfer_paid: float = 0.0
    penalty_paid: float = 0.0
    refused_entries: int = 0

    def start(self) -> None:
        c = self.cfg
        self.adj_k = self.adj_h = c.capital / 2.0 * (1.0 - c.conversion_cost)
        self.conversion_paid = c.capital * c.conversion_cost
        self.nav.append(c.capital)

    def account(self, sims: Sequence[SymbolSim], k: int, worst: bool = False) -> Dict[str, float]:
        ek, eh = self.adj_k, self.adj_h
        mm_k = mm_h = im_k = im_h = gross = reserved = 0.0
        for s in sims:
            ek += s.cash_k
            eh += s.cash_h
            if s.q != 0.0 or s.mode == OPEN:
                mk, hk = s.marks(k, worst)
                nk, nh_ = abs(s.q) * mk, abs(s.q) * hk
                ek += s.q * mk
                eh += -s.q * hk
                mm_k += s.mm * nk
                mm_h += nh_ / (2.0 * s.hl_lev)
                gross += nk
                res = max(nk, s.cfg.size_usd) if s.mode == OPEN else nk
                reserved += res
                im_k += s.im * res
                im_h += res / s.hl_lev
        return {"ek": ek, "eh": eh, "mm_k": mm_k, "mm_h": mm_h, "im_k": im_k, "im_h": im_h, "gross": gross,
                "reserved": reserved}

    def in_transit(self, venue: Optional[int] = None) -> float:
        return float(sum(x[2] for x in self.transit if venue is None or x[1] == venue))

    def check_liquidation(self, sims: Sequence[SymbolSim], k: int) -> None:
        """Liquidation check at slot k on the worst prices of the hour k−1 (every position at once).

        On a hit every position on both venues is closed by the taker rule AT THOSE WORST PRICES (a wick that
        reverts inside the hour is paid in full), the liquidated venue forfeits its maintenance requirement, and
        no symbol may start a new entry in this slot."""
        if k < 1:
            return
        a = self.account(sims, k, worst=True)
        hit_k, hit_h = a["ek"] < a["mm_k"], a["eh"] < a["mm_h"]
        if not ((hit_k or hit_h) and a["gross"] > 0):
            return
        t_ms = sims[0].start_ms + k * HOUR_MS
        for s in sims:
            s._close_episode(t_ms, False)
            s.no_entry_k = k
            if s.q != 0.0:
                s.taker_exit(k, "liquidation", worst_hour=True)
            elif s.mode == OPEN:
                s.mode, s.dir, s.entry_on = FLAT, 0, False
        pen = (a["mm_k"] if hit_k else 0.0) + (a["mm_h"] if hit_h else 0.0)
        if hit_k:
            self.adj_k -= a["mm_k"]
        if hit_h:
            self.adj_h -= a["mm_h"]
        self.penalty_paid += pen
        self.liquidations.append({"k": k, "kraken": bool(hit_k), "hedge": bool(hit_h), "ek": a["ek"],
                                  "eh": a["eh"], "mm_k": a["mm_k"], "mm_h": a["mm_h"], "gross": a["gross"]})

    def hourly(self, sims: Sequence[SymbolSim], k: int) -> None:
        c = self.cfg
        self.check_liquidation(sims, k)
        if k % 24 == 0:
            for x in [x for x in self.transit if x[0] <= k]:
                if x[1] == 0:
                    self.adj_k += x[2]
                else:
                    self.adj_h += x[2]
                self.transit.remove(x)
            a = self.account(sims, k)
            if k > 0:
                self.nav.append(a["ek"] + a["eh"] + self.in_transit())
            self.eq_k.append(a["ek"])
            self.eq_h.append(a["eh"])
            self.gross.append(a["gross"])
            ek, eh = a["ek"] + self.in_transit(0), a["eh"] + self.in_transit(1)
            tot = ek + eh
            if tot > 0 and min(ek, eh) / tot < c.rebalance_trigger:
                rich_is_k = ek > eh
                x = abs(ek - eh) / 2.0
                keep = c.sender_keep_mm * (a["mm_k"] if rich_is_k else a["mm_h"])
                x = min(x, (a["ek"] if rich_is_k else a["eh"]) - keep)
                if x >= c.min_transfer:
                    cost = x * c.conversion_cost + c.transfer_fixed
                    if rich_is_k:
                        self.adj_k -= x
                    else:
                        self.adj_h -= x
                    self.transit.append([k + c.transfer_delay_hours, 1 if rich_is_k else 0, x - cost])
                    self.transfer_paid += cost
                    self.transfers.append({"k": k, "from": "kraken" if rich_is_k else "hedge", "amount": x})

    def room(self, sims: Sequence[SymbolSim], k: int, cand: SymbolSim, continuing: bool = False) -> bool:
        """Capacity rule for a symbol that starts (or, `continuing`, keeps) quoting its entry at slot k.

        `refused_entries` counts refusals per hour (a symbol refused for 5 hours counts 5)."""
        a = self.account(sims, k)
        size, lev = cand.cfg.size_usd, self.cfg.leverage
        res, im_k, im_h, need = a["reserved"], a["im_k"], a["im_h"], size
        if continuing:  # its own reservation is already inside the totals: take it out, then ask for it again
            need = max(abs(cand.q) * cand.marks(k)[0], size)
            res, im_k, im_h = res - need, im_k - cand.im * need, im_h - need / cand.hl_lev
        ok = (
            res + need <= lev * a["ek"]
            and res + need <= lev * a["eh"]
            and im_k + cand.im * need <= a["ek"]
            and im_h + need / cand.hl_lev <= a["eh"]
        )
        if not ok:
            self.refused_entries += 1
        return ok

    def finish(self, sims: Sequence[SymbolSim], k: int) -> None:
        a = self.account(sims, k)
        self.nav.append(a["ek"] + a["eh"] + self.in_transit())


def run(sims: Sequence[SymbolSim], port: Optional[PortfolioConfig] = None) -> Dict[str, Any]:
    """Drive every symbol through the window. Returns round trips, entry episodes and (with `port`) the NAV path."""
    nh = sims[0].nh
    if any(s.nh != nh for s in sims):
        raise ValueError("all symbols must share the hour grid")
    ps = None
    if port is not None:
        ps = PortfolioState(port)
        ps.start()
    for k in range(nh):
        for s in sims:
            if s.q != 0.0:
                s.accrue(k)
        if ps is not None:
            ps.hourly(sims, k)
        for s in sims:
            if s.mode != FLAT:
                s.decide(k)
        want = sorted(((s.entry_request(k), i) for i, s in enumerate(sims) if s.mode == FLAT), reverse=True)
        for pr, i in want:
            if pr <= 0.0:
                break
            if ps is None or ps.room(sims, k, sims[i]):
                sims[i].start_entry(k)
        for s in sims:
            if s.mode != FLAT:
                allowed = True
                if ps is not None and s.wants_top_up(k) and not s.entry_on_fresh:
                    allowed = ps.room(sims, k, s, continuing=True)
                s.entry_on_fresh = False
                s.refresh_entry(k, allowed)
                s.run_hour(k)
    for s in sims:
        if s.q != 0.0:
            s.accrue(nh)
    if ps is not None:
        ps.check_liquidation(sims, nh)  # the last hour of the window is checked too
    for s in sims:
        if s.q != 0.0:
            s.taker_exit(nh, "window_end")
        s._close_episode(s.start_ms + nh * HOUR_MS, False)
    out: Dict[str, Any] = {
        "round_trips": [rt for s in sims for rt in s.round_trips],
        "episodes": [e for s in sims for e in s.episodes],
        "totals": {t: float(sum(s.tot[t] for s in sims)) for t in TERMS},
        "fallbacks": {
            "fstar": int(sum(s.ask.n_fstar_fallback + s.bid.n_fstar_fallback for s in sims)),
            "pi_missing": int(sum(s.ask.n_pi_missing + s.bid.n_pi_missing for s in sims)),
            "missing_kraken_rate_hours": int(sum(s.n_missing_ak for s in sims)),
            "missing_hl_rate_hours": int(sum(s.n_missing_fh for s in sims)),
            "non_book_prints_excluded": int(sum(s.n_non_book_prints for s in sims)),
        },
    }
    if ps is not None:
        ps.finish(sims, nh)
        out["portfolio"] = ps
    return out
