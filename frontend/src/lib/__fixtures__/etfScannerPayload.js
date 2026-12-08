// Synthetic /api/etf-scanner payloads (shapes of backend/etf_scanner/query.py), shared by the lib and page tests.
import { DISCLAIMER_TEXT } from "../etfScanner";

const sig = {
    isin: "IE00B4L5Y983", trigger_date: "2026-09-01", ticker: "EUNL.DE", venue: "XETRA", sector: "broad",
    name: "iShares Core MSCI World", currency: "EUR", k: 3, h_max: 20, triggered_utc: "2026-09-01T15:10:00+00:00",
    minutes_to_close: 20, drawdown: 0.04, range_pos: 0.1, peak_price: 100, entry_price: 96, take_profit_price: 99.5,
    stop_loss_price: 93.12, expected_gain_pct: 3.6458333, tp_gap: 0.005, sl_pct: 0.03, stop_pct: 0.03,
    stop_mode: "close", idiosyncratic_flag: 1, benchmark: "SWDA.MI", market_drawdown: 0.004, universe_size: 1043,
    state: "PRE_CLOSE_TRIGGERED", bars_seen: 2, mae: -0.0052, data_issue: null, updated_utc: "2026-09-03T18:00:00+00:00",
};

// a row stored before the two-stage scanner: 1 % intraday stop, none of the new columns
const legacy = {
    ...sig, stop_loss_price: 95.04, sl_pct: 0.01, stop_pct: 0.01, stop_mode: "intrabar", idiosyncratic_flag: null,
    benchmark: null, market_drawdown: null, universe_size: null,
};

export const statusPayload = (over = {}) => ({
    db: { path_name: "etf_scanner.db", state: "ok", schema_version: 3 },
    states: ["PRE_CLOSE_TRIGGERED", "TP_FILLED", "SL_HIT", "EXPIRED", "CENSORED"],
    counts: { PRE_CLOSE_TRIGGERED: 1, TP_FILLED: 1, SL_HIT: 1, EXPIRED: 0, CENSORED: 0 },
    last_trigger_date: "2026-09-01", last_update_utc: "2026-09-03T18:00:00+00:00",
    monthly: { rows: 3, tickers: 1, last_month: "2026-10" },
    scanner: {
        k: 3, threshold: 0.04, tp_gap: 0.005, sl_pct: 0.03, stop_pct: 0.03, stop_mode: "close", h_max: 20,
        stage1_min_drawdown: 0.025, stage1_chunk: 175, stop_modes: ["close", "intrabar"],
        idiosyncratic: { benchmark_eu: "SWDA.MI", benchmark_us: "SPY", benchmark_drop: 0.02, only_default: false },
    },
    universe: {
        file: "universe_1000.csv", kind: "universe_1000", state: "ok", size: 1043, within_target: true,
        by_venue: { EAM: 40, EPA: 60, LSE: 180, MIL: 150, NASDAQ: 33, NYSE: 480, XETRA: 100 },
        by_sector: { broad: 400, defense: 25, sector: 300, small_cap: 90, emerging_markets: 80, bonds: 148 },
        target_min: 1000, target_max: 1200,
    },
    stages: {
        stage1: [
            { id: 7, venue: "NYSE", target_session: "2026-09-01", started_utc: "2026-09-01T06:00:00+00:00",
                universe_size: 513, n_loaded: 510, n_candidates: 1, n_errors: 0, duration_s: 30 },
            { id: 6, venue: "XETRA", target_session: "2026-09-01", started_utc: "2026-09-01T06:00:00+00:00",
                universe_size: 100, n_loaded: 97, n_candidates: 2, n_errors: 3, duration_s: 41.5 },
        ],
        stage2: { id: 9, started_utc: "2026-09-01T15:10:00+00:00", venue: "XETRA", universe_size: 1043,
            n_candidates: 3, n_evaluated: 3, n_signals: 1, n_errors: 0, duration_s: 2.2 },
    },
    disclaimer: DISCLAIMER_TEXT,
    ...over,
});

