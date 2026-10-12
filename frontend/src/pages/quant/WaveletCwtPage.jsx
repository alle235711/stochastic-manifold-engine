/**
 * WaveletCwtPage — Morlet continuous wavelet transform of the ticker's
 * log-returns (Torrence & Compo 1998): scalogram with cone of influence and
 * AR(1) red-noise significance, global spectrum, band variances, dominant
 * ridge and shock index. Descriptive analysis of a non-stationary series,
 * not a trading signal.
 */

import React, { useCallback, useMemo, useState } from "react";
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
} from "recharts";

import { PageHeader, Panel, StatTile, StatusBadge, PALETTE } from "../../components/quant/shared/primitives";
import { LoadingBlock, ErrorBlock, DegradedBanner } from "../../components/quant/predict/PredictShared";
import { axisCommon, tooltipStyle, gridStroke } from "../../components/quant/shared/chartTheme";
import { SafeChart } from "../../components/quant/shared/ChartErrorBoundary";
import HeatmapCanvas from "../../components/quant/shared/HeatmapCanvas";
import { SelectControl, RunButton, CaveatList } from "../../components/quant/shared/controls";
import { useTicker } from "../../context/TickerContext";
import { useLatestRequest } from "../../hooks/useLatestRequest";
import { fetchWaveletTransform } from "../../lib/api";
import { viridisRgb, viridisGradient } from "../../lib/colorScales";
import {
    waveletGlobalSeries,
    waveletTimeRows,
    waveletBandKeys,
    scalogramMatrix,
    waveletSummary,
} from "../../lib/nonStationary";

const fmt = (v, d = 2) => (v == null || !Number.isFinite(Number(v)) ? "—" : Number(v).toFixed(d));
const pct = (v, d = 1) => (v == null || !Number.isFinite(Number(v)) ? "—" : `${(Number(v) * 100).toFixed(d)}%`);

const MODE_OPTIONS = [
    { value: "returns", label: "rendimenti r" },
    { value: "abs_returns", label: "|r| (volatilità)" },
];
const LOOKBACK_OPTIONS = [252, 504, 756, 1260].map((v) => ({ value: v, label: `${v}d` }));
const RIDGE_OPTIONS = [1, 2, 3].map((v) => ({ value: v, label: `${v} ridge` }));
const BAND_COLORS = [PALETTE.accent, PALETTE.blue, PALETTE.purple];

