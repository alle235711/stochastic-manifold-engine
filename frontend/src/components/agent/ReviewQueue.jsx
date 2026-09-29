/**
 * ReviewQueue — review items ordered by the deterministic priority, with the
 * analyst's actions (open, acknowledge, accept, reject, note). An action
 * posts to the review route and updates the item in place; it never alters
 * the protocol books.
 */

import React, { useState } from "react";
import { toast } from "sonner";

import { Panel, PALETTE } from "../quant/shared/primitives";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import MetricLabel from "./MetricLabel";
import { postAgentReviewAction } from "../../lib/api";
import { REVIEW_ACTIONS, priorityText } from "../../lib/agentMonitorV2";

const OPEN = new Set(["new", "acknowledged"]);
const ALLOWED = { new: ["acknowledge", "accept", "reject", "note"], acknowledged: ["accept", "reject", "note"] };

function ItemRow({ item, meta, onOpenAsset, onUpdated }) {
    const [busy, setBusy] = useState(false);
    const [note, setNote] = useState("");
    const [noting, setNoting] = useState(false);
    const act = async (action) => {
        if (action === "note" && !noting) {
            setNoting(true);
            return;
        }
        setBusy(true);
        try {
            const res = await postAgentReviewAction(item.id, action, action === "note" ? note : null);
            onUpdated?.(res);
            setNoting(false);
            setNote("");
            toast.success(`Voce ${item.ticker || "globale"}: ${res.status}`, {
                description: res.in_h_window ? "Registrata entro la scadenza del book H" : "Registrata",
            });
        } catch (err) {
            const d = err?.response?.data?.detail;
            toast.error("Azione non registrata", { description: d?.message || err?.message || "errore" });
        } finally {
            setBusy(false);
        }
    };
    const allowed = ALLOWED[item.status] || [];
    return (
        <li className="border-b border-[#1B2335] py-2 font-mono text-[11px]" data-testid={`review-item-${item.id}`}>
            <div className="flex flex-wrap items-center gap-2">
                <Tooltip>
                    <TooltipTrigger asChild>
                        <button type="button" aria-label={`Priorità ${Number(item.priority).toFixed(1)}: formula`}
                            className="min-w-[2.5rem] px-1 border text-center"
                            style={{ color: item.priority >= 6 ? PALETTE.danger : item.priority >= 3 ? PALETTE.warn : PALETTE.muted,
                                borderColor: PALETTE.border }}>
                            {Number(item.priority).toFixed(1)}
                        </button>
                    </TooltipTrigger>
                    <TooltipContent className="rounded-none border border-[#2A3550] bg-[#0A0F1C] text-[10px] font-mono text-slate-200">
                        {priorityText(item)}
                    </TooltipContent>
                </Tooltip>
                <MetricLabel k={item.type} meta={meta} className="text-slate-300" />
                {item.ticker ? (
                    <button type="button" onClick={() => onOpenAsset?.(item.ticker)}
                        className="text-[#00E5C0] hover:underline" data-testid={`review-open-${item.id}`}>
                        {item.ticker}
                    </button>
                ) : <span className="text-slate-500">universo</span>}
                <span className="text-slate-500">{item.session}</span>
                <span className="ml-auto uppercase text-[9px] tracking-wider" data-testid={`review-status-${item.id}`}
                    style={{ color: OPEN.has(item.status) ? PALETTE.accent : PALETTE.muted }}>
                    <MetricLabel k={item.status} meta={meta} />
                </span>
            </div>
            <div className="mt-1 text-slate-400">{item.reason}</div>
            {allowed.length ? (
                <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                    {REVIEW_ACTIONS.filter((a) => allowed.includes(a.key)).map((a) => (
                        <button key={a.key} type="button" disabled={busy} onClick={() => act(a.key)}
                            data-testid={`review-${a.key}-${item.id}`}
                            className="px-2 py-0.5 border border-[#2A3550] text-[10px] text-slate-300 hover:text-[#00E5C0] disabled:opacity-40">
                            {a.label}
                        </button>
                    ))}
                    {noting ? (
                        <input value={note} onChange={(e) => setNote(e.target.value)}
                            aria-label="Nota dell'analista" placeholder="nota…"
                            className="flex-1 min-w-[8rem] bg-[#070B14] border border-[#2A3550] px-1 text-[10px]" />
                    ) : null}
                </div>
            ) : null}
        </li>
    );
}

export default function ReviewQueue({ items, meta, onOpenAsset, onUpdated, showClosed, onToggleClosed }) {
    const list = (items || []).filter((i) => showClosed || OPEN.has(i.status));
    return (
        <Panel
            testId="agent-review-queue"
            title="Coda di revisione"
            subtitle="Voci ordinate per priorità deterministica; le azioni non modificano i book del protocollo"
            actions={
                <label className="text-[10px] font-mono text-slate-400 flex items-center gap-1">
                    <input type="checkbox" checked={Boolean(showClosed)} onChange={onToggleClosed}
                        aria-label="Mostra anche le voci chiuse e scadute" />
                    chiuse e scadute
                </label>
            }
        >
            <ul aria-label="Voci di revisione" className="max-h-[28rem] overflow-y-auto">
                {list.slice(0, 50).map((i) => (
                    <ItemRow key={i.id} item={i} meta={meta} onOpenAsset={onOpenAsset} onUpdated={onUpdated} />
                ))}
                {!list.length ? (
                    <li className="text-[11px] font-mono text-slate-600 py-2">nessuna voce aperta</li>
                ) : null}
            </ul>
        </Panel>
    );
}
