/**
 * etfScanner.js — pure view-model helpers of the ETF scanner room
 * (/etf-scanner). No React, no I/O: formatting that never prints NaN or
 * undefined, the signal states, the polling cadence and the views of the
 * active signals (P_peak / P_entry / P_tp / P_sl), of the outcome history
 * and of the monthly history.
 *
 * Payloads come from routes/etf_scanner.py (backend/etf_scanner/query.py):
 *   /status   {db, counts, last_trigger_date, monthly, scanner}
 *   /signals  {db, signals: [...SIGNAL_FIELDS, expires_on, risk_pct, reward_risk], n}
 *   /outcomes {db, outcomes: [...OUTCOME_FIELDS], n, summary}
 *   /monthly  {db, columns, rows, n, tickers}
 *   /universe {funds, n_funds, n_listings, by_sector, dropped}
 * Returns are fractions (ret, mae, drawdown); expected_gain_pct and risk_pct
 * are already in percent. Nothing is recomputed here except display maths.
 */

export const DASH = "—";
export const POLL_ACTIVE_MS = 60000;
export const POLL_IDLE_MS = 300000;
export const TICKER_RE = /^[A-Z0-9.\-^=]{1,15}$/;

export const DISCLAIMER_TEXT =
    "Segnali simulati a scopo esclusivamente di ricerca: nessun ordine viene inviato e nulla di quanto " +
    "mostrato costituisce consulenza o sollecitazione all'investimento. I livelli di uscita (TP = picco " +
    "pre-crollo −0,5 %, SL = ingresso −1 %) sono stati esplorati solo in-sample (studio " +
    "etf_peak_recovery, nessuna regola confermata); gli esiti mostrati qui sono dati dal vivo, descrittivi.";

export const STATES = ["PRE_CLOSE_TRIGGERED", "TP_FILLED", "SL_HIT", "EXPIRED", "CENSORED"];
export const OUTCOME_STATES = ["TP_FILLED", "SL_HIT", "EXPIRED", "CENSORED"];

/** Signal states → label and tone (toneColor names of shared/primitives). */
export const STATE_META = {
    PRE_CLOSE_TRIGGERED: { label: "Attivo", tone: "info" },
    TP_FILLED: { label: "TP raggiunto", tone: "positive" },
    SL_HIT: { label: "Stop", tone: "negative" },
    EXPIRED: { label: "Scaduto", tone: "warning" },
    CENSORED: { label: "Censurato", tone: "muted" },
};

export const DB_STATE_TEXT = {
    ok: null,
    missing: "Nessun database dello scanner: avviare `python -m etf_scanner.runner loop` (o `scan`).",
    schema_old: "Database con schema precedente: il runner lo migra alla prossima scrittura.",
    schema_new: "Database più recente del codice: aggiornare il backend.",
    unreadable: "Database non leggibile (bloccato o corrotto).",
};

const isNum = (v) => v !== null && v !== undefined && v !== "" && Number.isFinite(Number(v));

export const normalizeTicker = (raw) => String(raw ?? "").trim().toUpperCase();
export const isValidTicker = (raw) => TICKER_RE.test(normalizeTicker(raw));

export const fmtNum = (v, d = 2) => (isNum(v) ? Number(v).toFixed(d) : DASH);

/** Fraction → signed percent ("+3.65 %"). */
export const fmtFracPct = (v, d = 2) => {
    if (!isNum(v)) return DASH;
    const x = 100 * Number(v);
    return `${x > 0 ? "+" : ""}${x.toFixed(d)} %`;
};

/** Value already in percent → "3.65 %" (signed when asked). */
export const fmtPct = (v, d = 2, signed = false) => {
    if (!isNum(v)) return DASH;
    const x = Number(v);
    return `${signed && x > 0 ? "+" : ""}${x.toFixed(d)} %`;
};

