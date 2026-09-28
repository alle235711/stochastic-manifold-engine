/**
 * HeatKernelPage — Module 3: heat-kernel propagation of geometric stress across
 * the peer-basket correlation graph. Shows a stress heatmap (asset × diffusion
 * time), a lead/lag ranking and the cross-asset systemic risk score.
 */

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
    ResponsiveContainer,
    LineChart,
    Line,
    XAxis,
    YAxis,
    CartesianGrid,
    Tooltip,
    Legend,
} from "recharts";

import { PageHeader, Panel, StatusBadge, RiskLight } from "../../components/quant/shared/primitives";
import { SafeChart } from "../../components/quant/shared/ChartErrorBoundary";
import { axisCommon, tooltipStyle, gridStroke } from "../../components/quant/shared/chartTheme";
import {
    DegradedBanner,
    LoadingBlock,
    ErrorBlock,
    PredictControls,
} from "../../components/quant/predict/PredictShared";
import { useHorizon } from "../../context/HorizonContext";
import { useTicker } from "../../context/TickerContext";
import { fetchPredictHeatKernel } from "../../lib/api";

const LINE_COLORS = ["#00E5C0", "#4F8BFF", "#A78BFA", "#FFB020", "#FF4D5E", "#34D399", "#F472B6", "#60A5FA", "#FBBF24", "#22D3EE"];

// stress heat color: low (calm, teal) -> mid (amber) -> high (red)
function heatColor(v) {
    const t = Math.max(0, Math.min(1, Number(v) || 0));
    let r, g, b;
    if (t < 0.5) {
        const k = t / 0.5; // teal -> amber
        r = Math.round(0 + k * 255);
        g = Math.round(229 + k * (176 - 229));
        b = Math.round(192 + k * (32 - 192));
    } else {
        const k = (t - 0.5) / 0.5; // amber -> red
        r = 255;
        g = Math.round(176 + k * (77 - 176));
        b = Math.round(32 + k * (94 - 32));
    }
    return `rgb(${r},${g},${b})`;
}

const riskState = (v) => (v > 0.66 ? "critical" : v > 0.4 ? "high" : "low");

