/**
 * AgentMonitorPage — the Elfo DSS v2 monitor (decision support on SIMULATED
 * portfolios; no real orders, no personalised recommendations).
 *
 * Information architecture (blueprint v2 §3.5): status bar → summary row
 * (global regime, books, today's pulse) → review queue → universe table →
 * asset drawer (Decisione, Feature, Uscite, Pulse, Advisor) → collapsed
 * advanced section (LLM telemetry, epoch, configuration). Every metric has a
 * glossary tooltip; thresholds come from /api/agent/meta.
 *
 * Polling hygiene: one 60 s interval per mount, cleared on unmount; every
 * response is dropped if the page has unmounted or a newer request has
 * started. New high-priority review items raise a sonner toast (not on the
 * first load).
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { PageHeader, Panel } from "../../components/quant/shared/primitives";
import { ErrorBlock } from "../../components/quant/predict/PredictShared";
import { TooltipProvider } from "@/components/ui/tooltip";
import AssetDrawer from "../../components/agent/AssetDrawer";
import BooksPanel from "../../components/agent/BooksPanel";
import ExplainerDrawer from "../../components/agent/ExplainerDrawer";
import GlobalRegimeCard from "../../components/agent/GlobalRegimeCard";
import MetricLabel from "../../components/agent/MetricLabel";
import PulsePanel from "../../components/agent/PulsePanel";
import ReviewQueue from "../../components/agent/ReviewQueue";
import StatusBar from "../../components/agent/StatusBar";
import UniverseTable from "../../components/agent/UniverseTable";
import {
    fetchAgentMeta,
    fetchAgentPulse,
    fetchAgentReviewQueue,
    fetchAgentV2Nav,
    fetchAgentV2Overview,
    fetchAgentV2Universe,
} from "../../lib/api";
import { DISCLAIMER, POLL_MS, shortHash } from "../../lib/agentMonitorV2";

export const HIGH_PRIORITY = 6;
const EMPTY = { overview: null, universe: null, nav: {}, queue: [], pulse: null };

const today = () => new Date().toISOString().slice(0, 10);

function Advanced({ overview, meta }) {
    const tele = overview?.telemetry || [];
    const ep = overview?.epoch;
    return (
        <details className="mt-6 border border-[#1B2335] bg-[#0A0F1C]" data-testid="agent-advanced">
            <summary className="cursor-pointer px-4 py-2 font-mono text-[11px] uppercase tracking-[0.2em] text-slate-400">
                Sezione avanzata: telemetria LLM, epoca, configurazione
            </summary>
            <div className="px-4 pb-4 grid gap-4 lg:grid-cols-3 font-mono text-[10px]">
                <div>
                    <div className="text-slate-500 uppercase tracking-wider mb-1">Telemetria dell'ultimo ciclo</div>
                    <table className="w-full" data-testid="agent-telemetry">
                        <tbody>
                            {tele.map((t) => (
                                <tr key={`${t.call}-${t.attempt}`} className="border-t border-[#1B2335]">
                                    <td className="text-slate-300">{t.call}</td>
                                    <td>#{t.attempt}</td>
                                    <td style={{ color: t.valid ? "#00E5C0" : "#FF4D5E" }}>{t.valid ? "valida" : "non valida"}</td>
                                    <td>{t.latency_s == null ? "—" : `${Number(t.latency_s).toFixed(1)} s`}</td>
                                    <td className="text-slate-500">{t.prompt_tokens ?? "—"}/{t.completion_tokens ?? "—"}</td>
                                </tr>
                            ))}
                            {!tele.length ? <tr><td className="text-slate-600">nessuna chiamata</td></tr> : null}
                        </tbody>
                    </table>
                </div>
                <div>
                    <div className="text-slate-500 uppercase tracking-wider mb-1">
                        <MetricLabel k="epoch" meta={meta}>Epoca</MetricLabel>
                    </div>
                    {ep ? (
                        <ul className="space-y-0.5 text-slate-300" data-testid="agent-epoch-details">
                            <li>id {ep.epoch_id} · dal {ep.opened_as_of}</li>
                            <li>fingerprint del modello {ep.model_fingerprint || "non fissato"}</li>
                            <li>compiler {ep.compiler_version}</li>
                            <li>config {shortHash(ep.params?.config_hash, 16)}</li>
                            <li>protocollo {shortHash(ep.params?.protocol_hash, 16)}</li>
                            <li>universo {shortHash(ep.params?.universe_hash, 16)}</li>
                            <li>costo stimato {ep.params?.cost_bps ?? "—"} bps</li>
                        </ul>
                    ) : <p className="text-slate-600">nessuna epoca aperta</p>}
                </div>
                <div>
                    <div className="text-slate-500 uppercase tracking-wider mb-1">Configurazione</div>
                    {meta ? (
                        <ul className="space-y-0.5 text-slate-300" data-testid="agent-config">
                            <li>universo {meta.universe?.n} asset, congelato al {meta.universe?.frozen_as_of}</li>
                            <li>NAV iniziale {Number(meta.initial_nav_usd).toLocaleString("it-IT")} USD</li>
                            <li>EOD {String(meta.schedule?.eod_hour).padStart(2, "0")}:{String(meta.schedule?.eod_minute).padStart(2, "0")} · pulse {meta.schedule?.pulse_hours}:{meta.schedule?.pulse_minute} ({meta.schedule?.timezone})</li>
                            <li>book facoltativi X {meta.books?.X ? "attivo" : "spento"} · H {meta.books?.H ? "attivo" : "spento"}</li>
                        </ul>
                    ) : <p className="text-slate-600">—</p>}
                </div>
            </div>
        </details>
    );
}

const AgentMonitorPage = () => {
    const [snap, setSnap] = useState(EMPTY);
    const [meta, setMeta] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);
    const [updatedAt, setUpdatedAt] = useState(null);
    const [asset, setAsset] = useState(null);
    const [explainOpen, setExplainOpen] = useState(false);
    const [showClosed, setShowClosed] = useState(false);
    const seqRef = useRef(0);
    const aliveRef = useRef(false);
    const seenRef = useRef(null);

    const load = useCallback(async () => {
        const seq = ++seqRef.current;
        try {
            const [overview, universe, nav, queue, pulse] = await Promise.all([
                fetchAgentV2Overview(),
                fetchAgentV2Universe(),
                fetchAgentV2Nav(),
                fetchAgentReviewQueue(),
                fetchAgentPulse(today()),
            ]);
            if (!aliveRef.current || seq !== seqRef.current) return;
            const items = queue || [];
            if (seenRef.current) {
                const fresh = items.filter((i) => !seenRef.current.has(i.id)
                    && i.priority >= HIGH_PRIORITY && (i.status === "new" || i.status === "acknowledged"));
                for (const i of fresh.slice(0, 3)) {
                    toast.warning(`Nuova voce: ${i.type}${i.ticker ? ` · ${i.ticker}` : ""}`, {
                        description: `priorità ${Number(i.priority).toFixed(1)} · ${i.reason}`,
                    });
                }
            }
            seenRef.current = new Set(items.map((i) => i.id));
            setSnap({ overview, universe, nav: nav || {}, queue: items, pulse });
            setError(null);
            setUpdatedAt(new Date());
        } catch (err) {
            if (!aliveRef.current || seq !== seqRef.current) return;
            setError(err?.response?.data?.detail || err?.message || "Backend non raggiungibile");
        } finally {
            if (aliveRef.current && seq === seqRef.current) setLoading(false);
        }
    }, []);

    useEffect(() => {
        aliveRef.current = true;
        load();
        const id = setInterval(load, POLL_MS);
        return () => {
            aliveRef.current = false;
            clearInterval(id);
        };
    }, [load]);

    useEffect(() => {
        let alive = true;
        fetchAgentMeta().then((m) => { if (alive) setMeta(m); }).catch(() => {});
        return () => { alive = false; };
    }, []);

    const onUpdated = useCallback((item) => {
        setSnap((s) => ({ ...s, queue: s.queue.map((i) => (i.id === item.id ? { ...i, ...item } : i)) }));
    }, []);
    const openAsset = useCallback((t) => setAsset(t), []);
    const summary = snap.overview?.global?.summary;
    const initialized = useMemo(() => Boolean(snap.overview?.epoch), [snap.overview]);

    return (
        <TooltipProvider delayDuration={150}>
            <div data-testid="agent-monitor-page">
                <PageHeader
                    kicker="Elfo DSS v2 · supporto decisionale · portafogli simulati"
                    title="Agent"
                    accent="Monitor"
                    description={`Sei portafogli SIMULATI (C, A, B, A0, X, H) gestiti da un daemon separato su un universo di ${meta?.universe?.n ?? "—"} titoli: le proposte dell'Elfo, le uscite, la sentinella intraday e la coda di revisione. Sola lettura, aggiornata ogni 60 s.`}
                />
                <p className="mb-3 border border-[#FFB020]/30 bg-[#FFB020]/[0.05] px-3 py-2 text-[11px] font-mono text-[#FFB020]/90"
                    data-testid="agent-disclaimer">
                    {DISCLAIMER}
                </p>
                <StatusBar overview={snap.overview} meta={meta} error={error} updatedAt={updatedAt}
                    onRefresh={load} onExplain={() => setExplainOpen(true)} />
                {error ? <div className="mb-4"><ErrorBlock error={error} testId="agent-error" /></div> : null}
                {!loading && !error && !initialized ? (
                    <div data-testid="agent-uninitialized"
                        className="mb-4 border border-[#FFB020]/40 px-4 py-3 text-[11px] font-mono text-[#FFB020]/90">
                        Nessuna epoca v2 aperta: il ledger v2 non contiene ancora cicli.
                    </div>
                ) : null}
                <div className="grid gap-4 lg:grid-cols-3 mb-4">
                    <GlobalRegimeCard overview={snap.overview} meta={meta} />
                    <BooksPanel overview={snap.overview} nav={snap.nav} meta={meta} onHalted={load} />
                    <PulsePanel overview={snap.overview} pulse={snap.pulse} meta={meta} onOpenAsset={openAsset} />
                </div>
                <div className="grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
                    <ReviewQueue items={snap.queue} meta={meta} onOpenAsset={openAsset} onUpdated={onUpdated}
                        showClosed={showClosed} onToggleClosed={() => setShowClosed((v) => !v)} />
                    <UniverseTable universe={snap.universe} meta={meta} onOpenAsset={openAsset} />
                </div>
                <Advanced overview={snap.overview} meta={meta} />
                <Panel testId="agent-footer" title="Nota" subtitle="">
                    <p className="text-[10px] font-mono text-slate-500">{DISCLAIMER}</p>
                </Panel>
                <AssetDrawer ticker={asset} open={Boolean(asset)} meta={meta} summary={summary}
                    onOpenChange={(o) => { if (!o) setAsset(null); }} />
                <ExplainerDrawer open={explainOpen} onOpenChange={setExplainOpen} />
            </div>
        </TooltipProvider>
    );
};

export default AgentMonitorPage;
