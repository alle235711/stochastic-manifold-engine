/**
 * FokkerPlanckPage — Module 1: forward price probability density.
 * Visualizes p(x, t+1/t+5/t+21) plus prob-up gauges and 95% VaR risk metrics.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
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

import { PageHeader, Panel, StatusBadge, StatTile, Gauge } from "../../components/quant/shared/primitives";
import { SafeChart } from "../../components/quant/shared/ChartErrorBoundary";
import { axisCommon, tooltipStyle, gridStroke } from "../../components/quant/shared/chartTheme";
import {
    DegradedBanner,
    LoadingBlock,
    ErrorBlock,
    PredictControls,
    ParameterFieldPanel,
} from "../../components/quant/predict/PredictShared";
import { useHorizon } from "../../context/HorizonContext";
import { useTicker } from "../../context/TickerContext";
import { fetchPredictFokkerPlanck } from "../../lib/api";
import { quantizeSentiment } from "../../lib/sentiment";

const SERIES = [
    { key: "t1", label: "t+1", color: "#4F8BFF" },
    { key: "t5", label: "t+5", color: "#00E5C0" },
    { key: "t21", label: "t+21", color: "#A78BFA" },
];

const fmt = (v, d = 2) => (v == null || Number.isNaN(Number(v)) ? "\u2014" : Number(v).toFixed(d));

const FokkerPlanckPage = () => {
    const { symbol } = useTicker();
    const { horizon } = useHorizon();
    const [searchParams] = useSearchParams();
    const ticker = (searchParams.get("ticker") || symbol || "AAPL").toUpperCase();

    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);
    const [localHorizon, setLocalHorizon] = useState(horizon);
    const [visible, setVisible] = useState({ t1: true, t5: true, t21: true });
    // Committed sentiment ψ (the slider commits on release/key press only);
    // seeded from ?sentiment_index=… so the dashboard link carries ψ across.
    const [sentiment, setSentiment] = useState(() => quantizeSentiment(searchParams.get("sentiment_index")));
    // Monotone request id: a slower response for a superseded (ticker, horizon,
    // ψ) must never overwrite the latest one.
    const requestSeq = useRef(0);

    const load = useCallback(async () => {
        const seq = ++requestSeq.current;
        setLoading(true);
        setError(null);
        try {
            const res = await fetchPredictFokkerPlanck(ticker, { horizon: localHorizon, sentimentIndex: sentiment });
            if (seq === requestSeq.current) setData(res?.result || null);
        } catch (err) {
            if (seq === requestSeq.current) setError(err?.response?.data?.detail || err.message || "Errore caricamento");
        } finally {
            if (seq === requestSeq.current) setLoading(false);
        }
    }, [ticker, localHorizon, sentiment]);

    useEffect(() => {
        load();
    }, [load]);

    const chartData = useMemo(() => {
        if (!data?.x_grid) return [];
        const { x_grid, pdf_t1 = [], pdf_t5 = [], pdf_t21 = [] } = data;
        return x_grid.map((x, i) => ({
            x,
            t1: pdf_t1[i] ?? 0,
            t5: pdf_t5[i] ?? 0,
            t21: pdf_t21[i] ?? 0,
        }));
    }, [data]);

    const price = data?.current_price;

    return (
        <div data-testid="fokker-planck-page">
            <PageHeader
                kicker="Modulo 1 \u00b7 PDE Fokker-Planck"
                title="Fokker-Planck"
                accent="Density"
                description="Densit\u00e0 di probabilit\u00e0 del prezzo a t+1 / t+5 / t+21 ottenuta risolvendo l'equazione di Fokker-Planck (schema Chang-Cooper + Crank-Nicolson + salto di Merton) con coefficienti condizionati dalla geometria."
                actions={
                    <PredictControls
                        horizon={localHorizon}
                        onHorizonChange={setLocalHorizon}
                        sentiment={sentiment}
                        onSentimentChange={setSentiment}
                        onRefresh={load}
                        loading={loading}
                    />
                }
            />

            <div className="mb-6 flex flex-wrap items-center gap-4 text-[11px] font-mono text-slate-500">
                <span>Ticker: <strong className="text-slate-200">{ticker}</strong></span>
                {price != null && <span>Spot: <strong className="text-slate-200">{fmt(price)}</strong></span>}
                {data && <StatusBadge status={data.degraded ? "mock" : "live"} />}
                {data?.parameter_field?.behavioral?.applied && (
                    <span data-testid="fp-counterfactual-badge" className="text-[#FFB020]"
                        title="Coefficienti Fokker-Planck deformati dal sentiment ψ impostato: scenario ipotetico, non la stima geometrica di base.">
                        scenario controfattuale · ψ = {fmt(data.parameter_field.behavioral.sentiment_index, 1)}
                    </span>
                )}
            </div>

            {error && <div className="mb-6"><ErrorBlock error={error} testId="fp-error" /></div>}
            {data?.degraded && <DegradedBanner warnings={data.warnings} />}
            {loading && !data && <LoadingBlock label="solving fokker-planck" testId="fp-loading" />}

            {data && (
                <>
                    {/* metric tiles */}
                    <div className="grid grid-cols-2 lg:grid-cols-5 gap-4 mb-6">
                        <StatTile label="Spot" value={fmt(price)} testId="fp-spot" />
                        <StatTile label="E[price] t+5" value={fmt(data.expected_price_t5)}
                            tone={data.expected_price_t5 >= price ? "positive" : "negative"} testId="fp-exp-t5" />
                        <StatTile label="E[price] t+21" value={fmt(data.expected_price_t21)}
                            tone={data.expected_price_t21 >= price ? "positive" : "negative"} testId="fp-exp-t21" />
                        <StatTile label="VaR 95% t+5" value={fmt(data.var_95_t5)} tone="negative" testId="fp-var-t5" />
                        <StatTile label="VaR 95% t+21" value={fmt(data.var_95_t21)} tone="negative" testId="fp-var-t21" />
                    </div>

                    {/* density chart */}
                    <Panel
                        title="Probability density \u00b7 p(x, t)"
                        className="mb-6"
                        actions={
                            <div className="flex items-center gap-2">
                                {SERIES.map((s) => (
                                    <button
                                        key={s.key}
                                        type="button"
                                        onClick={() => setVisible((v) => ({ ...v, [s.key]: !v[s.key] }))}
                                        data-testid={`fp-toggle-${s.key}`}
                                        className="px-2 py-1 text-[10px] font-mono uppercase tracking-wider border transition-colors"
                                        style={{
                                            color: visible[s.key] ? s.color : "#475569",
                                            borderColor: visible[s.key] ? `${s.color}66` : "#1B2335",
                                            background: visible[s.key] ? `${s.color}12` : "transparent",
                                        }}
                                    >
                                        {s.label}
                                    </button>
                                ))}
                            </div>
                        }
                    >
                        <SafeChart height={380}>
                            <ResponsiveContainer width="100%" height={380}>
                                <AreaChart data={chartData} margin={{ top: 10, right: 16, bottom: 8, left: 4 }}>
                                    <defs>
                                        {SERIES.map((s) => (
                                            <linearGradient key={s.key} id={`fp-grad-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                                                <stop offset="0%" stopColor={s.color} stopOpacity={0.5} />
                                                <stop offset="100%" stopColor={s.color} stopOpacity={0.03} />
                                            </linearGradient>
                                        ))}
                                    </defs>
                                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} vertical={false} />
                                    <XAxis dataKey="x" {...axisCommon} type="number" domain={["dataMin", "dataMax"]}
                                        tickFormatter={(v) => Number(v).toFixed(0)} />
                                    <YAxis {...axisCommon} tickFormatter={(v) => Number(v).toFixed(2)} width={44} />
                                    <Tooltip contentStyle={tooltipStyle}
                                        labelFormatter={(v) => `price ${Number(v).toFixed(2)}`}
                                        formatter={(val, name) => [Number(val).toFixed(4), name]} />
                                    {price != null && (
                                        <ReferenceLine x={price} stroke="#E6EAF2" strokeDasharray="4 3"
                                            label={{ value: "spot", fill: "#94A3B8", fontSize: 10, position: "top" }} />
                                    )}
                                    {SERIES.filter((s) => visible[s.key]).map((s) => (
                                        <Area key={s.key} type="monotone" dataKey={s.key} stroke={s.color}
                                            strokeWidth={2} fill={`url(#fp-grad-${s.key})`} isAnimationActive={false} />
                                    ))}
                                </AreaChart>
                            </ResponsiveContainer>
                        </SafeChart>
                    </Panel>

                    {/* prob up gauges */}
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mb-6">
                        <Panel title="P(price up) \u00b7 t+5">
                            <div className="flex items-center justify-center py-2">
                                <Gauge value={data.prob_up_t5 ?? 0} label="prob \u2191 t+5" testId="fp-probup-t5" />
                            </div>
                        </Panel>
                        <Panel title="P(price up) \u00b7 t+21">
                            <div className="flex items-center justify-center py-2">
                                <Gauge value={data.prob_up_t21 ?? 0} label="prob \u2191 t+21" testId="fp-probup-t21" />
                            </div>
                        </Panel>
                    </div>

                    {/* parameter field */}
                    <Panel title="Parameter field \u00b7 geometry \u2192 SDE">
                        <ParameterFieldPanel field={data.parameter_field} />
                    </Panel>
                </>
            )}
        </div>
    );
};

export default FokkerPlanckPage;
