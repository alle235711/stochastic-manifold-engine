/**
 * HolomorphicPage — Module 4: structural singularity detector on the complex
 * price + i·volume function. Shows the rolling residue sparkline, winding
 * number, Möbius disk radius, spectral zeta and the market regime.
 */

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
    ResponsiveContainer,
    AreaChart,
    Area,
    XAxis,
    YAxis,
    CartesianGrid,
    Tooltip,
    ReferenceLine,
} from "recharts";
import { AlertTriangle, CheckCircle2 } from "lucide-react";

import { PageHeader, Panel, StatusBadge, StatTile, Gauge } from "../../components/quant/shared/primitives";
import { SafeChart } from "../../components/quant/shared/ChartErrorBoundary";
import { axisCommon, tooltipStyle, gridStroke } from "../../components/quant/shared/chartTheme";
import {
    DegradedBanner,
    LoadingBlock,
    ErrorBlock,
    PredictControls,
    RegimePill,
    SingularityPill,
} from "../../components/quant/predict/PredictShared";
import { useHorizon } from "../../context/HorizonContext";
import { useTicker } from "../../context/TickerContext";
import { fetchPredictHolomorphic } from "../../lib/api";

const fmt = (v, d = 3) => (v == null || Number.isNaN(Number(v)) ? "—" : Number(v).toFixed(d));
const RESIDUE_THRESHOLD = 0.15;

