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
 *
 * Sizing (backend etf_scanner/sizing.py): /signals, /candidates and /outcomes rows also carry the additive fields
 * affordable_shares, invested_amount, capital_utilization_pct, is_affordable (true | false | null), cost_total,
 * breakeven_pct, price_net_05pct, price_net_10pct (same unit as entry_price), net_tp_amount / net_tp_pct,
 * net_sl_amount / net_sl_pct, fx_rate, fx_rate_ts, price_currency, capital_currency, sizing_note, fx_exposure_note,
 * and the response a `sizing` block {capital, capital_currency, commission_per_order, spread_bps, affordable_only,
 * summary: {total, affordable, price_gt_capital, currency_or_fx_missing}} (counts before the affordable-only filter).
 * Candidates also carry live_bar_status / live_volume_missing / live_price / drawdown_closed / candidate_basis.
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
        sizing: sizingView(s),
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
        live: liveBadge(c),
        sizing: sizingView(c),
    };
}

// ── sizing controls (capital, commission, spread; persisted in localStorage) ──
export const SIZING_DEFAULTS = Object.freeze({ capital: 700, commission: 0, spreadBps: 10, affordableOnly: false });
export const SIZING_STORAGE_KEY = "quantdesk.etfScanner.sizing";

const num = (v) => {
    if (v === null || v === undefined || (typeof v === "string" && v.trim() === "")) return NaN;
    return Number(typeof v === "string" ? v.trim().replace(",", ".") : v);
};

/** Text inputs → validated numbers. Invalid fields come back in `errors` (and the caller keeps the last valid value). */
export function parseSizingDraft(draft) {
    const d = draft || {};
    const errors = {};
    const capital = num(d.capital);
    const commission = num(d.commission);
    const spreadBps = num(d.spreadBps);
    if (!(Number.isFinite(capital) && capital > 0)) errors.capital = "capitale > 0";
    if (!(Number.isFinite(commission) && commission >= 0)) errors.commission = "commissione ≥ 0";
    if (!(Number.isFinite(spreadBps) && spreadBps >= 0)) errors.spreadBps = "spread ≥ 0";
    return {
        value: { capital, commission, spreadBps, affordableOnly: Boolean(d.affordableOnly) },
        errors,
        valid: Object.keys(errors).length === 0,
    };
}

/** Anything (a parsed localStorage value) → a valid sizing object; invalid fields fall back to the defaults. */
export function sanitizeSizing(raw) {
    const r = raw && typeof raw === "object" ? raw : {};
    const p = parseSizingDraft({
        capital: r.capital, commission: r.commission, spreadBps: r.spreadBps, affordableOnly: r.affordableOnly,
    });
    return {
        capital: Number.isFinite(p.value.capital) && !p.errors.capital ? p.value.capital : SIZING_DEFAULTS.capital,
        commission: !p.errors.commission ? p.value.commission : SIZING_DEFAULTS.commission,
        spreadBps: !p.errors.spreadBps ? p.value.spreadBps : SIZING_DEFAULTS.spreadBps,
        affordableOnly: r.affordableOnly === true,
    };
}

const defaultStorage = () => {
    try {
        return typeof window !== "undefined" ? window.localStorage : null;
    } catch (err) {                          // access to localStorage can itself throw (privacy modes)
        return null;
    }
};

export function loadSizing(storage = defaultStorage()) {
    try {
        const text = storage ? storage.getItem(SIZING_STORAGE_KEY) : null;
        return text ? sanitizeSizing(JSON.parse(text)) : { ...SIZING_DEFAULTS };
    } catch (err) {
        return { ...SIZING_DEFAULTS };
    }
}

export function saveSizing(sizing, storage = defaultStorage()) {
    try {
        if (!storage) return false;
        storage.setItem(SIZING_STORAGE_KEY, JSON.stringify(sanitizeSizing(sizing)));
        return true;
    } catch (err) {
        return false;
    }
}

