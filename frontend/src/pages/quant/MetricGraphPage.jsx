/**
 * MetricGraphPage — Schrödinger operator H = −d²/dx² + V on the correlation
 * metric graph (Kirchhoff–Neumann). Λ scales a Corwin–Schultz illiquidity
 * potential; the ground state's L² mass is a MODEL HYPOTHESIS about where
 * systemic fragility concentrates, not a trading signal.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
    ResponsiveContainer,
    ComposedChart,
    BarChart,
    ScatterChart,
    Line,
    Bar,
    Scatter,
    XAxis,
    YAxis,
    ZAxis,
    CartesianGrid,
    Tooltip,
    ReferenceLine,
    Cell,
} from "recharts";

import { PageHeader, Panel, StatTile, StatusBadge, CommittedSlider, PALETTE }
    from "../../components/quant/shared/primitives";
import { LoadingBlock, ErrorBlock, DegradedBanner } from "../../components/quant/predict/PredictShared";
import { axisCommon, tooltipStyle, gridStroke } from "../../components/quant/shared/chartTheme";
import { SafeChart } from "../../components/quant/shared/ChartErrorBoundary";
import { useTicker } from "../../context/TickerContext";
import { fetchMetricGraph } from "../../lib/api";
import {
    lambdaFromSlider,
    groundStateBars,
    participationNumber,
    weylSeries,
    surplusSeries,
    illiquidityVsMass,
} from "../../lib/metricGraph";

const fmt = (v, d = 2) => (v == null || Number.isNaN(Number(v)) ? "—" : Number(v).toFixed(d));
const K_OPTIONS = [10, 20, 30, 50];
const LOOKBACK_OPTIONS = [126, 252, 504];

const MetricGraphPage = () => {
    const { symbol } = useTicker();
    const [searchParams] = useSearchParams();
    const ticker = (searchParams.get("ticker") || symbol || "SPY").toUpperCase();

    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);

    // controls (each commits once per interaction)
    const [lambdaSlider, setLambdaSlider] = useState(0);   // log10 Λ, 0 → Λ=1
    const [vZero, setVZero] = useState(false);             // V ≡ 0 reference
    const [mAuto, setMAuto] = useState(true);
    const [mVal, setMVal] = useState(4);
    const [k, setK] = useState(20);
    const [lookback, setLookback] = useState(252);
    const [mpClip, setMpClip] = useState(true);
    const [selectedMode, setSelectedMode] = useState(0);

    const lambda = vZero ? 0 : lambdaFromSlider(lambdaSlider);
    const requestSeq = useRef(0);

    const load = useCallback(async () => {
        const seq = ++requestSeq.current;
        setLoading(true);
        setError(null);
        try {
            const res = await fetchMetricGraph(ticker, {
                lambda,
                m: mAuto ? undefined : mVal,
                k,
                lookbackDays: lookback,
                mpClip,
            });
            if (seq === requestSeq.current) setData(res?.result || null);
        } catch (err) {
            if (seq === requestSeq.current) {
                setError(err?.response?.data?.detail || err.message || "Errore caricamento");
            }
        } finally {
            if (seq === requestSeq.current) setLoading(false);
        }
    }, [ticker, lambda, mAuto, mVal, k, lookback, mpClip]);

    useEffect(() => {
        load();
    }, [load]);

    const degraded = data && data.status === "degraded";
    const g = data?.graph;
    // memoised so the `|| []` fresh reference doesn't retrigger the useMemos below
    const modes = useMemo(() => data?.modes || [], [data]);
    const potential = data?.potential;

    const spectrum = useMemo(() => (data ? weylSeries(data) : []), [data]);
    const surplus = useMemo(() => surplusSeries(modes, g?.beta_1 ?? 0), [modes, g]);
    const bars = useMemo(
        () => (data ? groundStateBars(data, Math.min(selectedMode, modes.length - 1), 15) : []),
        [data, selectedMode, modes.length],
    );
    const scatter = useMemo(
        () => (data ? illiquidityVsMass(data, Math.min(selectedMode, modes.length - 1)) : []),
        [data, selectedMode, modes.length],
    );

    // nodal-surplus summary (simple modes only)
    const definedSurplus = surplus.filter((s) => !s.degenerate);
    const maxSurplus = definedSurplus.length ? Math.max(...definedSurplus.map((s) => s.surplus)) : null;
    const selMode = modes[Math.min(selectedMode, Math.max(modes.length - 1, 0))];
    const modeMass = selMode?.mass_by_vertex || [];

    return (
        <div data-testid="metric-graph-page">
            <PageHeader
                kicker="Spettro · Grafo metrico"
                title="Metric Graph"
                accent="Spectrum"
                description="Operatore di Schrödinger −d²/dx² + V con condizioni di Kirchhoff-Neumann sul grafo metrico delle correlazioni. V ∝ 1/D (illiquidità di Corwin-Schultz), scalato da Λ."
                actions={
                    <div className="flex flex-wrap items-center gap-3">
                        <CommittedSlider
                            testId="mg-lambda-slider"
                            label="log₁₀ Λ"
                            min={-2}
                            max={2}
                            step={0.1}
                            value={lambdaSlider}
                            onCommit={setLambdaSlider}
                            disabled={vZero}
                            ariaLabel="log10 Lambda"
                            sliderClassName="relative flex w-28 h-4 touch-none select-none items-center"
                            valueClassName="w-16"
                            trackStyle={{ background: PALETTE.border }}
                            showRange
                            rangeStyle={{ background: PALETTE.accent }}
                            thumbColor={() => PALETTE.accent}
                            valueColor={() => PALETTE.accent}
                            format={(x) => `Λ=${lambdaFromSlider(x).toFixed(2)}`}
                        />
                        <label className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-slate-400">
                            <input type="checkbox" data-testid="mg-vzero-toggle" checked={vZero}
                                onChange={(e) => setVZero(e.target.checked)} className="accent-[#00E5C0]" />
                            V ≡ 0
                        </label>
                        <label className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-slate-400">
                            <input type="checkbox" data-testid="mg-mauto-toggle" checked={mAuto}
                                onChange={(e) => setMAuto(e.target.checked)} className="accent-[#00E5C0]" />
                            m auto ⌈N/5⌉
                        </label>
                        {!mAuto && (
                            <CommittedSlider
                                testId="mg-m-slider"
                                label="m"
                                min={0}
                                max={20}
                                step={1}
                                value={mVal}
                                onCommit={setMVal}
                                ariaLabel="extra edges m"
                                sliderClassName="relative flex w-24 h-4 touch-none select-none items-center"
                                valueClassName="w-6"
                                trackStyle={{ background: PALETTE.border }}
                                showRange
                                rangeStyle={{ background: PALETTE.blue }}
                                thumbColor={() => PALETTE.blue}
                                valueColor={() => PALETTE.blue}
                                format={(x) => `${Math.round(x)}`}
                            />
                        )}
                        <select data-testid="mg-k-select" value={k} onChange={(e) => setK(Number(e.target.value))}
                            className="bg-[#0A0F1C] border border-[#1B2335] text-[11px] font-mono px-2 py-2 text-slate-300">
                            {K_OPTIONS.map((opt) => <option key={opt} value={opt}>k={opt}</option>)}
                        </select>
                        <select data-testid="mg-lookback-select" value={lookback}
                            onChange={(e) => setLookback(Number(e.target.value))}
                            className="bg-[#0A0F1C] border border-[#1B2335] text-[11px] font-mono px-2 py-2 text-slate-300">
                            {LOOKBACK_OPTIONS.map((opt) => <option key={opt} value={opt}>{opt}d</option>)}
                        </select>
                        <label className="flex items-center gap-1.5 text-[10px] font-mono uppercase tracking-wider text-slate-400">
                            <input type="checkbox" data-testid="mg-mpclip-toggle" checked={mpClip}
                                onChange={(e) => setMpClip(e.target.checked)} className="accent-[#00E5C0]" />
                            MP clip
                        </label>
                        <button type="button" onClick={load} disabled={loading} data-testid="mg-run-btn"
                            className="px-3 py-2 border border-[#1B2335] text-[10px] font-mono uppercase tracking-wider text-slate-400 hover:text-white hover:border-slate-500 disabled:opacity-40">
                            Run
                        </button>
                    </div>
                }
            />

            <div className="mb-6 flex flex-wrap items-center gap-4 text-[11px] font-mono text-slate-500">
                <span>Ticker: <strong className="text-slate-200">{ticker}</strong></span>
                <span data-testid="mg-lambda-readout">Λ = <strong className="text-slate-200">{fmt(lambda, 3)}</strong></span>
                {data && <StatusBadge status={degraded ? "mock" : "beta"} />}
            </div>

            {!mpClip && (
                <div data-testid="mg-mpclip-warning" className="mb-4 border border-[#FFB020]/40 bg-[#FFB020]/[0.06] px-4 py-2 text-[11px] font-mono text-[#FFB020]/90">
                    Clipping di Marchenko-Pastur disattivato: la topologia (MST/contrazione) può diventare instabile al rumore di stima.
                </div>
            )}

            {error && <div className="mb-6"><ErrorBlock error={error} testId="mg-error" /></div>}
            {degraded && (
                <div data-testid="mg-degraded" className="mb-6">
                    <DegradedBanner warnings={data?.warnings} message={data?.reason} />
                </div>
            )}
            {loading && !data && <LoadingBlock label="solving metric-graph spectrum" testId="mg-loading" />}

            {data && !degraded && g && (
                <>
                    {/* 1. topological indicators */}
                    <div className="grid grid-cols-2 lg:grid-cols-6 gap-4 mb-6">
                        <StatTile label="β₁ (cicli)" value={g.beta_1}
                            sub={`${g.n_tree_edges} albero + ${g.n_extra_edges} aggiunti`} tone="accent" testId="mg-beta1-tile" />
                        <StatTile label="Vertici" value={`${g.n_vertices} / ${g.N}`}
                            sub={`${(g.contracted_pairs || []).length} coppie fuse`} testId="mg-vertices-tile" />
                        <StatTile label="Componenti" value={g.n_components} testId="mg-components-tile" />
                        <StatTile label="L_tot" value={fmt(g.L_tot, 2)} testId="mg-ltot-tile" />
                        <StatTile label="Gap λ₂−λ₁" value={fmt(data.spectral_gap, 3)} testId="mg-gap-tile" />
                        <StatTile label="Surplus nodale"
                            value={maxSurplus == null ? "—" : `${maxSurplus} / ${g.beta_1}`}
                            sub={`${definedSurplus.length} modi definiti`} testId="mg-surplus-tile" />
                    </div>

                    {/* 2. spectrum vs Weyl */}
                    <Panel title="Spettro √λₙ vs n · retta di Weyl" className="mb-6">
                        <SafeChart height={320}>
                            <ResponsiveContainer width="100%" height={320}>
                                <ComposedChart data={spectrum} margin={{ top: 10, right: 16, bottom: 8, left: 4 }}>
                                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} vertical={false} />
                                    <XAxis dataKey="n" {...axisCommon} />
                                    <YAxis {...axisCommon} width={48} />
                                    <Tooltip contentStyle={tooltipStyle} />
                                    <Line type="monotone" dataKey="sqrtLambda" stroke={PALETTE.accent} dot strokeWidth={2} isAnimationActive={false} name="√λ ext" />
                                    <Line type="monotone" dataKey="sqrtLambdaRaw" stroke={PALETTE.muted} strokeDasharray="4 3" dot={false} isAnimationActive={false} name="√λ raw" />
                                    <Line type="monotone" dataKey="weyl" stroke={PALETTE.warn} strokeDasharray="6 3" dot={false} isAnimationActive={false} name="Weyl πn/L" />
                                </ComposedChart>
                            </ResponsiveContainer>
                        </SafeChart>
                        <SafeChart height={180}>
                            <ResponsiveContainer width="100%" height={180}>
                                <ComposedChart data={spectrum.map((p, i) => ({ n: p.n, rem: modes[i]?.weyl_remainder ?? null }))}
                                    margin={{ top: 6, right: 16, bottom: 8, left: 4 }}>
                                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} vertical={false} />
                                    <XAxis dataKey="n" {...axisCommon} />
                                    <YAxis {...axisCommon} width={48} />
                                    <Tooltip contentStyle={tooltipStyle} />
                                    <ReferenceLine y={0} stroke={PALETTE.borderStrong} />
                                    <Line type="monotone" dataKey="rem" stroke={PALETTE.blue} dot={false} isAnimationActive={false} name="resto di Weyl" />
                                </ComposedChart>
                            </ResponsiveContainer>
                        </SafeChart>
                    </Panel>

                    {/* 3. nodal surplus */}
                    <Panel title="Surplus nodale σₙ per modo" className="mb-6">
                        <SafeChart height={240}>
                            <ResponsiveContainer width="100%" height={240}>
                                <BarChart data={surplus.map((s) => ({ n: s.n, surplus: s.surplus, oob: s.out_of_bounds }))}
                                    margin={{ top: 10, right: 16, bottom: 8, left: 4 }}>
                                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} vertical={false} />
                                    <XAxis dataKey="n" {...axisCommon} />
                                    <YAxis {...axisCommon} width={40} />
                                    <Tooltip contentStyle={tooltipStyle} />
                                    <ReferenceLine y={0} stroke={PALETTE.borderStrong} />
                                    <ReferenceLine y={g.beta_1} stroke={PALETTE.warn} strokeDasharray="4 3" label={{ value: "β₁", fill: PALETTE.warn, fontSize: 10 }} />
                                    <Bar dataKey="surplus" isAnimationActive={false}>
                                        {surplus.map((s, i) => (
                                            <Cell key={i} fill={s.out_of_bounds ? PALETTE.danger : PALETTE.accent} />
                                        ))}
                                    </Bar>
                                </BarChart>
                            </ResponsiveContainer>
                        </SafeChart>
                        <div className="mt-2 text-[10px] font-mono text-slate-500">
                            modi degeneri: {surplus.filter((s) => s.degenerate).map((s) => s.n).join(", ") || "nessuno"} (n/d)
                        </div>
                    </Panel>

                    {/* 4. ground-state localization */}
                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
                        <Panel title="Localizzazione · massa L² per asset"
                            actions={
                                <select data-testid="mg-mode-select" value={selectedMode}
                                    onChange={(e) => setSelectedMode(Number(e.target.value))}
                                    className="bg-[#0A0F1C] border border-[#1B2335] text-[10px] font-mono px-2 py-1 text-slate-300">
                                    {modes.map((mode, i) => <option key={i} value={i}>modo {mode.index}</option>)}
                                </select>
                            }
                        >
                            <div className="flex items-center gap-4 mb-3 text-[11px] font-mono text-slate-400">
                                <span>IPR: <strong className="text-slate-200">{fmt(selMode?.ipr, 3)}</strong></span>
                                <span>asset effettivi: <strong className="text-slate-200">{fmt(participationNumber(modeMass), 2)}</strong></span>
                            </div>
                            <div data-testid="mg-groundstate-list" className="space-y-1">
                                {bars.map((b, i) => (
                                    <div key={i} data-testid={`mg-gs-row-${i}`}
                                        className="flex items-center justify-between text-[11px] font-mono border-b border-[#141B2A] pb-1">
                                        <span className={b.label === "altri" ? "text-slate-500" : "text-slate-300"}>{b.label}</span>
                                        <span className="text-slate-200">{fmt(b.mass, 4)}</span>
                                    </div>
                                ))}
                            </div>
                            <p className="mt-3 text-[10px] font-mono text-slate-500 leading-relaxed">
                                massa L² del modo fondamentale — la lettura come rischio sistemico è un'ipotesi del modello.
                            </p>
                        </Panel>
                        <Panel title="Massa vs illiquidità D (Corwin-Schultz)">
                            <SafeChart height={280}>
                                <ResponsiveContainer width="100%" height={280}>
                                    <ScatterChart margin={{ top: 10, right: 16, bottom: 12, left: 4 }}>
                                        <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                        <XAxis type="number" dataKey="d" name="D" {...axisCommon} />
                                        <YAxis type="number" dataKey="mass" name="massa" {...axisCommon} width={48} />
                                        <ZAxis range={[40, 40]} />
                                        <Tooltip contentStyle={tooltipStyle} cursor={{ strokeDasharray: "3 3" }} />
                                        <Scatter data={scatter} fill={PALETTE.accent} isAnimationActive={false} />
                                    </ScatterChart>
                                </ResponsiveContainer>
                            </SafeChart>
                        </Panel>
                    </div>

                    {/* 5. potential */}
                    <Panel title="Potenziale · Corwin-Schultz" className="mb-6">
                        <div className="flex flex-wrap gap-4 mb-3 text-[11px] font-mono text-slate-400">
                            <span>Λ={fmt(potential?.Lambda, 3)}</span>
                            <span>ε={fmt(potential?.epsilon, 3)}</span>
                            <span>L̄={fmt(potential?.L_bar, 3)}</span>
                            <span>D_ref={fmt(potential?.D_ref, 5)}</span>
                            <span>modalità={potential?.mode}</span>
                        </div>
                        <div className="max-h-64 overflow-auto">
                            <table className="w-full text-[11px] font-mono">
                                <thead className="text-slate-500 text-left">
                                    <tr><th className="pb-1">asset</th><th className="pb-1">D</th><th className="pb-1">ṽ</th></tr>
                                </thead>
                                <tbody data-testid="mg-potential-table">
                                    {Object.entries(potential?.D_asset || {}).map(([asset, d], i) => (
                                        <tr key={asset} className="border-b border-[#141B2A]">
                                            <td className="py-0.5 text-slate-300">{asset}</td>
                                            <td className="py-0.5 text-slate-200">{fmt(d, 5)}</td>
                                            <td className="py-0.5 text-slate-200">{fmt((potential?.v_tilde || [])[i], 4)}</td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    </Panel>

                    {/* 6. numerical diagnostics */}
                    <Panel title="Diagnostica numerica">
                        <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 text-[11px] font-mono text-slate-400">
                            <span>N_dof: <strong className="text-slate-200">{data.diagnostics?.n_dof}</strong></span>
                            <span>h: <strong className="text-slate-200">{fmt(data.diagnostics?.h, 5)}</strong></span>
                            <span>residuo: <strong className="text-slate-200">{fmt(data.diagnostics?.residual_max, 2)}</strong></span>
                            <span>ortonorm.: <strong className="text-slate-200">{fmt(data.diagnostics?.ortho_err, 2)}</strong></span>
                            <span>Richardson: <strong className="text-slate-200">{fmt(data.diagnostics?.error_estimator, 2)}</strong></span>
                        </div>
                        {(data.warnings || []).length > 0 && (
                            <ul data-testid="mg-warnings" className="mt-3 list-disc list-inside text-[10px] font-mono text-[#FFB020]/80">
                                {data.warnings.map((w, i) => <li key={i}>{w}</li>)}
                            </ul>
                        )}
                    </Panel>
                </>
            )}
        </div>
    );
};

export default MetricGraphPage;
