/**
 * agentMonitor.js — pure view-model helpers for the Execution Agent (Elfo)
 * monitor over the read-only /api/agent/* endpoints. No I/O: the page fetches,
 * these shape, so the logic is unit-testable without React.
 */

export const BOOKS = ["C", "A", "B"];

export const BOOK_META = {
    C: { label: "Book C", sub: "core · inverse-vol", color: "#4F8BFF" },
    A: { label: "Book A", sub: "core + tilt + rischio", color: "#A78BFA" },
    B: { label: "Book B", sub: "A modulato dall'Elfo", color: "#00E5C0" },
};

/** Polling period of the monitor (the daemon writes a heartbeat every 60 s). */
export const POLL_MS = 60_000;

/** The word the backend requires, typed by hand, to halt a book. */
export const HALT_WORD = "HALT";

/** Exact, case-sensitive match: no trimming, no normalisation. */
export function isHaltConfirmed(text) {
    return text === HALT_WORD;
}

/**
 * Heartbeat liveness from /agent/status: the daemon beats every 60 s, so up to
 * 3 min is alive, up to 10 min late, beyond that stale; no row → absent.
 */
export function heartbeatState(status) {
    const age = status?.heartbeat_age_s;
    if (!status?.heartbeat || age == null || !Number.isFinite(Number(age))) {
        return { state: "absent", tone: "neutral", age: null };
    }
    const a = Math.max(0, Number(age));
    if (a <= 180) return { state: "alive", tone: "positive", age: a };
    if (a <= 600) return { state: "late", tone: "warning", age: a };
    return { state: "stale", tone: "negative", age: a };
}

/** Seconds → compact age ("42 s", "7 min", "3 h", "2 g"). */
export function formatAge(seconds) {
    if (seconds == null || !Number.isFinite(Number(seconds))) return "—";
    const s = Math.max(0, Number(seconds));
    if (s < 60) return `${Math.round(s)} s`;
    if (s < 3600) return `${Math.floor(s / 60)} min`;
    if (s < 86400) return `${Math.floor(s / 3600)} h`;
    return `${Math.floor(s / 86400)} g`;
}

/**
 * NAV / initial NAV per book on a common date axis:
 * [{as_of, C, A, B}] sorted by date. The base is the book's initial NAV (from
 * /agent/books), else its first snapshot; a book without a base is omitted.
 */
export function normalizedNav(navByBook, initialByBook = {}) {
    const byDate = new Map();
    for (const b of BOOKS) {
        const rows = navByBook?.[b] || [];
        const init = Number(initialByBook?.[b]);
        const base = init > 0 ? init : Number(rows[0]?.nav);
        if (!(base > 0)) continue;
        for (const r of rows) {
            const v = r?.nav == null ? NaN : Number(r.nav);    // Number(null) is 0
            if (!r?.as_of || !Number.isFinite(v)) continue;
            const row = byDate.get(r.as_of) || { as_of: r.as_of };
            row[b] = v / base;
            byDate.set(r.as_of, row);
        }
    }
    return [...byDate.values()].sort((x, y) => (x.as_of < y.as_of ? -1 : x.as_of > y.as_of ? 1 : 0));
}

/**
 * Decisions of the most recent cycle, one row per ticker with the three books
 * side by side ({ticker, C, A, B}), plus the Elfo summary of that cycle.
 */
export function latestCycle(decisions) {
    if (!decisions?.length) return { as_of: null, rows: [], elfo: null };
    const asOf = decisions.reduce((m, d) => (d.as_of > m ? d.as_of : m), decisions[0].as_of);
    const byTicker = new Map();
    let elfo = null;
    for (const d of decisions) {
        if (d.as_of !== asOf) continue;
        const row = byTicker.get(d.ticker) || { ticker: d.ticker };
        row[d.book] = d;
        if (d.book === "B" && d.elfo && !elfo) elfo = d.elfo;
        byTicker.set(d.ticker, row);
    }
    const rows = [...byTicker.values()].sort((a, b) => a.ticker.localeCompare(b.ticker));
    return { as_of: asOf, rows, elfo };
}

/** Per-book card model from /agent/status (control, last cycle) + /agent/books. */
export function bookCards(status, books) {
    const rows = Object.fromEntries((books || []).map((b) => [b.book, b]));
    return BOOKS.map((b) => {
        const st = status?.books?.[b];
        const row = rows[b];
        const nav = row?.last?.nav ?? null;
        const initial = row?.initial_nav ?? null;
        return {
            book: b,
            ...BOOK_META[b],
            halted: Boolean(st?.halted ?? row?.halted),
            haltReason: st?.halt_reason ?? row?.reason ?? null,
            lastCycle: st?.last_cycle ?? null,
            nav,
            navNorm: nav != null && initial > 0 ? nav / initial : null,
            drawdown: row?.last?.drawdown ?? null,
            asOf: row?.last?.as_of ?? null,
        };
    });
}

/** A violation is {scope, rule, message} (validator) or a string (transport error). */
export function violationLabel(v) {
    if (v == null) return "";
    if (typeof v === "string") return v;
    return [v.scope, v.rule].filter(Boolean).join(":") || v.message || JSON.stringify(v);
}

/** Flat rows of /agent/llm-calls for the telemetry table. */
export function telemetryRows(calls) {
    return (calls || []).map((c) => {
        const t = c?.telemetry || {};
        return {
            key: `${c.as_of}-${c.book}-${c.attempt}`,
            as_of: c.as_of,
            attempt: c.attempt,
            valid: Boolean(c.valid),
            latency_s: t.latency_s ?? null,
            prompt_tokens: t.prompt_tokens ?? null,
            completion_tokens: t.completion_tokens ?? null,
            finish_reason: t.finish_reason ?? null,
            fingerprint: t.fingerprint ?? null,
            violations: Array.isArray(c.violations) ? c.violations.map(violationLabel) : [],
        };
    });
}

/** Aggregates over the fetched calls: count, first-attempt validity, latency. */
export function telemetryStats(calls) {
    const rows = telemetryRows(calls);
    const lat = rows.map((r) => Number(r.latency_s)).filter(Number.isFinite).sort((a, b) => a - b);
    const first = rows.filter((r) => r.attempt === 1);
    const median = lat.length
        ? (lat.length % 2 ? lat[(lat.length - 1) / 2] : (lat[lat.length / 2 - 1] + lat[lat.length / 2]) / 2)
        : null;
    return {
        n: rows.length,
        validFirst: first.length ? first.filter((r) => r.valid).length / first.length : null,
        latencyMedian: median,
        latencyMax: lat.length ? lat[lat.length - 1] : null,
        fingerprint: rows.find((r) => r.fingerprint)?.fingerprint ?? null,
    };
}
