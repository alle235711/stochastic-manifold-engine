"""
exits.py — transparent exit rules of the risk gate (ADR-04, blueprint v2
§3.1). Pure: a per-position state machine evaluated once per EOD.
================================================================================
Horizon risk (computed at the end of the day):
    sigma_tau = sigma_hat_1 * tau^{H_tilde}     (H_tilde = 1/2 if missing)
Log prices p = ln P.

Protective exit (volatility-scaled ratchet trailing level):
    at entry   l_s,0 = p_entry - k_s sigma_{tau_s}
    then       l_s,t = max(l_s,t-1, ln M_t - k_s sigma_{tau_s,t}),
               M_t = highest close since entry (entry day included)
    trigger    ln C_t <= l_s,t  ->  target 0 at Open_{t+1} (constraint
               protective_exit), then `cooldown` sessions with target 0
               (constraint cooldown); the level never widens.
Target exit (conditional):
    level      l_t,t = p_entry + (1 + n) k_t sigma_{tau_t,t}, n = steps taken
    trigger    ln C_t >= l_t,t AND the directional signal has decayed (no
               S_H / S_C at least moderate and positive, i.e. none, weak or
               negative) AND at least `target_gap` sessions since the last
               target trigger of this position
               -> target = min(target, f_t * w_cur) (constraint target_exit)
               and the level steps up by one k_t sigma_{tau_t} (n += 1).
Priority: protective > target. Exits only lower weights.

First-passage diagnostic (Brownian approximation, H = 1/2, zero drift; the
interface labels it as such): with d_s = ln C - l_s > 0, d_t = l_t - ln C > 0
    P(protective before target) = d_t / (d_s + d_t)
    E[tau] = d_s d_t / sigma_hat_1^2 sessions;   buffer = d_s / sigma_hat_1.

States are immutable; step() is a pure function of (previous state, inputs),
so recomputing a session's levels is exactly idempotent. Session indices
are the ordinal of the session in the book's calendar (for the cooldown and
the target gap).
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Dict, Optional, Tuple

FLAT, OPEN, COOLDOWN = "flat", "open", "cooldown"
PROTECTIVE, TARGET, COOLDOWN_EXIT = "protective_exit", "target_exit", \
    "cooldown"
MODERATE = 0.05
HISTORY_MAX = 64


@dataclass(frozen=True)
class ExitParams:
    k_s: float = 2.5
    tau_s: int = 5
    cooldown: int = 5
    k_t: float = 2.0
    tau_t: int = 21
    f_t: float = 0.5
    target_gap: int = 21
    h_default: float = 0.5


@dataclass(frozen=True)
class ExitState:
    """One position of one book after an EOD evaluation."""
    status: str = FLAT
    entry_session: Optional[str] = None
    entry_index: Optional[int] = None
    p_entry: Optional[float] = None
    log_max: Optional[float] = None
    level_s: Optional[float] = None
    target_steps: int = 0
    last_target_index: Optional[int] = None
    cooldown_left: int = 0
    ratchet: Tuple[Tuple[str, float], ...] = field(default_factory=tuple)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["ratchet"] = [list(x) for x in self.ratchet]
        return d

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "ExitState":
        if not d:
            return cls()
        d = dict(d)
        d["ratchet"] = tuple((str(a), float(b)) for a, b in
                             d.get("ratchet") or ())
        return cls(**d)


@dataclass(frozen=True)
class ExitInputs:
    session: str
    index: int
    held: bool
    close: float
    sigma1: Optional[float]
    h_tilde: Optional[float]
    entry_price: Optional[float] = None   # fill price when a position opens
    s_h: Optional[float] = None
    s_c: Optional[float] = None


@dataclass(frozen=True)
class ExitDecision:
    """What the gate must apply today, with the full provenance."""
    kind: Optional[str]                 # protective_exit|target_exit|cooldown
    cap_factor: Optional[float]         # target <= cap_factor * w_cur
    level_s: Optional[float]
    level_t: Optional[float]
    provenance: Dict[str, Any]

    @property
    def excluded_from_elfo(self) -> bool:
        return self.kind in (PROTECTIVE, COOLDOWN_EXIT)


def sigma_tau(sigma1: float, h_tilde: Optional[float], tau: int,
              h_default: float = 0.5) -> float:
    h = h_default if h_tilde is None or not math.isfinite(h_tilde) \
        else float(h_tilde)
    return float(sigma1) * float(tau) ** h


def signal_decayed(s_h: Optional[float], s_c: Optional[float]) -> bool:
    """none, weak or negative: no directional signal >= +0.05."""
    return not any(x is not None and x >= MODERATE for x in (s_h, s_c))


def target_level(p_entry: float, steps: int, sig_t: float,
                 p: ExitParams) -> float:
    return p_entry + (1 + steps) * p.k_t * sig_t


def first_passage(log_close: float, level_s: Optional[float],
                  level_t: Optional[float], sigma1: Optional[float]
                  ) -> Optional[Dict[str, float]]:
    """Brownian first-passage diagnostic (None outside the corridor)."""
    if level_s is None or level_t is None or not sigma1 or sigma1 <= 0:
        return None
    d_s = log_close - level_s
    d_t = level_t - log_close
    if not (d_s > 0 and d_t > 0):
        return None
    return {"d_s": d_s, "d_t": d_t,
            "p_protective_first": d_t / (d_s + d_t),
            "expected_sessions": d_s * d_t / sigma1 ** 2,
            "buffer_sigma": d_s / sigma1,
            "approximation": "brownian, H=1/2, zero drift"}


def exit_slippage(level_s: float, fill_price: float) -> Dict[str, float]:
    """Gap of a protective exit fill against its level (negative = worse)."""
    lvl = math.exp(level_s)
    return {"level_price": lvl, "fill_price": float(fill_price),
            "slippage_rel": float(fill_price) / lvl - 1.0}


def _no_exit(state_levels: Tuple[Optional[float], Optional[float]],
             prov: Dict[str, Any]) -> ExitDecision:
    return ExitDecision(None, None, state_levels[0], state_levels[1], prov)


def step(state: ExitState, x: ExitInputs,
         p: ExitParams = ExitParams()) -> Tuple[ExitState, ExitDecision]:
    """Evaluate one position at the close of session x.index."""
    prov: Dict[str, Any] = {"session": x.session, "index": x.index,
                            "close": x.close, "sigma1": x.sigma1,
                            "h_tilde": x.h_tilde, "k_s": p.k_s,
                            "tau_s": p.tau_s, "k_t": p.k_t,
                            "tau_t": p.tau_t}
    if state.status == COOLDOWN:
        left = state.cooldown_left - 1
        nxt = replace(state, cooldown_left=left) if left > 0 \
            else ExitState()
        prov.update(cooldown_left=max(0, left))
        return nxt, ExitDecision(COOLDOWN_EXIT, 0.0, state.level_s, None,
                                 prov)
    if not x.held:
        return ExitState(), _no_exit((None, None), prov)
    if x.sigma1 is None or not x.sigma1 > 0 or not x.close > 0:
        prov["reason"] = "sigma_unavailable"
        return state, _no_exit((state.level_s, None), prov)
    lc = math.log(x.close)
    sig_s = sigma_tau(x.sigma1, x.h_tilde, p.tau_s, p.h_default)
    sig_t = sigma_tau(x.sigma1, x.h_tilde, p.tau_t, p.h_default)
    if state.status == FLAT:                       # new entry
        entry = x.entry_price if x.entry_price and x.entry_price > 0 \
            else x.close
        p_entry = math.log(entry)
        state = ExitState(status=OPEN, entry_session=x.session,
                          entry_index=x.index, p_entry=p_entry,
                          log_max=lc, level_s=p_entry - p.k_s * sig_s)
        prov["entry"] = {"price": entry, "level_s0": state.level_s}
    log_max = max(state.log_max, lc)
    candidate = log_max - p.k_s * sig_s
    level_s = max(state.level_s, candidate)
    ratchet = state.ratchet
    if level_s != state.level_s or not ratchet:
        ratchet = (ratchet + ((x.session, level_s),))[-HISTORY_MAX:]
    lvl_t = target_level(state.p_entry, state.target_steps, sig_t, p)
    prov.update(p_entry=state.p_entry, max_close=math.exp(log_max),
                sigma_tau_s=sig_s, sigma_tau_t=sig_t,
                level_s_prev=state.level_s, level_s_candidate=candidate,
                level_s=level_s, level_t=lvl_t,
                target_steps=state.target_steps)
    st = replace(state, log_max=log_max, level_s=level_s, ratchet=ratchet)
    if lc <= level_s:
        prov["trigger"] = PROTECTIVE
        cool = ExitState(status=COOLDOWN, cooldown_left=p.cooldown,
                         level_s=level_s, ratchet=ratchet,
                         entry_session=st.entry_session,
                         p_entry=st.p_entry) if p.cooldown > 0 \
            else ExitState()
        return cool, ExitDecision(PROTECTIVE, 0.0, level_s, lvl_t, prov)
    gap_ok = st.last_target_index is None or \
        x.index - st.last_target_index >= p.target_gap
    decayed = signal_decayed(x.s_h, x.s_c)
    prov.update(signal_decayed=decayed, target_gap_ok=gap_ok)
    if lc >= lvl_t and decayed and gap_ok:
        prov["trigger"] = TARGET
        st = replace(st, target_steps=st.target_steps + 1,
                     last_target_index=x.index)
        new_t = target_level(st.p_entry, st.target_steps, sig_t, p)
        prov["level_t_next"] = new_t
        return st, ExitDecision(TARGET, p.f_t, level_s, lvl_t, prov)
    prov["first_passage"] = first_passage(lc, level_s, lvl_t, x.sigma1)
    return st, _no_exit((level_s, lvl_t), prov)
