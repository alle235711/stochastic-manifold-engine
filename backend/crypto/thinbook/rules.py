# flake8: noqa: E501  (long prose lines: this file IS the pre-registration)
"""
crypto/thinbook/rules.py — the pre-registered rules of the thin-book funding study (pure; no I/O).

Everything the replay and the gates depend on is a constant of this file. `preregistration()` returns the whole
set as one JSON-able mapping; it was appended to the study registry (docs/crypto/thinbook/registry_thinbook.jsonl,
study `crypto.thinbook.preregistration`) BEFORE any execution print was downloaded. A change to any value after
that entry is a new trial and must be declared as such (new registry entry, the report says which numbers moved).

Notation. Minute m = [t_m, t_m + 60 s). I_m^{o,h,l,c} = Kraken index (`spot` chart) candle of minute m.
Hour stamps T are on the UTC hour. f^K_T = Kraken relative funding rate stamped T (average premium of [T−1h, T)
divided by 8, known at T); a_T = the absolute rate (USD per coin per hour). f^H_T, π^H_T = Hyperliquid funding rate
and average premium of the row stamped T (paid at T for [T−1h, T)). All rates are per hour; "per day" = × 24.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Tuple

STUDY = "crypto.thinbook"
WINDOW_START = "2025-11-11T00:00:00Z"
CUTOFF_EXCLUSIVE = "2026-08-01T00:00:00Z"  # == crypto/holdout_freeze.json; nothing dated on/after it is ever read
SEED = 20261114  # every bootstrap / permutation in this study

# ── universe (rule U) ────────────────────────────────────────────────────────────────────────────────────────────
# crypto bases that legitimately end in "X"; every other base ending in "X" is treated as a tokenised stock /
# ETF / pre-IPO share and excluded (the instrument list does not flag them: `tradfi` is true for FX only).
CRYPTO_BASES_ENDING_IN_X: Tuple[str, ...] = ("AVAX", "CFX", "CVX", "DYDX", "IMX", "IOTX", "SNX", "SPX", "STX", "TRX")
# stablecoins, fiat, tokenised commodities and indices
EXCLUDED_BASES: Tuple[str, ...] = (
    "USDT", "USDC", "DAI", "PYUSD", "USDE", "USDS", "FDUSD", "TUSD", "EURT", "EURC", "USD1", "RLUSD", "USDG",
    "EUR", "GBP", "CHF", "JPY", "AUD", "CAD",
    "PAXG", "XAUT", "XAU", "XAG", "GOLD", "SILVER", "OIL", "WTI", "BRENT",
)
KRAKEN_TO_HL_BASE: Dict[str, str] = {"XBT": "BTC"}  # Kraken's name → the usual one
HL_KILO_PREFIX = "k"  # Hyperliquid quotes some coins per 1000 units as k<COIN>


@dataclass(frozen=True)
class UniverseRule:
    platform_required: str = "europa"
    min_median_daily_usd: float = 1e4  # median over the window of close × volume of the `trade` 1 d candles
    max_median_daily_usd: float = 1e6  # exclusive
    min_funding_hours: int = 24 * 30
    min_hl_overlap: float = 0.90  # share of the Kraken funding hours that also have a Hyperliquid row
    # identity of the hedge coin: correlation of 4 h log returns, Kraken index vs Hyperliquid candle close,
    # over the window; a coin without Hyperliquid candles is kept and flagged `identity_unchecked`
    min_identity_corr: float = 0.70
    note: str = (
        "membership uses the window median of the daily traded value and today's instrument list: the universe is "
        "fixed ex post (survivorship + liquidity look-ahead on membership only), exactly as in DIRECTION.md §2.4–2.5"
    )


# ── signal, entry and exit (hourly decisions; identical in the carry map and in the replay) ─────────────────────
@dataclass(frozen=True)
class SignalRule:
    lookback_hours: int = 24
    min_valid_hours: int = 20
    theta_in_per_day: float = 0.0030  # |s_T| >= 0.30 %/day opens (short Kraken if s_T > 0, long if < 0)
    theta_out_per_day: float = 0.0010  # carry in our direction < 0.10 %/day closes
    max_days: float = 14.0  # backstop: age since the first entry fill
    definition: str = (
        "d_T = f^K_T − f^H_T (Hyperliquid stamp rounded to the hour); s_T = 24 × mean of d over the stamps "
        "T−23h..T (at least 20 valid); decisions at T use stamps <= T only. Carry in our direction = s_T for a "
        "Kraken short, −s_T for a Kraken long. A NaN signal opens nothing and closes nothing (the backstop still does)"
    )


# ── carry map (phase 2, gate G1): funding only, instantaneous entry/exit at the hour ────────────────────────────
@dataclass(frozen=True)
class CarryMapRule:
    passive_round_trip_cost: float = 0.0015  # the parameter of DIRECTION.md §5 (four legs, all passive on Kraken)
    g1_min_net_per_day: float = 0.0010  # pooled over the universe: (Σ differential − cost × trades) / Σ days held
    g1_min_symbols: int = 10
    g1_min_signal_days: int = 20  # a signal day = a 00:00 UTC stamp with |s_T| >= theta_in
    accrual: str = (
        "a position held over (T, T+1h] collects dir × (f^K_T − f^H_{T+1h}) of notional (Kraken rate stamped T "
        "applies to the hour that starts at T; Hyperliquid pays at T+1h for the hour that ends there)"
    )
    h2_descriptive: str = (
        "price leg at marks (not tradable): for a Kraken short, −(M_out/M_in − 1) + (I_out(1+π_out)/(I_in(1+π_in)) − 1) "
        "with M the Kraken mark and I(1+π) the model of the hedge price, at the entry and exit hours; reported with a "
        "7-day block bootstrap. H2 is decided inside G2 (entry/exit margins of the identity), not here"
    )


# ── execution replay (phase 3, gate G2) ─────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class ReplayRule:
    deltas: Tuple[float, ...] = (0.0005, 0.0010, 0.0020)  # quote distance from the index of the previous minute
    sizes_usd: Tuple[float, ...] = (100.0, 250.0)
    latency_s: float = 5.0  # primary; sensitivity 30
    latency_sensitivity_s: float = 30.0
    quote: str = (
        "one passive order per symbol. Entry short: ask p_m = ceil_tick(I^c_{m−1} (1+δ)); entry long: bid "
        "p_m = floor_tick(I^c_{m−1} (1−δ)); exits quote the opposite side with the same formula. The order of minute "
        "m is live on [t_m + L, t_{m+1} + L) (the stale order stays fillable for L seconds after the re-peg); no index "
        "candle for minute m−1 → no order in minute m. Order quantity = remaining USD target / p_m"
    )
    fill: str = (
        "volume variant of the project rule (CRYPTO_PLAN §3): an ask at p is filled only by real prints with taker "
        "Buy and price STRICTLY > p, a bid only by prints with taker Sell and price STRICTLY < p, while the order is "
        "live; filled quantity = min(remaining, print quantity) at our price p; never on touch; no price improvement"
    )
    whole_order_variant: str = "sensitivity only (labelled): the first qualifying print fills the whole remainder"
    phantom_threshold: float = 0.0010  # taker fee 0.05 % + 0.05 %
    phantom_threshold_sensitivity: float = 0.0005
    phantom: str = (
        "phantom arbitrageur: if I^h_m > p_m (1+φ) for our ask (I^l_m < p_m (1−φ) for our bid) the whole remainder "
        "is filled at p_m in minute m even with no print"
    )
    kraken_maker_fee: float = 0.0002
    kraken_taker_fee: float = 0.0005
    hedge_taker_fee: float = 0.00045
    hedge_half_spread: float = 0.0005
    hedge_half_spread_sensitivity: float = 0.0010
    hedge: str = (
        "every Kraken fill of minute m is hedged in the same minute for the same coin quantity on Hyperliquid at "
        "the WORST index of that minute times the venue premium: buy at I^h_m (1+π) (1+c), sell at I^l_m (1+π) (1−c), "
        "c = taker fee + half spread; π = average premium of the Hyperliquid row stamped at the end of the hour that "
        "contains m (a model of the realised price, not a decision input; missing → last row within 3 h, else 0 and "
        "flagged). Hyperliquid's 10 USD minimum order is not modelled"
    )
    funding: str = (
        "Kraken: −Q_K × a_T per hour, pro rata in time, the rate stamped T applying to [T, T+1h) (timing A; "
        "sensitivity B: to [T−1h, T)). Hyperliquid: −Q_H × I^c(minute before τ) × f^H_τ at each stamp τ. A position "
        "increase takes effect at the end of its fill minute, a decrease at the start (pessimistic by < 1 minute)"
    )
    exit_deadline_hours: float = 12.0
    exit: str = (
        "at an hour T with an open position (not already exiting): if carry < theta_out or age >= max_days, entry "
        "quoting stops and the exit is quoted passively from T; what is left at T + 12 h leaves as a taker in that "
        "minute: buy-to-close at max(last taker-Buy print, mark close of the previous minute) × (1 + q75), "
        "sell-to-close at min(last taker-Sell print, mark) × (1 − q75), q75 = 75 % quantile over the symbol's window "
        "prints of side × (price / mark − 1) (a cost parameter, floored at 0); taker fee; hedge closed at the worst "
        "index of that minute. No re-evaluation while exiting; flat → a new entry is possible from the next hour. "
        "Positions still open at the end of the window leave by the same taker rule in the last minute"
    )
    entry_top_up: str = (
        "entry quoting is on at the minutes of an hour T iff the symbol is not exiting, carry in the direction "
        ">= theta_in at T and filled USD < target (a flat symbol takes the direction of sign(s_T))"
    )
    g2_cells: str = "the 6 cells δ × size; L = 5 s, φ = 0.10 %, volume variant, funding timing A, half spread 0.05 %"
    g2_statistic: str = (
        "per cell, pooled over all symbols: net per round trip = Σ net USD / Σ entry notional USD (a round trip runs "
        "from the first entry fill to flat); one-sided lower bound by a bootstrap of 7-day calendar blocks of entry "
        "dates (2000 draws, seed SEED) at level 1 − 0.10/6 (Bonferroni over the 6 cells); fill probability = "
        "Kaplan–Meier P(full fill within 12 h of the start of an entry episode), censored when quoting stops"
    )
    g2_fail: str = (
        "G2 fails unless at least one cell has net per round trip > 0, Bonferroni lower bound > 0 and fill "
        "probability >= 0.50. Phase 4 uses, among the passing cells, the one with the largest total net USD per "
        "USD of target size; the other cells are reported, not re-selected"
    )
    prints_order: str = (
        "prints are downloaded in the order of a permutation of the universe drawn with numpy default_rng(SEED); if "
        "the download cannot finish in the session the replay uses the completed prefix and says so"
    )
    bootstrap_draws: int = 2000
    fill_prob_min: float = 0.50


# ── portfolio (phase 4, gate G3) ────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class PortfolioRule:
    capital_usdt: float = 1000.0
    leverages: Tuple[float, ...] = (2.0, 3.0, 5.0)
    conversion_cost: float = 0.0010  # USDT → USD (Kraken leg: EEA haircut 100 % on USDT) and USDT → USDC (hedge leg)
    transfer_fixed_usd: float = 1.0
    transfer_delay_hours: float = 24.0
    rebalance: str = (
        "at 00:00 UTC, if min(E_K, E_H) / (E_K + E_H) < 0.40 the richer venue sends half the gap, capped so that it "
        "keeps 1.5 × its maintenance requirement; debited at once, credited 24 h later net of conversion_cost + 1 USD"
    )
    capacity: str = (
        "a symbol may start (or continue) entry quoting at hour T only if, on BOTH venues, gross notional + reserved "
        "targets + its own target <= leverage × venue equity, and the initial margins fit (Kraken retailMarginLevels "
        "initialMargin; Hyperliquid 1 / maxLeverage). More candidates than room: largest |s_T| first"
    )
    liquidation: str = (
        "checked every hour with the worst prices of the hour applied to every position at once: Kraken equity "
        "(collateral in USD + unrealised at the mark) < Σ maintenanceMargin × notional, or Hyperliquid equity "
        "(hedge marked at I (1+π)) < Σ notional / (2 × maxLeverage) → liquidation event: every position on both "
        "venues is closed at the taker rule and the liquidated venue forfeits its maintenance requirement"
    )
    nav: str = "NAV = E_K + E_H + in transit at 00:00 UTC; day return = NAV_d / NAV_{d−1} − 1"
    metrics: str = (
        "mean daily net % (arithmetic) with Newey–West SE (lag floor(4 (T/100)^(2/9))), MDE = (z_.975 + z_.80) SE, "
        "geometric daily growth, 90 % CI by a 7-day block bootstrap (2000 draws, seed SEED), max drawdown, share of "
        "days invested, decomposition into the identity terms, equal-weight buy-and-hold of the universe coins at the "
        "index (no cost) and cash"
    )
    g3_min_net_per_day: float = 0.0010  # at leverage 5
    g3_fail: str = "G3 fails if the mean daily net at leverage 5 is < 0.10 %, or any liquidation event occurs at leverage <= 3"


@dataclass(frozen=True)
class Rules:
    universe: UniverseRule = field(default_factory=UniverseRule)
    signal: SignalRule = field(default_factory=SignalRule)
    carry_map: CarryMapRule = field(default_factory=CarryMapRule)
    replay: ReplayRule = field(default_factory=ReplayRule)
    portfolio: PortfolioRule = field(default_factory=PortfolioRule)


IDENTITY = (
    "per completed round trip, in USD, with q_i the signed Kraken coin quantity of fill i (sell < 0), p_i its price, "
    "F0_i = I^c of the minute before the order's minute, F*_i = worst index of the fill minute, h_i the hedge price: "
    "net = Σ q_i (F0_i − p_i) [quoted margin, entry and exit] + Σ q_i (F*_i − F0_i) [adverse selection] "
    "+ Σ q_i F*_i π_i [hedge basis] + (Σ q_i (h_i − F*_i) − basis) [hedge fee and half spread] − Kraken fees "
    "+ Kraken funding − Hyperliquid funding; the residual is zero to rounding (tested)"
)

GATES = {
    "G1": "carry map: pooled net differential per day held < 0.10 % or fewer than 10 symbols with >= 20 signal days → stop",
    "G2": "replay: no cell of the 6 with net/round trip > 0, Bonferroni lower bound > 0 and KM fill probability >= 0.50 → stop",
    "G3": "portfolio: mean daily net at leverage 5 < 0.10 % or a liquidation at leverage <= 3 → stop",
    "phase5": "the sign of the result must hold with L = 30 s, φ halved, hedge half spread doubled, funding timing B",
    "outcomes": "net >= 1 %/day at leverage <= 5 without liquidations: target reached in exploration (protocol draft only); "
    "0.1–1 %: partial; below 0.1 % or a failed gate: direction closed, naming the identity term that closed it. "
    "No threshold moves after the numbers; a failed gate stops the work there",
}

HYPOTHESES = {
    "H1": "the Kraken − Hyperliquid funding differential is large, persistent and Kraken-specific on the whole universe (G1)",
    "H2": "the price leg between the venues does not offset the differential (descriptive at marks in phase 2; decided by the margins inside G2)",
    "H3": "a passive 100–250 USD order is filled in useful time by real prints and its margin against the external price, net of adverse selection, does not eat the funding (G2)",
    "H4": "at leverage per leg <= 5 the portfolio has no simulated liquidation (G3; hard condition at leverage <= 3)",
}


def preregistration() -> Dict[str, Any]:
    r = Rules()
    return {
        "study": STUDY,
        "window": {"start": WINDOW_START, "cutoff_exclusive": CUTOFF_EXCLUSIVE},
        "seed": SEED,
        "universe": {
            **asdict(r.universe),
            "crypto_bases_ending_in_x": list(CRYPTO_BASES_ENDING_IN_X),
            "excluded_bases": list(EXCLUDED_BASES),
            "kraken_to_hl_base": dict(KRAKEN_TO_HL_BASE),
            "hl_kilo_prefix": HL_KILO_PREFIX,
            "rule": "PF_*USD perpetual, `europa` permitted, not tradfi, base not excluded and not ending in X unless "
            "whitelisted, listed (not delisted) on Hyperliquid as <base> or k<base>, median daily traded value in "
            "[1e4, 1e6) USD, >= 720 funding hours, Hyperliquid funding on >= 90 % of them, identity correlation >= 0.70",
        },
        "signal": asdict(r.signal),
        "carry_map": asdict(r.carry_map),
        "replay": asdict(r.replay),
        "portfolio": asdict(r.portfolio),
        "identity": IDENTITY,
        "gates": dict(GATES),
        "hypotheses": dict(HYPOTHESES),
    }
