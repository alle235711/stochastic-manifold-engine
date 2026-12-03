/**
 * etfScanner.js — pure view-model helpers of the ETF scanner room
 * (/etf-scanner). No React, no I/O: formatting that never prints NaN or
 * undefined, the signal states, the polling cadence and the views of the
 * active signals (P_peak / P_entry / P_tp / P_sl), of the outcome history
 * and of the monthly history.
 *
 * Payloads come from routes/etf_scanner.py (backend/etf_scanner/query.py):
 *   /status     {db, counts, last_trigger_date, monthly, scanner, universe, stages}
 *   /signals    {db, signals: [...SIGNAL_FIELDS, expires_on, risk_pct, reward_risk], n}
 *   /candidates {db, candidates: [Stage-1 rows + run_utc], n}
 *   /outcomes   {db, outcomes: [...OUTCOME_FIELDS], n, summary}
 *   /monthly    {db, columns, rows, n, tickers}
 *   /universe   {funds, n_funds, n_shown, n_listings, by_sector, by_venue, dropped}
 * /signals, /candidates, /outcomes and /universe take `venue` and `sector`.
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
    "pre-crollo −0,5 %, SL = ingresso −3 % a chiusura di seduta) sono parametri operativi " +
    "dichiarati, esplorati solo in-sample (studio etf_peak_recovery, nessuna regola confermata): lo " +
    "scanner segnala tutti gli ETF che soddisfano il filtro, senza alcun blocco derivato da backtest; gli " +
    "esiti mostrati qui sono dati dal vivo, descrittivi.";

export const VENUES = ["XETRA", "MIL", "LSE", "EPA", "EAM", "NYSE", "NASDAQ"];
export const VENUE_OPTIONS = [{ value: "", label: "Tutte le venue" }, ...VENUES.map((v) => ({ value: v, label: v }))];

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

/** Stop distance of a stored signal: `stop_pct`, else the legacy `sl_pct`; "−3.0 %". */
const stopPctText = (s) => {
    const v = isNum(s?.stop_pct) ? s.stop_pct : s?.sl_pct;
    return isNum(v) ? `−${(100 * Number(v)).toFixed(1)} %` : DASH;
};

/**
 * The idiosyncratic flag of a signal. 1 = the benchmark fell less than the threshold over the same k sessions
 * (isolated drop), 0 = it fell as much (systemic), null = benchmark not evaluable (or a row from before the flag).
 * A label, never a filter, unless the scanner runs with --idiosyncratic-only.
 */
export function idiosyncraticMeta(flag, benchmark, marketDrawdown) {
    const detail = benchmark
        ? `${benchmark} ${isNum(marketDrawdown) ? fmtFracPct(-Number(marketDrawdown), 1) : DASH} nelle k sedute`
        : null;
    if (flag === null || flag === undefined) return { label: DASH, tone: "muted", detail };
    return Number(flag) === 1
        ? { label: "isolato", tone: "positive", detail }
        : { label: "sistemico", tone: "warning", detail };
}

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
        stopPct: stopPctText(s),
        isolated: idiosyncraticMeta(s?.idiosyncratic_flag, s?.benchmark, s?.market_drawdown),
        universeSize: isNum(s?.universe_size) ? String(Number(s.universe_size)) : DASH,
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

/** venue / sector selections → the query arguments of the list endpoints (only the ones that are set). */
export const scopeArgs = (venue, sector) => ({
    ...(venue ? { venue } : {}),
    ...(sector ? { sector } : {}),
});

/** Sector select options from the counts of the active universe ("" = all). */
export const sectorOptions = (bySector) => [
    { value: "", label: "Tutti i settori" },
    ...sectorList(bySector).map((s) => ({ value: s.sector, label: `${s.sector} (${s.n})` })),
];

const fmtDuration = (sec) => {
    if (!isNum(sec)) return DASH;
    const x = Number(sec);
    return x < 90 ? `${x.toFixed(1)} s` : `${Math.floor(x / 60)} min ${String(Math.round(x % 60)).padStart(2, "0")} s`;
};

/** Active universe block of /status → the tile (value, sub, tone). */
export function universeTile(u) {
    if (!u || u.state !== "ok") {
        return { value: DASH, sub: u?.state === "unreadable" ? "universo non leggibile" : "universo non disponibile", tone: "muted" };
    }
    const built = u.kind === "universe_1000";
    let note;
    if (built) note = u.within_target === false ? `fuori dall'intervallo ${u.target_min}–${u.target_max}` : "universo costruito";
    else if (u.kind === "hand_catalogue") note = "catalogo manuale: eseguire build-universe";
    else note = "universo personalizzato";
    return {
        value: String(u.size ?? 0),
        sub: `${note} · ${u.file || DASH}`,
        tone: built && u.within_target !== false ? "positive" : "warning",
    };
}

