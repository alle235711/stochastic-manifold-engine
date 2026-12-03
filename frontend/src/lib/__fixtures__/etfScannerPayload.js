// Synthetic /api/etf-scanner payloads (shapes of backend/etf_scanner/query.py), shared by the lib and page tests.
import { DISCLAIMER_TEXT } from "../etfScanner";

const sig = {
    isin: "IE00B4L5Y983", trigger_date: "2026-09-01", ticker: "EUNL.DE", venue: "XETRA", sector: "broad",
    name: "iShares Core MSCI World", currency: "EUR", k: 3, h_max: 20, triggered_utc: "2026-09-01T15:10:00+00:00",
    minutes_to_close: 20, drawdown: 0.04, range_pos: 0.1, peak_price: 100, entry_price: 96, take_profit_price: 99.5,
    stop_loss_price: 95.04, expected_gain_pct: 3.6458333, tp_gap: 0.005, sl_pct: 0.01, stop_mode: "intrabar",
    state: "PRE_CLOSE_TRIGGERED", bars_seen: 2, mae: -0.0052, data_issue: null, updated_utc: "2026-09-03T18:00:00+00:00",
};

export const statusPayload = (over = {}) => ({
    db: { path_name: "etf_scanner.db", state: "ok", schema_version: 2 },
    states: ["PRE_CLOSE_TRIGGERED", "TP_FILLED", "SL_HIT", "EXPIRED", "CENSORED"],
    counts: { PRE_CLOSE_TRIGGERED: 1, TP_FILLED: 1, SL_HIT: 1, EXPIRED: 0, CENSORED: 0 },
    last_trigger_date: "2026-09-01", last_update_utc: "2026-09-03T18:00:00+00:00",
    monthly: { rows: 3, tickers: 1, last_month: "2026-10" },
    scanner: { k: 3, threshold: 0.04, tp_gap: 0.005, sl_pct: 0.01, stop_mode: "intrabar", h_max: 20 },
    disclaimer: DISCLAIMER_TEXT,
    ...over,
});

export const signalsPayload = (over = {}) => ({
    db: { state: "ok" },
    signals: [{ ...sig, expires_on: "2026-09-29", risk_pct: 1.0, reward_risk: 3.6458333 }],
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
    ...sig, isin: "IE00BK5BQT80", ticker: "VWCE.DE", trigger_date: "2026-08-24", state: "SL_HIT",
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
    n_funds: 72, n_listings: 98,
    by_sector: { broad: 16, defense: 4, small_cap: 4, emerging_markets: 5 },
    dropped: [{ ticker: "TQQQ", isin: "US74347X8314", reason: "leveraged_or_inverse" },
        { ticker: "DFNS.MI", isin: "IE000YYE6WK5", reason: "duplicate ISIN: kept DFEN.DE" }],
    disclaimer: DISCLAIMER_TEXT,
});
