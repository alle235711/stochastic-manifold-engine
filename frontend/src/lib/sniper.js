/**
 * sniper.js — pure view-model helpers of the Intraday Sniper room
 * (/sniper). No React, no I/O: formatting that never prints NaN or
 * undefined, the runner states, the polling cadence, and the views of the
 * open signal, the history, the statistics and the chart.
 *
 * The backend validates tickers with routes/_common.py SYMBOL_RE
 * (^[A-Z0-9.\-^=]{1,15}$ after trim + upper-case); TICKER_RE is the same.
 */

export const TICKER_RE = /^[A-Z0-9.\-^=]{1,15}$/;
export const INTERVALS = ["5m", "15m"];
export const POLL_ON_MS = 15000;
export const POLL_OFF_MS = 60000;
export const MIN_N = 30;
export const DASH = "—";

export const DISCLAIMER_TEXT =
    "Output di modelli stocastici a scopo esclusivamente di ricerca accademica. " +
    "Segnali e portafogli sono simulati; nessun ordine viene inviato. " +
    "Non costituisce consulenza né sollecitazione all'investimento. " +
    "Sotto l'ipotesi di assenza di drift il valore atteso è nullo al lordo e negativo al netto dei costi.";

/** Runner states → label, tone (StatusBadge-like colours) and hint. */
export const STATE_META = {
    off: { label: "Spento", tone: "muted", hint: "nessun processo attivo" },
    starting: { label: "Avvio", tone: "info", hint: "il runner sta caricando lo storico" },
    running: { label: "Attivo", tone: "positive", hint: "barre chiuse aggiornate" },
    waiting_market: { label: "Mercato chiuso", tone: "info", hint: "in attesa della prossima apertura" },
    stale_data: { label: "Dati non aggiornati", tone: "warning", hint: "l'ultima barra è in ritardo" },
    crashed: { label: "Interrotto", tone: "negative", hint: "il processo è terminato in modo anomalo" },
    uncalibrated: { label: "Non calibrato", tone: "warning", hint: "profilo o spread non ancora calibrati: segnali spenti" },
};

export const REASON_LABELS = {
    disabled: "IBKR disabilitato",
    unreachable: "IBKR irraggiungibile",
    no_permissions: "IBKR senza permessi sui dati",
    error: "errore IBKR",
};

export const OUTCOME_LABELS = { tp: "TP", sl: "SL", expiry: "scadenza" };

const isNum = (v) => v !== null && v !== undefined && v !== "" && Number.isFinite(Number(v));

/** Upper-case + trim; "" for nullish. */
export const normalizeTicker = (raw) => String(raw ?? "").trim().toUpperCase();
export const isValidTicker = (raw) => TICKER_RE.test(normalizeTicker(raw));

export const fmtNum = (v, d = 2) => (isNum(v) ? Number(v).toFixed(d) : DASH);
export const fmtPrice = (v) => {
    if (!isNum(v)) return DASH;
    const x = Number(v);
    return x.toFixed(Math.abs(x) >= 100 ? 2 : Math.abs(x) >= 1 ? 3 : 5);
};
export const fmtPct = (v, d = 1) => (isNum(v) ? `${(Number(v) * 100).toFixed(d)}%` : DASH);
export const fmtBps = (v, d = 1) => {
    if (!isNum(v)) return DASH;
    const x = Number(v);
    return `${x > 0 ? "+" : ""}${x.toFixed(d)} bps`;
};
export const fmtR = (v, d = 2) => {
    if (!isNum(v)) return DASH;
    const x = Number(v);
    return `${x > 0 ? "+" : ""}${x.toFixed(d)} R`;
};
export const fmtP = (v) => {
    if (!isNum(v)) return DASH;
    const x = Number(v);
    return x < 1e-4 ? "< 0.0001" : x.toFixed(4);
};

/** Age in seconds → "42 s" / "3 min" / "2 h" / "—". */
export const fmtAge = (s) => {
    if (!isNum(s)) return DASH;
    const x = Math.max(0, Number(s));
    if (x < 90) return `${Math.round(x)} s`;
    if (x < 5400) return `${Math.round(x / 60)} min`;
    return `${(x / 3600).toFixed(1)} h`;
};

/** A string for the DOM, never "undefined" / "null" / "NaN". */
export const txt = (v) => (v === null || v === undefined || (typeof v === "number" && !Number.isFinite(v)) ? DASH : String(v));

export const stateMeta = (state) => STATE_META[state] || STATE_META.off;

/** The runner counts as "on" (switch checked) unless off or crashed. */
export const isActive = (state) => Boolean(state) && state !== "off" && state !== "crashed";

/** Polling period: 15 s with the Sniper on, 60 s when off. */
export const pollIntervalMs = (state) => (isActive(state) ? POLL_ON_MS : POLL_OFF_MS);

export const sourceLabel = (src) => (src === "ibkr" ? "IBKR" : src === "yahoo" ? "Yahoo" : src ? String(src) : DASH);
export const fallbackLabel = (reason) => (reason ? REASON_LABELS[reason] || String(reason) : null);