/** Price with the listing currency; GBX is shown as pence. */
export const fmtPrice = (v, currency) => {
    if (!isNum(v)) return DASH;
    const x = Number(v);
    const d = Math.abs(x) >= 1000 ? 1 : x >= 100 ? 2 : 3;
    return currency ? `${x.toFixed(d)} ${currency === "GBX" ? "GBp" : currency}` : x.toFixed(d);
};

export const stateMeta = (state) => STATE_META[state] || { label: state || DASH, tone: "muted" };

/** Polling cadence: every minute while signals are open, every five minutes otherwise. */
export const pollIntervalMs = (nActive) => (Number(nActive) > 0 ? POLL_ACTIVE_MS : POLL_IDLE_MS);

/** Position of a level between SL (0) and TP (1); null without levels. */
export const levelPosition = (price, sl, tp) => {
    if (![price, sl, tp].every(isNum) || Number(tp) <= Number(sl)) return null;
    const p = (Number(price) - Number(sl)) / (Number(tp) - Number(sl));
    return Math.min(1, Math.max(0, p));
};

/** One active signal → a display row. Recomputes nothing but the entry's place between SL and TP. */
export function signalRow(s) {
    const cur = s?.currency;
    return {
        key: `${s?.isin}|${s?.trigger_date}`,
        ticker: s?.ticker || DASH,
        name: s?.name || "",
        venue: s?.venue || DASH,
        sector: s?.sector || DASH,
        triggerDate: s?.trigger_date || DASH,
        expiresOn: s?.expires_on || DASH,
        drawdown: fmtFracPct(isNum(s?.drawdown) ? -Number(s.drawdown) : null, 1),
        peak: fmtPrice(s?.peak_price, cur),
        entry: fmtPrice(s?.entry_price, cur),
        tp: fmtPrice(s?.take_profit_price, cur),
        sl: fmtPrice(s?.stop_loss_price, cur),
        gain: fmtPct(s?.expected_gain_pct, 2, true),
        risk: isNum(s?.risk_pct) ? `−${Number(s.risk_pct).toFixed(2)} %` : DASH,
        rewardRisk: isNum(s?.reward_risk) ? `${Number(s.reward_risk).toFixed(2)}×` : DASH,
        stopMode: s?.stop_mode === "close" ? "chiusura" : s?.stop_mode === "intrabar" ? "intraday" : DASH,
        barsSeen: isNum(s?.bars_seen) ? `${Number(s.bars_seen)}/${isNum(s?.h_max) ? Number(s.h_max) : "?"}` : DASH,
        mae: fmtFracPct(s?.mae, 2),
        entryPos: levelPosition(s?.entry_price, s?.stop_loss_price, s?.take_profit_price),
        dataIssue: s?.data_issue || null,
    };
}

/** One closed signal → a display row. */
export function outcomeRow(o) {
    const cur = o?.currency;
    const meta = stateMeta(o?.state);
    const optimistic = o?.outcome_optimistic && o.outcome_optimistic !== o.state ? stateMeta(o.outcome_optimistic) : null;
    return {
        key: `${o?.isin}|${o?.trigger_date}`,
        ticker: o?.ticker || DASH,
        venue: o?.venue || DASH,
        triggerDate: o?.trigger_date || DASH,
        exitDate: o?.exit_date || DASH,
        state: o?.state || null,
        label: meta.label,
        tone: meta.tone,
        days: isNum(o?.days_to_exit) ? String(Number(o.days_to_exit)) : DASH,
        entry: fmtPrice(o?.entry_price, cur),
        tp: fmtPrice(o?.take_profit_price, cur),
        sl: fmtPrice(o?.stop_loss_price, cur),
        exit: fmtPrice(o?.exit_price, cur),
        ret: fmtFracPct(o?.ret, 2),
        retTone: isNum(o?.ret) ? (Number(o.ret) > 0 ? "positive" : Number(o.ret) < 0 ? "negative" : "neutral") : "muted",
        gap: Boolean(o?.gap_exit),
        ambiguous: Boolean(o?.both_touched_same_bar),
        optimisticLabel: optimistic ? optimistic.label : null,
        retOptimistic: optimistic ? fmtFracPct(o?.ret_optimistic, 2) : null,
        mae: fmtFracPct(o?.mae, 2),
    };
}