const WaveletCwtPage = () => {
    const { symbol } = useTicker();
    const [searchParams] = useSearchParams();
    const ticker = (searchParams.get("ticker") || symbol || "SPY").toUpperCase();

    const [seriesMode, setSeriesMode] = useState("returns");
    const [lookback, setLookback] = useState(504);
    const [nRidges, setNRidges] = useState(1);
    const [hover, setHover] = useState(null);

    const { data: payload, loading, error, reload } = useLatestRequest(
        () => fetchWaveletTransform(ticker, { lookbackDays: lookback, seriesMode, nRidges }),
        [ticker, lookback, seriesMode, nRidges],
    );
    const res = payload?.result || null;
    const degraded = res && res.status === "degraded";
    const ok = res && res.status === "ok";

    const summary = useMemo(() => (ok ? waveletSummary(res) : null), [ok, res]);
    const global = useMemo(() => (ok ? waveletGlobalSeries(res) : []), [ok, res]);
    const rows = useMemo(() => (ok ? waveletTimeRows(res) : []), [ok, res]);
    const bands = useMemo(() => (ok ? waveletBandKeys(res) : []), [ok, res]);
    const scal = useMemo(() => (ok ? scalogramMatrix(res) : null), [ok, res]);

    // colour: log-scaled P/P95 (P/P95 ≥ 1 ⇔ significant at 95 %), COI dimmed
    const top = scal ? Math.max(2, scal.max) : 2;
    const pixel = useCallback((r, c) => {
        if (!scal) return null;
        const v = scal.ratio[r * scal.cols + c];
        if (!Number.isFinite(v)) return null;
        const t = Math.log1p(Math.max(0, v)) / Math.log1p(top);
        const rgb = viridisRgb(t);
        return scal.coi[r * scal.cols + c] ? rgb.map((x) => Math.round(x * 0.35)) : rgb;
    }, [scal, top]);

    const periods = res?.periods || [];
    const periodTicks = scal
        ? [...new Set([0, 0.25, 0.5, 0.75, 1].map((f) => Math.round((scal.rows - 1) * f)))]
        : [];
    const hoverText = hover && scal
        ? `t=${hover.col} · periodo ${fmt(periods[hover.row], 1)} sessioni · P/P95=${fmt(scal.ratio[hover.row * scal.cols + hover.col], 2)}${scal.coi[hover.row * scal.cols + hover.col] ? " · COI" : ""}`
        : "passa il cursore sullo scalogramma";

    return (
        <div data-testid="wavelet-page">
            <PageHeader
                kicker="Dinamica non-stazionaria · Analisi tempo-frequenza"
                title="Wavelet"
                accent="CWT"
                description="Trasformata wavelet continua di Morlet (ω₀ = 6) dei log-rendimenti: dove e quando si concentra la varianza per scala, con cono d'influenza e significatività contro rumore rosso AR(1)."
                actions={
                    <div className="flex flex-wrap items-center gap-3">
                        <SelectControl label="serie" value={seriesMode} options={MODE_OPTIONS}
                            onChange={setSeriesMode} testId="wv-mode-select" />
                        <SelectControl label="finestra" value={lookback} options={LOOKBACK_OPTIONS}
                            onChange={setLookback} testId="wv-lookback-select" />
                        <SelectControl label="ridge" value={nRidges} options={RIDGE_OPTIONS}
                            onChange={setNRidges} testId="wv-ridges-select" />
                        <RunButton onClick={reload} disabled={loading} testId="wv-run-btn" />
                    </div>
                }
            />

            <div className="mb-6 flex flex-wrap items-center gap-4 text-[11px] font-mono text-slate-500">
                <span>Ticker: <strong className="text-slate-200">{ticker}</strong></span>
                {res && <StatusBadge status={degraded ? "mock" : "beta"} />}
            </div>

            {error && <div className="mb-6"><ErrorBlock error={error} testId="wv-error" /></div>}
            {degraded && (
                <div data-testid="wv-degraded">
                    <DegradedBanner warnings={res.warnings} message={res.reason} />
                </div>
            )}
            {loading && !res && <LoadingBlock label="computing Morlet CWT" testId="wv-loading" />}

            {ok && summary && (
                <>
                    <div className="grid grid-cols-2 lg:grid-cols-6 gap-4 mb-6">
                        <StatTile label="N · scale J" value={`${summary.N} · ${summary.J}`} sub="campioni · voci (dj = 1/8)" testId="wv-n-tile" />
                        <StatTile label="AR(1) α" value={fmt(summary.alpha, 3)} sub="fondo di rumore rosso" testId="wv-alpha-tile" />
                        <StatTile label="Varianza catturata" value={pct(summary.varianceCaptured)} sub="nella finestra" testId="wv-var-tile" />
                        <StatTile label="Errore ricostruzione" value={pct(summary.reconstructionError, 2)} sub="‖x̂ − x‖ / ‖x‖" testId="wv-recon-tile" />
                        <StatTile label="Periodo di picco" value={summary.peakPeriod == null ? "—" : `${fmt(summary.peakPeriod, 1)} d`}
                            sub={`${summary.nSignificantPeriods} periodi > soglia 95%`} tone="accent" testId="wv-peak-tile" />
                        <StatTile label="Ridge significativo" value={pct(summary.ridgeSignificant, 0)} sub="frazione dei punti al 95%" testId="wv-ridge-tile" />
                    </div>

                    <Panel title="Scalogramma · potenza / soglia AR(1) al 95%" subtitle="righe = periodi (corti in alto) · colonne = sessioni · zona scura = cono d'influenza" className="mb-6" testId="wv-scalogram">
                        <div className="flex gap-3">
                            <div className="relative shrink-0 w-12 text-[9px] font-mono text-slate-600" style={{ height: 260 }}>
                                {periodTicks.map((r) => (
                                    <span key={r} className="absolute right-0 -translate-y-1/2"
                                        style={{ top: `${((r + 0.5) / scal.rows) * 100}%` }}>
                                        {fmt(periods[r], 0)}d
                                    </span>
                                ))}
                            </div>
                            <div className="flex-1 min-w-0">
                                <HeatmapCanvas rows={scal.rows} cols={scal.cols} pixel={pixel} height={260}
                                    testId="wv-scalogram-canvas" ariaLabel="scalogramma wavelet" onHover={setHover} />
                                <div className="flex justify-between mt-1 text-[9px] font-mono text-slate-600">
                                    <span>t = 0</span><span>t = {Math.round(scal.cols / 2)}</span><span>t = {scal.cols - 1}</span>
                                </div>
                            </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-4 mt-4">
                            <span className="text-[9px] font-mono uppercase tracking-[0.2em] text-slate-600">P / P95</span>
                            <div className="h-2 w-48" style={{ background: viridisGradient() }} />
                            <span className="text-[9px] font-mono text-slate-600">0 → {fmt(top, 1)} (≥ 1 significativo)</span>
                            <span data-testid="wv-hover" className="ml-auto text-[10px] font-mono text-slate-400">{hoverText}</span>
                        </div>
                    </Panel>

                    <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 mb-6">
                        <Panel title="Spettro globale vs soglie AR(1)" subtitle="media temporale fuori dal COI · asse periodi logaritmico">
                            <SafeChart minHeight={280}>
                                <ResponsiveContainer width="100%" height={280}>
                                    <ComposedChart data={global} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
                                        <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                        <XAxis dataKey="period" type="number" scale="log" domain={["auto", "auto"]} {...axisCommon}
                                            tickFormatter={(v) => `${Math.round(v)}`} />
                                        <YAxis {...axisCommon} width={48} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 4)} labelFormatter={(l) => `periodo ${fmt(l, 1)} d`} />
                                        <Legend wrapperStyle={{ fontSize: 10, fontFamily: "JetBrains Mono, monospace" }} />
                                        <Line dataKey="power" name="potenza globale" stroke={PALETTE.accent} dot={false} strokeWidth={2} isAnimationActive={false} />
                                        <Line dataKey="thr95" name="soglia 95%" stroke={PALETTE.warn} strokeDasharray="5 3" dot={false} isAnimationActive={false} />
                                        <Line dataKey="thr99" name="soglia 99%" stroke={PALETTE.danger} strokeDasharray="2 3" dot={false} isAnimationActive={false} />
                                    </ComposedChart>
                                </ResponsiveContainer>
                            </SafeChart>
                        </Panel>
                        <Panel title="Ridge dominante · periodo istantaneo" subtitle="punti evidenziati = significativi al 95%">
                            <SafeChart minHeight={280}>
                                <ResponsiveContainer width="100%" height={280}>
                                    <ComposedChart data={rows} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
                                        <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                        <XAxis dataKey="t" {...axisCommon} />
                                        <YAxis {...axisCommon} width={48} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 1)} labelFormatter={(l) => `t = ${l}`} />
                                        <Line dataKey="ridge" name="periodo ridge" stroke={PALETTE.muted} dot={false} isAnimationActive={false} connectNulls={false} />
                                        <Line dataKey="ridgeSig" name="significativo" stroke={PALETTE.accent} strokeWidth={2} dot={false} isAnimationActive={false} connectNulls={false} />
                                    </ComposedChart>
                                </ResponsiveContainer>
                            </SafeChart>
                        </Panel>
                    </div>

                    <Panel title="Varianza per banda di periodi" subtitle="ricostruzione di Torrence & Compo per banda (sessioni)" className="mb-6" testId="wv-bands">
                        <SafeChart minHeight={260}>
                            <ResponsiveContainer width="100%" height={260}>
                                <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
                                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                    <XAxis dataKey="t" {...axisCommon} />
                                    <YAxis {...axisCommon} width={56} tickFormatter={(v) => Number(v).toExponential(1)} />
                                    <Tooltip contentStyle={tooltipStyle} formatter={(v) => Number(v).toExponential(3)} labelFormatter={(l) => `t = ${l}`} />
                                    <Legend wrapperStyle={{ fontSize: 10, fontFamily: "JetBrains Mono, monospace" }} />
                                    {bands.map((b, i) => (
                                        <Line key={b} dataKey={`band_${b}`} name={`banda ${b} d`} stroke={BAND_COLORS[i % BAND_COLORS.length]}
                                            dot={false} isAnimationActive={false} connectNulls={false} />
                                    ))}
                                </LineChart>
                            </ResponsiveContainer>
                        </SafeChart>
                    </Panel>

                    <Panel title="Indice di shock" subtitle="intensità della potenza oltre la soglia sulle scale corte" className="mb-6">
                        <SafeChart minHeight={200}>
                            <ResponsiveContainer width="100%" height={200}>
                                <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
                                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                    <XAxis dataKey="t" {...axisCommon} />
                                    <YAxis {...axisCommon} width={48} />
                                    <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 3)} labelFormatter={(l) => `t = ${l}`} />
                                    <Line dataKey="shock" name="intensità" stroke={PALETTE.danger} dot={false} isAnimationActive={false} connectNulls={false} />
                                    <Line dataKey="shockSig" name="frazione significativa" stroke={PALETTE.warn} dot={false} isAnimationActive={false} connectNulls={false} />
                                </LineChart>
                            </ResponsiveContainer>
                        </SafeChart>
                    </Panel>

                    <Panel title="Avvertenze del modello">
                        <CaveatList caveats={res.caveats} warnings={res.warnings} testId="wv-caveats" />
                    </Panel>
                </>
            )}
        </div>
    );
};

export default WaveletCwtPage;
