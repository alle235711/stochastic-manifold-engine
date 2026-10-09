/**
 * IntradaySniperPage — control panel of the Intraday Sniper runner and its
 * SIMULATED signals (Entry / TP / SL) with their null probabilities and the
 * forward statistics against the null. Research only: no order is sent,
 * the books and the signals are simulated, and the disclaimer is fixed.
 *
 * Polling: every 15 s with the Sniper on, every 60 s when off; paused while
 * the tab is hidden (visibilitychange) and resumed with an immediate load.
 */

import React, { useCallback, useEffect, useRef, useState } from "react";

import { PageHeader, Panel, StatusBadge } from "../../components/quant/shared/primitives";
import { CaveatList } from "../../components/quant/shared/controls";
import AcademicDisclaimer from "../../components/sniper/AcademicDisclaimer";
import SniperControlPanel from "../../components/sniper/SniperControlPanel";
import OpenSignalCard from "../../components/sniper/OpenSignalCard";
import SignalsTable from "../../components/sniper/SignalsTable";
import SniperStatsPanel from "../../components/sniper/SniperStatsPanel";
import SniperChart from "../../components/sniper/SniperChart";
import { useTicker } from "../../context/TickerContext";
import { errorMessage } from "../../hooks/useLatestRequest";
import {
    activateSniper, deactivateSniper, fetchSniperBars, fetchSniperSignals, fetchSniperStats,
    fetchSniperStatus,
} from "../../lib/api";
import { normalizeTicker, pollIntervalMs } from "../../lib/sniper";

const CAVEATS = [
    "Le regole di direzione (breakout_z, reversion_z, s0_filter) e la soglia z* = 2 sono ipotesi dichiarate, non calibrate né validate.",
    "Fill simulato all'Open della barra k+1 ± metà spread: il prezzo precede di grace minuti l'istante della decisione (latenza nulla, ipotesi ottimistica).",
    "Spread Corwin–Schultz congelato sulle sedute di taratura dello Sniper; commissione dal modello dei costi (EUR × EURUSD).",
    "TP e SL nella stessa barra: esito 'ambiguo', risolto come SL (conservativo); gap oltre una barriera: uscita all'Open, non alla barriera.",
    "Barre da 1 minuto per la risoluzione solo quando coprono la finestra (Yahoo le conserva per 7 giorni); altrimenti barre dell'intervallo.",
    "Mai posizioni overnight: uscita a tempo alla chiusura della barra k+H, con H ≤ barre residue della seduta; nessun segnale nelle mezze giornate.",
];

const settled = (r) => (r.status === "fulfilled" ? r.value : null);

const IntradaySniperPage = () => {
    const { symbol } = useTicker();
    const [snap, setSnap] = useState({ status: null, signals: null, stats: null, bars: null });
    const [error, setError] = useState(null);
    const [busy, setBusy] = useState(false);
    const [hidden, setHidden] = useState(() => (typeof document !== "undefined" ? Boolean(document.hidden) : false));
    const [kick, setKick] = useState(0);
    const stateRef = useRef("off");
    const aliveRef = useRef(true);
    const seqRef = useRef(0);

    const load = useCallback(async () => {
        const seq = ++seqRef.current;
        try {
            const status = await fetchSniperStatus();
            const ticker = status?.ticker || undefined;
            const interval = status?.interval || undefined;
            const [signals, stats, bars] = (await Promise.allSettled([
                fetchSniperSignals({ ticker, limit: 100 }),
                fetchSniperStats({ ticker, interval }),
                fetchSniperBars({ ticker, interval }),
            ])).map(settled);
            if (!aliveRef.current || seq !== seqRef.current) return;
            stateRef.current = status?.state || "off";
            setSnap({ status, signals, stats, bars });
            setError(null);
        } catch (err) {
            if (!aliveRef.current || seq !== seqRef.current) return;
            setError(errorMessage(err));
        }
    }, []);

    useEffect(() => {
        aliveRef.current = true;
        return () => { aliveRef.current = false; };
    }, []);

    useEffect(() => {
        const onVisibility = () => setHidden(Boolean(document.hidden));
        document.addEventListener("visibilitychange", onVisibility);
        return () => document.removeEventListener("visibilitychange", onVisibility);
    }, []);

    // polling chain: immediate load, then every pollIntervalMs(state);
    // nothing runs while the tab is hidden
    useEffect(() => {
        if (hidden) return undefined;
        let cancelled = false;
        let timer = null;
        const tick = async () => {
            await load();
            if (cancelled) return;
            timer = setTimeout(tick, pollIntervalMs(stateRef.current));
        };
        tick();
        return () => {
            cancelled = true;
            if (timer) clearTimeout(timer);
        };
    }, [hidden, load, kick]);

    const onActivate = useCallback(async (ticker, interval, replace) => {
        setBusy(true);
        try {
            await activateSniper(ticker, interval, Boolean(replace));
            setError(null);
        } catch (err) {
            setError(errorMessage(err));
        } finally {
            setBusy(false);
            setKick((k) => k + 1);
        }
    }, []);

    const onDeactivate = useCallback(async () => {
        setBusy(true);
        try {
            await deactivateSniper();
            setError(null);
        } catch (err) {
            setError(errorMessage(err));
        } finally {
            setBusy(false);
            setKick((k) => k + 1);
        }
    }, []);

    const { status, signals, stats, bars } = snap;

    return (
        <div data-testid="sniper-page">
            <PageHeader
                kicker="Esecuzione simulata · Ricerca"
                title="Intraday"
                accent="Sniper"
                description="Segnali simulati con livelli Entry / TP / SL su barre intraday chiuse, confrontati con le probabilità sotto l'ipotesi nulla di martingala. Nessun ordine viene inviato."
                actions={(
                    <div className="flex items-center gap-2">
                        <StatusBadge status="beta" />
                        <span className="px-2 py-0.5 text-[9px] font-mono uppercase tracking-[0.2em] border border-[#FFB020]/50 text-[#FFB020]">PAPER</span>
                    </div>
                )}
            />

            <div className="mb-6"><AcademicDisclaimer /></div>

            {error ? (
                <div data-testid="sniper-error" className="mb-6 border border-[#FF4D5E]/40 bg-[#FF4D5E]/[0.06] px-4 py-3 text-[11px] font-mono text-[#FF4D5E]">
                    {String(error)}
                </div>
            ) : null}

            <div className="mb-6">
                <SniperControlPanel
                    key={status ? "ready" : "loading"}
                    status={status}
                    defaultTicker={normalizeTicker(symbol || "AAPL")}
                    busy={busy}
                    onActivate={onActivate}
                    onDeactivate={onDeactivate}
                />
            </div>

            <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 mb-6">
                <OpenSignalCard signal={signals?.open || null} />
                <SniperChart bars={bars} />
            </div>

            <div className="mb-6"><SniperStatsPanel stats={stats} /></div>

            <div className="mb-3"><SignalsTable history={signals?.history || []} /></div>
            <div className="mb-6"><AcademicDisclaimer compact testId="sniper-disclaimer-bottom" /></div>

            <Panel title="Ipotesi e avvertenze" testId="sniper-caveats">
                <CaveatList caveats={CAVEATS} />
            </Panel>
        </div>
    );
};

export default IntradaySniperPage;