const HolomorphicPage = () => {
    const { symbol } = useTicker();
    const { horizon } = useHorizon();
    const [searchParams] = useSearchParams();
    const ticker = (searchParams.get("ticker") || symbol || "AAPL").toUpperCase();

    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);
    const [localHorizon, setLocalHorizon] = useState(horizon);

    const load = useCallback(async () => {
        setLoading(true);
        setError(null);
        try {
            const res = await fetchPredictHolomorphic(ticker, { horizon: localHorizon });
            setData(res?.result || null);
        } catch (err) {
            setError(err?.response?.data?.detail || err.message || "Errore caricamento");
        } finally {
            setLoading(false);
        }
    }, [ticker, localHorizon]);

    useEffect(() => {
        load();
    }, [load]);

    const residueData = useMemo(() => {
        if (!data?.residue_series) return [];
        return data.residue_series.map((v, i) => ({ i, residue: v }));
    }, [data]);

    const broken = data?.structural_break_alert;

    return (
        <div data-testid="holomorphic-page">
            <PageHeader
                kicker="Modulo 4 · Singolarità olomorfe"
                title="Holomorphic"
                accent="Singularity"
                description="Il mercato come funzione complessa f(z) = log-prezzo + i·log-volume. Residui via integrale di contorno, numero di avvolgimento, mappa di Möbius sul disco unitario e funzione zeta spettrale rivelano rotture strutturali e regime."
                actions={
                    <PredictControls
                        horizon={localHorizon}
                        onHorizonChange={setLocalHorizon}
                        onRefresh={load}
                        loading={loading}
                    />
                }
            />

            <div className="mb-6 flex flex-wrap items-center gap-4 text-[11px] font-mono text-slate-500">
                <span>Ticker: <strong className="text-slate-200">{ticker}</strong></span>
                {data?.window != null && <span>Window: <strong className="text-slate-200">{data.window}</strong></span>}
                {data && <StatusBadge status={data.degraded ? "mock" : "live"} />}
            </div>

            {error && <div className="mb-6"><ErrorBlock error={error} testId="holo-error" /></div>}
            {data?.degraded && <DegradedBanner warnings={data.warnings} />}
            {loading && !data && <LoadingBlock label="detecting singularities" testId="holo-loading" />}

            {data && (
                <>
                    <div
                        className="mb-6 border px-4 py-3 flex items-center gap-3"
                        style={{
                            borderColor: broken ? "#FF4D5E66" : "#00E5C066",
                            background: broken ? "#FF4D5E12" : "#00E5C012",
                        }}
                        data-testid="holo-break-banner"
                    >
                        {broken ? <AlertTriangle size={16} className="text-[#FF4D5E]" /> : <CheckCircle2 size={16} className="text-[#00E5C0]" />}
                        <span className="text-[12px] font-mono" style={{ color: broken ? "#FF4D5E" : "#00E5C0" }}>
                            {broken ? "STRUCTURAL BREAK DETECTED — non-regular singularity" : "NO STRUCTURAL BREAK — market is regular"}
                        </span>
                        <div className="ml-auto flex items-center gap-2">
                            <SingularityPill type={data.singularity_type} testId="holo-sing-pill" />
                            <RegimePill regime={data.regime} testId="holo-regime-pill" />
                        </div>
                    </div>

                    <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
                        <StatTile label="Current residue" value={fmt(data.current_residue, 4)}
                            tone={data.current_residue > RESIDUE_THRESHOLD ? "warning" : "neutral"} testId="holo-residue" />
                        <StatTile label="Winding number" value={data.winding_number ?? "—"}
                            tone={data.winding_number !== 0 ? "negative" : "neutral"} testId="holo-winding" />
                        <StatTile label="Möbius disk radius" value={fmt(data.disk_radius, 3)}
                            tone={data.disk_radius > 0.85 ? "warning" : "neutral"} testId="holo-disk" />
                        <StatTile label="Spectral ζ score" value={fmt(data.zeta_score, 3)} tone="accent" testId="holo-zeta" />
                    </div>

                    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-6">
                        <Panel title="Singularity probability">
                            <div className="flex items-center justify-center py-2">
                                <Gauge value={data.singularity_probability ?? 0} label="P(singularity)" testId="holo-prob" />
                            </div>
                        </Panel>
                        <Panel title="Residue series · rolling |Res|" className="lg:col-span-2">
                            <SafeChart height={260}>
                                <ResponsiveContainer width="100%" height={260}>
                                    <AreaChart data={residueData} margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
                                        <defs>
                                            <linearGradient id="holo-grad" x1="0" y1="0" x2="0" y2="1">
                                                <stop offset="0%" stopColor="#A78BFA" stopOpacity={0.5} />
                                                <stop offset="100%" stopColor="#A78BFA" stopOpacity={0.03} />
                                            </linearGradient>
                                        </defs>
                                        <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} vertical={false} />
                                        <XAxis dataKey="i" {...axisCommon} />
                                        <YAxis {...axisCommon} width={48} tickFormatter={(v) => Number(v).toFixed(2)} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={(v) => [Number(v).toFixed(4), "residue"]} />
                                        <ReferenceLine y={RESIDUE_THRESHOLD} stroke="#FFB020" strokeDasharray="4 3"
                                            label={{ value: "pole thr", fill: "#FFB020", fontSize: 9, position: "right" }} />
                                        <Area type="monotone" dataKey="residue" stroke="#A78BFA" strokeWidth={2}
                                            fill="url(#holo-grad)" isAnimationActive={false} />
                                    </AreaChart>
                                </ResponsiveContainer>
                            </SafeChart>
                        </Panel>
                    </div>

                    <Panel title="Interpretation">
                        <div className="text-[12px] font-mono text-slate-400 leading-relaxed space-y-2">
                            <p>
                                <span className="text-slate-500">regime · </span>
                                <span className="text-slate-200">{data.regime}</span>
                                {" — spectral ζ = "}{fmt(data.zeta_score, 3)}{" ( >1.5 trending, <0.7 mean-reverting )."}
                            </p>
                            <p>
                                <span className="text-slate-500">singularity · </span>
                                <span className="text-slate-200">{data.singularity_type}</span>
                                {` — winding ${data.winding_number}, disk radius ${fmt(data.disk_radius, 3)} ( >0.85 = essential / chaotic ).`}
                            </p>
                            <p className="text-slate-600 italic">
                                Observations: {data.n_observations} bars · rolling window {data.window}. Descriptive only — not a trade recommendation.
                            </p>
                        </div>
                    </Panel>
                </>
            )}
        </div>
    );
};

export default HolomorphicPage;
