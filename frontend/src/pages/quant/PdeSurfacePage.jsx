/**
 * PDE Density Surface — u(X, T) from the live geometry-conditioned
 * Fokker–Planck solver (/api/pde/surface): drift κ(θ − X), diffusion
 * ½σ²X², exact multiplicative Merton jumps; Chang–Cooper + Crank–Nicolson.
 * One solve per horizon T = 1 … n_days, resampled on a common price grid.
 */

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
    ResponsiveContainer,
    AreaChart,
    ComposedChart,
    Area,
    Line,
    XAxis,
    YAxis,
    CartesianGrid,
    Tooltip,
    ReferenceLine,
} from "recharts";

import { PageHeader, Panel, StatTile, StatusBadge, PALETTE } from "../../components/quant/shared/primitives";
import DataSourceBadge from "../../components/quant/shared/DataSourceBadge";
import { LoadingBlock, ErrorBlock } from "../../components/quant/predict/PredictShared";
import { axisCommon, tooltipStyle, gridStroke } from "../../components/quant/shared/chartTheme";
import { SafeChart } from "../../components/quant/shared/ChartErrorBoundary";
import HeatmapCanvas from "../../components/quant/shared/HeatmapCanvas";
import { SelectControl, RunButton, CaveatList } from "../../components/quant/shared/controls";
import AnalystGuidePanel from "../../components/quant/shared/AnalystGuidePanel";
import { useHorizon } from "../../context/HorizonContext";
import { useTicker } from "../../context/TickerContext";
import { useLatestRequest } from "../../hooks/useLatestRequest";
import { fetchPdeSurface } from "../../lib/api";
import { viridisRgb, viridisGradient } from "../../lib/colorScales";

const fmt = (v, d = 2) => (v == null || !Number.isFinite(Number(v)) ? "—" : Number(v).toFixed(d));
const NDAYS_OPTIONS = [10, 21, 42].map((v) => ({ value: v, label: `T ≤ ${v}` }));