export const signalsPayload = (over = {}) => ({
    db: { state: "ok" },
    signals: [{ ...sig, expires_on: "2026-09-29", risk_pct: 3.0, reward_risk: 1.2152778 }],
    n: 1,
    disclaimer: DISCLAIMER_TEXT,
    ...over,
});

const tp = {
    ...sig, isin: "IE00B5BMR087", ticker: "SXR8.DE", trigger_date: "2026-08-25", state: "TP_FILLED",
    exit_date: "2026-08-27", exit_price: 99.5, days_to_exit: 2, gap_exit: 0, ret: 0.0364583,
    outcome_optimistic: "TP_FILLED", ret_optimistic: 0.0364583, both_touched_same_bar: 0, mae: -0.0042,
};
const sl = {
    ...legacy, isin: "IE00BK5BQT80", ticker: "VWCE.DE", trigger_date: "2026-08-24", state: "SL_HIT",
    exit_date: "2026-08-25", exit_price: 95.04, days_to_exit: 1, gap_exit: 0, ret: -0.01,
    outcome_optimistic: "TP_FILLED", ret_optimistic: 0.0364583, both_touched_same_bar: 1, mae: -0.01,
};

export const outcomesPayload = (over = {}) => ({
    db: { state: "ok" },
    outcomes: [tp, sl],
    n: 2,
    summary: {
        counts: { TP_FILLED: 1, SL_HIT: 1, EXPIRED: 0, CENSORED: 0 }, n_closed: 2, pct_tp: 0.5, pct_sl: 0.5,
        pct_expired: 0, mean_ret: 0.01322915, mean_ret_optimistic: 0.0364583, median_days_to_tp: 2,
        profit_factor: 3.64583, ambiguous: 1,
        note: "dati dal vivo (dopo 2026-08-01): descrittivi, nessuna inferenza senza pre-registrazione",
    },
    disclaimer: DISCLAIMER_TEXT,
    ...over,
});

const month = (ticker, m, close, ret, complete = 1) => ({
    ticker, isin: "X", venue: "XETRA", month: m, close, ret_pct: ret, max_dd_pct: 2.5, trend_r2: 0.81,
    trend_slope_ann: 0.12, trend_window: 252, n_sessions: 21, complete, source: "yahoo_adjusted",
    updated_utc: "2026-11-01T00:00:00+00:00",
});

export const monthlyPayload = (over = {}) => ({
    db: { state: "ok" },
    columns: ["ticker", "isin", "venue", "month", "close", "ret_pct", "max_dd_pct", "trend_r2", "trend_slope_ann",
        "trend_window", "n_sessions", "complete", "source", "updated_utc"],
    rows: [month("EUNL.DE", "2026-08", 98.1, null), month("EUNL.DE", "2026-09", 99.3, 1.2232),
        month("EUNL.DE", "2026-10", 97.0, -2.3162, 0), month("SXR8.DE", "2026-10", 510.2, 0.5)],
    n: 4,
    tickers: ["EUNL.DE", "SXR8.DE"],
    disclaimer: DISCLAIMER_TEXT,
    ...over,
});

export const universePayload = () => ({
    funds: [{ ticker: "EUNL.DE", sector: "broad" }, { ticker: "DFEN.DE", sector: "defense" }],
    n_funds: 72, n_shown: 2, n_listings: 98,
    by_sector: { broad: 16, defense: 4, small_cap: 4, emerging_markets: 5 },
    by_venue: { XETRA: 40, MIL: 32 },
    dropped: [{ ticker: "TQQQ", isin: "US74347X8314", reason: "leveraged_or_inverse" },
        { ticker: "DFNS.MI", isin: "IE000YYE6WK5", reason: "duplicate ISIN: kept DFEN.DE" }],
    disclaimer: DISCLAIMER_TEXT,
});

