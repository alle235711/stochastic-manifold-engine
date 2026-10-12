/**
 * UniverseTable — one row per asset of the last cycle: filters (Tutti,
 * Detenuti, Focus, Allerte), sortable columns with glossary tooltips,
 * deterministic sort (ties by ticker), pages of 25 rows.
 */

import React, { useMemo, useState } from "react";
import { ArrowDown, ArrowUp } from "lucide-react";

import { Panel, PALETTE } from "../quant/shared/primitives";
import MetricLabel from "./MetricLabel";
import StanceBadge from "./StanceBadge";
import {
    COLUMNS, FILTERS, PAGE_SIZE, filterRows, fmtNum, fmtPct, paginate, sortRows,
} from "../../lib/agentMonitorV2";

function featCell(f, digits = 3) {
    if (!f) return <span className="text-slate-600">—</span>;
    if (f.value == null) return <span className="text-slate-600" title={f.status}>null</span>;
    if (f.unit === "flag") return <span style={{ color: f.value === 1 ? PALETTE.warn : PALETTE.muted }}>{f.label}</span>;
    return (
        <span>
            {fmtNum(f.value, digits)}
            {f.label ? <span className="text-slate-500"> {f.label}</span> : null}
        </span>
    );
}

const CELL = {
    ticker: (r, open) => (
        <button type="button" onClick={() => open(r.ticker)} className="text-[#00E5C0] hover:underline"
            aria-label={`Apri il dettaglio di ${r.ticker}`}>{r.ticker}</button>
    ),
    attention: (r) => (
        <span title={JSON.stringify(r.attention?.terms || {})}>
            {r.attention?.score ?? 0}{r.focus ? " ◆" : ""}{(r.held || []).length ? " ●" : ""}
        </span>
    ),
    S_H: (r) => featCell(r.features?.S_H),
    S_C: (r) => featCell(r.features?.S_C),
    VOL_H: (r) => featCell(r.features?.VOL_H),
    RV_ALARM: (r) => featCell(r.features?.RV_ALARM),
    LZ_EXP: (r) => featCell(r.features?.LZ_EXP, 2),
    ILLIQ: (r) => featCell(r.features?.ILLIQ, 1),
    w_A: (r) => fmtPct(r.w_a),
    stance: (r) => <StanceBadge stance={r.stance?.stance} reason={r.stance?.reason_code} />,
    w_B: (r) => fmtPct(r.w_b),
    w_final: (r) => fmtPct(r.weights?.B),
    exits: (r) => (Object.keys(r.exits || {}).length
        ? Object.entries(r.exits).map(([b, k]) => `${b}:${k === "protective_exit" ? "prot" : k === "target_exit" ? "obj" : k}`).join(" ")
        : "—"),
    priority: (r) => (r.review?.n ? `${Number(r.review.max_priority).toFixed(1)} (${r.review.n})` : "—"),
};

export default function UniverseTable({ universe, meta, onOpenAsset }) {
    const [filter, setFilter] = useState("all");
    const [sort, setSort] = useState({ key: "attention", dir: "desc" });
    const [page, setPage] = useState(0);
    const rows = useMemo(() => sortRows(filterRows(universe?.rows, filter), sort.key, sort.dir),
        [universe, filter, sort]);
    const pg = paginate(rows, page, PAGE_SIZE);
    const toggle = (key) => {
        setPage(0);
        setSort((s) => (s.key === key ? { key, dir: s.dir === "desc" ? "asc" : "desc" } : { key, dir: "desc" }));
    };
    return (
        <Panel testId="agent-universe" title="Universo"
            subtitle={`Ciclo ${universe?.as_of || "—"} · ${universe?.rows?.length || 0} asset · pesi del book B`}>
            <div className="flex flex-wrap gap-1.5 mb-2" role="group" aria-label="Filtro dell'universo">
                {FILTERS.map((f) => (
                    <button key={f.key} type="button" aria-pressed={filter === f.key}
                        data-testid={`universe-filter-${f.key}`}
                        onClick={() => { setFilter(f.key); setPage(0); }}
                        className="px-2 py-0.5 text-[10px] font-mono uppercase tracking-wider border"
                        style={{ color: filter === f.key ? PALETTE.accent : PALETTE.muted,
                            borderColor: filter === f.key ? `${PALETTE.accent}66` : PALETTE.border }}>
                        {f.label} ({filterRows(universe?.rows, f.key).length})
                    </button>
                ))}
            </div>
            <div className="overflow-x-auto">
                <table className="w-full text-[10px] font-mono" data-testid="universe-table">
                    <thead>
                        <tr className="text-slate-500 text-left">
                            {COLUMNS.map((c) => (
                                <th key={c.key} scope="col" className="px-1.5 py-1 font-normal whitespace-nowrap"
                                    aria-sort={sort.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>
                                    <span className="inline-flex items-center gap-0.5">
                                        <button type="button" onClick={() => toggle(c.key)}
                                            data-testid={`sort-${c.key}`} className="hover:text-[#00E5C0]">
                                            {c.key}
                                        </button>
                                        {sort.key === c.key ? (sort.dir === "asc" ? <ArrowUp size={10} aria-hidden="true" />
                                            : <ArrowDown size={10} aria-hidden="true" />) : null}
                                        <MetricLabel k={c.glossary} meta={meta} showLabel={false} />
                                    </span>
                                </th>
                            ))}
                        </tr>
                    </thead>
                    <tbody>
                        {pg.rows.map((r) => (
                            <tr key={r.ticker} className="border-t border-[#1B2335] text-slate-200"
                                data-testid={`universe-row-${r.ticker}`}>
                                {COLUMNS.map((c) => (
                                    <td key={c.key} className="px-1.5 py-1 whitespace-nowrap">{CELL[c.key](r, onOpenAsset)}</td>
                                ))}
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
            <div className="mt-2 flex items-center gap-2 text-[10px] font-mono text-slate-400" aria-label="Paginazione">
                <button type="button" disabled={pg.page === 0} onClick={() => setPage(pg.page - 1)}
                    data-testid="universe-prev" className="px-2 border border-[#1B2335] disabled:opacity-40">‹</button>
                <span data-testid="universe-page">pagina {pg.page + 1} di {pg.pages} · {pg.total} righe</span>
                <button type="button" disabled={pg.page >= pg.pages - 1} onClick={() => setPage(pg.page + 1)}
                    data-testid="universe-next" className="px-2 border border-[#1B2335] disabled:opacity-40">›</button>
            </div>
        </Panel>
    );
}