const PdeSurfacePage = () => {
    const { horizon } = useHorizon();
    const { symbol } = useTicker();
    const ticker = (symbol || "AAPL").toUpperCase();
    const [nDays, setNDays] = useState(21);
    const [selT, setSelT] = useState(null);

    const { data: payload, loading, error, reload } = useLatestRequest(
        () => fetchPdeSurface(ticker, { horizon, nDays }),
        [ticker, horizon, nDays],
    );
    const res = payload?.result || null;
    const ok = res && res.status === "ok" && Array.isArray(res.U) && res.U.length > 0;

    const X = useMemo(() => (ok ? res.X : []), [ok, res]);
    const T = useMemo(() => (ok ? res.T : []), [ok, res]);
    const U = useMemo(() => (ok ? res.U : []), [ok, res]);
    const col = selT == null ? Math.max(0, T.length - 1) : Math.min(selT, T.length - 1);

    useEffect(() => { setSelT(null); }, [ticker, horizon, nDays]);

    // Per-column normalisation: the density spreads (peak ∝ 1/√T), so a
    // global max would leave the later horizons almost black.
    const colMax = useMemo(() => {
        if (!ok) return [];
        const m = new Array(T.length).fill(0);
        U.forEach((row) => row.forEach((v, c) => { if (Number.isFinite(v) && v > m[c]) m[c] = v; }));
        return m.map((v) => v || 1);
    }, [ok, U, T.length]);
    // canvas rows run top→bottom = high price → low price (financial convention)
    const pixel = useCallback((r, c) => {
        const i = X.length - 1 - r;
        const v = U[i]?.[c];
        if (!Number.isFinite(v)) return null;
        return viridisRgb(v / (colMax[c] || 1));
    }, [X.length, U, colMax]);

    const slice = useMemo(() => (ok ? X.map((x, i) => ({ price: x, density: U[i][col] })) : []), [ok, X, U, col]);
    const fan = useMemo(() => (ok ? (res.stats || []).map((s) => ({
        T: s.T,
        band90: [s.q05, s.q95],
        band50: [s.q25, s.q75],
        median: s.q50,
        mean: s.mean,
    })) : []), [ok, res]);
    const last = ok ? (res.stats || [])[res.stats.length - 1] : null;
    const pf = res?.parameter_field || {};
    const meta = res?.meta || {};

    return (
        <div data-testid="pde-surface-page">
            <PageHeader
                kicker="Motore stocastico · Equazioni alle derivate parziali"
                title="PDE Density"
                accent="Surface"
                description="Evoluzione della densità di prezzo u(X,T) dell'equazione di Fokker–Planck condizionata dalla geometria: ritorno verso θ, diffusione ½σ²X², salti di Merton. Solver live, una soluzione per ogni orizzonte."
                actions={
                    <div className="flex flex-wrap items-center gap-3">
                        <SelectControl label="orizzonti" value={nDays} options={NDAYS_OPTIONS}
                            onChange={setNDays} testId="pde-ndays-select" />
                        <RunButton onClick={reload} disabled={loading} testId="pde-run-btn" />
                        <DataSourceBadge source={error ? "error" : "live"} />
                        <StatusBadge status="beta" />
                        <AnalystGuidePanel model="pde" />
                    </div>
                }
            />

            <div className="mb-6 flex flex-wrap items-center gap-4 text-[11px] font-mono text-slate-500">
                <span>Ticker: <strong className="text-slate-200">{ticker}</strong></span>
                <span>Orizzonte geometria: <strong className="text-slate-200">{horizon}</strong></span>
                {ok && <span>Prezzo corrente: <strong className="text-slate-200">{fmt(res.current_price, 2)}</strong></span>}
            </div>

            {error && <div className="mb-6"><ErrorBlock error={error} testId="pde-error" /></div>}
            {loading && !res && <LoadingBlock label="solving Fokker–Planck per horizon" testId="pde-loading" />}

            {ok && (
                <>
                    <div className="grid grid-cols-2 lg:grid-cols-6 gap-4 mb-6">
                        <StatTile label="Schema" value="Crank–Nicolson" sub="Chang–Cooper · salti Strang" tone="accent" testId="pde-scheme-tile" />
                        <StatTile label="Diffusione σ" value={fmt(pf.sigma, 3)} sub={`drift μ = ${fmt(pf.mu, 3)}`} tone="info" testId="pde-sigma-tile" />
                        <StatTile label="Salti λ" value={fmt(pf.lambda_j, 2)} sub={`κ = ${fmt(pf.kappa, 2)} · θ = ${fmt(pf.theta, 2)}`} testId="pde-jump-tile" />
                        <StatTile label="Griglia" value={`${X.length}×${T.length}`} sub={`dx=${fmt(meta.dx, 3)} · dt=${meta.dt ?? "—"}`} testId="pde-grid-tile" />
                        <StatTile label={`P(su) a T+${last?.T ?? "—"}`} value={last ? `${(last.prob_up * 100).toFixed(1)}%` : "—"}
                            sub={`media ${fmt(last?.mean, 2)}`} testId="pde-probup-tile" />
                        <StatTile label={`Intervallo 90% a T+${last?.T ?? "—"}`} value={last ? `${fmt(last.q05, 1)} – ${fmt(last.q95, 1)}` : "—"}
                            sub="quantili 5% · 95%" testId="pde-range-tile" />
                    </div>

                    <Panel title="u(X, T) — heatmap spazio-tempo" subtitle={`${meta.equation || ""} · clic su una colonna per la sezione`} className="mb-6" testId="pde-heatmap">
                        <div className="flex gap-3">
                            <div className="flex flex-col justify-between py-1 text-[9px] font-mono text-slate-600 text-right shrink-0 w-12" style={{ height: 300 }}>
                                {[0, 0.25, 0.5, 0.75, 1].map((f) => (
                                    <span key={f}>{fmt(X[Math.round((X.length - 1) * (1 - f))], 0)}</span>
                                ))}
                            </div>
                            <div className="flex-1 min-w-0">
                                <HeatmapCanvas rows={X.length} cols={T.length} pixel={pixel} height={300}
                                    testId="pde-heatmap-canvas" ariaLabel="densità u(X,T)"
                                    onCellClick={({ col: c }) => setSelT(c)} />
                                <div className="flex justify-between mt-1 text-[9px] font-mono text-slate-600">
                                    <span>T+{T[0]}</span><span>T+{T[Math.floor(T.length / 2)]}</span><span>T+{T[T.length - 1]}</span>
                                </div>
                            </div>
                        </div>
                        <div className="flex items-center gap-3 mt-5">
                            <span className="text-[9px] font-mono uppercase tracking-[0.2em] text-slate-600">u(X,T)</span>
                            <div className="flex-1 h-2 max-w-xs" style={{ background: viridisGradient() }} />
                            <span className="text-[9px] font-mono text-slate-600">bassa → alta densità · normalizzata per colonna (max_X u(·,T) = 1)</span>
                        </div>
                    </Panel>

                    <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 mb-6">
                        <Panel title={`Sezione della densità · T+${T[col]}`} subtitle="pdf marginale u(·, T) all'orizzonte selezionato" testId="pde-slice">
                            <SafeChart minHeight={280}>
                                <ResponsiveContainer width="100%" height={280}>
                                    <AreaChart data={slice} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
                                        <CartesianGrid stroke={gridStroke} strokeDasharray="3 3" />
                                        <XAxis dataKey="price" {...axisCommon} tickFormatter={(v) => Number(v).toFixed(0)} minTickGap={28} />
                                        <YAxis {...axisCommon} tickFormatter={(v) => Number(v).toFixed(3)} width={52} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={(v) => Number(v).toFixed(5)}
                                            labelFormatter={(l) => `X = ${Number(l).toFixed(2)}`} />
                                        <ReferenceLine x={res.current_price} stroke={PALETTE.warn} strokeDasharray="4 3" />
                                        <Area type="monotone" dataKey="density" name="u(X,T)" stroke={PALETTE.accent} strokeWidth={1.6}
                                            fill={PALETTE.accent} fillOpacity={0.15} dot={false} isAnimationActive={false} />
                                    </AreaChart>
                                </ResponsiveContainer>
                            </SafeChart>
                        </Panel>
                        <Panel title="Ventaglio dei quantili nel tempo" subtitle="bande 5–95% e 25–75% · mediana e media per orizzonte" testId="pde-fan">
                            <SafeChart minHeight={280}>
                                <ResponsiveContainer width="100%" height={280}>
                                    <ComposedChart data={fan} margin={{ top: 8, right: 16, bottom: 8, left: 0 }}>
                                        <CartesianGrid stroke={gridStroke} strokeDasharray="3 3" />
                                        <XAxis dataKey="T" {...axisCommon} tickFormatter={(v) => `T+${v}`} />
                                        <YAxis {...axisCommon} width={52} domain={["auto", "auto"]} tickFormatter={(v) => Number(v).toFixed(0)} />
                                        <Tooltip contentStyle={tooltipStyle}
                                            formatter={(v) => (Array.isArray(v) ? v.map((x) => fmt(x, 2)).join(" – ") : fmt(v, 2))} />
                                        <ReferenceLine y={res.current_price} stroke={PALETTE.warn} strokeDasharray="4 3" />
                                        <Area dataKey="band90" name="5–95%" stroke="none" fill={PALETTE.blue} fillOpacity={0.15} isAnimationActive={false} />
                                        <Area dataKey="band50" name="25–75%" stroke="none" fill={PALETTE.blue} fillOpacity={0.3} isAnimationActive={false} />
                                        <Line dataKey="median" name="mediana" stroke={PALETTE.accent} dot={false} isAnimationActive={false} />
                                        <Line dataKey="mean" name="media" stroke={PALETTE.purple} strokeDasharray="4 3" dot={false} isAnimationActive={false} />
                                    </ComposedChart>
                                </ResponsiveContainer>
                            </SafeChart>
                        </Panel>
                    </div>

                    <Panel title="Metodo e avvertenze">
                        <CaveatList
                            caveats={[meta.method, meta.scheme].filter(Boolean)}
                            warnings={res.warnings}
                            testId="pde-caveats"
                        />
                    </Panel>
                </>
            )}
        </div>
    );
};

export default PdeSurfacePage;