const cand = (over) => ({
    run_id: 6, isin: "IE00BMW3QX54", venue: "XETRA", sector: "defense", name: "iShares Defense", currency: "EUR",
    target_session: "2026-09-01", last_session: "2026-08-31", last_close: 94.8, peak_price: 100, drawdown: 0.052,
    slope_ann: 0.12, r2: 0.8, pct_pos_months: 0.7, trend_max_dd: 0.1, trend_basis: "adj_close",
    run_utc: "2026-09-01T06:00:00+00:00", ...over,
});

export const candidatesPayload = (over = {}) => ({
    db: { state: "ok" },
    candidates: [
        cand({ ticker: "DFEN.DE" }),
        cand({ ticker: "EUNL.DE", isin: "IE00B4L5Y983", sector: "broad", last_close: 96.9, drawdown: 0.031 }),
        cand({ run_id: 7, ticker: "ITA", isin: "US4642887529", venue: "NYSE", currency: "USD", last_close: 97.3,
            drawdown: 0.027 }),
    ],
    n: 3,
    disclaimer: DISCLAIMER_TEXT,
    ...over,
});

// ── sizing fields (backend etf_scanner/sizing.py), additive on the payloads above ──────────────────────────────
const sized = (over) => ({
    affordable_shares: 7, invested_amount: 672, capital_utilization_pct: 96, is_affordable: true, cost_total: 1.344,
    breakeven_pct: 0.2, price_net_05pct: 96.672, price_net_10pct: 97.152, net_tp_amount: 23.456, net_tp_pct: 3.49,
    net_sl_amount: -21.3, net_sl_pct: -3.17, fx_rate: 1, fx_rate_ts: null, price_currency: "EUR",
    capital_currency: "EUR", sizing_note: "ok", fx_exposure_note: null, ...over,
});

const sizingBlock = (summary, over = {}) => ({
    capital: 700, capital_currency: "EUR", commission_per_order: 0, spread_bps: 10, net_targets: [0.005, 0.01],
    affordable_only: false, summary: { total: 3, affordable: 1, price_gt_capital: 1, currency_or_fx_missing: 1, ...summary },
    ...over,
});

export const sizedSignalsPayload = () => {
    const base = signalsPayload();
    return { ...base, signals: base.signals.map((s) => ({ ...s, ...sized({}) })),
        sizing: sizingBlock({ total: 1, affordable: 1, price_gt_capital: 0, currency_or_fx_missing: 0 }) };
};

export const sizedCandidatesPayload = (over = {}) => {
    const base = candidatesPayload();
    const [a, b, c] = base.candidates;
    return {
        ...base,
        candidates: [
            { ...a, ...sized({}), live_bar_status: "used", live_price: 94.8, live_volume_missing: true,
                drawdown_closed: 0.02, candidate_basis: "live" },
            { ...b, ...sized({ affordable_shares: 0, is_affordable: false, invested_amount: null,
                capital_utilization_pct: null, cost_total: null, breakeven_pct: null, price_net_05pct: null,
                price_net_10pct: null, net_tp_amount: null, net_tp_pct: null, net_sl_amount: null, net_sl_pct: null,
                sizing_note: "price_gt_capital" }), live_bar_status: "disabled", live_volume_missing: false },
            { ...c, ...sized({ affordable_shares: null, is_affordable: null, invested_amount: null,
                capital_utilization_pct: null, cost_total: null, breakeven_pct: null, price_net_05pct: null,
                price_net_10pct: null, net_tp_amount: null, net_tp_pct: null, net_sl_amount: null, net_sl_pct: null,
                fx_rate: null, price_currency: "USD", sizing_note: "fx_unavailable" }),
            live_bar_status: "stale", live_volume_missing: false },
        ],
        sizing: sizingBlock({}),
        ...over,
    };
};
