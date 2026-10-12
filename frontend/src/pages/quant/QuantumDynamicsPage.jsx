/**
 * QuantumDynamicsPage — unitary evolution of the asset state on the
 * correlation metric graph, H(t) = H₀ + V(t) with a causal Corwin–Schultz
 * potential. Shows the tracked adiabatic energy levels, the instantaneous gap
 * and the adiabaticity parameter A (near-crossings), ground-state fidelity
 * against the dissipative Feynman–Kac comparison, populations and work.
 * A descriptive model hypothesis, not a trading signal.
 */

import React, { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
    ResponsiveContainer,
    ComposedChart,
    LineChart,
    Line,
    XAxis,
    YAxis,
    CartesianGrid,
    Tooltip,
    Legend,
    ReferenceLine,
} from "recharts";

import { PageHeader, Panel, StatTile, StatusBadge, PALETTE } from "../../components/quant/shared/primitives";
import { LoadingBlock, ErrorBlock, DegradedBanner } from "../../components/quant/predict/PredictShared";
import { axisCommon, tooltipStyle, gridStroke } from "../../components/quant/shared/chartTheme";
import { SafeChart } from "../../components/quant/shared/ChartErrorBoundary";
import { SelectControl, RunButton, CaveatList } from "../../components/quant/shared/controls";
import { useTicker } from "../../context/TickerContext";
import { useLatestRequest } from "../../hooks/useLatestRequest";
import { fetchQuantumDynamics } from "../../lib/api";
import { quantumRows, topPopulations, quantumSummary } from "../../lib/nonStationary";

const fmt = (v, d = 3) => (v == null || !Number.isFinite(Number(v)) ? "—" : Number(v).toFixed(d));
const sci = (v) => (v == null || !Number.isFinite(Number(v)) ? "—" : Number(v).toExponential(1));

const PEER_OPTIONS = [8, 15, 20, 30].map((v) => ({ value: v, label: `${v} asset` }));
const LOOKBACK_OPTIONS = [504, 756, 1008].map((v) => ({ value: v, label: `${v}d` }));
const LAMBDA_OPTIONS = [0, 0.5, 1, 2, 5].map((v) => ({ value: v, label: `Λ_V=${v}` }));
const TGAP_OPTIONS = [10, 21, 42, 63].map((v) => ({ value: v, label: `T_gap=${v}` }));
const TRACK_OPTIONS = [3, 4, 6].map((v) => ({ value: v, label: `${v} livelli` }));
const LEVEL_COLORS = [PALETTE.accent, PALETTE.blue, PALETTE.purple, PALETTE.warn, PALETTE.danger, "#94A3B8"];

