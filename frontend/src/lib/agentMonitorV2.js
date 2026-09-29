/**
 * agentMonitorV2 — pure helpers of the Elfo DSS v2 monitor (testable without
 * React): universe filters, deterministic sorting and pagination, waterfall
 * and exit-level chart data, the grounding marks of the Advisor's answer,
 * heartbeat and formatting.
 */

export const POLL_MS = 60_000;
export const PAGE_SIZE = 25;
export const BOOKS_V2 = ["C", "A", "B", "A0", "X", "H"];
export const FILTERS = [
    { key: "all", label: "Tutti" },
    { key: "held", label: "Detenuti" },
    { key: "focus", label: "Focus" },
    { key: "alerts", label: "Allerte" },
];
export const REVIEW_ACTIONS = [
    { key: "acknowledge", label: "Presa visione" },
    { key: "accept", label: "Accetta" },
    { key: "reject", label: "Rifiuta" },
    { key: "note", label: "Nota" },
];
export const DISCLAIMER = "Sistema di ricerca e supporto decisionale su portafogli simulati. "
    + "Non esegue ordini reali e non fornisce raccomandazioni personalizzate.";

// Stance: text + icon name (never colour alone).
export const STANCE_META = {
    ADD: { text: "ADD", icon: "ArrowUp", tone: "accent" },
    ACCEPT: { text: "ACCEPT", icon: "Check", tone: "neutral" },
    HOLD: { text: "HOLD", icon: "Pause", tone: "muted" },
    REDUCE: { text: "REDUCE", icon: "ArrowDown", tone: "warn" },
    EXIT: { text: "EXIT", icon: "X", tone: "danger" },
    OVERRIDE: { text: "OVERRIDE", icon: "Shield", tone: "warn" },
};

const num = (v) => (v == null || !Number.isFinite(Number(v)) ? null : Number(v));

export const fmtPct = (v, d = 2) => (num(v) == null ? "—" : `${(Number(v) * 100).toFixed(d)}%`);
export const fmtNum = (v, d = 3) => (num(v) == null ? "—" : Number(v).toFixed(d));
export const fmtUsd = (v) => (num(v) == null ? "—"
    : `$${Number(v).toLocaleString("en-US", { maximumFractionDigits: 0 })}`);
export const shortHash = (h, n = 10) => (h ? String(h).slice(0, n) : "—");

/** alive ≤ 3 min, late ≤ 10 min, stale beyond, absent without a beat. */
export function heartbeatV2(hb) {
    if (!hb || hb.age_s == null) return { state: "absent", tone: "danger", age: null };
    const a = Number(hb.age_s);
    if (a <= 180) return { state: "alive", tone: "positive", age: a };
    if (a <= 600) return { state: "late", tone: "warn", age: a };
    return { state: "stale", tone: "danger", age: a };
}

export function formatAge(seconds) {
    if (seconds == null) return "—";
    const s = Math.max(0, Math.round(seconds));
    if (s < 60) return `${s}s`;
    if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
    const h = Math.floor(s / 3600);
    return h < 48 ? `${h}h ${Math.floor((s % 3600) / 60)}m` : `${Math.floor(h / 24)}g`;
}

const featureValue = (row, name) => row?.features?.[name]?.value ?? null;

export function isAlert(row) {
    const f = row.features || {};
    return Object.keys(row.exits || {}).length > 0
        || (row.review?.n || 0) > 0
        || f.RV_ALARM?.value === 1
        || f.LZ_EXP?.label === "high"
        || f.ILLIQ?.label === "high";
}

export function filterRows(rows, filter) {
    const all = rows || [];
    switch (filter) {
        case "held":
            return all.filter((r) => (r.held || []).length > 0);
        case "focus":
            return all.filter((r) => r.focus);
        case "alerts":
            return all.filter(isAlert);
        default:
            return all;
    }
}

/** Sortable columns: key, glossary key, value accessor. */
export const COLUMNS = [
    { key: "ticker", glossary: "ticker", get: (r) => r.ticker },
    { key: "attention", glossary: "attention", get: (r) => r.attention?.score ?? 0 },
    { key: "S_H", glossary: "S_H", get: (r) => featureValue(r, "S_H") },
    { key: "S_C", glossary: "S_C", get: (r) => featureValue(r, "S_C") },
    { key: "VOL_H", glossary: "VOL_H", get: (r) => featureValue(r, "VOL_H") },
    { key: "RV_ALARM", glossary: "RV_ALARM", get: (r) => featureValue(r, "RV_ALARM") },
    { key: "LZ_EXP", glossary: "LZ_EXP", get: (r) => featureValue(r, "LZ_EXP") },
    { key: "ILLIQ", glossary: "ILLIQ", get: (r) => featureValue(r, "ILLIQ") },
    { key: "w_A", glossary: "w_A", get: (r) => r.w_a ?? null },
    { key: "stance", glossary: "stance", get: (r) => r.stance?.stance ?? null },
    { key: "w_B", glossary: "w_B", get: (r) => r.w_b ?? null },
    { key: "w_final", glossary: "w_final", get: (r) => r.weights?.B ?? null },
    { key: "exits", glossary: "exits", get: (r) => Object.values(r.exits || {}).join(",") || null },
    { key: "priority", glossary: "priority", get: (r) => r.review?.max_priority ?? 0 },
];