export const sizingDraft = (sizing) => ({
    capital: String(sizing?.capital ?? SIZING_DEFAULTS.capital),
    commission: String(sizing?.commission ?? SIZING_DEFAULTS.commission),
    spreadBps: String(sizing?.spreadBps ?? SIZING_DEFAULTS.spreadBps),
});

export const sameSizing = (a, b) => ["capital", "commission", "spreadBps", "affordableOnly"].every((k) => a?.[k] === b?.[k]);

/** Sizing state → the arguments of fetchEtfScannerSignals / fetchEtfScannerCandidates. */
export const sizingArgs = (s) => ({
    capital: s.capital,
    commissionPerOrder: s.commission,
    spreadBps: s.spreadBps,
    affordableOnly: Boolean(s.affordableOnly),
});

// ── sizing view of a row ──────────────────────────────────────────────────
const NOTE_TEXT = {
    price_gt_capital: "Il prezzo di una quota supera il capitale: non acquistabile.",
    invalid_price: "Prezzo non valido: nessuna quota calcolata.",
    currency_unknown: "Valuta del listino sconosciuta: dimensionamento non calcolato (la valuta non si deduce dal prezzo).",
    fx_unavailable: "Tasso di cambio non disponibile: dimensionamento non calcolato (mai assunto 1:1 fra valute diverse).",
    fx_cached_fallback: "Tasso di cambio dall'ultima cache valida: il dato live non era raggiungibile.",
};

const fmtMoney = (v, ccy, signed = false) => {
    if (!isNum(v)) return DASH;
    const x = Number(v);
    return `${signed && x > 0 ? "+" : ""}${x.toFixed(2)} ${ccy || ""}`.trim();
};

/** Tooltip of the sizing cells: the note, the FX used and the missing FX-variation warning. */
export function sizingTooltip(row) {
    const parts = [];
    const note = row?.sizing_note;
    if (note && NOTE_TEXT[note]) parts.push(NOTE_TEXT[note]);
    if (isNum(row?.fx_rate) && row?.price_currency && row?.capital_currency && Number(row.fx_rate) !== 1) {
        parts.push(`1 ${row.price_currency} = ${Number(row.fx_rate).toFixed(4)} ${row.capital_currency}`
            + `${row.fx_rate_ts ? ` (${row.fx_rate_ts})` : ""}`);
    }
    if (row?.fx_exposure_note) parts.push("La variazione del cambio durante la detenzione non è inclusa.");
    return parts.length ? parts.join(" ") : null;
}

/**
 * Sizing fields of a signal / candidate row → display strings. `present` is false for a payload from a backend
 * without the sizing fields (every cell then shows the dash and no badge is drawn).
 */
export function sizingView(row) {
    const present = Boolean(row) && Object.prototype.hasOwnProperty.call(row, "sizing_note");
    const cap = row?.capital_currency || "EUR";
    const aff = present ? row.is_affordable : null;
    const ok = aff === true;
    const tpTone = isNum(row?.net_tp_amount) ? (Number(row.net_tp_amount) > 0 ? "positive" : "negative") : "muted";
    return {
        present,
        affordable: aff === true ? true : aff === false ? false : null,
        notAffordable: present && aff === false,
        shares: ok ? String(row.affordable_shares) : DASH,
        invested: ok ? fmtMoney(row.invested_amount, cap) : DASH,
        utilization: ok ? fmtPct(row.capital_utilization_pct, 1) : DASH,
        tpNet: ok && isNum(row.net_tp_amount)
            ? `${fmtMoney(row.net_tp_amount, cap, true)} (${fmtPct(row.net_tp_pct, 2, true)})` : DASH,
        tpTone,
        net05: ok ? fmtPrice(row.price_net_05pct, row.currency) : DASH,
        net10: ok ? fmtPrice(row.price_net_10pct, row.currency) : DASH,
        breakeven: ok ? fmtPct(row.breakeven_pct, 3) : DASH,
        slNet: ok && isNum(row.net_sl_amount)
            ? `${fmtMoney(row.net_sl_amount, cap, true)} (${fmtPct(row.net_sl_pct, 2, true)})` : DASH,
        note: present ? row.sizing_note || null : null,
        fxCached: present && row.sizing_note === "fx_cached_fallback",
        tooltip: present ? sizingTooltip(row) : null,
    };
}

