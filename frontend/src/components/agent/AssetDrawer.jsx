/**
 * AssetDrawer — the asset's persisted records (GET /agent/assets/{t}/explain)
 * in five tabs: Decisione (waterfall, stance, evidence, summary), Feature
 * (values, labels, null reasons), Uscite (price and levels, ratchet, first
 * passage), Pulse (event timeline), Advisor (pre-filled question).
 */

import React, { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";

import {
    Drawer, DrawerClose, DrawerContent, DrawerDescription, DrawerHeader, DrawerTitle,
} from "@/components/ui/drawer";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { fetchAgentAssetExplain } from "../../lib/api";
import { fmtNum } from "../../lib/agentMonitorV2";
import AdvisorChatPanel from "./AdvisorChatPanel";
import DecisionWaterfall from "./DecisionWaterfall";
import ExitLevelsChart from "./ExitLevelsChart";
import MetricLabel from "./MetricLabel";
import StanceBadge from "./StanceBadge";

const FEATURES = ["S_H", "S_C", "VOL_H", "RV_ALARM", "NU_TOP", "LZ_EXP", "ILLIQ", "HF_Z"];
const TAB = "px-2.5 py-1 text-[10px] font-mono uppercase tracking-wider data-[state=active]:text-[#00E5C0] data-[state=active]:border-b data-[state=active]:border-[#00E5C0] text-slate-400";

export default function AssetDrawer({ ticker, open, onOpenChange, meta, summary }) {
    const [data, setData] = useState(null);
    const [error, setError] = useState(null);
    const seq = useRef(0);

    useEffect(() => {
        if (!open || !ticker) return undefined;
        const my = ++seq.current;
        let alive = true;
        setData(null);
        setError(null);
        fetchAgentAssetExplain(ticker)
            .then((d) => { if (alive && my === seq.current) setData(d); })
            .catch((e) => { if (alive && my === seq.current) setError(e?.message || "errore"); });
        return () => { alive = false; };
    }, [open, ticker]);

    const st = data?.stance;
    return (
        <Drawer open={open} onOpenChange={onOpenChange} direction="right">
            <DrawerContent
                data-testid="asset-drawer"
                className="left-auto right-0 top-0 bottom-0 mt-0 h-full w-full max-w-[720px] rounded-none border-l border-[#2A3550] bg-[#0A0F1C] text-slate-100 overflow-y-auto"
            >
                <DrawerHeader className="flex items-start justify-between">
                    <div>
                        <DrawerTitle className="font-mono text-lg text-[#00E5C0]" data-testid="asset-drawer-title">
                            {ticker}
                        </DrawerTitle>
                        <DrawerDescription className="font-mono text-[10px] text-slate-500">
                            ciclo {data?.as_of || "—"} · record persistiti, nessun ricalcolo
                        </DrawerDescription>
                    </div>
                    <DrawerClose asChild>
                        <button type="button" aria-label="Chiudi il dettaglio" data-testid="asset-drawer-close"
                            className="p-1 border border-[#2A3550] text-slate-400 hover:text-[#00E5C0]">
                            <X size={14} aria-hidden="true" />
                        </button>
                    </DrawerClose>
                </DrawerHeader>
                <div className="px-4 pb-6">
                    {error ? <p className="text-[11px] font-mono text-[#FF4D5E]">&gt; {error}</p> : null}
                    {!data && !error ? <p className="text-[11px] font-mono text-slate-500">Caricamento…</p> : null}
                    {data ? (
                        <Tabs defaultValue="decision">
                            <TabsList className="bg-transparent gap-1 mb-3" aria-label="Sezioni del dettaglio">
                                <TabsTrigger value="decision" className={TAB} data-testid="tab-decision">Decisione</TabsTrigger>
                                <TabsTrigger value="features" className={TAB} data-testid="tab-features">Feature</TabsTrigger>
                                <TabsTrigger value="exits" className={TAB} data-testid="tab-exits">Uscite</TabsTrigger>
                                <TabsTrigger value="pulse" className={TAB} data-testid="tab-pulse">Pulse</TabsTrigger>
                                <TabsTrigger value="advisor" className={TAB} data-testid="tab-advisor">Advisor</TabsTrigger>
                            </TabsList>
                            <TabsContent value="decision">
                                <div className="mb-2 font-mono text-[11px] flex flex-wrap items-center gap-3">
                                    <span>Stance <StanceBadge stance={st?.stance} reason={st?.reason_code} /></span>
                                    {st?.reason_code ? <MetricLabel k={st.reason_code} meta={meta} className="text-slate-300" /> : null}
                                    {st?.evidence?.length ? (
                                        <span className="text-slate-400">evidenze: {st.evidence.map((e) => (
                                            <MetricLabel key={e} k={e} meta={meta} className="mr-1">{e}</MetricLabel>))}</span>
                                    ) : null}
                                </div>
                                {summary ? <p className="mb-2 text-[11px] text-slate-300">{summary}</p> : null}
                                <DecisionWaterfall explain={data} meta={meta} />
                            </TabsContent>
                            <TabsContent value="features">
                                <table className="w-full text-[11px] font-mono" data-testid="feature-table">
                                    <tbody>
                                        {FEATURES.map((k) => {
                                            const f = data.features?.[k];
                                            return (
                                                <tr key={k} className="border-t border-[#1B2335]">
                                                    <td className="py-1"><MetricLabel k={k} meta={meta}>{k}</MetricLabel></td>
                                                    <td>{f?.value == null ? "null" : fmtNum(f.value, 4)}</td>
                                                    <td className="text-slate-400">{f?.label || ""}{f?.tag ? ` · ${f.tag}` : ""}</td>
                                                    <td className="text-slate-500">
                                                        {f?.value == null ? `motivo: ${f?.status || "n/d"}` : f?.se != null ? `SE ${fmtNum(f.se, 4)}` : ""}
                                                    </td>
                                                </tr>
                                            );
                                        })}
                                    </tbody>
                                </table>
                            </TabsContent>
                            <TabsContent value="exits">
                                <ExitLevelsChart explain={data} meta={meta} />
                            </TabsContent>
                            <TabsContent value="pulse">
                                <ol className="text-[10px] font-mono space-y-1" data-testid="pulse-timeline">
                                    {(data.pulse_events || []).map((e) => (
                                        <li key={`${e.session}-${e.bar_end}-${e.type}`} className="flex gap-2">
                                            <span className="text-slate-500">{e.session} {String(e.bar_end).slice(11, 16)} UTC</span>
                                            <MetricLabel k={e.type} meta={meta} className="text-slate-300" />
                                            {e.z != null ? <span>z {fmtNum(e.z, 2)}</span> : null}
                                            {e.price != null ? <span className="text-slate-400">prezzo {fmtNum(e.price, 2)}</span> : null}
                                        </li>
                                    ))}
                                    {!(data.pulse_events || []).length ? <li className="text-slate-600">nessun evento</li> : null}
                                </ol>
                            </TabsContent>
                            <TabsContent value="advisor">
                                <AdvisorChatPanel ticker={ticker} stance={st?.stance} asOf={data.as_of} />
                            </TabsContent>
                        </Tabs>
                    ) : null}
                </div>
            </DrawerContent>
        </Drawer>
    );
}
