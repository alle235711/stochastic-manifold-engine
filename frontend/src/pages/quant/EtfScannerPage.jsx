/**
 * EtfScannerPage — the multi-venue ETF scanner room (/etf-scanner): the
 * SIMULATED pre-close signals with their levels (P_peak, P_entry, P_tp =
 * P_peak·(1−0.5 %), P_sl = P_entry·(1−3 %) on the close), the active universe
 * (~1,000 ETF) and the state of the two scan stages (daily prefilter, then
 * the intraday pre-close check of the candidates only), the Stage-1
 * candidates, the TP_FILLED / SL_HIT / EXPIRED history and the monthly
 * history with its CSV / JSON export. Research only: no order is sent; the
 * disclaimer is fixed. Every ETF that satisfies the filter is listed: nothing
 * is withheld by a backtest verdict.
 *
 * Read-only: every number comes from /api/etf-scanner/* (SQLite mode=ro on
 * the backend). Polling: every 60 s while signals are open, every 5 min
 * otherwise; paused while the tab is hidden and resumed with an immediate
 * load. The venue / sector / outcome filters refetch the lists (the universe
 * only when a filter changes); the monthly ticker switch is local.
 *
 * Sizing: capital, commission per order, round-trip spread and the "only affordable" toggle (persisted in
 * localStorage) are sent to /signals and /candidates, which answer with whole shares, invested amount and the
 * levels net of costs (backend etf_scanner/sizing.py). Inputs are debounced; nothing is recomputed here.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Download, ShieldAlert } from "lucide-react";

import { PageHeader, Panel, StatTile, StatusBadge, toneColor } from "../../components/quant/shared/primitives";
import { CaveatList, SelectControl } from "../../components/quant/shared/controls";
import { ETF_SCANNER as T } from "../../constants/testIds";
import { errorMessage } from "../../hooks/useLatestRequest";
import {
    etfScannerMonthlyCsvUrl, fetchEtfScannerCandidates, fetchEtfScannerMonthly, fetchEtfScannerOutcomes,
    fetchEtfScannerSignals, fetchEtfScannerStatus, fetchEtfScannerUniverse,
} from "../../lib/api";
import {
    DASH, DISCLAIMER_TEXT, VENUE_OPTIONS, candidateRow, dbNotice, excludedCounter, exportCsvText, exportJsonText,
    fmtFracPct, fmtPct, loadSizing, monthlyJsonText, monthlyView, outcomeRow, paramsView, parseSizingDraft,
    pollIntervalMs, sameSizing, saveSizing, scopeArgs, sectorList, sectorOptions, signalRow, sizingArgs, sizingDraft,
    stageView, summaryTiles, universeTile,
} from "../../lib/etfScanner";

const CAVEATS = [
    "Scansione a due stadi: lo stadio 1 (barre giornaliere, una volta al giorno) tiene gli ETF con trend regolare già ≥ 2,5 % sotto il picco delle ultime k sedute; lo stadio 2 controlla in intraday, nella finestra T−25…T−5 minuti dalla chiusura della venue, solo quei candidati.",
    "Lo stadio 1 vede solo le chiusure giornaliere, più — con l'opzione --include-live-bar (attiva di default in scan e loop) — la barra parziale della seduta in corso: trend e picco restano calcolati sulle sole barre chiuse, il prezzo live entra soltanto nel calo (picco − prezzo live) / picco e può solo allargare i candidati. Senza barra live un crollo avvenuto soltanto nella seduta in corso (calo < 2,5 % alla chiusura precedente) non entra tra i candidati di quel giorno; un prezzo live assente, non valido o con orario reale troppo vecchio è scartato (badge «live scaduto» / «live assente»).",
    "Quote e livelli netti: le quote sono intere, N = floor(capitale / prezzo in valuta del capitale); il break-even è (2 × commissione + spread in pb sul controvalore) / controvalore. Lo spread è una costante dichiarata (default 10 pb a/r), non una misura; non sono inclusi slippage oltre lo spread, imposte, dividendi né la variazione del cambio durante la detenzione. Con valuta o cambio mancanti il dimensionamento non è calcolato (mai assunto 1:1); un cambio dall'ultima cache valida è segnalato.",
    "Il trigger è valutato su prezzi provvisori: l'ingresso simulato è il prezzo della finestra pre-chiusura, non l'asta di chiusura.",
    "TP = picco delle k sedute prima del calo × (1 − 0,5 %); SL = ingresso × (1 − 3 %) valutato sulla chiusura (Close ≤ SL, uscita al prezzo di chiusura; il TP resta un ordine limite intraday); scadenza dopo H sedute della venue.",
    "In modalità stop intraday una barra giornaliera che tocca sia TP sia SL è registrata come SL (conservativo) e la colonna ottimistica mostra l'esito alternativo; un gap oltre un livello esce all'apertura. I segnali storici con stop −1 % intraday restano com'erano.",
    "L'etichetta «isolato» / «sistemico» confronta il calo con il benchmark (SWDA.MI per le venue europee, SPY per gli USA) sulle stesse k sedute: è un'etichetta, non un filtro, salvo l'opzione --idiosyncratic-only del runner. Senza benchmark valutabile resta «—».",
    "Nessun blocco passa/non passa da backtest: lo scanner elenca tutti gli ETF che soddisfano il filtro. I parametri operativi (SL 3 % a chiusura, prefiltro 2,5 %) sono candidati in-sample, non validati: lo studio etf_peak_recovery (1728 righe, nessun test passa/non passa) non ha confermato alcuna regola (rendimento medio lordo della regola base +0,19 % UCITS, netto 50 pb negativo).",
    "L'universo è costruito da financedatabase e verificato su Yahoo (storia, volume, barre degeneri); settore, distribuzione e UCITS sono derivati da nome e categoria, quindi euristici. La liquidità minima usa cambi approssimati.",
    "Gli esiti qui sotto sono dati raccolti dopo il 2026-08-01: descrittivi; qualunque inferenza richiede una nuova pre-registrazione.",
];

const OUTCOME_FILTERS = [
    { value: "", label: "Tutti" },
    { value: "TP_FILLED", label: "TP raggiunto" },
    { value: "SL_HIT", label: "Stop" },
    { value: "EXPIRED", label: "Scaduti" },
    { value: "CENSORED", label: "Censurati" },
];

const settled = (r) => (r.status === "fulfilled" ? r.value : null);

const Disclaimer = ({ testId, compact = false }) => (
    <div
        role="note"
        data-testid={testId}
        className={`border border-[#FFB020]/40 bg-[#FFB020]/[0.06] px-4 ${compact ? "py-2" : "py-3"} flex items-start gap-3`}
    >
        <ShieldAlert size={compact ? 14 : 16} className="mt-0.5 shrink-0 text-[#FFB020]" aria-hidden="true" />
        <p className={`${compact ? "text-[10px]" : "text-[11px]"} font-mono text-[#FFB020]/90 leading-relaxed`}>
            {DISCLAIMER_TEXT}
        </p>
    </div>
);

const th = "px-2 py-2 text-left text-[9px] font-mono uppercase tracking-[0.18em] text-slate-500 whitespace-nowrap";
const td = "px-2 py-2 text-[11px] font-mono text-slate-300 whitespace-nowrap";

/** SL ─ entry ─ TP bar: where the entry sits between the two levels. */
const LevelBar = ({ pos }) => (
    <div className="relative h-1.5 w-20 bg-[#1B2335]" aria-hidden="true">
        <div className="absolute inset-y-0 left-0 w-[2px] bg-[#FF4D5E]" />
        <div className="absolute inset-y-0 right-0 w-[2px] bg-[#00E5C0]" />
        {pos === null ? null : (
            <div className="absolute -top-0.5 h-2.5 w-[3px] bg-slate-200" style={{ left: `calc(${(100 * pos).toFixed(1)}% - 1px)` }} />
        )}
    </div>
);

