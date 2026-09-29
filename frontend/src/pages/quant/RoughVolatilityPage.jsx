/**
 * RoughVolatilityPage — Hurst exponents of returns (H_ret) and of the
 * log-volatility increments (H_vol), estimated from a wavelet exact-response
 * WLS on a daily range proxy, with identifiability flags and causal
 * hysteresis alarms. Prices are never modelled as fBM: H_ret concerns
 * returns, H_vol the roughness of volatility.
 */

import React, { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
    ResponsiveContainer,
    ComposedChart,
    Area,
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
import { SelectControl, ToggleControl, RunButton, CaveatList } from "../../components/quant/shared/controls";
import { useTicker } from "../../context/TickerContext";
import { useLatestRequest } from "../../hooks/useLatestRequest";
import { fetchRoughVolatility } from "../../lib/api";
import { roughRows, roughSummary } from "../../lib/nonStationary";

const fmt = (v, d = 3) => (v == null || !Number.isFinite(Number(v)) ? "—" : Number(v).toFixed(d));

const WINDOW_OPTIONS = [63, 126, 252].map((v) => ({ value: v, label: `W=${v}` }));
const PROXY_OPTIONS = [
    { value: "parkinson", label: "Parkinson" },
    { value: "garman_klass", label: "Garman–Klass" },
    { value: "rogers_satchell", label: "Rogers–Satchell" },
];
const MODE_OPTIONS = [
    { value: "trailing", label: "trailing (causale)" },
    { value: "centered", label: "centrata" },
];
const LOOKBACK_OPTIONS = [756, 1260, 2520].map((v) => ({ value: v, label: `${v}d` }));

const STATE_LABEL = { 1: "sopra riferimento", 0: "neutro", "-1": "sotto riferimento" };
const stateText = (s) => (s == null ? "—" : STATE_LABEL[String(s)] || String(s));
const stateTone = (s) => (s === 1 ? "warning" : s === -1 ? "info" : "neutral");

const RoughVolatilityPage = () => {
    const { symbol } = useTicker();
    const [searchParams] = useSearchParams();
    const ticker = (searchParams.get("ticker") || symbol || "SPY").toUpperCase();

    const [windowLen, setWindowLen] = useState(126);
    const [proxy, setProxy] = useState("parkinson");
    const [mode, setMode] = useState("trailing");
    const [lookback, setLookback] = useState(1260);
    const [standardize, setStandardize] = useState(false);

    const { data: payload, loading, error, reload } = useLatestRequest(
        () => fetchRoughVolatility(ticker, {
            lookbackDays: lookback, window: windowLen, proxy, mode, standardizeReturns: standardize,
        }),
        [ticker, lookback, windowLen, proxy, mode, standardize],
    );
    const res = payload?.result || null;
    const degraded = res && res.status === "degraded";
    const ok = res && res.status === "ok";

    const rows = useMemo(() => (ok ? roughRows(res) : []), [ok, res]);
    const s = useMemo(() => (ok ? roughSummary(res) : null), [ok, res]);
    const zIn = s?.zIn ?? 2;

    return (
        <div data-testid="rough-vol-page">
            <PageHeader
                kicker="Dinamica non-stazionaria · Volatilità rough"
                title="Rough"
                accent="Volatility"
                description="Esponenti di Hurst dei rendimenti (H_ret) e degli incrementi della log-volatilità (H_vol) su proxy di range giornaliero, con identificabilità e allarmi di regime causali a isteresi."
                actions={
                    <div className="flex flex-wrap items-center gap-3">
                        <SelectControl label="finestra" value={windowLen} options={WINDOW_OPTIONS}
                            onChange={setWindowLen} testId="rv-window-select" />
                        <SelectControl label="proxy" value={proxy} options={PROXY_OPTIONS}
                            onChange={setProxy} testId="rv-proxy-select" />
                        <SelectControl label="stima" value={mode} options={MODE_OPTIONS}
                            onChange={setMode} testId="rv-mode-select" />
                        <SelectControl label="storia" value={lookback} options={LOOKBACK_OPTIONS}
                            onChange={setLookback} testId="rv-lookback-select" />
                        <ToggleControl label="r standardizzati" checked={standardize}
                            onChange={setStandardize} testId="rv-standardize-toggle" />
                        <RunButton onClick={reload} disabled={loading} testId="rv-run-btn" />
                    </div>
                }
            />

            <div className="mb-6 flex flex-wrap items-center gap-4 text-[11px] font-mono text-slate-500">
                <span>Ticker: <strong className="text-slate-200">{ticker}</strong></span>
                {res && <StatusBadge status={degraded ? "mock" : "beta"} />}
            </div>

            {error && <div className="mb-6"><ErrorBlock error={error} testId="rv-error" /></div>}
            {degraded && (
                <div data-testid="rv-degraded">
                    <DegradedBanner warnings={res.warnings} message={res.reason} />
                </div>
            )}
            {loading && !res && <LoadingBlock label="estimating Hurst exponents" testId="rv-loading" />}

            {ok && s && (
                <>
                    <div className="grid grid-cols-2 lg:grid-cols-6 gap-4 mb-6">
                        <StatTile label="H_ret globale" value={fmt(s.hRet)} sub={`± ${fmt(s.hRetSe)} (SE) · ½ = random walk`}
                            tone="accent" testId="rv-hret-tile" />
                        <StatTile label="H_vol globale" value={fmt(s.hVol)}
                            sub={s.hVolIdentifiable ? `± ${fmt(s.hVolSe)} · SNR ${fmt(s.hVolSnr, 2)}` : "non identificabile"}
                            tone={s.hVolIdentifiable ? "info" : "warning"} testId="rv-hvol-tile" />
                        <StatTile label="Fattore orizzonte 21d" value={fmt(s.factor21)}
                            sub={s.factor21Ci ? `IC95 [${fmt(s.factor21Ci[0])}, ${fmt(s.factor21Ci[1])}]` : "vs scaling √t"}
                            testId="rv-factor-tile" />
                        <StatTile label="Vol-of-vol" value={fmt(s.volOfVol, 3)}
                            sub={s.volOfVol == null ? "nulla se H_vol non identificabile" : "ν = √A della log-volatilità"} testId="rv-vov-tile" />
                        <StatTile label="Allarme H_ret" value={stateText(s.stateRet)} sub={`H locale ${fmt(s.hRetLast)}`}
                            tone={stateTone(s.stateRet)} testId="rv-state-ret-tile" />
                        <StatTile label="Allarme H_vol" value={stateText(s.stateVol)} sub={`riferimento ${fmt(s.hRefVol)}`}
                            tone={stateTone(s.stateVol)} testId="rv-state-vol-tile" />
                    </div>

                    <Panel title="H_ret locale con banda ±1.96·SE" subtitle={`finestra ${res.params?.window} sessioni · linea tratteggiata = ½ (assenza di memoria)`}
                        className="mb-6" testId="rv-hret-chart">
                        <SafeChart minHeight={280}>
                            <ResponsiveContainer width="100%" height={280}>
                                <ComposedChart data={rows} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
                                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                    <XAxis dataKey="date" {...axisCommon} minTickGap={48} />
                                    <YAxis {...axisCommon} width={44} domain={[0, 1]} />
                                    <Tooltip contentStyle={tooltipStyle} formatter={(v) => (Array.isArray(v) ? v.map((x) => fmt(x)).join(" – ") : fmt(v))} />
                                    <ReferenceLine y={0.5} stroke={PALETTE.warn} strokeDasharray="5 3" />
                                    <Area dataKey="hRetBand" name="IC 95%" stroke="none" fill={PALETTE.accent} fillOpacity={0.12} isAnimationActive={false} />
                                    <Line dataKey="hRet" name="H_ret" stroke={PALETTE.accent} dot={false} strokeWidth={1.6} isAnimationActive={false} connectNulls={false} />
                                </ComposedChart>
                            </ResponsiveContainer>
                        </SafeChart>
                    </Panel>

                    <Panel title="H_vol locale · solo punti identificabili" subtitle="grigio = SE > 0.10 o SNR < 0.5 (stima non affidabile)"
                        className="mb-6" testId="rv-hvol-chart">
                        <SafeChart minHeight={260}>
                            <ResponsiveContainer width="100%" height={260}>
                                <ComposedChart data={rows} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
                                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                    <XAxis dataKey="date" {...axisCommon} minTickGap={48} />
                                    <YAxis {...axisCommon} width={44} />
                                    <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v)} />
                                    <Legend wrapperStyle={{ fontSize: 10, fontFamily: "JetBrains Mono, monospace" }} />
                                    {s.hRefVol != null && <ReferenceLine y={s.hRefVol} stroke={PALETTE.warn} strokeDasharray="5 3" />}
                                    <Line dataKey="hVolUnident" name="non identificabile" stroke={PALETTE.muted} dot={false} isAnimationActive={false} connectNulls={false} />
                                    <Line dataKey="hVol" name="H_vol" stroke={PALETTE.blue} dot={false} strokeWidth={1.6} isAnimationActive={false} connectNulls={false} />
                                </ComposedChart>
                            </ResponsiveContainer>
                        </SafeChart>
                    </Panel>

                    <Panel title="z-score e soglie di allarme" subtitle={`ingresso |z| ≥ ${fmt(zIn, 1)} per m giorni, uscita con isteresi`} className="mb-6" testId="rv-z-chart">
                        <SafeChart minHeight={240}>
                            <ResponsiveContainer width="100%" height={240}>
                                <ComposedChart data={rows} margin={{ top: 8, right: 16, bottom: 8, left: 4 }}>
                                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                    <XAxis dataKey="date" {...axisCommon} minTickGap={48} />
                                    <YAxis {...axisCommon} width={44} />
                                    <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 2)} />
                                    <Legend wrapperStyle={{ fontSize: 10, fontFamily: "JetBrains Mono, monospace" }} />
                                    <ReferenceLine y={zIn} stroke={PALETTE.danger} strokeDasharray="4 3" />
                                    <ReferenceLine y={-zIn} stroke={PALETTE.danger} strokeDasharray="4 3" />
                                    <ReferenceLine y={0} stroke={PALETTE.borderStrong} />
                                    <Line dataKey="zRet" name="z H_ret" stroke={PALETTE.accent} dot={false} isAnimationActive={false} connectNulls={false} />
                                    <Line dataKey="zVol" name="z H_vol" stroke={PALETTE.blue} dot={false} isAnimationActive={false} connectNulls={false} />
                                </ComposedChart>
                            </ResponsiveContainer>
                        </SafeChart>
                    </Panel>

                    <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
                        <Panel title="Segmenti di regime" subtitle={`MDD: H_ret ${fmt(s.mddRet)} · H_vol ${fmt(s.mddVol)}`}>
                            {s.segments.length === 0 ? (
                                <div data-testid="rv-no-segments" className="text-[11px] font-mono text-slate-500">nessun allarme nella storia analizzata</div>
                            ) : (
                                <table className="w-full text-[11px] font-mono" data-testid="rv-segments">
                                    <thead className="text-slate-500 text-left">
                                        <tr><th className="pb-1">serie</th><th className="pb-1">inizio</th><th className="pb-1">fine</th><th className="pb-1">segno</th><th className="pb-1">giorni</th><th className="pb-1">H medio</th></tr>
                                    </thead>
                                    <tbody>
                                        {s.segments.map((seg, i) => (
                                            <tr key={i} className="border-b border-[#141B2A]">
                                                <td className="py-0.5 text-slate-300">{seg.series}</td>
                                                <td className="py-0.5 text-slate-200">{res.meta?.dates?.[seg.start] ?? seg.start}</td>
                                                <td className="py-0.5 text-slate-200">{res.meta?.dates?.[seg.end] ?? seg.end}</td>
                                                <td className="py-0.5 text-slate-200">{seg.sign > 0 ? "+" : "−"}</td>
                                                <td className="py-0.5 text-slate-200">{seg.n_days}</td>
                                                <td className="py-0.5 text-slate-200">{fmt(seg.mean_H)}</td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            )}
                        </Panel>
                        <Panel title="Avvertenze del modello">
                            <CaveatList caveats={res.caveats} warnings={res.warnings} testId="rv-caveats" />
                        </Panel>
                    </div>
                </>
            )}
        </div>
    );
};

export default RoughVolatilityPage;
