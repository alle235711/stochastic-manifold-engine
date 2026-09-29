/**
 * StatusBar — daemon heartbeat, epoch and protocol, last EOD and last pulse,
 * data freshness, per-book halts and the "Come funziona" button.
 */

import React from "react";
import { BookOpen, RefreshCw } from "lucide-react";

import { PALETTE, toneColor } from "../quant/shared/primitives";
import MetricLabel from "./MetricLabel";
import { BOOKS_V2, formatAge, heartbeatV2, shortHash } from "../../lib/agentMonitorV2";

const HB_LABEL = { alive: "vivo", late: "in ritardo", stale: "fermo", absent: "assente" };

function Cell({ label, children, testId }) {
    return (
        <div className="flex flex-col gap-0.5 min-w-[7rem]" data-testid={testId}>
            <div className="text-[9px] uppercase tracking-[0.2em] text-slate-500">{label}</div>
            <div className="text-[11px] text-slate-200">{children}</div>
        </div>
    );
}

export default function StatusBar({ overview, meta, error, updatedAt, onRefresh, onExplain }) {
    const hb = heartbeatV2(overview?.heartbeat);
    const ep = overview?.epoch;
    const lastPulse = overview?.last_pulse;
    const data = overview?.data || {};
    return (
        <section
            aria-label="Stato del sistema"
            data-testid="agent-status-bar"
            className="mb-4 border border-[#1B2335] bg-[#0A0F1C] px-4 py-3 font-mono flex flex-wrap items-start gap-x-6 gap-y-3"
        >
            <Cell label={<MetricLabel k="heartbeat" meta={meta}>Daemon</MetricLabel>} testId="agent-heartbeat">
                <span style={{ color: toneColor(hb.tone) }}>{HB_LABEL[hb.state]}</span>
                {hb.age != null ? ` · ${formatAge(hb.age)}` : ""}
                {overview && !overview.enabled ? (
                    <span className="ml-1 text-[#FFB020]">(disabilitato)</span>
                ) : null}
            </Cell>
            <Cell label={<MetricLabel k="epoch" meta={meta}>Epoca</MetricLabel>} testId="agent-epoch">
                {ep ? `${shortHash(ep.epoch_id, 8)} · dal ${ep.opened_as_of}` : "nessuna"}
                <div className="text-[10px] text-slate-500">
                    protocollo {shortHash(ep?.params?.protocol_hash, 8)} · config {shortHash(overview?.config_hash, 8)}
                </div>
            </Cell>
            <Cell label="Ultimo EOD" testId="agent-last-eod">
                {overview?.last_eod?.as_of || "—"}
                <div className="text-[10px] text-slate-500">
                    {Object.entries(overview?.last_eod?.books || {}).map(([b, s]) => `${b} ${s}`).join(" · ") || "—"}
                </div>
            </Cell>
            <Cell label="Ultimo pulse" testId="agent-last-pulse">
                {lastPulse ? `${lastPulse.session} · barra ${String(lastPulse.bar_end).slice(11, 16)} UTC` : "—"}
                <div className="text-[10px] text-slate-500">
                    {lastPulse ? `${lastPulse.n_events} eventi · ${lastPulse.status}` : "nessun run"}
                </div>
            </Cell>
            <Cell label="Dati" testId="agent-data-freshness">
                {data.available ? `daily ${data.last_daily || "—"}` : "cache assente"}
                <div className="text-[10px]" style={{ color: (data.data_missing || []).length ? PALETTE.warn : PALETTE.muted }}>
                    {data.available ? `60m ${String(data.last_h60_end_utc || "—").slice(0, 16)} · mancanti ${(data.data_missing || []).length}` : ""}
                </div>
            </Cell>
            <Cell label="Halt" testId="agent-halts">
                {BOOKS_V2.map((b) => {
                    const h = overview?.halts?.[b]?.halted;
                    return (
                        <span key={b} className="mr-1.5" style={{ color: h ? PALETTE.danger : PALETTE.muted }}>
                            {b}{h ? " ■" : " ·"}
                        </span>
                    );
                })}
            </Cell>
            <div className="ml-auto flex items-center gap-2">
                <span className="text-[10px] text-slate-500" data-testid="agent-updated-at">
                    {error ? <span className="text-[#FF4D5E]">errore</span>
                        : updatedAt ? `agg. ${updatedAt.toLocaleTimeString("it-IT")}` : "—"}
                </span>
                <button type="button" onClick={onRefresh} aria-label="Aggiorna" data-testid="agent-refresh"
                    className="p-1.5 border border-[#1B2335] text-slate-400 hover:text-[#00E5C0]">
                    <RefreshCw size={13} aria-hidden="true" />
                </button>
                <button type="button" onClick={onExplain} data-testid="agent-explain-open"
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 text-[10px] uppercase tracking-[0.2em] border border-[#00E5C0]/40 text-[#00E5C0] hover:bg-[#00E5C0]/10">
                    <BookOpen size={12} aria-hidden="true" /> Come funziona
                </button>
            </div>
        </section>
    );
}
