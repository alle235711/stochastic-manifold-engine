/**
 * EtfScannerPage — the multi-venue ETF scanner room (/etf-scanner): the
 * SIMULATED pre-close signals with their levels (P_peak, P_entry, P_tp =
 * P_peak·(1−0.5 %), P_sl = P_entry·(1−1 %)), the TP_FILLED / SL_HIT /
 * EXPIRED history and the monthly history with its CSV / JSON export.
 * Research only: no order is sent; the disclaimer is fixed.
 *
 * Read-only: every number comes from /api/etf-scanner/* (SQLite mode=ro on
 * the backend). Polling: every 60 s while signals are open, every 5 min
 * otherwise; paused while the tab is hidden and resumed with an immediate
 * load. The outcome filter refetches the history; the monthly ticker switch
 * is local.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Download, ShieldAlert } from "lucide-react";

import { PageHeader, Panel, StatTile, StatusBadge, toneColor } from "../../components/quant/shared/primitives";
import { CaveatList, SelectControl } from "../../components/quant/shared/controls";
import { ETF_SCANNER as T } from "../../constants/testIds";
import { errorMessage } from "../../hooks/useLatestRequest";
import {
    etfScannerMonthlyCsvUrl, fetchEtfScannerMonthly, fetchEtfScannerOutcomes, fetchEtfScannerSignals,
    fetchEtfScannerStatus, fetchEtfScannerUniverse,
} from "../../lib/api";
import {
    DASH, DISCLAIMER_TEXT, dbNotice, fmtFracPct, fmtPct, monthlyJsonText, monthlyView, outcomeRow,
    pollIntervalMs, sectorList, signalRow, summaryTiles,
} from "../../lib/etfScanner";

const CAVEATS = [
    "Il trigger è valutato su prezzi provvisori nella finestra T−25…T−5 minuti dalla chiusura della venue: l'ingresso simulato è quel prezzo, non l'asta di chiusura.",
    "TP = picco delle k sedute prima del calo × (1 − 0,5 %); SL = ingresso × (1 − 1 %); scadenza dopo H sedute della venue, valutata alla chiusura di quella seduta.",
    "Una barra giornaliera che tocca sia TP sia SL è registrata come SL (conservativo); la colonna ottimistica mostra l'esito alternativo. Un gap oltre un livello esce all'apertura.",
    "Con lo stop sulla chiusura (Close ≤ SL) l'uscita è al prezzo di chiusura; il TP resta un ordine limite intraday.",
    "Lo studio etf_peak_recovery (in-sample, 1728 righe, nessun test passa/non passa) non ha confermato alcuna regola: rendimento medio lordo della regola base +0,19 % UCITS, netto 50 pb negativo.",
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
                            "R/R", "Livelli", "Stop", "Sedute", "MAE", "Scade"].map((h) => <th key={h} className={th}>{h}</th>)}
                    </tr>
                </thead>
                <tbody>
                    {rows.map((r) => (
                        <tr key={r.key} data-testid={T.activeRow} className="border-b border-[#1B2335]/60">
                            <td className={td}>
                                <div className="text-slate-100">{r.ticker}</div>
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
                            <td className={td}>{r.stopMode}</td>
                            <td className={td}>{r.barsSeen}</td>
                            <td className={td}>{r.mae}</td>
                            <td className={td} title={r.dataIssue || undefined}>
                                {r.expiresOn}{r.dataIssue ? " ⚠" : ""}
                            </td>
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

const UniversePanel = ({ universe }) => {
    if (!universe) return null;
    const sectors = sectorList(universe.by_sector);
    const lev = (universe.dropped || []).filter((d) => d.reason === "leveraged_or_inverse").map((d) => d.ticker);
    return (
        <Panel
            title="Universo"
            subtitle={`${universe.n_funds} fondi da ${universe.n_listings} quotazioni (dedup ISIN, senza leva/inversi)`}
            testId={T.universe}
        >
            <div className="flex flex-wrap gap-2 mb-3">
                {sectors.map((s) => (
                    <span key={s.sector} className="px-2 py-0.5 border border-[#1B2335] text-[10px] font-mono text-slate-400">
                        {s.sector} · {s.n}
                    </span>
                ))}
            </div>
            <p className="text-[10px] font-mono text-slate-500">
                Esclusi per leva o inversione: {lev.length ? lev.join(", ") : DASH}. La verifica del tipo di quotazione
                (Yahoo) è fatta dal runner, non qui.
            </p>
        </Panel>
    );
};

const EtfScannerPage = () => {
    const [snap, setSnap] = useState({ status: null, signals: null, outcomes: null, monthly: null, universe: null });
    const [error, setError] = useState(null);
    const [filter, setFilter] = useState("");
    const [hidden, setHidden] = useState(() => (typeof document !== "undefined" ? Boolean(document.hidden) : false));
    const activeRef = useRef(0);
    const aliveRef = useRef(true);
    const seqRef = useRef(0);

    const load = useCallback(async () => {
        const seq = ++seqRef.current;
        try {
            const status = await fetchEtfScannerStatus();
            const [signals, outcomes, monthly, universe] = (await Promise.allSettled([
                fetchEtfScannerSignals({ limit: 200 }),
                fetchEtfScannerOutcomes({ state: filter || undefined, limit: 200 }),
                fetchEtfScannerMonthly({}),
                fetchEtfScannerUniverse(),
            ])).map(settled);
            if (!aliveRef.current || seq !== seqRef.current) return;
            activeRef.current = signals?.n || 0;
            setSnap({ status, signals, outcomes, monthly, universe });
            setError(null);
        } catch (err) {
            if (!aliveRef.current || seq !== seqRef.current) return;
            setError(errorMessage(err));
        }
    }, [filter]);

    useEffect(() => {
        aliveRef.current = true;
        return () => { aliveRef.current = false; };
    }, []);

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

    const { status, signals, outcomes, monthly, universe } = snap;
    const counts = status?.counts || {};
    const sc = status?.scanner || {};
    const notice = dbNotice(status?.db);

    return (
        <div data-testid={T.page}>
            <PageHeader
                kicker="Segnali simulati · Ricerca"
                title="ETF Scanner"
                accent="multi-venue"
                description="Cali di almeno il 4 % in k sedute rilevati prima della chiusura su XETRA, Borsa Italiana, LSE, Euronext e NYSE/NASDAQ, con uscita al picco pre-crollo −0,5 % o allo stop −1 % dall'ingresso. Nessun ordine viene inviato."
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

            <div data-testid={T.statusTiles} className="grid grid-cols-2 lg:grid-cols-5 gap-4 mb-6">
                <StatTile label="Segnali aperti" value={String(counts.PRE_CLOSE_TRIGGERED ?? 0)}
                    sub={`ultimo trigger ${status?.last_trigger_date || DASH}`} tone="info" />
                <StatTile label="TP raggiunto" value={String(counts.TP_FILLED ?? 0)} sub="dal vivo" tone="positive" />
                <StatTile label="Stop" value={String(counts.SL_HIT ?? 0)} sub="dal vivo" tone="negative" />
                <StatTile label="Scaduti / censurati" value={`${counts.EXPIRED ?? 0} / ${counts.CENSORED ?? 0}`}
                    sub={`H = ${sc.h_max ?? DASH} sedute`} tone="warning" />
                <StatTile label="Storico mensile" value={String(status?.monthly?.tickers ?? 0)}
                    sub={`ETF · ultimo mese ${status?.monthly?.last_month || DASH}`} tone="neutral" />
            </div>

            <Panel
                title="Segnali attivi"
                subtitle={`calo ≥ ${fmtPct(100 * (sc.threshold ?? 0.04), 1)} in k = ${sc.k ?? 3} sedute · TP = picco × (1 − ${fmtPct(100 * (sc.tp_gap ?? 0.005), 1)}) · SL = ingresso × (1 − ${fmtPct(100 * (sc.sl_pct ?? 0.01), 1)}) · stop ${sc.stop_mode === "close" ? "sulla chiusura" : "intraday"}`}
                className="mb-6"
            >
                <ActiveSignals signals={signals?.signals} />
            </Panel>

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
            <div className="mb-6"><UniversePanel universe={universe} /></div>

            <div className="mb-3"><Disclaimer testId={T.disclaimerBottom} compact /></div>

            <Panel title="Ipotesi e avvertenze" testId={T.caveats}>
                <CaveatList caveats={CAVEATS} />
            </Panel>
        </div>
    );
};

export default EtfScannerPage;