/** Operating parameters of /status.scanner → [{key, label, value}] for the parameter strip. */
export function paramsView(sc) {
    const s = sc || {};
    const idio = s.idiosyncratic || {};
    const stop = isNum(s.stop_pct) ? s.stop_pct : s.sl_pct;
    return [
        { key: "trigger", label: "Trigger",
            value: `calo ≥ ${fmtPct(100 * (isNum(s.threshold) ? s.threshold : 0.04), 1)} in k = ${isNum(s.k) ? s.k : 3} sedute` },
        { key: "tp", label: "Take profit",
            value: `picco × (1 − ${fmtPct(100 * (isNum(s.tp_gap) ? s.tp_gap : 0.005), 1)})` },
        { key: "sl", label: "Stop loss",
            value: `ingresso × (1 − ${fmtPct(100 * (isNum(stop) ? stop : 0.03), 1)}) · ${s.stop_mode === "intrabar" ? "intraday" : "sulla chiusura"}` },
        { key: "stage1", label: "Prefiltro (stadio 1)",
            value: `≥ ${fmtPct(100 * (isNum(s.stage1_min_drawdown) ? s.stage1_min_drawdown : 0.025), 1)} dal picco · trend regolare` },
        { key: "idio", label: "Isolamento",
            value: `${idio.benchmark_eu || DASH} (UE) · ${idio.benchmark_us || DASH} (USA) · benchmark < ${fmtPct(100 * (isNum(idio.benchmark_drop) ? idio.benchmark_drop : 0.02), 1)}${idio.only_default ? " · solo isolati" : ""}` },
    ];
}

/** stages block of /status → Stage-1 rows per venue and the last Stage-2 scan. */
export function stageView(stages) {
    const st = stages || {};
    const count = (v) => (isNum(v) ? String(Number(v)) : DASH);
    return {
        stage1: (Array.isArray(st.stage1) ? st.stage1 : []).map((r) => ({
            key: `s1|${r.venue}|${r.target_session}`,
            venue: r.venue || DASH,
            session: r.target_session || DASH,
            started: r.started_utc || DASH,
            universe: count(r.universe_size),
            loaded: count(r.n_loaded),
            candidates: count(r.n_candidates),
            errors: count(r.n_errors),
            errorTone: isNum(r.n_errors) && Number(r.n_errors) > 0 ? "warning" : "neutral",
            duration: fmtDuration(r.duration_s),
        })),
        stage2: st.stage2 ? {
            started: st.stage2.started_utc || DASH,
            venue: st.stage2.venue || DASH,
            universe: count(st.stage2.universe_size),
            candidates: count(st.stage2.n_candidates),
            evaluated: count(st.stage2.n_evaluated),
            signals: count(st.stage2.n_signals),
            errors: count(st.stage2.n_errors),
            duration: fmtDuration(st.stage2.duration_s),
        } : null,
    };
}

/** One Stage-1 candidate → a display row. */
export function candidateRow(c) {
    const cur = c?.currency;
    return {
        key: `${c?.run_id}|${c?.ticker}`,
        ticker: c?.ticker || DASH,
        name: c?.name || "",
        venue: c?.venue || DASH,
        sector: c?.sector || DASH,
        session: c?.target_session || DASH,
        lastSession: c?.last_session || DASH,
        last: fmtPrice(c?.last_close, cur),
        peak: fmtPrice(c?.peak_price, cur),
        drawdown: fmtFracPct(isNum(c?.drawdown) ? -Number(c.drawdown) : null, 1),
        slope: fmtFracPct(c?.slope_ann, 1),
        r2: fmtNum(c?.r2, 2),
        basis: c?.trend_basis || DASH,
    };
}

/** Sector counts of /universe → sorted [{sector, n}], largest first. */
export const sectorList = (bySector) => Object.entries(bySector || {})
    .map(([sector, n]) => ({ sector, n: Number(n) || 0 }))
    .sort((a, b) => b.n - a.n || a.sector.localeCompare(b.sector));

/** Database block → notice text (null when the database is readable). */
export const dbNotice = (db) => {
    if (!db || db.state === "ok") return null;
    return DB_STATE_TEXT[db.state] || `Database: ${db.state}`;
};