/** Summary of /outcomes → tiles. */
export function summaryTiles(summary) {
    const s = summary || {};
    const c = s.counts || {};
    return [
        { key: "closed", label: "Chiusi", value: isNum(s.n_closed) ? String(s.n_closed) : "0",
            sub: `censurati ${isNum(c.CENSORED) ? c.CENSORED : 0}`, tone: "neutral" },
        { key: "tp", label: "TP raggiunto", value: fmtFracPct(s.pct_tp, 1).replace("+", ""),
            sub: `${isNum(c.TP_FILLED) ? c.TP_FILLED : 0} segnali`, tone: "positive" },
        { key: "sl", label: "Stop", value: fmtFracPct(s.pct_sl, 1).replace("+", ""),
            sub: `${isNum(c.SL_HIT) ? c.SL_HIT : 0} segnali · ambigui ${isNum(s.ambiguous) ? s.ambiguous : 0}`,
            tone: "negative" },
        { key: "ret", label: "Rendimento medio", value: fmtFracPct(s.mean_ret, 2),
            sub: `ottimistico ${fmtFracPct(s.mean_ret_optimistic, 2)} · PF ${fmtNum(s.profit_factor, 2)}`,
            tone: isNum(s.mean_ret) ? (Number(s.mean_ret) >= 0 ? "positive" : "negative") : "muted" },
        { key: "days", label: "Sedute fino al TP", value: isNum(s.median_days_to_tp) ? fmtNum(s.median_days_to_tp, 0) : DASH,
            sub: "mediana", tone: "neutral" },
    ];
}

/** Monthly rows → tickers present and the rows of one ticker, newest month first. */
export function monthlyView(rows, ticker) {
    const list = Array.isArray(rows) ? rows : [];
    const tickers = [...new Set(list.map((r) => r.ticker))].sort();
    const pick = ticker && tickers.includes(ticker) ? ticker : tickers[0] || null;
    const mine = list.filter((r) => r.ticker === pick).sort((a, b) => String(b.month).localeCompare(String(a.month)));
    return {
        tickers,
        ticker: pick,
        rows: mine.map((r) => ({
            key: `${r.ticker}|${r.month}`,
            month: r.month || DASH,
            close: fmtNum(r.close, 2),
            ret: fmtPct(r.ret_pct, 2, true),
            retTone: isNum(r.ret_pct) ? (Number(r.ret_pct) >= 0 ? "positive" : "negative") : "muted",
            maxDd: isNum(r.max_dd_pct) ? `−${Number(r.max_dd_pct).toFixed(2)} %` : DASH,
            r2: fmtNum(r.trend_r2, 2),
            slope: fmtFracPct(r.trend_slope_ann, 1),
            sessions: isNum(r.n_sessions) ? String(r.n_sessions) : DASH,
            complete: Number(r.complete) === 1,
        })),
    };
}

/** Rows → JSON text for a client-side download (what /monthly returned, unchanged). */
export const monthlyJsonText = (rows) => `${JSON.stringify(Array.isArray(rows) ? rows : [], null, 1)}\n`;

/** Sector counts of /universe → sorted [{sector, n}], largest first. */
export const sectorList = (bySector) => Object.entries(bySector || {})
    .map(([sector, n]) => ({ sector, n: Number(n) || 0 }))
    .sort((a, b) => b.n - a.n || a.sector.localeCompare(b.sector));

/** Database block → notice text (null when the database is readable). */
export const dbNotice = (db) => {
    if (!db || db.state === "ok") return null;
    return DB_STATE_TEXT[db.state] || `Database: ${db.state}`;
};