const SIZING_HEADERS = ["Quote", "Controvalore", "TP netto", "+0,5 % netto", "+1,0 % netto", "Break-even",
    "Perdita netta SL"];

/** The seven sizing cells of a row (shares, invested, net TP, net prices, break-even, net loss at SL). */
const SizingCells = ({ z }) => (
    <>
        <td className={td} title={z.tooltip || undefined} data-testid={T.sizingShares}>
            {z.shares}{z.fxCached ? <span className="ml-1 text-[9px]" style={{ color: toneColor("warning") }}>FX cache</span> : null}
        </td>
        <td className={td} title={z.tooltip || undefined}>
            {z.invested}
            {z.utilization !== DASH ? <div className="text-[9px] text-slate-500">{z.utilization} del capitale</div> : null}
        </td>
        <td className={td} style={{ color: toneColor(z.tpTone) }} data-testid={T.sizingTpNet} title={z.tooltip || undefined}>
            {z.tpNet}
        </td>
        <td className={td} title="Prezzo (stessa unità dell'ingresso) a cui il rendimento netto dei costi è +0,5 %">{z.net05}</td>
        <td className={td} title="Prezzo (stessa unità dell'ingresso) a cui il rendimento netto dei costi è +1,0 %">{z.net10}</td>
        <td className={td}>{z.breakeven}</td>
        <td className={td} style={{ color: z.slNet === DASH ? undefined : toneColor("negative") }}>{z.slNet}</td>
    </>
);