/** Fields of the open-signal card (null when no live signal). */
export function openSignalView(sig) {
    if (!sig) return null;
    const filled = Boolean(sig.filled);
    return {
        id: sig.signal_id,
        side: sig.side === "SHORT" ? "SHORT" : "LONG",
        filled,
        status: sig.status,
        eRef: fmtPrice(sig.e_ref),
        entry: filled ? fmtPrice(sig.entry) : "in attesa del fill",
        tp: fmtPrice(filled ? sig.tp : sig.tp_ref),
        sl: fmtPrice(filled ? sig.sl : sig.sl_ref),
        levelsBasis: filled ? "su E (fill simulato)" : "provvisori su E_ref",
        rr: isNum(sig.rr) ? `${fmtNum(sig.rr, 2)} : 1` : DASH,
        horizon: isNum(sig.H) ? `${sig.H} barre` : DASH,
        expiry: txt(sig.expiry_ny),
        signalBar: txt(sig.bar_end_ny),
        z: fmtNum(sig.z, 2),
        zStar: fmtNum(sig.z_star, 2),
        pT: fmtPct(sig.p_tp_T, 1),
        pInf: fmtPct(sig.p_tp_inf, 1),
        evH0: fmtBps(sig.ev_h0_bps, 1),
        mark: sig.mark ? fmtPrice(sig.mark.price) : DASH,
        markAt: sig.mark ? txt(sig.mark.bar_end) : DASH,
        unrealizedR: fmtR(sig.unrealized_r),
        rule: txt(sig.rule),
    };
}

/** History rows for the table. */
export function signalRows(history) {
    return (history || []).map((s) => {
        const o = s.outcome || null;
        let outcome;
        if (o) outcome = OUTCOME_LABELS[o.reason] || txt(o.reason);
        else if (s.status === "void") outcome = "nullo";
        else outcome = "aperto";
        return {
            id: s.signal_id,
            time: txt(s.bar_end_ny),
            side: s.side === "SHORT" ? "SHORT" : "LONG",
            fill: s.filled ? fmtPrice(s.entry) : DASH,
            tp: fmtPrice(s.filled ? s.tp : s.tp_ref),
            sl: fmtPrice(s.filled ? s.sl : s.sl_ref),
            outcome,
            r: o ? fmtR(o.r_multiple) : DASH,
            netBps: o ? fmtBps(o.net_bps, 1) : DASH,
            ambiguous: Boolean(o && o.ambiguous),
            source: o ? txt(o.source && o.source.replace("ibkr", "IBKR").replace("yahoo", "Yahoo")) : sourceLabel(s.data_source),
            bars: o ? txt(o.bars_used) : DASH,
        };
    });
}

/** Statistics panel: "insufficient" below MIN_N, inferential stats above. */
export function statsView(payload) {
    const st = payload?.stats || {};
    const n = isNum(st.n) ? Number(st.n) : 0;
    const minN = isNum(st.min_n) ? Number(st.min_n) : MIN_N;
    const base = {
        n,
        minN,
        tp: isNum(st.tp) ? String(st.tp) : "0",
        ambiguous: isNum(st.ambiguous) ? String(st.ambiguous) : "0",
        nOpen: isNum(payload?.n_open) ? String(payload.n_open) : "0",
        nVoid: isNum(payload?.n_void) ? String(payload.n_void) : "0",
        rule: txt(payload?.rule),
        interval: txt(payload?.interval),
    };
    if (st.status !== "ok" || n < minN) {
        return { ...base, sufficient: false, message: `campione insufficiente (n = ${n} < ${minN})` };
    }
    const t = st.tp_test || {};
    const m = st.net_return_bps || {};
    return {
        ...base,
        sufficient: true,
        tpFreq: fmtPct(t.freq, 1),
        pBar: fmtPct(t.p_bar, 1),
        z: fmtNum(t.z, 2),
        pTp: fmtP(t.p_value),
        tpMethod: t.method === "exact_poisson_binomial" ? "Poisson-binomiale esatta" : "normale",
        meanNet: fmtBps(m.mean, 1),
        seHac: isNum(m.se_hac) ? `${Number(m.se_hac).toFixed(1)} bps` : DASH,
        tStat: fmtNum(m.t, 2),
        pMean: fmtP(m.p_one_sided),
        lag: txt(m.lag),
    };
}

/** Chart rows (finite prices only) and the horizontal levels. */
export function chartData(payload) {
    const bars = (payload?.bars || []).filter((b) => isNum(b.close));
    const rows = bars.map((b) => ({
        t: txt(b.t_ny),
        close: Number(b.close),
        high: isNum(b.high) ? Number(b.high) : Number(b.close),
        low: isNum(b.low) ? Number(b.low) : Number(b.close),
    }));
    const s = payload?.signal || null;
    const levels = [];
    if (s) {
        const filled = Boolean(s.filled);
        const add = (key, label, v) => { if (isNum(v)) levels.push({ key, label, value: Number(v) }); };
        add("entry", filled ? "Ingresso E" : "E_ref", filled ? s.entry : s.e_ref);
        add("tp", "TP", filled ? s.tp : s.tp_ref);
        add("sl", "SL", filled ? s.sl : s.sl_ref);
    }
    const vals = [...rows.flatMap((r) => [r.high, r.low]), ...levels.map((l) => l.value)];
    const domain = vals.length
        ? [Math.min(...vals), Math.max(...vals)]
        : [0, 1];
    const pad = (domain[1] - domain[0]) * 0.05 || Math.abs(domain[0]) * 0.001 || 1;
    return { rows, levels, domain: [domain[0] - pad, domain[1] + pad], session: txt(payload?.session) };
}