const HeatKernelPage = () => {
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
            const res = await fetchPredictHeatKernel(ticker, { horizon: localHorizon });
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

    // memoised so the fallback `|| []` is a stable reference for the useMemo below
    const times = useMemo(() => data?.diffusion_times || [], [data]);
    const labels = useMemo(() => data?.labels || Object.keys(data?.heat_evolution || {}), [data]);

    const evolutionData = useMemo(() => {
        if (!data?.heat_evolution || !times.length) return [];
        return times.map((t, ti) => {
            const row = { t: `t=${t}` };
            labels.forEach((l) => {
                row[l] = data.heat_evolution[l]?.[ti] ?? 0;
            });
            return row;
        });
    }, [data, times, labels]);

    return (
        <div data-testid="heat-kernel-page">
            <PageHeader
                kicker="Modulo 3 · Heat Kernel su grafo"
                title="Heat Kernel"
                accent="Propagator"
                description="Propagazione dell'ostruzione geometrica attraverso il grafo di correlazione del paniere peer via equazione del calore u(t) = exp(-tL)·u(0). Heat elevato su un asset = stress geometrico in arrivo."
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
                <span>Anchor: <strong className="text-slate-200">{ticker}</strong></span>
                {data && <span>Peers: <strong className="text-slate-200">{labels.length}</strong></span>}
                {data?.n_edges != null && <span>Edges: <strong className="text-slate-200">{data.n_edges}</strong></span>}
                {data && <StatusBadge status={data.degraded ? "mock" : "live"} />}
            </div>

            {error && <div className="mb-6"><ErrorBlock error={error} testId="heat-error" /></div>}
            {data?.degraded && <DegradedBanner warnings={data.warnings} message="Peer basket / graph unavailable; heat propagation falling back to neutral." />}
            {loading && !data && <LoadingBlock label="propagating heat kernel" testId="heat-loading" />}

            {data && labels.length > 0 && (
                <>
                    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-6">
                        <RiskLight
                            label="Cross-asset systemic stress (mean heat @ t=5)"
                            posterior={data.cross_asset_risk_score ?? 0}
                            state={riskState(data.cross_asset_risk_score ?? 0)}
                            testId="heat-risk-light"
                        />
                        <div className="lg:col-span-2">
                            <Panel title="Heatmap · stress propagation" bodyClassName="overflow-x-auto">
                                <div className="min-w-[420px]">
                                    <div className="flex items-center">
                                        <div className="w-20 shrink-0 text-[10px] font-mono uppercase tracking-[0.2em] text-slate-600">asset</div>
                                        {times.map((t) => (
                                            <div key={t} className="flex-1 text-center text-[10px] font-mono text-slate-500">t={t}</div>
                                        ))}
                                    </div>
                                    {labels.map((l) => (
                                        <div key={l} className="flex items-center mt-1" data-testid={`heat-row-${l}`}>
                                            <div className={`w-20 shrink-0 text-[11px] font-mono ${l === ticker ? "text-[#00E5C0] font-semibold" : "text-slate-300"}`}>{l}</div>
                                            {times.map((t, ti) => {
                                                const v = data.heat_evolution[l]?.[ti] ?? 0;
                                                return (
                                                    <div key={t} className="flex-1 px-0.5">
                                                        <div
                                                            className="h-8 flex items-center justify-center text-[10px] font-mono"
                                                            style={{ background: heatColor(v), color: "#070B14" }}
                                                            title={`${l} @ t=${t}: ${v.toFixed(3)}`}
                                                        >
                                                            {v.toFixed(2)}
                                                        </div>
                                                    </div>
                                                );
                                            })}
                                        </div>
                                    ))}
                                    <div className="flex items-center gap-3 mt-4 text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500">
                                        <span>calm</span>
                                        <div className="flex-1 h-2" style={{ background: "linear-gradient(90deg,#00E5C0,#FFB020,#FF4D5E)" }} />
                                        <span>stress</span>
                                    </div>
                                </div>
                            </Panel>
                        </div>
                    </div>

                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
                        <Panel title="Heat evolution · u(t)">
                            <SafeChart height={300}>
                                <ResponsiveContainer width="100%" height={300}>
                                    <LineChart data={evolutionData} margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
                                        <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} vertical={false} />
                                        <XAxis dataKey="t" {...axisCommon} />
                                        <YAxis {...axisCommon} width={40} tickFormatter={(v) => Number(v).toFixed(2)} />
                                        <Tooltip contentStyle={tooltipStyle} />
                                        <Legend wrapperStyle={{ fontFamily: "JetBrains Mono, monospace", fontSize: 9 }} />
                                        {labels.map((l, i) => (
                                            <Line key={l} type="monotone" dataKey={l} stroke={LINE_COLORS[i % LINE_COLORS.length]}
                                                strokeWidth={l === ticker ? 2.5 : 1.2} dot={false} isAnimationActive={false} />
                                        ))}
                                    </LineChart>
                                </ResponsiveContainer>
                            </SafeChart>
                        </Panel>

                        <Panel title="Lead / lag ranking" bodyClassName="p-0">
                            <div className="max-h-[300px] overflow-y-auto">
                                <table className="w-full text-[11px] font-mono">
                                    <thead className="sticky top-0 bg-[#0A0F1C]">
                                        <tr className="text-slate-500 uppercase tracking-[0.15em] text-[9px]">
                                            <th className="text-left px-4 py-2">peer</th>
                                            <th className="text-right px-4 py-2">lag (d)</th>
                                            <th className="text-right px-4 py-2">heat t5</th>
                                            <th className="text-right px-4 py-2">dir</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {(data.lead_lag_ranking || []).map((r) => (
                                            <tr key={r.ticker} className="border-t border-[#141B2A]" data-testid={`leadlag-${r.ticker}`}>
                                                <td className="px-4 py-2 text-slate-200">{r.ticker}</td>
                                                <td className="px-4 py-2 text-right text-slate-300">{Number(r.lag_estimate_days).toFixed(2)}</td>
                                                <td className="px-4 py-2 text-right" style={{ color: heatColor(r.heat_t5) }}>{Number(r.heat_t5).toFixed(3)}</td>
                                                <td className="px-4 py-2 text-right">
                                                    <span className={r.direction === "LEADS" ? "text-[#FFB020]" : "text-[#4F8BFF]"}>{r.direction}</span>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        </Panel>
                    </div>
                </>
            )}
        </div>
    );
};

export default HeatKernelPage;