const LIVE_META = {
    used: { label: "live", tone: "info", title: "Calo calcolato col prezzo live della seduta in corso" },
    stale: { label: "live scaduto", tone: "warning", title: "Prezzo live troppo vecchio: usate le sole barre chiuse" },
    absent: { label: "live assente", tone: "muted", title: "Nessuna barra live utilizzabile: usate le sole barre chiuse" },
    session_closed: { label: "seduta chiusa", tone: "muted", title: "Nessuna seduta in corso: l'ultima barra è già chiusa" },
};
const BASIS_TEXT = { closed: "barre chiuse", live: "barra live", both: "barre chiuse e live" };

/** live_bar_status of a candidate → badge (null when the live bar is off or the payload predates it). */
export function liveBadge(row) {
    const status = row?.live_bar_status;
    const meta = LIVE_META[status];
    if (!meta) return null;
    const extra = [];
    if (status === "used" && isNum(row?.drawdown_closed)) extra.push(`calo sulle sole chiusure ${fmtFracPct(-Number(row.drawdown_closed), 2)}`);
    if (row?.candidate_basis && BASIS_TEXT[row.candidate_basis]) extra.push(`candidato per ${BASIS_TEXT[row.candidate_basis]}`);
    if (row?.live_bar_note) extra.push(row.live_bar_note);
    return {
        status,
        label: meta.label,
        tone: meta.tone,
        title: [meta.title, ...extra].join(" · "),
        volumeMissing: Boolean(row?.live_volume_missing),
    };
}

/** `sizing` block of a response + the toggle → the "rows excluded" counter (null while the toggle is off). */
export function excludedCounter(block, affordableOnly) {
    if (!affordableOnly || !block?.summary) return null;
    const a = Number(block.summary.price_gt_capital) || 0;
    const b = Number(block.summary.currency_or_fx_missing) || 0;
    return { total: a + b, priceGtCapital: a, missing: b };
}

// ── client-side export (CSV / JSON) ───────────────────────────────────────
export const EXPORT_SIZING_COLUMNS = [
    "affordable_shares", "invested_amount", "capital_utilization_pct", "is_affordable", "breakeven_pct",
    "price_net_05pct", "price_net_10pct", "net_tp_amount", "net_tp_pct", "net_sl_amount", "fx_rate", "price_currency",
    "capital_currency", "sizing_note", "live_bar_status",
];
export const EXPORT_BASE_COLUMNS = {
    signals: ["ticker", "isin", "venue", "sector", "trigger_date", "currency", "peak_price", "entry_price",
        "take_profit_price", "stop_loss_price"],
    candidates: ["ticker", "isin", "venue", "sector", "target_session", "currency", "last_close", "peak_price",
        "drawdown", "live_price", "live_volume_missing"],
};

export const exportColumns = (kind) => [...(EXPORT_BASE_COLUMNS[kind] || EXPORT_BASE_COLUMNS.signals), ...EXPORT_SIZING_COLUMNS];

const csvCell = (v) => {
    if (v === null || v === undefined) return "";
    const t = typeof v === "number" && !Number.isFinite(v) ? "" : String(v);
    return /[",\n\r]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
};

export function exportCsvText(rows, kind) {
    const cols = exportColumns(kind);
    const lines = [cols.join(",")];
    (Array.isArray(rows) ? rows : []).forEach((r) => lines.push(cols.map((c) => csvCell(r?.[c])).join(",")));
    return `${lines.join("\n")}\n`;
}

export function exportJsonText(rows, kind) {
    const cols = exportColumns(kind);
    const out = (Array.isArray(rows) ? rows : []).map((r) => Object.fromEntries(cols.map((c) => {
        const v = r?.[c];
        return [c, v === undefined || (typeof v === "number" && !Number.isFinite(v)) ? null : v];
    })));
    return `${JSON.stringify(out, null, 1)}\n`;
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