const QuantumDynamicsPage = () => {
    const { symbol } = useTicker();
    const [searchParams] = useSearchParams();
    const ticker = (searchParams.get("ticker") || symbol || "SPY").toUpperCase();

    const [nPeers, setNPeers] = useState(15);
    const [lookback, setLookback] = useState(756);
    const [lambdaV, setLambdaV] = useState(1);
    const [tGap, setTGap] = useState(21);
    const [nTrack, setNTrack] = useState(4);

    const { data: payload, loading, error, reload } = useLatestRequest(
        () => fetchQuantumDynamics(ticker, { nPeers, lookbackDays: lookback, lambdaV, tGap, nTrack }),
        [ticker, nPeers, lookback, lambdaV, tGap, nTrack],
    );
    const res = payload?.result || null;
    const degraded = res && res.status === "degraded";
    const ok = res && res.status === "ok";

    const rows = useMemo(() => (ok ? quantumRows(res) : []), [ok, res]);
    const pops = useMemo(() => (ok ? topPopulations(res, 5) : { labels: [], rows: [] }), [ok, res]);
    const s = useMemo(() => (ok ? quantumSummary(res) : null), [ok, res]);
    const levels = ok ? (res.adiabatic?.n_track || 0) : 0;
    const crossings = useMemo(
        () => (ok ? [...(res.adiabatic?.near_crossings || [])].sort((a, b) => (b.A_max ?? 0) - (a.A_max ?? 0)).slice(0, 12) : []),
        [ok, res],
    );

    return (
        <div data-testid="quantum-dynamics-page">
            <PageHeader
                kicker="Dinamica non-stazionaria · Evoluzione unitaria"
                title="Quantum"
                accent="Dynamics"
                description="Evoluzione di Schrödinger dello stato degli asset sul grafo metrico delle correlazioni, H(t) = H₀ + V(t) con potenziale causale di illiquidità: livelli adiabatici, gap, quasi-incroci (Landau–Zener) e lavoro."
                actions={
                    <div className="flex flex-wrap items-center gap-3">
                        <SelectControl label="basket" value={nPeers} options={PEER_OPTIONS}
                            onChange={setNPeers} testId="qd-peers-select" />
                        <SelectControl label="storia" value={lookback} options={LOOKBACK_OPTIONS}
                            onChange={setLookback} testId="qd-lookback-select" />
                        <SelectControl label="potenziale" value={lambdaV} options={LAMBDA_OPTIONS}
                            onChange={setLambdaV} testId="qd-lambda-select" />
                        <SelectControl label="scala" value={tGap} options={TGAP_OPTIONS}
                            onChange={setTGap} testId="qd-tgap-select" />
                        <SelectControl label="livelli" value={nTrack} options={TRACK_OPTIONS}
                            onChange={setNTrack} testId="qd-track-select" />
                        <RunButton onClick={reload} disabled={loading} testId="qd-run-btn" />
                    </div>
                }
            />

            <div className="mb-6 flex flex-wrap items-center gap-4 text-[11px] font-mono text-slate-500">
                <span>Ancora: <strong className="text-slate-200">{ticker}</strong></span>
                {payload?.basket && (
                    <span data-testid="qd-basket" className="truncate max-w-[60ch]">basket: {payload.basket.join(", ")}</span>
                )}
                {res && <StatusBadge status={degraded ? "mock" : "beta"} />}
            </div>

            {error && <div className="mb-6"><ErrorBlock error={error} testId="qd-error" /></div>}
            {degraded && (
                <div data-testid="qd-degraded">
                    <DegradedBanner warnings={res.warnings} message={res.reason} />
                </div>
            )}
            {loading && !res && <LoadingBlock label="propagating the asset state" testId="qd-loading" />}

            {ok && s && (
                <>
                    <div className="grid grid-cols-2 lg:grid-cols-6 gap-4 mb-6">
                        <StatTile label="Vertici · giorni" value={`${s.nVertices} · ${s.Tdyn}`} sub={`${s.N} asset allineati`} testId="qd-size-tile" />
                        <StatTile label="ν (scala)" value={fmt(s.nu)} sub={`λ₂ = ${fmt(s.lambda2, 4)}`} testId="qd-nu-tile" />
                        <StatTile label="Quasi-incroci" value={s.nCrossings} sub={`A > ${fmt(s.aThreshold, 2)}`} tone={s.nCrossings ? "warning" : "neutral"} testId="qd-crossings-tile" />
                        <StatTile label="Gap minimo" value={fmt(s.minGap, 4)} sub="E₁ − E₀ istantaneo" tone="accent" testId="qd-gap-tile" />
                        <StatTile label="Fedeltà finale" value={fmt(s.lastFidelity)} sub="|⟨φ₀|ψ⟩|²" testId="qd-fidelity-tile" />
                        <StatTile label="Unitarietà" value={sci(s.unitarity)} sub="errore cumulato" testId="qd-unitarity-tile" />
                    </div>

                    <Panel title="Livelli energetici adiabatici Eₖ(n)" subtitle={`${levels} livelli tracciati per continuità degli autovettori`} className="mb-6" testId="qd-energy-chart">
                        <SafeChart minHeight={300}>
                            <ResponsiveContainer width="100%" height={300}>
                                <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
                                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                    <XAxis dataKey="n" {...axisCommon} />
                                    <YAxis {...axisCommon} width={52} />
                                    <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 4)} labelFormatter={(l) => `giorno ${l}`} />
                                    <Legend wrapperStyle={{ fontSize: 10, fontFamily: "JetBrains Mono, monospace" }} />
                                    {Array.from({ length: levels }, (_, k) => (
                                        <Line key={k} dataKey={`E${k}`} name={`E${k}`} stroke={LEVEL_COLORS[k % LEVEL_COLORS.length]}
                                            dot={false} strokeWidth={k === 0 ? 2 : 1.2} isAnimationActive={false} />
                                    ))}
                                </LineChart>
                            </ResponsiveContainer>
                        </SafeChart>
                    </Panel>

                    <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 mb-6">
                        <Panel title="Gap istantaneo e parametro di adiabaticità A" subtitle="A alto con gap piccolo = passaggio non adiabatico">
                            <SafeChart minHeight={260}>
                                <ResponsiveContainer width="100%" height={260}>
                                    <ComposedChart data={rows} margin={{ top: 8, right: 8, bottom: 8, left: 4 }}>
                                        <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                        <XAxis dataKey="n" {...axisCommon} />
                                        <YAxis yAxisId="gap" {...axisCommon} width={48} />
                                        <YAxis yAxisId="A" orientation="right" {...axisCommon} width={48} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 4)} labelFormatter={(l) => `giorno ${l}`} />
                                        <Legend wrapperStyle={{ fontSize: 10, fontFamily: "JetBrains Mono, monospace" }} />
                                        {s.aThreshold != null && <ReferenceLine yAxisId="A" y={s.aThreshold} stroke={PALETTE.danger} strokeDasharray="4 3" />}
                                        <Line yAxisId="gap" dataKey="gap" name="gap E₁−E₀" stroke={PALETTE.accent} dot={false} isAnimationActive={false} />
                                        <Line yAxisId="A" dataKey="A" name="A" stroke={PALETTE.warn} dot={false} isAnimationActive={false} />
                                    </ComposedChart>
                                </ResponsiveContainer>
                            </SafeChart>
                        </Panel>
                        <Panel title="Fedeltà allo stato fondamentale" subtitle="evoluzione unitaria vs catena dissipativa di Feynman–Kac">
                            <SafeChart minHeight={260}>
                                <ResponsiveContainer width="100%" height={260}>
                                    <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
                                        <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                        <XAxis dataKey="n" {...axisCommon} />
                                        <YAxis {...axisCommon} width={44} domain={[0, 1]} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 4)} labelFormatter={(l) => `giorno ${l}`} />
                                        <Legend wrapperStyle={{ fontSize: 10, fontFamily: "JetBrains Mono, monospace" }} />
                                        <Line dataKey="fidelity" name="unitaria" stroke={PALETTE.accent} dot={false} isAnimationActive={false} />
                                        <Line dataKey="fkFidelity" name="Feynman–Kac" stroke={PALETTE.blue} strokeDasharray="5 3" dot={false} isAnimationActive={false} />
                                    </LineChart>
                                </ResponsiveContainer>
                            </SafeChart>
                        </Panel>
                    </div>

                    <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 mb-6">
                        <Panel title="Popolazioni · 5 vertici principali" subtitle="|ψᵥ|² per vertice del grafo">
                            <SafeChart minHeight={260}>
                                <ResponsiveContainer width="100%" height={260}>
                                    <LineChart data={pops.rows} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
                                        <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                        <XAxis dataKey="n" {...axisCommon} />
                                        <YAxis {...axisCommon} width={44} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 4)} labelFormatter={(l) => `giorno ${l}`} />
                                        <Legend wrapperStyle={{ fontSize: 10, fontFamily: "JetBrains Mono, monospace" }} />
                                        {pops.labels.map((lab, i) => (
                                            <Line key={lab} dataKey={lab} name={lab} stroke={LEVEL_COLORS[i % LEVEL_COLORS.length]} dot={false} isAnimationActive={false} />
                                        ))}
                                    </LineChart>
                                </ResponsiveContainer>
                            </SafeChart>
                        </Panel>
                        <Panel title="Lavoro W e lavoro cumulato" subtitle={`residuo relativo dell'identità del lavoro ${sci(s.workResidual)}`}>
                            <SafeChart minHeight={260}>
                                <ResponsiveContainer width="100%" height={260}>
                                    <ComposedChart data={rows} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
                                        <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                        <XAxis dataKey="n" {...axisCommon} />
                                        <YAxis {...axisCommon} width={52} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 4)} labelFormatter={(l) => `giorno ${l}`} />
                                        <Legend wrapperStyle={{ fontSize: 10, fontFamily: "JetBrains Mono, monospace" }} />
                                        <ReferenceLine y={0} stroke={PALETTE.borderStrong} />
                                        <Line dataKey="W" name="W (giornaliero)" stroke={PALETTE.muted} dot={false} isAnimationActive={false} />
                                        <Line dataKey="Wcum" name="W cumulato" stroke={PALETTE.purple} dot={false} strokeWidth={1.6} isAnimationActive={false} />
                                    </ComposedChart>
                                </ResponsiveContainer>
                            </SafeChart>
                        </Panel>
                    </div>

                    <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
                        <Panel title="Quasi-incroci principali" subtitle="ordinati per A massimo">
                            {crossings.length === 0 ? (
                                <div data-testid="qd-no-crossings" className="text-[11px] font-mono text-slate-500">nessun quasi-incrocio sopra soglia</div>
                            ) : (
                                <table className="w-full text-[11px] font-mono" data-testid="qd-crossings">
                                    <thead className="text-slate-500 text-left">
                                        <tr><th className="pb-1">giorno</th><th className="pb-1">gap min</th><th className="pb-1">A max</th><th className="pb-1">c₀ prima</th><th className="pb-1">c₀ dopo</th></tr>
                                    </thead>
                                    <tbody>
                                        {crossings.map((c) => (
                                            <tr key={c.index} className="border-b border-[#141B2A]">
                                                <td className="py-0.5 text-slate-300">{c.index}</td>
                                                <td className="py-0.5 text-slate-200">{fmt(c.gap_min, 4)}</td>
                                                <td className="py-0.5 text-slate-200">{fmt(c.A_max, 3)}</td>
                                                <td className="py-0.5 text-slate-200">{fmt(c.c0_before, 3)}</td>
                                                <td className="py-0.5 text-slate-200">{fmt(c.c0_after, 3)}</td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            )}
                        </Panel>
                        <Panel title="Avvertenze del modello">
                            <CaveatList caveats={res.caveats} warnings={res.warnings} testId="qd-caveats" />
                        </Panel>
                    </div>
                </>
            )}
        </div>
    );
};

export default QuantumDynamicsPage;
