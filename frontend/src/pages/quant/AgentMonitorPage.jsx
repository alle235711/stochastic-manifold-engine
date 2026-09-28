/**
 * AgentMonitorPage — read-only monitor of the Execution Agent "Elfo".
 *
 * The daemon (a separate process, python -m agent.daemon) manages three
 * SIMULATED books: C = inverse-vol core, A = core + deterministic tilt and
 * risk, B = A modulated by a local LLM under a deterministic Risk Gate. This
 * page polls /api/agent/* every 60 s; the one action is halting a book, which
 * needs the word HALT typed by hand. Re-arming a book is CLI only.
 *
 * Polling hygiene: one interval per mount, cleared on unmount; every response
 * is dropped if the page has unmounted or a newer request has started.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { OctagonX, RefreshCw } from "lucide-react";
import {
    ResponsiveContainer,
    LineChart,
    Line,
    XAxis,
    YAxis,
    CartesianGrid,
    Tooltip,
    ReferenceLine,
} from "recharts";

import { PageHeader, Panel, StatTile, StatusBadge, Legend, PALETTE, toneColor }
    from "../../components/quant/shared/primitives";
import { ErrorBlock } from "../../components/quant/predict/PredictShared";
import { axisCommon, tooltipStyle, gridStroke } from "../../components/quant/shared/chartTheme";
import { SafeChart } from "../../components/quant/shared/ChartErrorBoundary";
import {
    AlertDialog,
    AlertDialogTrigger,
    AlertDialogContent,
    AlertDialogHeader,
    AlertDialogFooter,
    AlertDialogTitle,
    AlertDialogDescription,
    AlertDialogCancel,
} from "../../components/ui/alert-dialog";
import { Input } from "../../components/ui/input";
import {
    fetchAgentStatus,
    fetchAgentBooks,
    fetchAgentNav,
    fetchAgentDecisions,
    fetchAgentLlmCalls,
    postAgentHalt,
} from "../../lib/api";
import {
    BOOKS,
    BOOK_META,
    POLL_MS,
    HALT_WORD,
    isHaltConfirmed,
    heartbeatState,
    formatAge,
    normalizedNav,
    latestCycle,
    bookCards,
    telemetryRows,
    telemetryStats,
} from "../../lib/agentMonitor";

const DECISIONS_LIMIT = 100;   // ≥ one full cycle (16 tickers × 3 books)
const CALLS_LIMIT = 10;

const EMPTY = { status: null, books: [], nav: {}, decisions: [], calls: [] };

const num = (v) => (v == null || !Number.isFinite(Number(v)) ? null : Number(v));
const fmtPct = (v, d = 2) => (num(v) == null ? "—" : `${(Number(v) * 100).toFixed(d)}%`);
const fmtSignedPct = (v, d = 2) => {
    if (num(v) == null) return "—";
    const x = Number(v) * 100;
    return `${x >= 0 ? "+" : ""}${x.toFixed(d)}%`;
};
const fmtUsd = (v) => (num(v) == null ? "—"
    : `$${Number(v).toLocaleString("en-US", { maximumFractionDigits: 0 })}`);
const fmtNum = (v, d = 2) => (num(v) == null ? "—" : Number(v).toFixed(d));
const shortHash = (h, n = 10) => (h ? String(h).slice(0, n) : "—");

const STANCE_COLOR = {
    ADD: PALETTE.accent,
    ACCEPT: PALETTE.text,
    HOLD: PALETTE.muted,
    REDUCE: PALETTE.warn,
    EXIT: PALETTE.danger,
};

const HEARTBEAT_LABEL = { alive: "vivo", late: "in ritardo", stale: "fermo", absent: "assente" };

/** Halt one book: a Radix alert dialog that requires HALT typed by hand. */
function HaltDialog({ book, disabled, onHalted }) {
    const [open, setOpen] = useState(false);
    const [text, setText] = useState("");
    const [busy, setBusy] = useState(false);
    const [err, setErr] = useState(null);
    const alive = useRef(false);

    useEffect(() => {
        alive.current = true;
        return () => {
            alive.current = false;
        };
    }, []);

    const onOpenChange = (next) => {
        if (busy) return;
        setOpen(next);
        if (!next) {
            setText("");
            setErr(null);
        }
    };

    const confirmed = isHaltConfirmed(text);

    const submit = async (e) => {
        e.preventDefault();
        if (!confirmed || busy) return;
        setBusy(true);
        setErr(null);
        try {
            await postAgentHalt(book, text);
            if (!alive.current) return;
            toast.success(`Book ${book} in HALT`, {
                description: `Riarmo solo da CLI: python -m agent.daemon --rearm ${book}`,
            });
            setOpen(false);
            setText("");
            onHalted?.();
        } catch (error) {
            if (alive.current) {
                setErr(error?.response?.data?.detail || error?.message || "Halt non riuscito");
            }
        } finally {
            if (alive.current) setBusy(false);
        }
    };

    const block = (e) => e.preventDefault();   // typed by hand: no paste, no drop

    return (
        <AlertDialog open={open} onOpenChange={onOpenChange}>
            <AlertDialogTrigger asChild>
                <button
                    type="button"
                    disabled={disabled}
                    data-testid={`agent-halt-open-${book}`}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 text-[10px] font-mono uppercase tracking-[0.2em] border border-[#FF4D5E]/50 text-[#FF4D5E] hover:bg-[#FF4D5E]/10 disabled:opacity-40 disabled:cursor-not-allowed"
                >
                    <OctagonX size={12} /> Halt
                </button>
            </AlertDialogTrigger>
            <AlertDialogContent
                data-testid={`agent-halt-dialog-${book}`}
                className="rounded-none sm:rounded-none border-[#2A3550] bg-[#0A0F1C] text-slate-100 font-mono"
            >
                <form onSubmit={submit} className="grid gap-4">
                    <AlertDialogHeader>
                        <AlertDialogTitle className="text-base font-mono text-[#FF4D5E]">
                            Halt del book {book}
                        </AlertDialogTitle>
                        <AlertDialogDescription className="text-xs font-mono text-slate-400 leading-relaxed">
                            Dal prossimo ciclo il book {book} non opera più e i suoi ordini pendenti
                            vengono annullati. Il riarmo è possibile solo da CLI
                            (python -m agent.daemon --rearm {book}). Per confermare digita {HALT_WORD}.
                        </AlertDialogDescription>
                    </AlertDialogHeader>
                    <Input
                        value={text}
                        onChange={(e) => setText(e.target.value)}
                        onPaste={block}
                        onDrop={block}
                        placeholder={HALT_WORD}
                        autoComplete="off"
                        autoCorrect="off"
                        autoCapitalize="off"
                        spellCheck={false}
                        aria-label={`Digita ${HALT_WORD} per confermare l'halt del book ${book}`}
                        data-testid={`agent-halt-input-${book}`}
                        className="rounded-none border-[#2A3550] bg-[#070B14] font-mono tracking-[0.3em]"
                    />
                    {err ? (
                        <p data-testid={`agent-halt-error-${book}`} className="text-[11px] text-[#FF4D5E]">
                            &gt; {String(err)}
                        </p>
                    ) : null}
                    <AlertDialogFooter>
                        <AlertDialogCancel
                            type="button"
                            disabled={busy}
                            className="rounded-none border-[#2A3550] bg-transparent text-slate-300 font-mono text-xs"
                        >
                            Annulla
                        </AlertDialogCancel>
                        <button
                            type="submit"
                            disabled={!confirmed || busy}
                            data-testid={`agent-halt-confirm-${book}`}
                            className="px-4 py-2 text-xs font-mono uppercase tracking-[0.2em] border border-[#FF4D5E] bg-[#FF4D5E]/15 text-[#FF4D5E] disabled:opacity-40 disabled:cursor-not-allowed"
                        >
                            {busy ? "Invio…" : "Conferma halt"}
                        </button>
                    </AlertDialogFooter>
                </form>
            </AlertDialogContent>
        </AlertDialog>
    );
}

function BookCard({ card, onHalted }) {
    const cyc = card.lastCycle;
    const detail = cyc?.detail || {};
    return (
        <Panel
            testId={`agent-book-${card.book}`}
            title={card.label}
            subtitle={card.sub}
            badge={
                <span
                    data-testid={`agent-book-state-${card.book}`}
                    className="px-2 py-0.5 text-[9px] font-mono uppercase tracking-[0.2em] border"
                    style={{
                        color: card.halted ? PALETTE.danger : PALETTE.accent,
                        borderColor: `${card.halted ? PALETTE.danger : PALETTE.accent}55`,
                    }}
                >
                    {card.halted ? "HALTED" : "ATTIVO"}
                </span>
            }
            actions={<HaltDialog book={card.book} disabled={card.halted} onHalted={onHalted} />}
        >
            <div className="grid grid-cols-2 gap-y-3 gap-x-4 text-[11px] font-mono">
                <div>
                    <div className="text-slate-500 uppercase tracking-[0.2em] text-[9px]">NAV</div>
                    <div className="text-lg text-slate-100">{fmtUsd(card.nav)}</div>
                </div>
                <div>
                    <div className="text-slate-500 uppercase tracking-[0.2em] text-[9px]">dal via</div>
                    <div
                        className="text-lg"
                        style={{ color: card.navNorm == null ? PALETTE.text
                            : card.navNorm >= 1 ? PALETTE.positive : PALETTE.danger }}
                    >
                        {card.navNorm == null ? "—" : fmtSignedPct(card.navNorm - 1)}
                    </div>
                </div>
                <div>
                    <div className="text-slate-500 uppercase tracking-[0.2em] text-[9px]">drawdown</div>
                    <div className="text-slate-200">{fmtPct(card.drawdown)}</div>
                </div>
                <div>
                    <div className="text-slate-500 uppercase tracking-[0.2em] text-[9px]">ultimo ciclo</div>
                    <div className="text-slate-200">
                        {cyc ? `${cyc.as_of} · ${cyc.status}` : "—"}
                    </div>
                </div>
            </div>
            <div className="mt-3 text-[10px] font-mono text-slate-500 space-y-0.5">
                {cyc ? (
                    <div>
                        ordini {detail.orders ?? "—"}
                        {detail.kill_switch ? " · kill switch" : ""}
                        {detail.fallback ? ` · fallback ${detail.fallback}` : ""}
                    </div>
                ) : null}
                {card.halted ? (
                    <div data-testid={`agent-book-halt-reason-${card.book}`} style={{ color: PALETTE.danger }}>
                        motivo: {card.haltReason || "—"} · riarmo solo da CLI
                    </div>
                ) : null}
            </div>
        </Panel>
    );
}

const AgentMonitorPage = () => {
    const [snap, setSnap] = useState(EMPTY);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);
    const [updatedAt, setUpdatedAt] = useState(null);
    const seqRef = useRef(0);
    const aliveRef = useRef(false);

    const load = useCallback(async () => {
        const seq = ++seqRef.current;
        try {
            const [status, books, decisions, calls, ...navs] = await Promise.all([
                fetchAgentStatus(),
                fetchAgentBooks(),
                fetchAgentDecisions(DECISIONS_LIMIT),
                fetchAgentLlmCalls(CALLS_LIMIT),
                ...BOOKS.map((b) => fetchAgentNav(b)),
            ]);
            if (!aliveRef.current || seq !== seqRef.current) return;
            setSnap({
                status,
                books: books || [],
                decisions: decisions || [],
                calls: calls || [],
                nav: Object.fromEntries(BOOKS.map((b, i) => [b, navs[i] || []])),
            });
            setError(null);
            setUpdatedAt(new Date());
        } catch (err) {
            if (!aliveRef.current || seq !== seqRef.current) return;
            setError(err?.response?.data?.detail || err?.message || "Backend non raggiungibile");
        } finally {
            if (aliveRef.current && seq === seqRef.current) setLoading(false);
        }
    }, []);

    // One interval per mount; cleared on unmount (StrictMode-safe: the second
    // mount re-arms aliveRef and gets its own interval).
    useEffect(() => {
        aliveRef.current = true;
        load();
        const id = setInterval(load, POLL_MS);
        return () => {
            aliveRef.current = false;
            clearInterval(id);
        };
    }, [load]);

    const { status } = snap;
    const hb = heartbeatState(status);
    const epoch = status?.epoch;
    const cards = useMemo(() => bookCards(status, snap.books), [status, snap.books]);
    const initial = useMemo(
        () => Object.fromEntries((snap.books || []).map((b) => [b.book, b.initial_nav])),
        [snap.books],
    );
    const navSeries = useMemo(() => normalizedNav(snap.nav, initial), [snap.nav, initial]);
    const cycle = useMemo(() => latestCycle(snap.decisions), [snap.decisions]);
    const tele = useMemo(() => telemetryRows(snap.calls), [snap.calls]);
    const teleStats = useMemo(() => telemetryStats(snap.calls), [snap.calls]);
    const lastCycleAsOf = cards.reduce(
        (m, c) => (c.lastCycle?.as_of && (!m || c.lastCycle.as_of > m) ? c.lastCycle.as_of : m), null);
    const bFallback = status?.books?.B?.last_cycle?.detail?.fallback;

    return (
        <div data-testid="agent-monitor-page">
            <PageHeader
                kicker="Execution Agent · Elfo · paper trading"
                title="Agent"
                accent="Monitor"
                description="Tre portafogli SIMULATI gestiti dal daemon (processo separato): C core inverse-vol, A core con tilt e rischio deterministici, B = A modulato dall'Elfo (LLM locale) sotto un Risk Gate deterministico. Sola lettura, aggiornata ogni 60 s; l'unica azione è l'halt di un book, il riarmo avviene solo da CLI."
                actions={
                    <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge status={error ? "error" : "live"} />
                        <span
                            data-testid="agent-enabled"
                            className="px-2 py-0.5 text-[9px] font-mono uppercase tracking-[0.2em] border"
                            style={{
                                color: status?.enabled ? PALETTE.accent : PALETTE.warn,
                                borderColor: `${status?.enabled ? PALETTE.accent : PALETTE.warn}55`,
                            }}
                        >
                            {status == null ? "—" : status.enabled ? "daemon abilitato" : "daemon disabilitato"}
                        </span>
                        <span className="text-[10px] font-mono text-slate-500" data-testid="agent-updated-at">
                            {updatedAt ? `agg. ${updatedAt.toLocaleTimeString("it-IT")}` : "—"}
                        </span>
                        <button
                            type="button"
                            onClick={load}
                            data-testid="agent-refresh"
                            aria-label="Aggiorna"
                            className="p-1.5 border border-[#1B2335] text-slate-400 hover:text-[#00E5C0] hover:border-[#2A3550]"
                        >
                            <RefreshCw size={14} />
                        </button>
                    </div>
                }
            />

            {error ? (
                <div className="mb-6">
                    <ErrorBlock error={error} testId="agent-error" />
                </div>
            ) : null}

            {!loading && status && !status.initialized ? (
                <div
                    data-testid="agent-uninitialized"
                    className="mb-6 border border-[#FFB020]/40 bg-[#FFB020]/[0.06] px-4 py-3 text-[11px] font-mono text-[#FFB020]/90"
                >
                    Ledger non inizializzato: il daemon non ha ancora eseguito alcun ciclo
                    (backend/data/agent_ledger.db assente).
                </div>
            ) : null}

            <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
                <StatTile
                    testId="agent-heartbeat"
                    label="Heartbeat daemon"
                    value={hb.state === "absent" ? "assente" : formatAge(hb.age)}
                    sub={status?.heartbeat
                        ? `${HEARTBEAT_LABEL[hb.state]} · pid ${status.heartbeat.pid}${status.heartbeat.note ? ` · ${status.heartbeat.note}` : ""}`
                        : "nessun battito registrato"}
                    tone={hb.tone}
                />
                <StatTile
                    testId="agent-epoch"
                    label="Epoca"
                    value={epoch ? shortHash(epoch.epoch_id, 8) : "—"}
                    sub={epoch
                        ? `dal ${epoch.opened_as_of} · ${epoch.compiler_version} · config ${shortHash(epoch.config_hash, 8)}`
                        : "nessuna epoca aperta"}
                    tone="accent"
                />
                <StatTile
                    testId="agent-last-cycle"
                    label="Ultimo ciclo"
                    value={lastCycleAsOf || "—"}
                    sub={cards.map((c) => `${c.book} ${c.lastCycle?.status ?? "—"}`).join(" · ")}
                />
                <StatTile
                    testId="agent-fingerprint"
                    label="Modello (fingerprint)"
                    value={epoch?.model_fingerprint ? shortHash(epoch.model_fingerprint, 12) : "non fissato"}
                    sub={epoch ? `prompt ${shortHash(epoch.prompt_hash, 10)}` : "—"}
                    tone={epoch?.model_fingerprint ? "neutral" : "warning"}
                />
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 mb-6">
                {cards.map((c) => (
                    <BookCard key={c.book} card={c} onHalted={load} />
                ))}
            </div>

            <Panel
                testId="agent-nav-panel"
                title="NAV normalizzato"
                subtitle="NAV / NAV iniziale per book (1 = capitale iniziale)"
                actions={<Legend items={BOOKS.map((b) => ({ label: b, color: BOOK_META[b].color }))} />}
                className="mb-6"
            >
                {navSeries.length ? (
                    <SafeChart minHeight={260} testId="agent-nav-chart-error">
                        <div data-testid="agent-nav-chart" style={{ width: "100%", height: 260 }}>
                            <ResponsiveContainer width="100%" height="100%">
                                <LineChart data={navSeries} margin={{ top: 8, right: 16, left: 0, bottom: 0 }}>
                                    <CartesianGrid stroke={gridStroke} vertical={false} />
                                    <XAxis dataKey="as_of" {...axisCommon} minTickGap={32} />
                                    <YAxis {...axisCommon} domain={["auto", "auto"]} width={56}
                                        tickFormatter={(v) => Number(v).toFixed(3)} />
                                    <Tooltip contentStyle={tooltipStyle}
                                        formatter={(v, name) => [fmtNum(v, 4), `Book ${name}`]} />
                                    <ReferenceLine y={1} stroke={PALETTE.borderStrong} strokeDasharray="4 4" />
                                    {BOOKS.map((b) => (
                                        <Line key={b} type="monotone" dataKey={b} dot={false}
                                            stroke={BOOK_META[b].color} strokeWidth={1.5}
                                            isAnimationActive={false} connectNulls />
                                    ))}
                                </LineChart>
                            </ResponsiveContainer>
                        </div>
                    </SafeChart>
                ) : (
                    <div data-testid="agent-nav-empty" className="text-[11px] font-mono text-slate-500">
                        Nessuno snapshot NAV.
                    </div>
                )}
                {navSeries.length ? (
                    <div data-testid="agent-nav-last" className="mt-3 text-[10px] font-mono text-slate-500">
                        {navSeries[navSeries.length - 1].as_of}:{" "}
                        {BOOKS.map((b) => `${b} ${fmtNum(navSeries[navSeries.length - 1][b], 4)}`).join(" · ")}
                    </div>
                ) : null}
            </Panel>

            <div className="grid grid-cols-1 xl:grid-cols-3 gap-4 mb-6">
                <Panel
                    testId="agent-cycle-panel"
                    title="Ultimo ciclo · decisioni"
                    subtitle={cycle.as_of ? `sessione ${cycle.as_of} · pesi in % del NAV` : "nessuna decisione"}
                    className="xl:col-span-2"
                    bodyClassName="p-0"
                >
                    <div className="overflow-x-auto">
                        <table className="w-full text-[11px] font-mono">
                            <thead>
                                <tr className="text-[9px] uppercase tracking-[0.2em] text-slate-500 border-b border-[#1B2335]">
                                    <th className="text-left px-3 py-2">Ticker</th>
                                    <th className="text-right px-3 py-2">w A</th>
                                    <th className="text-left px-3 py-2">Stance</th>
                                    <th className="text-left px-3 py-2">Motivo · evidenza</th>
                                    <th className="text-right px-3 py-2">w B</th>
                                    <th className="text-right px-3 py-2">finale C</th>
                                    <th className="text-right px-3 py-2">finale A</th>
                                    <th className="text-right px-3 py-2">finale B</th>
                                    <th className="text-left px-3 py-2">Azione B</th>
                                    <th className="text-left px-3 py-2">Vincoli B</th>
                                </tr>
                            </thead>
                            <tbody>
                                {cycle.rows.map((r) => {
                                    const b = r.B || {};
                                    return (
                                        <tr key={r.ticker} data-testid={`agent-cycle-row-${r.ticker}`}
                                            className="border-b border-[#141B2A] text-slate-300">
                                            <td className="px-3 py-1.5 text-slate-100">{r.ticker}</td>
                                            <td className="px-3 py-1.5 text-right">{fmtPct((r.A || r.B || r.C)?.w_a, 1)}</td>
                                            <td className="px-3 py-1.5" style={{ color: STANCE_COLOR[b.stance] || PALETTE.muted }}>
                                                {b.stance || "—"}
                                            </td>
                                            <td className="px-3 py-1.5 text-slate-400">
                                                {b.reason_code || "—"}
                                                {b.evidence?.length ? ` · ${b.evidence.join(", ")}` : ""}
                                            </td>
                                            <td className="px-3 py-1.5 text-right">{fmtPct(b.w_b, 1)}</td>
                                            <td className="px-3 py-1.5 text-right">{fmtPct(r.C?.w_final, 1)}</td>
                                            <td className="px-3 py-1.5 text-right">{fmtPct(r.A?.w_final, 1)}</td>
                                            <td className="px-3 py-1.5 text-right">{fmtPct(b.w_final, 1)}</td>
                                            <td className="px-3 py-1.5">{b.action || "—"}</td>
                                            <td className="px-3 py-1.5 text-slate-500">
                                                {b.binding?.length ? b.binding.join(", ") : "—"}
                                            </td>
                                        </tr>
                                    );
                                })}
                            </tbody>
                        </table>
                        {!cycle.rows.length ? (
                            <div className="px-5 py-4 text-[11px] font-mono text-slate-500">
                                Nessun ciclo registrato.
                            </div>
                        ) : null}
                    </div>
                </Panel>

                <Panel testId="agent-elfo-panel" title="Elfo · sintesi" subtitle={cycle.as_of || "—"}>
                    {cycle.elfo ? (
                        <div className="space-y-3 text-[11px] font-mono">
                            <p data-testid="agent-elfo-summary" className="text-slate-200 leading-relaxed">
                                {cycle.elfo.summary || "—"}
                            </p>
                            {cycle.elfo.global ? (
                                <div data-testid="agent-elfo-global" className="grid grid-cols-2 gap-2 text-slate-400">
                                    <span>regime</span>
                                    <span className="text-slate-100">{cycle.elfo.global.regime ?? "—"}</span>
                                    <span>moltiplicatore gross</span>
                                    <span className="text-slate-100">{fmtNum(cycle.elfo.global.gross_multiplier, 2)}</span>
                                    <span>motivo</span>
                                    <span className="text-slate-100">{cycle.elfo.global.reason_code ?? "—"}</span>
                                    <span>evidenza</span>
                                    <span className="text-slate-100">
                                        {cycle.elfo.global.evidence?.length ? cycle.elfo.global.evidence.join(", ") : "—"}
                                    </span>
                                </div>
                            ) : null}
                        </div>
                    ) : (
                        <p data-testid="agent-elfo-empty" className="text-[11px] font-mono text-slate-500">
                            Nessuna decisione valida dell'Elfo per questo ciclo.
                        </p>
                    )}
                    {bFallback ? (
                        <p data-testid="agent-elfo-fallback" className="mt-3 text-[11px] font-mono" style={{ color: PALETTE.warn }}>
                            Fallback: book B in HOLD ({bFallback}).
                        </p>
                    ) : null}
                </Panel>
            </div>

            <Panel
                testId="agent-telemetry-panel"
                title="Telemetria LLM"
                subtitle={`ultime ${tele.length} chiamate · fingerprint ${teleStats.fingerprint || "—"}`}
                bodyClassName="p-0"
            >
                <div className="grid grid-cols-3 gap-px bg-[#1B2335] border-b border-[#1B2335] text-[11px] font-mono">
                    <div className="bg-[#0E1422] px-5 py-3">
                        <div className="text-[9px] uppercase tracking-[0.2em] text-slate-500">validità 1° tentativo</div>
                        <div data-testid="agent-tele-valid" className="text-slate-100">{fmtPct(teleStats.validFirst, 0)}</div>
                    </div>
                    <div className="bg-[#0E1422] px-5 py-3">
                        <div className="text-[9px] uppercase tracking-[0.2em] text-slate-500">latenza mediana</div>
                        <div data-testid="agent-tele-latency" className="text-slate-100">
                            {teleStats.latencyMedian == null ? "—" : `${fmtNum(teleStats.latencyMedian, 1)} s`}
                        </div>
                    </div>
                    <div className="bg-[#0E1422] px-5 py-3">
                        <div className="text-[9px] uppercase tracking-[0.2em] text-slate-500">latenza max</div>
                        <div className="text-slate-100">
                            {teleStats.latencyMax == null ? "—" : `${fmtNum(teleStats.latencyMax, 1)} s`}
                        </div>
                    </div>
                </div>
                <div className="overflow-x-auto">
                    <table className="w-full text-[11px] font-mono">
                        <thead>
                            <tr className="text-[9px] uppercase tracking-[0.2em] text-slate-500 border-b border-[#1B2335]">
                                <th className="text-left px-3 py-2">Sessione</th>
                                <th className="text-right px-3 py-2">Tent.</th>
                                <th className="text-left px-3 py-2">Valida</th>
                                <th className="text-right px-3 py-2">Latenza</th>
                                <th className="text-right px-3 py-2">Token prompt / output</th>
                                <th className="text-left px-3 py-2">Fine</th>
                                <th className="text-left px-3 py-2">Violazioni</th>
                            </tr>
                        </thead>
                        <tbody>
                            {tele.map((t, i) => (
                                <tr key={t.key} data-testid={`agent-tele-row-${i}`} className="border-b border-[#141B2A] text-slate-300">
                                    <td className="px-3 py-1.5">{t.as_of}</td>
                                    <td className="px-3 py-1.5 text-right">{t.attempt}</td>
                                    <td className="px-3 py-1.5" style={{ color: toneColor(t.valid ? "positive" : "negative") }}>
                                        {t.valid ? "sì" : "no"}
                                    </td>
                                    <td className="px-3 py-1.5 text-right">
                                        {t.latency_s == null ? "—" : `${fmtNum(t.latency_s, 1)} s`}
                                    </td>
                                    <td className="px-3 py-1.5 text-right">
                                        {t.prompt_tokens ?? "—"} / {t.completion_tokens ?? "—"}
                                    </td>
                                    <td className="px-3 py-1.5">{t.finish_reason || "—"}</td>
                                    <td className="px-3 py-1.5 text-slate-500">
                                        {t.violations.length ? t.violations.join("; ") : "—"}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                    {!tele.length ? (
                        <div className="px-5 py-4 text-[11px] font-mono text-slate-500">
                            Nessuna chiamata registrata.
                        </div>
                    ) : null}
                </div>
            </Panel>
        </div>
    );
};

export default AgentMonitorPage;
