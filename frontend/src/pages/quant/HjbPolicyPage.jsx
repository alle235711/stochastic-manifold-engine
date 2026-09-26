/**
 * HjbPolicyPage — Module 2: Hamilton-Jacobi-Bellman optimal holding policy.
 * Shows the optimal action at the current price, the value function V(x,0)
 * and the policy map a*(x) over the price grid, with adjustable risk aversion.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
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
    ActionPill,
} from "../../components/quant/predict/PredictShared";
import { useHorizon } from "../../context/HorizonContext";
import { useTicker } from "../../context/TickerContext";
import { fetchPredictHjb } from "../../lib/api";
import { quantizeSentiment } from "../../lib/sentiment";

const fmt = (v, d = 2) => (v == null || Number.isNaN(Number(v)) ? "\u2014" : Number(v).toFixed(d));
const ACTION_NAME = { "-1": "SHORT", "0": "FLAT", "1": "LONG" };

const HjbPolicyPage = () => {
    const { symbol } = useTicker();
    const { horizon } = useHorizon();
    const [searchParams] = useSearchParams();
    const ticker = (searchParams.get("ticker") || symbol || "AAPL").toUpperCase();

    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);
    const [localHorizon, setLocalHorizon] = useState(horizon);
    const [gamma, setGamma] = useState(2.0);
    // Committed sentiment ψ (the slider commits on release/key press only);
    // seeded from ?sentiment_index=… so the dashboard link carries ψ across.
    const [sentiment, setSentiment] = useState(() => quantizeSentiment(searchParams.get("sentiment_index")));
    // Monotone request id: a slower response for a superseded (ticker, horizon,
    // γ, ψ) must never overwrite the latest one.
    const requestSeq = useRef(0);

    const load = useCallback(async () => {
        const seq = ++requestSeq.current;
        setLoading(true);
        setError(null);
        try {
            const res = await fetchPredictHjb(ticker, { horizon: localHorizon, gamma, sentimentIndex: sentiment });
            if (seq === requestSeq.current) setData(res?.result || null);
        } catch (err) {
            if (seq === requestSeq.current) setError(err?.response?.data?.detail || err.message || "Errore caricamento");
        } finally {
            if (seq === requestSeq.current) setLoading(false);
        }
    }, [ticker, localHorizon, gamma, sentiment]);

    useEffect(() => {
        load();
    }, [load]);

    const chartData = useMemo(() => {
        if (!data?.x_grid) return [];
        const { x_grid, value_grid = [], policy_grid = [] } = data;
        return x_grid.map((x, i) => ({ x, value: value_grid[i] ?? 0, policy: policy_grid[i] ?? 0 }));
    }, [data]);

    const price = data?.current_price;

    return (
        <div data-testid="hjb-page">
            <PageHeader
                kicker="Modulo 2 \u00b7 Hamilton-Jacobi-Bellman"
                title="HJB"
                accent="Policy"
                description="Politica di detenzione ottimale (LONG / FLAT / SHORT) ottenuta risolvendo all'indietro l'equazione HJB con avversione al rischio configurabile e diffusione implicita per la stabilit\u00e0."
                actions={
                    <PredictControls
                        horizon={localHorizon}
                        onHorizonChange={setLocalHorizon}
                        gamma={gamma}
                        onGammaChange={setGamma}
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
                    <span data-testid="hjb-counterfactual-badge" className="text-[#FFB020]"
                        title="Coefficienti HJB deformati dal sentiment ψ impostato: scenario ipotetico, non la stima geometrica di base.">
                        scenario controfattuale · ψ = {fmt(data.parameter_field.behavioral.sentiment_index, 1)}
                    </span>
                )}
            </div>

            {error && <div className="mb-6"><ErrorBlock error={error} testId="hjb-error" /></div>}
            {data?.degraded && <DegradedBanner warnings={data.warnings} />}
            {loading && !data && <LoadingBlock label="solving hjb value function" testId="hjb-loading" />}

            {data && (
                <>
                    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-6">
                        <Panel title="Optimal action" testId="hjb-action-panel">
                            <div className="flex flex-col items-center justify-center gap-3 py-3">
                                <ActionPill action={data.optimal_action} size="lg" testId="hjb-action-pill" />
                                <span className="text-[10px] font-mono uppercase tracking-[0.25em] text-slate-500">
                                    a*(spot, t=0)
                                </span>
                            </div>
                        </Panel>
                        <Panel title="Confidence">
                            <div className="flex items-center justify-center py-2">
                                <Gauge value={data.confidence ?? 0} label="|V| normalized" testId="hjb-confidence" />
                            </div>
                        </Panel>
                        <div className="grid grid-cols-1 gap-4">
                            <StatTile label="Value @ spot" value={fmt(data.value_at_current_price, 2)} testId="hjb-value" />
                            <StatTile label="Risk aversion \u03b3" value={fmt(data.risk_aversion_used, 1)} tone="accent" testId="hjb-gamma" />
                        </div>
                    </div>

                    <Panel title="Value function V(x, 0) & optimal policy a*(x)" className="mb-6">
                        <SafeChart height={380}>
                            <ResponsiveContainer width="100%" height={380}>
                                <ComposedChart data={chartData} margin={{ top: 10, right: 16, bottom: 8, left: 4 }}>
                                    <defs>
                                        <linearGradient id="hjb-policy-grad" x1="0" y1="0" x2="0" y2="1">
                                            <stop offset="0%" stopColor="#4F8BFF" stopOpacity={0.35} />
                                            <stop offset="100%" stopColor="#4F8BFF" stopOpacity={0.03} />
                                        </linearGradient>
                                    </defs>
                                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} vertical={false} />
                                    <XAxis dataKey="x" {...axisCommon} type="number" domain={["dataMin", "dataMax"]}
                                        tickFormatter={(v) => Number(v).toFixed(0)} />
                                    <YAxis yAxisId="v" {...axisCommon} width={52}
                                        tickFormatter={(v) => Number(v).toExponential(0)} />
                                    <YAxis yAxisId="p" orientation="right" {...axisCommon} domain={[-1.2, 1.2]}
                                        ticks={[-1, 0, 1]} width={36} tickFormatter={(v) => ACTION_NAME[String(v)] || v} />
                                    <Tooltip contentStyle={tooltipStyle}
                                        labelFormatter={(v) => `price ${Number(v).toFixed(2)}`}
                                        formatter={(val, name) =>
                                            name === "policy"
                                                ? [ACTION_NAME[String(Math.round(val))] || val, "action"]
                                                : [Number(val).toExponential(3), "value"]} />
                                    {price != null && (
                                        <ReferenceLine yAxisId="v" x={price} stroke="#E6EAF2" strokeDasharray="4 3"
                                            label={{ value: "spot", fill: "#94A3B8", fontSize: 10, position: "top" }} />
                                    )}
                                    <Area yAxisId="p" type="stepAfter" dataKey="policy" stroke="#4F8BFF"
                                        strokeWidth={1.5} fill="url(#hjb-policy-grad)" isAnimationActive={false} />
                                    <Line yAxisId="v" type="monotone" dataKey="value" stroke="#00E5C0"
                                        strokeWidth={2} dot={false} isAnimationActive={false} />
                                </ComposedChart>
                            </ResponsiveContainer>
                        </SafeChart>
                        <div className="mt-3 flex flex-wrap items-center gap-4 text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500">
                            <span className="flex items-center gap-2"><span className="w-3 h-3" style={{ background: "#00E5C0" }} /> value V(x,0)</span>
                            <span className="flex items-center gap-2"><span className="w-3 h-3" style={{ background: "#4F8BFF" }} /> policy a*(x)</span>
                        </div>
                    </Panel>

                    <Panel title="Parameter field \u00b7 geometry \u2192 SDE">
                        <ParameterFieldPanel field={data.parameter_field} />
                    </Panel>
                </>
            )}
        </div>
    );
};

export default HjbPolicyPage;