const Badge = ({ children, tone, title, testId }) => (
    <span
        data-testid={testId}
        title={title || undefined}
        className="ml-1.5 px-1.5 py-px text-[8px] font-mono uppercase tracking-wider border"
        style={{ color: toneColor(tone), borderColor: toneColor(tone) }}
    >
        {children}
    </span>
);

const NotAffordableBadge = ({ z }) => (z.notAffordable ? (
    <Badge tone="warning" title={z.tooltip} testId={T.notAffordable}>non acquistabile</Badge>
) : null);

const ExcludedCounter = ({ block, affordableOnly }) => {
    const c = excludedCounter(block, affordableOnly);
    if (!c) return null;
    return (
        <p data-testid={T.excluded} className="mb-3 text-[10px] font-mono text-slate-400">
            Solo acquistabili: {c.total} escluse — prezzo &gt; capitale {c.priceGtCapital} · valuta/FX mancante {c.missing}
        </p>
    );
};

/** Client-side download of the loaded rows (what the table shows, sizing columns included). */
function download(name, text, mime) {
    const blob = new Blob([text], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
}

const btnCls = "inline-flex items-center gap-1.5 px-2.5 py-1 border border-[#2A3550] text-[10px] font-mono uppercase tracking-wider text-slate-300 hover:border-[#00E5C0] hover:text-[#00E5C0] disabled:opacity-40";

const ExportButtons = ({ rows, kind }) => (
    <div className="flex items-center gap-2">
        <button type="button" className={btnCls} disabled={!rows?.length} data-testid={`${T.exportCsv}-${kind}`}
            onClick={() => download(`etf_${kind}_sizing.csv`, exportCsvText(rows, kind), "text/csv")}>
            <Download size={12} aria-hidden="true" /> CSV
        </button>
        <button type="button" className={btnCls} disabled={!rows?.length} data-testid={`${T.exportJson}-${kind}`}
            onClick={() => download(`etf_${kind}_sizing.json`, exportJsonText(rows, kind), "application/json")}>
            <Download size={12} aria-hidden="true" /> JSON
        </button>
    </div>
);

const inputCls = "w-20 bg-transparent border border-[#2A3550] px-2 py-1 text-[11px] font-mono text-slate-200 focus:border-[#00E5C0] outline-none";

/** Capital / commission / spread inputs (debounced) and the affordable-only toggle. */
const SizingControls = ({ sizing, onChange }) => {
    const [draft, setDraft] = useState(() => sizingDraft(sizing));
    const [errors, setErrors] = useState({});
    const sizingRef = useRef(sizing);
    sizingRef.current = sizing;

    useEffect(() => {
        const timer = setTimeout(() => {
            const parsed = parseSizingDraft({ ...draft, affordableOnly: sizingRef.current.affordableOnly });
            setErrors(parsed.errors);
            if (parsed.valid && !sameSizing(parsed.value, sizingRef.current)) onChange(parsed.value);
        }, 400);
        return () => clearTimeout(timer);
    }, [draft, onChange]);

    const field = (key, label, testId, unit) => (
        <label className="flex items-center gap-2 text-[10px] font-mono uppercase tracking-wider text-slate-500">
            {label}
            <input
                type="text"
                inputMode="decimal"
                className={inputCls}
                value={draft[key]}
                aria-invalid={errors[key] ? "true" : undefined}
                data-testid={testId}
                onChange={(e) => setDraft((d) => ({ ...d, [key]: e.target.value }))}
            />
            <span className="normal-case text-slate-600">{unit}</span>
        </label>
    );
    const msgs = Object.values(errors);
    return (
        <div data-testid={T.sizing} className="mb-6 border border-[#1B2335] px-4 py-3">
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
                {field("capital", "Capitale", T.sizingCapital, "EUR")}
                {field("commission", "Commissione/ordine", T.sizingCommission, "EUR")}
                {field("spreadBps", "Spread", T.sizingSpread, "pb a/r")}
                <label className="flex items-center gap-2 text-[10px] font-mono uppercase tracking-wider text-slate-500">
                    <input
                        type="checkbox"
                        checked={Boolean(sizing.affordableOnly)}
                        data-testid={T.sizingAffordableOnly}
                        onChange={(e) => onChange({ ...sizingRef.current, affordableOnly: e.target.checked })}
                    />
                    Solo acquistabili
                </label>
            </div>
            {msgs.length ? (
                <p data-testid={T.sizingError} className="mt-2 text-[10px] font-mono" style={{ color: toneColor("negative") }}>
                    Valore non valido ({msgs.join(", ")}): resta in uso l'ultimo valido.
                </p>
            ) : null}
            <p className="mt-2 text-[9px] font-mono text-slate-600">
                Quote intere sul capitale; il cambio è quello dell'ultima cache e la sua variazione durante la detenzione non è inclusa.
            </p>
        </div>
    );
};

const ActiveSignals = ({ signals }) => {
    const rows = (signals || []).map(signalRow);
    if (!rows.length) {
        return (
            <p data-testid={T.activeEmpty} className="text-[11px] font-mono text-slate-500">
                Nessun segnale aperto.
            </p>
        );
    }
    return (
        <div className="overflow-x-auto">
            <table data-testid={T.activeTable} className="min-w-full">
                <thead>
                    <tr className="border-b border-[#1B2335]">
                        {["ETF", "Trigger", "Calo k", "Picco", "Ingresso", "TP", "SL", "Guadagno atteso", "Rischio",
                            "R/R", "Livelli", "Stop", "Isolato", "Sedute", "MAE", "Scade", ...SIZING_HEADERS]
                            .map((h) => <th key={h} className={th}>{h}</th>)}
                    </tr>
                </thead>
                <tbody>
                    {rows.map((r) => (
                        <tr key={r.key} data-testid={T.activeRow} className="border-b border-[#1B2335]/60">
                            <td className={td}>
                                <div className="text-slate-100">{r.ticker}<NotAffordableBadge z={r.sizing} /></div>
                                <div className="text-[9px] text-slate-500">{r.venue} · {r.sector}</div>
                            </td>
                            <td className={td}>{r.triggerDate}</td>
                            <td className={td} style={{ color: toneColor("negative") }}>{r.drawdown}</td>
                            <td className={td}>{r.peak}</td>
                            <td className={td}>{r.entry}</td>
                            <td className={td} style={{ color: toneColor("positive") }}>{r.tp}</td>
                            <td className={td} style={{ color: toneColor("negative") }}>{r.sl}</td>
                            <td className={td}>{r.gain}</td>
                            <td className={td}>{r.risk}</td>
                            <td className={td}>{r.rewardRisk}</td>
                            <td className={td}><LevelBar pos={r.entryPos} /></td>
                            <td className={td}>{r.stopPct} · {r.stopMode}</td>
                            <td className={td} style={{ color: toneColor(r.isolated.tone) }} title={r.isolated.detail || undefined}>
                                {r.isolated.label}
                            </td>
                            <td className={td}>{r.barsSeen}</td>
                            <td className={td}>{r.mae}</td>
                            <td className={td} title={r.dataIssue || undefined}>
                                {r.expiresOn}{r.dataIssue ? " ⚠" : ""}
                            </td>
                            <SizingCells z={r.sizing} />
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
};

const OutcomesTable = ({ outcomes }) => {
    const rows = (outcomes || []).map(outcomeRow);
    if (!rows.length) {
        return <p className="text-[11px] font-mono text-slate-500">Nessun esito registrato.</p>;
    }
    return (
        <div className="overflow-x-auto">
            <table data-testid={T.outcomesTable} className="min-w-full">
                <thead>
                    <tr className="border-b border-[#1B2335]">
                        {["ETF", "Trigger", "Esito", "Uscita", "Sedute", "Ingresso", "TP", "SL", "Prezzo uscita",
                            "Rendimento", "Esito ottimistico", "MAE"].map((h) => <th key={h} className={th}>{h}</th>)}
                    </tr>
                </thead>
                <tbody>
                    {rows.map((r) => (
                        <tr key={r.key} data-testid={T.outcomeRow} className="border-b border-[#1B2335]/60">
                            <td className={td}>
                                <div className="text-slate-100">{r.ticker}</div>
                                <div className="text-[9px] text-slate-500">{r.venue}</div>
                            </td>
                            <td className={td}>{r.triggerDate}</td>
                            <td className={td} style={{ color: toneColor(r.tone) }}>
                                {r.label}{r.gap ? " · gap" : ""}{r.ambiguous ? " · ambiguo" : ""}
                            </td>
                            <td className={td}>{r.exitDate}</td>
                            <td className={td}>{r.days}</td>
                            <td className={td}>{r.entry}</td>
                            <td className={td}>{r.tp}</td>
                            <td className={td}>{r.sl}</td>
                            <td className={td}>{r.exit}</td>
                            <td className={td} style={{ color: toneColor(r.retTone) }}>{r.ret}</td>
                            <td className={td}>{r.optimisticLabel ? `${r.optimisticLabel} (${r.retOptimistic})` : DASH}</td>
                            <td className={td}>{r.mae}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
};

const ParamsStrip = ({ scanner }) => (
    <dl data-testid={T.params} className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-3 mb-5">
        {paramsView(scanner).map((p) => (
            <div key={p.key} className="border border-[#1B2335] px-3 py-2">
                <dt className="text-[9px] font-mono uppercase tracking-[0.18em] text-slate-500">{p.label}</dt>
                <dd className="mt-1 text-[11px] font-mono text-slate-200">{p.value}</dd>
            </div>
        ))}
    </dl>
);

const StagesPanel = ({ status }) => {
    const view = stageView(status?.stages);
    const sc = status?.scanner || {};
    return (
        <Panel
            title="Scansione a due stadi"
            subtitle="stadio 1: prefiltro giornaliero su tutto l'universo · stadio 2: controllo intraday pre-chiusura dei soli candidati"
            testId={T.stages}
            className="mb-6"
        >
            <ParamsStrip scanner={sc} />
            {view.stage1.length ? (
                <div className="overflow-x-auto">
                    <table className="min-w-full">
                        <thead>
                            <tr className="border-b border-[#1B2335]">
                                {["Venue", "Seduta target", "Universo", "Caricati", "Candidati", "Errori", "Durata",
                                    "Eseguito (UTC)"].map((h) => <th key={h} className={th}>{h}</th>)}
                            </tr>
                        </thead>
                        <tbody>
                            {view.stage1.map((r) => (
                                <tr key={r.key} data-testid={T.stage1Row} className="border-b border-[#1B2335]/60">
                                    <td className={`${td} text-slate-100`}>{r.venue}</td>
                                    <td className={td}>{r.session}</td>
                                    <td className={td}>{r.universe}</td>
                                    <td className={td}>{r.loaded}</td>
                                    <td className={td} style={{ color: toneColor("info") }}>{r.candidates}</td>
                                    <td className={td} style={{ color: toneColor(r.errorTone) }}>{r.errors}</td>
                                    <td className={td}>{r.duration}</td>
                                    <td className={td}>{r.started}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            ) : (
                <p className="text-[11px] font-mono text-slate-500">
                    Stadio 1 non ancora eseguito: `python -m etf_scanner.runner stage1` (o il loop) lo calcola una volta al giorno.
                </p>
            )}
            <p data-testid={T.stage2} className="mt-4 text-[11px] font-mono text-slate-400">
                {view.stage2
                    ? `Ultimo stadio 2 (${view.stage2.venue}, ${view.stage2.started}): ${view.stage2.candidates} candidati controllati, ${view.stage2.evaluated} valutati, ${view.stage2.signals} segnali, ${view.stage2.errors} errori, ${view.stage2.duration} · universo ${view.stage2.universe}.`
                    : "Nessuna scansione intraday registrata."}
            </p>
        </Panel>
    );
};

const CandidatesPanel = ({ candidates, affordableOnly }) => {
    const rows = (candidates?.candidates || []).map(candidateRow);
    return (
        <Panel
            title="Candidati dello stadio 1"
            subtitle={`${rows.length} ETF con trend regolare già ≥ 2,5 % sotto il picco · l'ultimo run di ciascuna venue`}
            className="mb-6"
            actions={<ExportButtons rows={candidates?.candidates} kind="candidates" />}
        >
            <ExcludedCounter block={candidates?.sizing} affordableOnly={affordableOnly} />
            {rows.length ? (
                <div className="overflow-x-auto max-h-[420px]">
                    <table data-testid={T.candidatesTable} className="min-w-full">
                        <thead>
                            <tr className="border-b border-[#1B2335]">
                                {["ETF", "Seduta target", "Ultima chiusura", "Picco", "Calo", "Pendenza ann.", "R²",
                                    "Base trend", ...SIZING_HEADERS].map((h) => <th key={h} className={th}>{h}</th>)}
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((r) => (
                                <tr key={r.key} data-testid={T.candidateRow} className="border-b border-[#1B2335]/60">
                                    <td className={td}>
                                        <div className="text-slate-100">
                                            {r.ticker}
                                            <NotAffordableBadge z={r.sizing} />
                                            {r.live ? (
                                                <Badge tone={r.live.tone} title={r.live.title} testId={T.liveBadge}>
                                                    {r.live.label}{r.live.volumeMissing ? " · vol. n/d" : ""}
                                                </Badge>
                                            ) : null}
                                        </div>
                                        <div className="text-[9px] text-slate-500">{r.venue} · {r.sector}</div>
                                    </td>
                                    <td className={td}>{r.session}</td>
                                    <td className={td}>{r.last}</td>
                                    <td className={td}>{r.peak}</td>
                                    <td className={td} style={{ color: toneColor("negative") }}>{r.drawdown}</td>
                                    <td className={td}>{r.slope}</td>
                                    <td className={td}>{r.r2}</td>
                                    <td className={td}>{r.basis}</td>
                                    <SizingCells z={r.sizing} />
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            ) : (
                <p data-testid={T.candidatesEmpty} className="text-[11px] font-mono text-slate-500">
                    Nessun candidato: nessun ETF dell'universo ha un trend regolare e un calo ≥ 2,5 % dal picco all'ultima chiusura.
                </p>
            )}
        </Panel>
    );
};

const MonthlyPanel = ({ monthly }) => {
    const [ticker, setTicker] = useState(null);
    const view = useMemo(() => monthlyView(monthly?.rows, ticker), [monthly, ticker]);
    const downloadJson = useCallback(() => {
        const blob = new Blob([monthlyJsonText(monthly?.rows)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "etf_monthly_history.json";
        a.click();
        URL.revokeObjectURL(url);
    }, [monthly]);
    const btn = "inline-flex items-center gap-1.5 px-2.5 py-1 border border-[#2A3550] text-[10px] font-mono uppercase tracking-wider text-slate-300 hover:border-[#00E5C0] hover:text-[#00E5C0]";
    return (
        <Panel
            title="Storico mensile"
            subtitle={`${view.tickers.length} ETF · ${monthly?.n ?? 0} mesi registrati`}
            testId={T.monthly}
            actions={(
                <div className="flex items-center gap-2">
                    {view.tickers.length ? (
                        <SelectControl
                            label="ETF"
                            value={view.ticker || ""}
                            options={view.tickers.map((t) => ({ value: t, label: t }))}
                            onChange={setTicker}
                            testId={T.monthlyTicker}
                        />
                    ) : null}
                    <a className={btn} href={etfScannerMonthlyCsvUrl()} download data-testid={T.monthlyCsv}>
                        <Download size={12} aria-hidden="true" /> CSV
                    </a>
                    <button type="button" className={btn} onClick={downloadJson} data-testid={T.monthlyJson}
                        disabled={!monthly?.rows?.length}>
                        <Download size={12} aria-hidden="true" /> JSON
                    </button>
                </div>
            )}
        >
            {view.rows.length ? (
                <div className="overflow-x-auto max-h-[420px]">
                    <table className="min-w-full">
                        <thead>
                            <tr className="border-b border-[#1B2335]">
                                {["Mese", "Chiusura (adj)", "Rendimento", "Max drawdown", "Trend R²", "Pendenza ann.",
                                    "Sedute", "Completo"].map((h) => <th key={h} className={th}>{h}</th>)}
                            </tr>
                        </thead>
                        <tbody>
                            {view.rows.map((r) => (
                                <tr key={r.key} className="border-b border-[#1B2335]/60">
                                    <td className={td}>{r.month}</td>
                                    <td className={td}>{r.close}</td>
                                    <td className={td} style={{ color: toneColor(r.retTone) }}>{r.ret}</td>
                                    <td className={td}>{r.maxDd}</td>
                                    <td className={td}>{r.r2}</td>
                                    <td className={td}>{r.slope}</td>
                                    <td className={td}>{r.sessions}</td>
                                    <td className={td}>{r.complete ? "sì" : "in corso"}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            ) : (
                <p className="text-[11px] font-mono text-slate-500">
                    Nessuno storico mensile: `python -m etf_scanner.runner monthly` lo compila.
                </p>
            )}
        </Panel>
    );
};

const UniversePanel = ({ universe, active }) => {
    if (!universe && !active) return null;
    const sectors = sectorList(active?.by_sector || universe?.by_sector);
    const venues = Object.entries(active?.by_venue || universe?.by_venue || {});
    const lev = (universe?.dropped || []).filter((d) => d.reason === "leveraged_or_inverse").map((d) => d.ticker);
    const shown = universe ? `${universe.n_shown ?? universe.n_funds} mostrati su ${universe.n_funds} fondi` : null;
    return (
        <Panel
            title="Universo"
            subtitle={`${active?.size ?? universe?.n_funds ?? 0} quotazioni attive${active?.file ? ` · ${active.file}` : ""}${shown ? ` · ${shown}` : ""} (dedup ISIN, senza leva/inversi)`}
            testId={T.universe}
        >
            <div className="flex flex-wrap gap-2 mb-3">
                {venues.map(([v, n]) => (
                    <span key={v} className="px-2 py-0.5 border border-[#2A3550] text-[10px] font-mono text-slate-300">
                        {v} · {n}
                    </span>
                ))}
            </div>
            <div className="flex flex-wrap gap-2 mb-3">
                {sectors.map((s) => (
                    <span key={s.sector} className="px-2 py-0.5 border border-[#1B2335] text-[10px] font-mono text-slate-400">
                        {s.sector} · {s.n}
                    </span>
                ))}
            </div>
            <p className="text-[10px] font-mono text-slate-500">
                Esclusi per leva o inversione: {lev.length ? lev.join(", ") : DASH}. L'universo ampio è costruito
                con `python -m etf_scanner.runner build-universe`, che verifica su Yahoo storia e volumi; il tipo di
                quotazione del catalogo manuale è verificato dal runner, non qui.
            </p>
        </Panel>
    );
};

const EtfScannerPage = () => {
    const [snap, setSnap] = useState({
        status: null, signals: null, candidates: null, outcomes: null, monthly: null,
    });
    const [universe, setUniverse] = useState(null);
    const [error, setError] = useState(null);
    const [filter, setFilter] = useState("");
    const [venue, setVenue] = useState("");
    const [sector, setSector] = useState("");
    const [sizing, setSizing] = useState(() => loadSizing());
    const [hidden, setHidden] = useState(() => (typeof document !== "undefined" ? Boolean(document.hidden) : false));
    const activeRef = useRef(0);
    const aliveRef = useRef(true);
    const seqRef = useRef(0);

    const load = useCallback(async () => {
        const seq = ++seqRef.current;
        try {
            const status = await fetchEtfScannerStatus();
            const scope = scopeArgs(venue, sector);
            const sz = sizingArgs(sizing);
            const [signals, candidates, outcomes, monthly] = (await Promise.allSettled([
                fetchEtfScannerSignals({ limit: 200, ...scope, sizing: sz }),
                fetchEtfScannerCandidates({ limit: 200, ...scope, sizing: sz }),
                fetchEtfScannerOutcomes({ state: filter || undefined, limit: 200, ...scope }),
                fetchEtfScannerMonthly({}),
            ])).map(settled);
            if (!aliveRef.current || seq !== seqRef.current) return;
            activeRef.current = signals?.n || 0;
            setSnap({ status, signals, candidates, outcomes, monthly });
            setError(null);
        } catch (err) {
            if (!aliveRef.current || seq !== seqRef.current) return;
            setError(errorMessage(err));
        }
    }, [filter, venue, sector, sizing]);

    useEffect(() => { saveSizing(sizing); }, [sizing]);

    useEffect(() => {
        aliveRef.current = true;
        return () => { aliveRef.current = false; };
    }, []);

    // the universe (up to ~1,100 funds) is fetched once and again only when a venue / sector filter changes
    useEffect(() => {
        let cancelled = false;
        (async () => {
            let u = null;
            try {
                u = (await fetchEtfScannerUniverse(scopeArgs(venue, sector))) ?? null;
            } catch (err) {                    // the universe panel is secondary: the rest of the page stands
                u = null;
            }
            if (!cancelled && aliveRef.current) setUniverse(u);
        })();
        return () => { cancelled = true; };
    }, [venue, sector]);

    useEffect(() => {
        const onVisibility = () => setHidden(Boolean(document.hidden));
        document.addEventListener("visibilitychange", onVisibility);
        return () => document.removeEventListener("visibilitychange", onVisibility);
    }, []);

    // polling chain: immediate load, then every pollIntervalMs(open signals); nothing while the tab is hidden
    useEffect(() => {
        if (hidden) return undefined;
        let cancelled = false;
        let timer = null;
        const tick = async () => {
            await load();
            if (cancelled) return;
            timer = setTimeout(tick, pollIntervalMs(activeRef.current));
        };
        tick();
        return () => {
            cancelled = true;
            if (timer) clearTimeout(timer);
        };
    }, [hidden, load]);

    const { status, signals, candidates, outcomes, monthly } = snap;
    const counts = status?.counts || {};
    const sc = status?.scanner || {};
    const notice = dbNotice(status?.db);
    const uTile = universeTile(status?.universe);
    const stopPct = sc.stop_pct ?? sc.sl_pct ?? 0.03;

    return (
        <div data-testid={T.page}>
            <PageHeader
                kicker="Segnali simulati · Ricerca"
                title="ETF Scanner"
                accent="multi-venue"
                description="Cali di almeno il 4 % in k sedute rilevati prima della chiusura su XETRA, Borsa Italiana, LSE, Euronext e NYSE/NASDAQ (~1.000 ETF: prefiltro giornaliero, poi controllo intraday dei soli candidati), con uscita al picco pre-crollo −0,5 % o allo stop −3 % sulla chiusura. Tutti gli ETF che soddisfano il filtro sono segnalati. Nessun ordine viene inviato."
                actions={(
                    <div className="flex items-center gap-2">
                        <StatusBadge status="beta" />
                        <span className="px-2 py-0.5 text-[9px] font-mono uppercase tracking-[0.2em] border border-[#FFB020]/50 text-[#FFB020]">PAPER</span>
                    </div>
                )}
            />

            <div className="mb-6"><Disclaimer testId={T.disclaimer} /></div>

            {error ? (
                <div data-testid={T.error} className="mb-6 border border-[#FF4D5E]/40 bg-[#FF4D5E]/[0.06] px-4 py-3 text-[11px] font-mono text-[#FF4D5E]">
                    {String(error)}
                </div>
            ) : null}
            {notice ? (
                <div data-testid={T.dbNotice} className="mb-6 border border-[#4F8BFF]/40 bg-[#4F8BFF]/[0.06] px-4 py-3 text-[11px] font-mono text-[#4F8BFF]">
                    {notice}
                </div>
            ) : null}

            <div className="mb-6 flex flex-wrap items-center gap-4">
                <SelectControl label="Venue" value={venue} options={VENUE_OPTIONS} onChange={setVenue}
                    testId={T.venueFilter} />
                <SelectControl label="Settore" value={sector} options={sectorOptions(status?.universe?.by_sector)}
                    onChange={setSector} testId={T.sectorFilter} />
            </div>

            <SizingControls sizing={sizing} onChange={setSizing} />

            <div data-testid={T.statusTiles} className="grid grid-cols-2 lg:grid-cols-6 gap-4 mb-6">
                <StatTile label="Universo attivo" value={uTile.value} sub={uTile.sub} tone={uTile.tone}
                    testId={T.universeTile} />
                <StatTile label="Segnali aperti" value={String(counts.PRE_CLOSE_TRIGGERED ?? 0)}
                    sub={`ultimo trigger ${status?.last_trigger_date || DASH}`} tone="info" />
                <StatTile label="TP raggiunto" value={String(counts.TP_FILLED ?? 0)} sub="dal vivo" tone="positive" />
                <StatTile label="Stop" value={String(counts.SL_HIT ?? 0)} sub="dal vivo" tone="negative" />
                <StatTile label="Scaduti / censurati" value={`${counts.EXPIRED ?? 0} / ${counts.CENSORED ?? 0}`}
                    sub={`H = ${sc.h_max ?? DASH} sedute`} tone="warning" />
                <StatTile label="Storico mensile" value={String(status?.monthly?.tickers ?? 0)}
                    sub={`ETF · ultimo mese ${status?.monthly?.last_month || DASH}`} tone="neutral" />
            </div>

            <StagesPanel status={status} />

            <Panel
                title="Segnali attivi"
                subtitle={`calo ≥ ${fmtPct(100 * (sc.threshold ?? 0.04), 1)} in k = ${sc.k ?? 3} sedute · TP = picco × (1 − ${fmtPct(100 * (sc.tp_gap ?? 0.005), 1)}) · SL = ingresso × (1 − ${fmtPct(100 * stopPct, 1)}) · stop ${sc.stop_mode === "intrabar" ? "intraday" : "sulla chiusura"}`}
                className="mb-6"
                actions={<ExportButtons rows={signals?.signals} kind="signals" />}
            >
                <ExcludedCounter block={signals?.sizing} affordableOnly={sizing.affordableOnly} />
                <ActiveSignals signals={signals?.signals} />
            </Panel>

            <CandidatesPanel candidates={candidates} affordableOnly={sizing.affordableOnly} />

            <Panel
                title="Esiti"
                subtitle="TP_FILLED · SL_HIT · EXPIRED · CENSORED (descrittivi)"
                className="mb-6"
                actions={(
                    <SelectControl label="Filtro" value={filter} options={OUTCOME_FILTERS} onChange={setFilter}
                        testId={T.outcomeFilter} />
                )}
            >
                <div data-testid={T.summary} className="grid grid-cols-2 lg:grid-cols-5 gap-4 mb-5">
                    {summaryTiles(outcomes?.summary).map((t) => (
                        <StatTile key={t.key} label={t.label} value={t.value} sub={t.sub} tone={t.tone} />
                    ))}
                </div>
                <OutcomesTable outcomes={outcomes?.outcomes} />
                {outcomes?.summary?.note ? (
                    <p className="mt-3 text-[10px] font-mono text-slate-500">
                        {outcomes.summary.note}. Rendimento medio conservativo {fmtFracPct(outcomes.summary.mean_ret)},
                        con le barre ambigue risolte a favore del TP {fmtFracPct(outcomes.summary.mean_ret_optimistic)}.
                    </p>
                ) : null}
            </Panel>

            <div className="mb-6"><MonthlyPanel monthly={monthly} /></div>
            <div className="mb-6"><UniversePanel universe={universe} active={status?.universe} /></div>

            <div className="mb-3"><Disclaimer testId={T.disclaimerBottom} compact /></div>

            <Panel title="Ipotesi e avvertenze" testId={T.caveats}>
                <CaveatList caveats={CAVEATS} />
            </Panel>
        </div>
    );
};

export default EtfScannerPage;