/**
 * Deterministic sort: by the column value (nulls last in both directions),
 * then by ticker ascending.
 */
export function sortRows(rows, key, dir = "desc") {
    const col = COLUMNS.find((c) => c.key === key) || COLUMNS[1];
    const sign = dir === "asc" ? 1 : -1;
    return [...(rows || [])].sort((a, b) => {
        const va = col.get(a);
        const vb = col.get(b);
        if (va == null && vb != null) return 1;
        if (vb == null && va != null) return -1;
        if (va != null && vb != null && va !== vb) {
            if (typeof va === "string" || typeof vb === "string") {
                return sign * String(va).localeCompare(String(vb));
            }
            return sign * (va < vb ? -1 : 1);
        }
        return a.ticker < b.ticker ? -1 : a.ticker > b.ticker ? 1 : 0;
    });
}

export function paginate(rows, page, size = PAGE_SIZE) {
    const total = (rows || []).length;
    const pages = Math.max(1, Math.ceil(total / size));
    const p = Math.min(Math.max(0, page), pages - 1);
    return { rows: (rows || []).slice(p * size, (p + 1) * size), page: p, pages, total };
}

/**
 * Floating bars of a waterfall record: one bar per step from the value
 * before to the value after (w_core first, w_final last).
 */
export function waterfallBars(record) {
    if (!record?.steps) return [];
    const bars = [{ step: "w_core", low: 0, high: record.w_core, delta: record.w_core,
        value: record.w_core, cause: null, kind: "total" }];
    let prev = record.w_core;
    for (const s of record.steps) {
        bars.push({
            step: s.step,
            low: Math.min(prev, s.value),
            high: Math.max(prev, s.value),
            delta: s.delta,
            value: s.value,
            cause: s.cause,
            kind: s.delta > 0 ? "up" : s.delta < 0 ? "down" : "flat",
        });
        prev = s.value;
    }
    bars.push({ step: "w_final", low: 0, high: record.w_final, delta: record.w_final,
        value: record.w_final, cause: null, kind: "total" });
    return bars;
}

/** Sum check shown under the chart (F1). */
export function waterfallResidual(record) {
    if (!record?.steps) return null;
    const s = record.steps.reduce((acc, x) => acc + Number(x.delta), Number(record.w_core));
    return s - Number(record.w_final);
}

/** Price and exit levels on one date axis (levels are log prices). */
export function exitSeries(explain) {
    const levels = {};
    for (const h of explain?.exit_history || []) {
        const ls = h.state?.status === "open" ? h.state.level_s
            : (h.kind === "protective_exit" ? h.level_s : null);
        levels[h.as_of] = {
            protective: ls != null ? Math.exp(ls) : null,
            target: h.level_t != null ? Math.exp(h.level_t) : null,
            kind: h.kind,
        };
    }
    return (explain?.prices || []).map((p) => ({
        date: p.date,
        close: p.close,
        protective: levels[p.date]?.protective ?? null,
        target: levels[p.date]?.target ?? null,
        event: levels[p.date]?.kind ?? null,
    }));
}

/** Split an answer into segments, marking every unverified number. */
export function markUnverified(text, unverified) {
    const src = String(text || "");
    const tokens = [...new Set((unverified || []).filter(Boolean))]
        .sort((a, b) => b.length - a.length);
    if (!tokens.length) return [{ text: src, unverified: false }];
    const esc = tokens.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    const re = new RegExp(`(${esc.join("|")})`, "g");
    const out = [];
    let last = 0;
    for (const m of src.matchAll(re)) {
        if (m.index > last) out.push({ text: src.slice(last, m.index), unverified: false });
        out.push({ text: m[0], unverified: true });
        last = m.index + m[0].length;
    }
    if (last < src.length) out.push({ text: src.slice(last), unverified: false });
    return out;
}

/** NAV / initial NAV of every book on a common date axis. */
export function navChart(nav) {
    const dates = new Set();
    for (const b of BOOKS_V2) for (const p of nav?.[b] || []) dates.add(p.as_of);
    const idx = {};
    for (const b of BOOKS_V2) {
        idx[b] = Object.fromEntries((nav?.[b] || []).map((p) => [p.as_of, p.nav_norm]));
    }
    return [...dates].sort().map((d) => {
        const row = { as_of: d };
        for (const b of BOOKS_V2) row[b] = idx[b][d] ?? null;
        return row;
    });
}

export function priorityText(item) {
    const t = item?.terms;
    if (!t) return "";
    return `${t.formula}: ${t.s_type} × ${t.held_term} × ${Number(t.magnitude_term).toFixed(2)} `
        + `= ${Number(item.priority).toFixed(2)}`;
}

/** The pre-filled Advisor question of the drawer. */
export function defaultQuestion(ticker, stance) {
    return `Perché l'Elfo propone ${stance || "questa decisione"} su ${ticker} oggi?`;
}
