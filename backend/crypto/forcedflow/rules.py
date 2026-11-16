# flake8: noqa: E501  (long prose lines: this file IS the pre-registration)
"""
crypto/forcedflow/rules.py — the pre-registered rules of the liquidation-crash study (pure; no I/O).

Question (docs/research/DIRECTION_2.md §6): after a liquidation crash on a liquid perpetual (a fall of at least 4 %
in 15 minutes with open interest collapsing), does a taker who buys on Kraken Futures and sells after a fixed
horizon earn money, net of everything and in the pessimistic case? How much per day on 1000 USDT?

Everything the event rule, the outcome, the execution replay, the portfolio and the gates depend on is a constant
of this file. `preregistration()` returns the whole set as one JSON-able mapping; it is appended as line 1 of the
study registry (docs/crypto/forcedflow/registry_forcedflow.jsonl, study `crypto.forcedflow.preregistration`) and
pushed BEFORE any price, open interest, candle or print of the confirmation windows is downloaded. A change to any
value after that entry is a new trial and must be declared as such (new registry entry; the report says which
numbers moved and why).

Notation. 5-minute bars; a bar is labelled by its CLOSE time T = open time + 5 min; C_T = Binance USDⓈ-M close.
r1_T = ln(C_T / C_{T-5m}); r15_T = ln(C_T / C_{T-15m}). sigma_T = std of r1 over the 288 bars before T (>= 250 valid).
OI_T = Binance `metrics` sum_open_interest (coins) of the row with create_time == T. All times UTC.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Tuple

STUDY = "crypto.forcedflow"
SEED = 20261114  # every bootstrap in this study
CUTOFF_EXCLUSIVE = "2026-08-01T00:00:00Z"  # == crypto/holdout_freeze.json; nothing dated on/after it is ever read
HYPOTHESIS_WINDOW = ("2022-01-01T00:00:00Z", "2025-01-01T00:00:00Z")  # generated A′: never evidence here

# ── universe ──────────────────────────────────────────────────────────────────────────────────────────────────────
# Primary: the 40 symbols of docs/research/direction_2/quickcheck_forced_flow.py::UNIVERSE (same order).
PRIMARY_UNIVERSE: Tuple[str, ...] = (
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "BNBUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT",
    "1000SHIBUSDT", "NEARUSDT", "DOTUSDT", "ETCUSDT", "FILUSDT", "GALAUSDT", "BCHUSDT", "ATOMUSDT", "CRVUSDT",
    "DYDXUSDT", "SANDUSDT", "AXSUSDT", "AAVEUSDT", "UNIUSDT", "RUNEUSDT", "TRXUSDT", "MANAUSDT", "CHZUSDT", "TRBUSDT",
    "SUSHIUSDT", "ALGOUSDT", "GRTUSDT", "ENSUSDT", "XLMUSDT", "ICPUSDT", "SNXUSDT", "ZECUSDT", "XMRUSDT", "EGLDUSDT",
    "COMPUSDT",
)
KILO_PREFIXES: Tuple[str, ...] = ("1000000", "10000", "1000")  # stripped from the Binance base for the Kraken name
KRAKEN_BASE_RENAME: Dict[str, str] = {"BTC": "XBT"}


def kraken_symbol(binance_symbol: str) -> str:
    """BTCUSDT -> PF_XBTUSD, 1000SHIBUSDT -> PF_SHIBUSD (the rule of direction_2/universe_rank.py)."""
    if not binance_symbol.endswith("USDT"):
        raise ValueError(binance_symbol)
    b = binance_symbol[:-4]
    for p in KILO_PREFIXES:
        if b.startswith(p):
            b = b[len(p):]
            break
    return "PF_" + KRAKEN_BASE_RENAME.get(b, b) + "USD"


@dataclass(frozen=True)
class BroadUniverseRule:
    """Secondary universe: reported, never part of a gate."""
    source: str = "quantdesk-data explore_v1/universe.csv (Binance USDⓈ-M USDT perpetuals, delisted included)"
    kraken_match: str = "base (kilo prefix stripped, BTC->XBT) has a crypto perpetual PF_<BASE>USD in the Kraken Futures instrument list fetched 2026-11-14 (category not xStocks/Forex, not tradfi)"
    min_listed_days_before_event: int = 90  # first 5m kline of the symbol at least 90 days before T
    windows: str = "2025 window only (2025-01-01 <= T < 2026-08-01): the 2021 window is not run for the broad universe (download budget, decided now)"
    if_not_downloaded: str = "if the broad download does not complete within the session the broad rows are reported as NOT RUN; nothing is decided on a partial broad set"


# ── windows (decided in DIRECTION_2 §6; coverage rule decided here, from file NAMES only) ─────────────────────────
@dataclass(frozen=True)
class Windows:
    binance_confirm: Tuple[Tuple[str, str], ...] = (
        ("2021-06-01T00:00:00Z", "2022-01-01T00:00:00Z"),
        ("2025-01-01T00:00:00Z", "2026-08-01T00:00:00Z"),
    )
    kraken: Tuple[str, str] = ("2025-01-01T00:00:00Z", "2026-08-01T00:00:00Z")
    warmup: str = (
        "the ONE UTC day before each window start (2021-05-31, 2024-12-31) is read for sigma / OI-std warm-up and for "
        "the declustering state only; no event with T < window start is ever used, no return before the window start is computed. "
        "Monthly kline files of the warm-up month are cut AT PARSE to [warm-up day, window end)."
    )
    grid: str = "per symbol and window, the close-time grid [warm-up start + 5 min, window end) step 5 min (V1: inclusive='left')"
    truncation: str = (
        "an event counts only if T >= window start and T + 49 bars (d=1 + h=48, the largest cell) <= the last grid close "
        "(window end - 5 min); otherwise it is dropped and counted as `truncated_at_window_end` (same set for every cell)"
    )


@dataclass(frozen=True)
class CoverageRule:
    """Archive coverage, checked 2026-11-14 from the bucket LISTING only (file names, no content)."""
    observed_from_names: Dict[str, str] = field(default_factory=lambda: {
        "metrics_first_day": "2021-12-01 for 38 of 40; BTCUSDT 2020-09-01; ICPUSDT 2021-12-23",
        "metrics_missing_days_2025_window": "0 for all 40 (2024-12-31 .. 2026-07-31)",
        "klines_5m_missing_months": "GALAUSDT, DYDXUSDT 2021-05..08 (listed 2021-09); ENSUSDT 2021-05..10 (listed 2021-11); none in 2024-12..2026-07",
        "consequence": "the 2021 window is in practice BTCUSDT 2021-06..12 plus 39 symbols in 2021-12 (ICP from 2021-12-23)",
    })
    rule: str = (
        "NO hand shortening or exclusion. The R★ mechanics apply unchanged on every symbol-window grid: a declustered "
        "candidate whose sigma or zOI15 is not finite (no metrics row, or < 250 valid values in the 288 previous bars) is "
        "discarded and counted as `no_oi` / `no_sigma`, exactly as V1. A day whose file is missing (404), fails its "
        ".CHECKSUM or fails to parse is a missing day (counted, never patched or interpolated)."
    )
    min_event_bars_per_window: int = 30
    window_rule: str = (
        "the C1 per-window sub-condition (mean <= 0 in one window) applies to a window only if it has >= 30 event-bars in "
        "the primary cell; a window with fewer is reported (n, mean, CI) but enters the decision only through the pooled "
        "test. Decided now because the names show the 2021 window is ~1 month for 39 of 40 symbols."
    )


# ── event rule R★ (the cell of DIRECTION_2 §4.4; no new parameter) ─────────────────────────────────────────────────
@dataclass(frozen=True)
class EventRule:
    bar_minutes: int = 5
    sigma_lookback: int = 288
    sigma_min_valid: int = 250
    w: int = 3  # 15-minute window
    z_threshold: float = 4.0  # declustering candidates: |r15 / (sigma*sqrt(3))| >= 4, BOTH signs
    decluster_bars: int = 12  # a candidate less than 12 bars after the previous KEPT candidate is dropped
    max_r15: float = -0.04  # r15 <= -4 %  (natural log)
    max_z15: float = -4.0  # r15 / (sigma*sqrt(3)) <= -4
    max_zoi15: float = -2.0  # zOI15 <= -2
    oi_definition: str = (
        "OI_T = sum_open_interest (coins) of the metrics row with create_time == T (no forward fill); dOI15 = OI_T/OI_{T-15m}-1; "
        "zOI15 = dOI15 / (std of the 5-minute dOI over the 288 bars before T (>=250 valid) * sqrt(3)); OI <= 0 -> missing"
    )
    order_of_operations: str = (
        "exactly events_for_symbol of docs/research/direction_2/quickcheck_forced_flow.py with w=3, Z=4: candidates = all bars "
        "with |z15| >= 4 (NaN z is not a candidate); walk them in time order, drop one less than 12 bars after the previous "
        "kept one (a kept candidate updates the state even if it is later discarded for missing OI); only then apply sign "
        "(r15 < 0), amplitude (r15 <= -4 %, z15 <= -4) and open interest (zOI15 <= -2)."
    )
    equivalence_test: str = "the port reproduces V1 on one month of 2022 (same events, same times) with V1's own function on the same arrays"


@dataclass(frozen=True)
class OutcomeRule:
    primary: Tuple[int, int] = (1, 48)  # (d, h) in bars: entry at C_{T+5m}, exit 4 h later
    secondary: Tuple[Tuple[int, int], ...] = ((0, 48), (1, 12), (0, 12))
    R: str = "R = C_{T+(d+h)*5m} / C_{T+d*5m} - 1 (long, gross, Binance closes); NaN price -> the event has no value in that cell (counted)"
    cascade: str = "event-bar = all symbols firing at the same T, equal weight; the statistic is the mean over event-bars of the per-bar mean R"


@dataclass(frozen=True)
class StatsRule:
    bootstrap: str = "cluster bootstrap by UTC day of T: resample, with replacement, the days that have >= 1 event-bar; statistic = sum of event-bar values / number of event-bars"
    draws: int = 2000
    seed: int = SEED
    lb_one_sided_c1: float = 0.95  # C1: lower bound = 5 % quantile
    lb_one_sided_g2: float = 0.90  # G2: lower bound = 10 % quantile
    best_days: int = 5
    best_days_rule: str = "the 5 UTC days with the largest SUM of event-bar values in the cell are removed; the mean of the remaining event-bars is reported"
    mde: str = "MDE = (z_0.95 + z_0.80) * SE_boot (one-sided 5 %, power 80 %), SE_boot = std of the bootstrap means"
    newey_west_lag: str = "floor(4 * (T/100)^(2/9)) on daily series (G3)"


# ── gates (DIRECTION_2 §6 and the session prompt; never moved after a number is seen) ─────────────────────────────
@dataclass(frozen=True)
class Gates:
    C1: str = (
        "CONFIRMATORY, one shot, primary universe, primary cell (d=1, h=48), both Binance windows pooled. FAILS if: pooled "
        "mean per event-bar <= 0; OR its one-sided 95 % lower bound <= 0; OR the mean is <= 0 in a window with >= 30 "
        "event-bars; OR the pooled mean without the 5 best days is <= 0. Always reported: MDE, d=0, h=12, broad universe, "
        "2025-10-10 alone, per window, per year. If C1 fails: report and stop (no variant). A C1 failure with MDE larger "
        "than the in-sample estimate is written 'not confirmed (power)', not 'refuted'."
    )
    G1: str = (
        "transfer to Kraken, 2025 window, the C1 events whose Kraken perpetual has trade candles: R_K = C^K(T+(d+h)5m) / "
        "C^K(T+d*5m) - 1 on Kraken 1-minute TRADE candles (C^K(t) = close of the candle opening at t-1m; if that minute has no "
        "candle, the last close within the previous 5 minutes; else the symbol-event has no G1 value, counted). FAILS if the "
        "mean per event-bar of R_K is <= 0 or < 0.5 x the Binance mean on the SAME symbol-events (same per-bar weights)."
    )
    G2: str = (
        "execution on real Kraken prints (ExecutionRule). FAILS if the mean NET per event-bar is <= +0.10 %, or its one-sided "
        "90 % lower bound is <= 0, or fewer than 90 % of the symbol-events with a listed Kraken perpetual have an executable entry."
    )
    G3: str = (
        "portfolio on 1000 USDT on Kraken (PortfolioRule). FAILS unless some f in {1,2,3} has compound net growth >= 0.10 % "
        "per day AND, for that f, the mean daily return without the 5 best days > 0; FAILS also if any liquidation occurs at "
        "f in {1,2}."
    )
    stop_rule: str = "the first failed gate closes the direction; the report names the term that closed it; no variant is searched"


# ── execution on Kraken prints (G2) ───────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class ExecutionRule:
    decision_time: str = "T_dec = T + d*5 min (d=1 primary: the close of the bar after the event bar); exit decision T_x = T_dec + h*5 min"
    latency_s: float = 2.0
    latency_sensitivity_s: float = 10.0
    window_s: float = 60.0
    buy: str = "buy at the HIGHEST eligible print with time in [T_dec + L, T_dec + L + 60 s] (both ends inclusive); none -> no entry (counted)"
    sell: str = (
        "sell at the LOWEST eligible print in [T_x + L, T_x + L + 60 s]; if none, at the lowest print of the 60 s starting at the "
        "first eligible print after T_x + L, if that print comes within 30 min; else the exit is `not executable` (counted) and "
        "valued at the lowest 1-minute trade-candle low in [T_dec, T_x + 30 min]"
    )
    eligible_print: str = "every public execution of the perpetual EXCEPT those whose maker order type is Assignment or Unwind (not book prints)"
    never: str = "a candle close, mark or index is never used as an executed price in G2"
    fee_taker: float = 0.0005  # per side, on notional
    cost_multiplier_sensitivity: float = 1.5  # fee x 1.5 (0.075 % per side)
    net: str = "net = P_sell/P_buy - 1 - fee*(1 + P_sell/P_buy) - funding; per event-bar = mean over its executed symbol-events"
    funding: str = (
        "Kraken hourly relative funding rate stamped H accrues on [H, H+1h) pro rata to the time held, on the entry notional; a "
        "long pays a positive rate (THINBOOK §3 timing A). Hours without a published rate accrue 0 and are counted."
    )
    listed: str = "a symbol-event is in the G2 denominator if the Kraken perpetual has >= 1 trade candle in [T-10m, T+10m]; otherwise it is `not listed` (counted, excluded)"
    size_diagnostic: str = "reported, not gated: USD notional of taker-buy prints in the entry window vs 333 / 1000 / 3000 USD"


# ── portfolio on Kraken (G3) ──────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class PortfolioRule:
    capital_usdt: float = 1000.0
    usdt_usd_conversion_cost: float = 0.0010  # per conversion: USDT->USD at the start and USD->USDT at the end (EEA: USDT has zero collateral value on Kraken)
    f_values: Tuple[float, ...] = (1.0, 2.0, 3.0)
    max_coins_per_cascade: int = 3  # the 3 with the most negative r15 (ties: symbol name)
    max_gross_exposure_x_nav: float = 5.0
    sizing: str = (
        "at T_dec the cascade notional is f x NAV_dec (NAV marked at the close of the last complete 1-minute trade candle), split "
        "equally among the chosen coins; if open gross exposure (at current marks) + new > 5 x NAV_dec, the new notionals are "
        "scaled down proportionally; <= 0 -> skipped (counted). A coin without an executable entry stays in cash (counted). "
        "Overlapping positions in the same coin are separate positions; margin is computed on the sum."
    )
    fills: str = "entry and exit prices, fees and funding exactly as ExecutionRule (L = 2 s)"
    leverage_cap_eea: float = 10.0  # retail EEA (secondary source): initial margin >= 10 %
    initial_margin: str = "max(retailMarginLevels tier initialMargin of the instrument list fetched 2026-11-14, 1/10)"
    maintenance_margin: str = "initial margin / 2 (pessimistic: 5 % for every coin, against 0.5-2.5 % in the retail tiers)"
    liquidation: str = (
        "every minute, equity at the WORST price of the minute of every open position (min of trade-candle low and mark-candle "
        "low, all coins at once) < sum of maintenance margins -> all positions closed at those worst prices and the maintenance "
        "margin amount is lost on top (penalty); trading continues with what is left"
    )
    stop_sensitivity: float = -0.08  # per position: if a minute's trade low <= entry*(1-0.08) the position exits AT THAT LOW (+ taker fee)
    nav_marking: str = "NAV at every UTC midnight = cash + open positions at the close of the 1-minute trade candle opening 23:59"
    days: str = "every UTC day of the Kraken window (2025-01-01 .. 2026-07-31), idle days included"
    growth: str = "compound net growth per day = (NAV_end_after_reconversion / 1000)^(1/days) - 1; daily simple returns for NW SE, MDE, drawdown"
    benchmarks: str = (
        "descriptive: (i) equal-weight buy-and-hold of the primary-universe Kraken perpetuals that have a daily trade candle on "
        "2025-01-01, bought at that candle's close, never rebalanced, valued at each daily close; (ii) cash (0). "
        "Reported: mean daily difference strategy - BH with NW SE."
    )


@dataclass(frozen=True)
class DataRule:
    binance: str = (
        "data.binance.vision only: futures/um/daily/metrics/<S>/<S>-metrics-<D>.zip and futures/um/monthly/klines/<S>/5m/; every "
        "zip verified against its .CHECKSUM; timestamps only through crypto.bulk.normalize_epoch_ms; rows outside [warm-up start, "
        "window end) are dropped INSIDE the parser (sentinel-row test) and every parsed time is re-checked against 2026-08-01 "
        "(HoldoutViolation is never caught)"
    )
    kraken: str = (
        "futures.kraken.com GET only: /api/charts/v1/analytics/<S>/{open-interest,liquidation-volume}, /api/charts/v1/{trade,mark}/<S>/1m "
        "and trade 1d, /api/history/v3/market/<S>/executions only in the windows [T-10m, T+15m], [T+50m, T+80m], [T+230m, T+255m] "
        "of each event (subsets of [T-10m, T+h+10m]), /derivatives/api/v4/historicalfundingrates, /derivatives/api/v3/instruments "
        "(metadata of 2026-11-14). No order book, no current ticker. Cut at read in the parser even where the endpoint filters."
    )
    kraken_label_check: str = "liquidation-volume bucket labelled by its OPEN: re-checked on 5 random days (seeded) against the prints"
    frozen_dataset: str = "Kraken data used are frozen as quantdesk-data/ffkraken_v1/ (parquet zstd, MANIFEST.json with sha256, rows, first/last time; files < 90 MB; never overwritten)"


@dataclass(frozen=True)
class Sensitivities:
    """Reported only after the gate they belong to has been read; none can rescue a failed gate."""
    items: Tuple[str, ...] = (
        "d=0 (entry at T)", "h=12 (1 h)", "latency 10 s", "cost x 1.5", "broad universe", "without 2025-10-10",
        "f <= 2 (ESMA 2:1 scenario)", "stop -8 % per position",
    )


def preregistration() -> Dict[str, Any]:
    return {
        "study": STUDY,
        "seed": SEED,
        "cutoff_exclusive": CUTOFF_EXCLUSIVE,
        "hypothesis_window_never_evidence": list(HYPOTHESIS_WINDOW),
        "primary_universe": list(PRIMARY_UNIVERSE),
        "kraken_symbols": {s: kraken_symbol(s) for s in PRIMARY_UNIVERSE},
        "broad_universe": asdict(BroadUniverseRule()),
        "windows": asdict(Windows()),
        "coverage": asdict(CoverageRule()),
        "event": asdict(EventRule()),
        "outcome": asdict(OutcomeRule()),
        "stats": asdict(StatsRule()),
        "gates": asdict(Gates()),
        "execution": asdict(ExecutionRule()),
        "portfolio": asdict(PortfolioRule()),
        "data": asdict(DataRule()),
        "sensitivities": asdict(Sensitivities()),
        "labels": "the C1 row is `confirmatory`; every other evaluated configuration is `exploratory`",
        "audit": "one adversarial audit (Opus) on frozen code BEFORE C1 is read; its fixes are an amendment line before any result",
    }


# ── amendment 1 (adversarial audit on frozen code, BEFORE C1 was read; registry line `crypto.forcedflow.amendment1`) ─
# The values above are unchanged (preregistration() returns exactly registry line 1); this block adds what the audit
# required. Nothing here was chosen after seeing an outcome: no return of any confirmation window had been computed.
AMENDMENT_1: Dict[str, Any] = {
    "size_rule": (
        "G2/G3: an entry is executable only if the entry window [T_dec+L, T_dec+L+60 s] holds TAKER-BUY eligible prints worth "
        ">= N USD (price: still the highest eligible print of the window); the exit needs TAKER-SELL prints worth >= N in "
        "[T_x+L, T_x+L+60 s], else the first 60 s starting at a taker-sell print within 30 min that holds them, else not "
        "executable. N = 333 USD in the G2 gate (1000 USDT x f=1 / 3 coins); G2 also reported at N = 1000, 2000, 3000 and "
        "without the check; G3 at f uses the fills computed with N = f x 1000 (whole cascade notional on one coin). Reason "
        "(audit 1): 35 of 74 event-bars of 2025-26 are thin coins where one bid-hit print of a few dollars made an entry "
        "'executable' at a bid price."
    ),
    "kraken_windows": "1-minute trade/mark candles [T-10m, T+278m); executions [T-10m, T+15m), [T+50m, T+98m), [T+230m, T+278m): the 30-minute exit fallback is covered (audit 4). ffkraken_v1 (already frozen) is a subset; the full set is ffkraken_v2.",
    "zero_volume_candles": "Kraken 1-minute TRADE candles with volume 0 (placeholders flat at the previous close) are dropped (audit 3); `listed` = instrument openingDate < T.",
    "fallback_bound": "the not-executable valuation reads only [T_dec, T_x + 30 min] (audit 5)",
    "funding": "Kraken public funding starts 2025-11-11 23:00: G2 also reported on events with T >= 2025-11-12 only, and with the mean funding paid on those imputed to the others when it is > 0 (sensitivity, not a gate) (audit 2)",
    "c1_integrity": "events_primary.parquet is pinned by its sha256 in the amendment line; confirm() refuses another file, writes a `C1.start` line before computing any outcome and refuses if C1 or C1.start exist (audit 6)",
    "stop_rule_in_code": "transfer/replay/portfolio refuse unless the previous gate's registry line passed (audit 7)",
    "c1_reporting": "C1 failing with MDE > 0.00898 (in-sample estimate, DIRECTION_2 §4.4) is labelled 'not confirmed (power)'; symbol-events with a NaN outcome are counted (audit 8)",
    "notes": [
        "survivorship: the universe was ranked on 2022-2024 volume and the Kraken list of 2026-11-14 (look-ahead for 2021); window 0 has 13 event-bars (< 30) and 24 of its 41 symbol-events fall on 2021-12-04",
        "d = 0 assumes the Binance OI row stamped T is known at T + 2 s: not verified",
        "G3 books funding when a leg closes: midnight NAV marks omit funding accrued on open legs",
        "retail margin tiers of the instrument list of 2026-11-14 are applied to 2025",
        "403 answers of data.binance.vision would be recorded as missing days: none in the primary 2025-26 window (0 missing days)",
        "the primary event set was recomputed after the last 2 metrics files arrived: identical (247 symbol-events, 87 event-bars)",
    ],
}
