/**
 * SandboxDashboardPage.jsx
 * ────────────────────────────────────────────────────────────────────────────
 * Quant Sandbox — backtest comparison of three strategies on the same window:
 *   • Buy & Hold (benchmark)
 *   • Static HJB (Merton closed-form, fixed γ)
 *   • Regime-Aware HJB (γ modulated by a Gaussian HMM)
 *
 * Includes:
 *   • Top control bar (ticker + date range + capital + γ + n_regimes)
 *   • Recharts ComposedChart with 3 equity curves + grey area overlay for
 *     high-vol regime windows.
 *   • Side-by-side comparison table (CAGR, Vol, Sharpe, Sortino, MDD).
 *   • Inline Quant Agent panel (Risk Manager mode) that streams a
 *     diagnostic via SSE with the full backtest payload attached.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
    Activity,
    Loader2,
    Network,
    PlayCircle,
    Sparkles,
    TrendingUp,
} from "lucide-react";
import {
    Area,
    CartesianGrid,
    ComposedChart,
    Legend,
    Line,
    ResponsiveContainer,
    Tooltip,
    XAxis,
    YAxis,
} from "recharts";

import { PageHeader, Panel, PALETTE, StatusBadge } from "../../components/quant/shared/primitives";
import {
    fetchQuantAgentStatus,
    postSandboxBacktest,
    streamQuantAgentAnalyze,
} from "../../lib/api";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const todayISO = () => new Date().toISOString().slice(0, 10);
const yearsAgoISO = (n) => {
    const d = new Date();
    d.setFullYear(d.getFullYear() - n);
    return d.toISOString().slice(0, 10);
};

const fmt = (v, d = 2) => (v == null || Number.isNaN(Number(v)) ? "—" : Number(v).toFixed(d));
const fmtPct = (v, d = 2) => (v == null || Number.isNaN(Number(v)) ? "—" : `${(Number(v) * 100).toFixed(d)}%`);
const fmtSigned = (v, d = 2) => {
    if (v == null || Number.isNaN(Number(v))) return "—";
    const sign = Number(v) >= 0 ? "+" : "";
    return `${sign}${(Number(v) * 100).toFixed(d)}%`;
};

const STRAT_META = {
    buy_and_hold: { label: "Buy & Hold", color: "#64748B", dashed: false },
    static_hjb: { label: "Static HJB", color: "#3B82F6", dashed: false },
    regime_aware_hjb: { label: "Regime-Aware HJB", color: "#00E5C0", dashed: false },
};

// ---------------------------------------------------------------------------
// Equity chart with regime overlay
// ---------------------------------------------------------------------------

function buildChartData(result) {
    if (!result || !result.dates) return { rows: [], chartMin: 0, chartMax: 0 };
    const dates = result.dates;
    const strategies = result.strategies || {};
    const regimePath = (result.regimes && result.regimes.regime_path) || [];
    const highIdx = (result.regimes && result.regimes.high_vol_state_index) ?? -1;

    // Bound the highVolBand to the chart's max equity so the area is visible.
    let chartMax = 0;
    for (const name of Object.keys(strategies)) {
        const eq = strategies[name].equity || [];
        for (const v of eq) if (Number.isFinite(v) && v > chartMax) chartMax = v;
    }
    const chartMin = result.initial_capital || 1000;
    const ceiling = chartMax * 1.05;

    const rows = dates.map((dt, i) => {
        const isHigh = regimePath[i] === highIdx;
        return {
            date: dt,
            buy_and_hold: strategies.buy_and_hold?.equity?.[i],
            static_hjb: strategies.static_hjb?.equity?.[i],
            regime_aware_hjb: strategies.regime_aware_hjb?.equity?.[i],
            highVolBand: isHigh ? ceiling : null,
        };
    });
    return { rows, chartMin: chartMin * 0.85, chartMax: ceiling };
}

const ChartTooltip = ({ active, payload, label }) => {
    if (!active || !payload || !payload.length) return null;
    return (
        <div className="border border-[#1B2335] bg-[#0A0F1C]/95 backdrop-blur px-3 py-2 text-[11px] font-mono">
            <div className="text-slate-400 mb-1">{label}</div>
            {payload
                .filter((p) => p.dataKey !== "highVolBand")
                .map((p) => (
                    <div key={p.dataKey} className="flex items-center gap-2">
                        <span
                            className="inline-block w-2 h-2"
                            style={{ background: p.stroke || p.color }}
                        />
                        <span className="text-slate-500">{STRAT_META[p.dataKey]?.label || p.dataKey}:</span>
                        <span className="text-slate-100 ml-auto">{fmt(p.value)}</span>
                    </div>
                ))}
            {payload.find((p) => p.dataKey === "highVolBand" && p.value != null) ? (
                <div className="mt-1 pt-1 border-t border-[#1B2335] text-[10px] text-[#FFB020]">
                    HIGH-VOL REGIME
                </div>
            ) : null}
        </div>
    );
};

function EquityChart({ result }) {
    const { rows, chartMin, chartMax } = useMemo(() => buildChartData(result), [result]);
    if (!rows.length) {
        return (
            <div className="h-[360px] flex items-center justify-center text-[11px] font-mono text-slate-600">
                run a simulation to see the equity curves
            </div>
        );
    }
    // Only tick a handful of dates so the X-axis stays readable.
    const tickStep = Math.max(1, Math.floor(rows.length / 8));
    const xTicks = rows.filter((_, i) => i % tickStep === 0).map((r) => r.date);

    return (
        <div className="h-[360px]" data-testid="equity-chart">
            <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={rows} margin={{ top: 8, right: 16, bottom: 30, left: 56 }}>
                    <defs>
                        <linearGradient id="highVolGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#FFB020" stopOpacity={0.18} />
                            <stop offset="100%" stopColor="#FFB020" stopOpacity={0.03} />
                        </linearGradient>
                    </defs>
                    <CartesianGrid stroke="#1B2335" strokeDasharray="2 4" />
                    <XAxis
                        dataKey="date"
                        ticks={xTicks}
                        tick={{ fill: "#64748B", fontSize: 10, fontFamily: "JetBrains Mono, monospace" }}
                    />
                    <YAxis
                        domain={[chartMin, chartMax]}
                        tick={{ fill: "#64748B", fontSize: 10, fontFamily: "JetBrains Mono, monospace" }}
                        tickFormatter={(v) => v.toFixed(0)}
                    />
                    <Tooltip content={<ChartTooltip />} />
                    <Legend
                        wrapperStyle={{ fontFamily: "JetBrains Mono, monospace", fontSize: 10, color: "#64748B" }}
                    />
                    {/* High-vol regime band drawn underneath the lines. */}
                    <Area
                        type="step"
                        dataKey="highVolBand"
                        stroke="none"
                        fill="url(#highVolGrad)"
                        isAnimationActive={false}
                        connectNulls={false}
                        name="High-vol regime"
                    />
                    {Object.entries(STRAT_META).map(([key, meta]) => (
                        <Line
                            key={key}
                            type="monotone"
                            dataKey={key}
                            stroke={meta.color}
                            strokeWidth={1.6}
                            dot={false}
                            isAnimationActive={false}
                            name={meta.label}
                        />
                    ))}
                </ComposedChart>
            </ResponsiveContainer>
        </div>
    );
}

// ---------------------------------------------------------------------------
// Wasserstein shift chart
// ---------------------------------------------------------------------------

const WassTooltip = ({ active, payload, label }) => {
    if (!active || !payload || !payload.length) return null;
    const v = payload[0]?.value;
    return (
        <div className="border border-[#1B2335] bg-[#0A0F1C]/95 backdrop-blur px-3 py-2 text-[11px] font-mono">
            <div className="text-slate-400">{label}</div>
            <div className="text-[#8B5CF6]">W₁/σ: {v == null ? "—" : Number(v).toFixed(4)}</div>
        </div>
    );
};

function WassersteinChart({ result }) {
    const rows = useMemo(() => {
        if (!result?.dates || !result?.wasserstein?.series) return [];
        const dates = result.dates;
        const series = result.wasserstein.series;
        return dates.map((d, i) => ({
            date: d,
            wass: series[i] == null ? null : Number(series[i]),
        }));
    }, [result]);

    if (!rows.length) {
        return (
            <div className="h-[140px] flex items-center justify-center text-[11px] font-mono text-slate-600">
                run a simulation to see the Wasserstein shift series
            </div>
        );
    }
    const tickStep = Math.max(1, Math.floor(rows.length / 8));
    const xTicks = rows.filter((_, i) => i % tickStep === 0).map((r) => r.date);
    const maxY = Math.max(0.1, ...rows.map((r) => (r.wass == null ? 0 : r.wass))) * 1.1;

    return (
        <div className="h-[140px]" data-testid="wasserstein-chart">
            <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={rows} margin={{ top: 4, right: 16, bottom: 24, left: 56 }}>
                    <defs>
                        <linearGradient id="wassGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#8B5CF6" stopOpacity={0.75} />
                            <stop offset="100%" stopColor="#8B5CF6" stopOpacity={0.05} />
                        </linearGradient>
                    </defs>
                    <CartesianGrid stroke="#1B2335" strokeDasharray="2 4" />
                    <XAxis
                        dataKey="date"
                        ticks={xTicks}
                        tick={{ fill: "#64748B", fontSize: 10, fontFamily: "JetBrains Mono, monospace" }}
                    />
                    <YAxis
                        domain={[0, maxY]}
                        tick={{ fill: "#64748B", fontSize: 10, fontFamily: "JetBrains Mono, monospace" }}
                        tickFormatter={(v) => v.toFixed(2)}
                    />
                    <Tooltip content={<WassTooltip />} />
                    <Area
                        type="monotone"
                        dataKey="wass"
                        stroke="#8B5CF6"
                        strokeWidth={1.2}
                        fill="url(#wassGrad)"
                        isAnimationActive={false}
                        connectNulls={false}
                        name="1-Wasserstein / σ"
                    />
                </ComposedChart>
            </ResponsiveContainer>
        </div>
    );
}

// ---------------------------------------------------------------------------
// Metrics comparison table
// ---------------------------------------------------------------------------

const METRIC_ROWS = [
    { key: "total_return", label: "Total Return", fmt: fmtSigned, higherIsBetter: true },
    { key: "cagr", label: "CAGR", fmt: fmtSigned, higherIsBetter: true },
    { key: "annualized_vol", label: "Annualized Vol", fmt: fmtPct, higherIsBetter: false },
    { key: "sharpe", label: "Sharpe (rf=4%)", fmt: fmt, higherIsBetter: true },
    { key: "sortino", label: "Sortino", fmt: fmt, higherIsBetter: true },
    { key: "max_drawdown", label: "Max Drawdown", fmt: fmtSigned, higherIsBetter: true },
];

function findBest(values, higherIsBetter) {
    const cleaned = values.map((v, i) => ({ v, i })).filter(({ v }) => Number.isFinite(v));
    if (cleaned.length === 0) return -1;
    cleaned.sort((a, b) => (higherIsBetter ? b.v - a.v : a.v - b.v));
    return cleaned[0].i;
}

const CONCENTRATION_COLORS = {
    LOW: "#00E5C0",
    MODERATE: "#FFB020",
    HIGH: "#FF4D5E",
    "N/A": "#64748B",
};

/** Strategy whose historical return looks best, and whether that's an artifact
 * of a handful of lucky days rather than consistent skill (see HUT 2025/2026
 * audit: a +95% headline return turned out to be 96% explained by 3 days). */
function bestStrategyConcentration(result) {
    if (!result?.strategies) return null;
    const names = ["buy_and_hold", "static_hjb", "regime_aware_hjb"];
    const returns = names.map((n) => result.strategies[n]?.metrics?.total_return);
    const bestIdx = findBest(returns, true);
    if (bestIdx < 0) return null;
    const bestName = names[bestIdx];
    const c = result.strategies[bestName]?.concentration;
    if (!c) return null;
    return { name: bestName, label: STRAT_META[bestName]?.label || bestName, ...c };
}

function ConcentrationRow({ result }) {
    if (!result || !result.strategies) return null;
    const strategies = result.strategies;
    const names = ["buy_and_hold", "static_hjb", "regime_aware_hjb"];
    return (
        <tr className="border-b border-[#1B233544]">
            <td className="px-3 py-2 text-slate-400">
                <span title="% of total log-return owed to the best 1-5 days. HIGH means the apparent historical edge depends on a handful of days, not consistent skill — see the system note.">
                    Return Concentration
                </span>
            </td>
            {names.map((n) => {
                const c = strategies[n]?.concentration;
                const flag = c?.return_concentration_flag;
                const color = CONCENTRATION_COLORS[flag] || "#64748B";
                return (
                    <td key={n} className="px-3 py-2 text-right" data-testid={`metric-${n}-concentration`}>
                        {c ? (
                            <span
                                className="inline-flex items-center px-1.5 py-0.5 text-[9px] font-mono uppercase tracking-[0.12em] border"
                                style={{ color, borderColor: `${color}55`, background: `${color}10` }}
                                title={
                                    c.top5_pct_of_return != null
                                        ? `top-5 days = ${c.top5_pct_of_return.toFixed(0)}% of total log-return`
                                        : "total return non-positive — no gain to attribute"
                                }
                            >
                                {flag}
                            </span>
                        ) : (
                            <span className="text-slate-600">—</span>
                        )}
                    </td>
                );
            })}
        </tr>
    );
}

function MetricsTable({ result }) {
    if (!result || !result.strategies) return null;
    const strategies = result.strategies;
    const names = ["buy_and_hold", "static_hjb", "regime_aware_hjb"];
    return (
        <div
            data-testid="metrics-table"
            className="overflow-hidden"
            style={{
                background: "linear-gradient(180deg, rgba(14,20,34,0.55), rgba(7,11,20,0.85))",
                backdropFilter: "blur(14px)",
                WebkitBackdropFilter: "blur(14px)",
                border: "1px solid #1B233599",
            }}
        >
            <table className="w-full text-[11px] font-mono">
                <thead>
                    <tr className="border-b border-[#1B2335]">
                        <th className="px-3 py-2.5 text-left text-slate-500 uppercase tracking-[0.18em]">Metric</th>
                        {names.map((n) => (
                            <th key={n} className="px-3 py-2.5 text-right text-slate-500 uppercase tracking-[0.18em]">
                                <div className="flex items-center justify-end gap-2">
                                    <span
                                        className="inline-block w-2 h-2"
                                        style={{ background: STRAT_META[n].color }}
                                    />
                                    {STRAT_META[n].label}
                                </div>
                            </th>
                        ))}
                    </tr>
                </thead>
                <tbody>
                    {METRIC_ROWS.map((row) => {
                        const values = names.map((n) => strategies[n]?.metrics?.[row.key]);
                        const bestIdx = findBest(values, row.higherIsBetter);
                        return (
                            <tr key={row.key} className="border-b border-[#1B233544]">
                                <td className="px-3 py-2 text-slate-400">{row.label}</td>
                                {names.map((n, i) => (
                                    <td
                                        key={n}
                                        className="px-3 py-2 text-right"
                                        data-testid={`metric-${n}-${row.key}`}
                                    >
                                        <span
                                            className={
                                                i === bestIdx
                                                    ? "text-[#00E5C0] font-semibold"
                                                    : "text-slate-300"
                                            }
                                        >
                                            {row.fmt(values[i])}
                                        </span>
                                    </td>
                                ))}
                            </tr>
                        );
                    })}
                    <ConcentrationRow result={result} />
                </tbody>
            </table>
        </div>
    );
}

// ---------------------------------------------------------------------------
// Risk Manager agent panel (streaming, backtest attached)
// ---------------------------------------------------------------------------

const RM_PRESETS = [
    {
        id: "risk-assessment",
        label: "Risk assessment",
        build: () =>
            "Acting as Risk Manager, did the regime-aware policy successfully prevent drawdowns vs. the static HJB? " +
            "Compare Sharpe / Sortino / MDD. ≤5 sentences.",
    },
    {
        id: "regime-attribution",
        label: "Regime attribution",
        build: () =>
            "Use the Markov transition matrix and the fraction of high-vol days to explain WHY the regime-aware " +
            "policy did or did not outperform on a risk-adjusted basis. ≤5 sentences.",
    },
    {
        id: "diagnostic",
        label: "Diagnostic next steps",
        build: () =>
            "If the regime-aware policy underperformed on Sharpe, propose 3 specific diagnostic next steps " +
            "(γ-multiplier retune, n_states bump, refit cadence, etc.) — each with a concrete number.",
    },
];

function RiskManagerPanel({ result, ticker }) {
    const [status, setStatus] = useState(null);
    const [query, setQuery] = useState(RM_PRESETS[0].build());
    const [streaming, setStreaming] = useState(false);
    const [text, setText] = useState("");
    const [meta, setMeta] = useState(null);
    const [error, setError] = useState(null);
    const ctrlRef = useRef(null);

    useEffect(() => {
        fetchQuantAgentStatus()
            .then(setStatus)
            .catch(() => setStatus({ configured: false, model: null }));
    }, []);

    const stop = useCallback(() => {
        if (ctrlRef.current) {
            ctrlRef.current.abort();
            ctrlRef.current = null;
        }
        setStreaming(false);
    }, []);

    const run = useCallback(
        (overrideQuery) => {
            if (!result || !ticker) return;
            stop();
            const q = (overrideQuery ?? query ?? "").trim() || "Evaluate the backtest.";
            setStreaming(true);
            setError(null);
            setText("");
            setMeta(null);
            ctrlRef.current = streamQuantAgentAnalyze(
                { ticker, query: q, lookback_days: 252, backtest: result },
                (ev) => {
                    if (ev.type === "context") {
                        setMeta({
                            model: ev.model,
                            timestamp_utc: ev.timestamp_utc,
                            screener_status: ev.screener_status,
                        });
                    } else if (ev.type === "delta") {
                        setText((t) => t + (ev.text || ""));
                    } else if (ev.type === "done") {
                        setStreaming(false);
                        ctrlRef.current = null;
                    } else if (ev.type === "error") {
                        setError(ev.message || "stream error");
                        setStreaming(false);
                        ctrlRef.current = null;
                    }
                },
            );
        },
        [result, ticker, query, stop],
    );

    useEffect(() => () => stop(), [stop]);

    return (
        <Panel
            title="Risk Manager · Gemini"
            subtitle={
                status?.model
                    ? `model · ${status.model} · backtest attached`
                    : "model · —"
            }
            badge={<StatusBadge status={status?.configured ? "live" : "error"} />}
            testId="risk-manager-panel"
        >
            <div className="flex flex-col gap-3">
                <div className="flex items-center justify-between gap-3">
                    <div className="text-[11px] font-mono text-slate-400">
                        {result
                            ? <>Backtest: <span className="text-[#00E5C0]">{result.ticker}</span> · {result.start_date} → {result.end_date} · {result.n_bars} bars</>
                            : "Run a simulation first to enable Risk Manager."}
                    </div>
                    <div className="flex items-center gap-2">
                        {streaming ? (
                            <button
                                type="button"
                                onClick={stop}
                                data-testid="rm-stop-button"
                                className="inline-flex items-center gap-2 px-3 py-2 border border-[#FF4D5E55] bg-[#FF4D5E12] text-[11px] font-mono uppercase tracking-[0.2em] text-[#FF4D5E] hover:bg-[#FF4D5E22] transition-colors"
                            >
                                <Loader2 size={12} className="animate-spin" />
                                Stop
                            </button>
                        ) : (
                            <button
                                type="button"
                                onClick={() => run()}
                                disabled={!result || !status?.configured}
                                data-testid="rm-analyze-button"
                                className="inline-flex items-center gap-2 px-4 py-2 border border-[#00E5C055] bg-[#00E5C012] text-[11px] font-mono uppercase tracking-[0.2em] text-[#00E5C0] hover:bg-[#00E5C022] disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                            >
                                <Sparkles size={12} />
                                Ask Risk Manager
                            </button>
                        )}
                    </div>
                </div>

                <textarea
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    rows={3}
                    placeholder="Ask the Risk Manager about the backtest…"
                    data-testid="rm-query-input"
                    className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-[#2A3550]"
                />

                <div className="flex flex-wrap gap-2">
                    {RM_PRESETS.map((p) => (
                        <button
                            key={p.id}
                            type="button"
                            onClick={() => {
                                const q = p.build();
                                setQuery(q);
                                run(q);
                            }}
                            disabled={!result || streaming || !status?.configured}
                            data-testid={`rm-preset-${p.id}`}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 border border-[#1B2335] hover:border-[#00E5C055] hover:text-[#00E5C0] text-[10px] font-mono uppercase tracking-[0.18em] text-slate-400 transition-colors disabled:opacity-40 disabled:cursor-not-allowed disabled:hover:border-[#1B2335] disabled:hover:text-slate-400"
                        >
                            <Sparkles size={10} />
                            {p.label}
                        </button>
                    ))}
                </div>

                {error ? (
                    <div
                        data-testid="rm-error"
                        className="border border-[#FF4D5E55] bg-[#FF4D5E12] px-3 py-2 text-[11px] font-mono text-[#FF4D5E]"
                    >
                        {error}
                    </div>
                ) : null}

                {(text || streaming) ? (
                    <div
                        data-testid="rm-response"
                        className="border border-[#1B2335] p-4 text-[12px] leading-relaxed text-slate-200 whitespace-pre-wrap min-h-[80px] relative"
                        style={{
                            fontFamily: "Inter, system-ui, sans-serif",
                            background: "linear-gradient(180deg, rgba(0,229,192,0.04), rgba(7,11,20,0.95))",
                        }}
                    >
                        {text}
                        {streaming ? (
                            <span
                                aria-hidden="true"
                                className="inline-block w-2 h-3.5 ml-0.5 -mb-0.5 bg-[#00E5C0] animate-pulse"
                            />
                        ) : null}
                        {meta && !streaming ? (
                            <div className="mt-3 pt-3 border-t border-[#1B2335] text-[10px] font-mono text-slate-600">
                                {meta.model} · {meta.timestamp_utc} · risk-manager mode
                            </div>
                        ) : null}
                    </div>
                ) : null}
            </div>
        </Panel>
    );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

export default function SandboxDashboardPage() {
    const [ticker, setTicker] = useState("SPY");
    const [startDate, setStartDate] = useState(yearsAgoISO(2));
    const [endDate, setEndDate] = useState(todayISO());
    const [capital, setCapital] = useState(1000);
    const [gamma, setGamma] = useState(2.0);
    const [nRegimes, setNRegimes] = useState(2);
    const [trainWindow, setTrainWindow] = useState(252);
    const [refitEvery, setRefitEvery] = useState(20);
    const [wassWindow, setWassWindow] = useState(63);
    const [result, setResult] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);

    const run = useCallback(async () => {
        setLoading(true);
        setError(null);
        try {
            const out = await postSandboxBacktest({
                ticker,
                start_date: startDate,
                end_date: endDate,
                initial_capital: Number(capital),
                base_gamma: Number(gamma),
                n_regimes: Number(nRegimes),
                train_window: Number(trainWindow),
                refit_every: Number(refitEvery),
                wasserstein_window: Number(wassWindow),
            });
            setResult(out);
        } catch (err) {
            setError(err?.response?.data?.detail || err.message || "backtest failed");
            setResult(null);
        } finally {
            setLoading(false);
        }
    }, [ticker, startDate, endDate, capital, gamma, nRegimes, trainWindow, refitEvery, wassWindow]);

    const regimes = result?.regimes;
    const highVolFrac = useMemo(() => {
        if (!regimes?.regime_path?.length) return null;
        const hi = regimes.high_vol_state_index;
        const n = regimes.regime_path.length;
        return regimes.regime_path.filter((s) => s === hi).length / n;
    }, [regimes]);
    const wassMax = result?.wasserstein?.max;
    const wassMean = result?.wasserstein?.mean;
    const bestConcentration = useMemo(() => bestStrategyConcentration(result), [result]);

    return (
        <div className="px-6 py-8 max-w-[1480px] mx-auto" data-testid="sandbox-page">
            <PageHeader
                kicker="Quant Sandbox · Walk-Forward · OOS"
                title="Regime-Switching"
                accent="HJB Backtest"
                description={
                    "Strict walk-forward backtest with rolling HMM refit on the filtration 𝓕ₜ. " +
                    "All metrics reported are Out-Of-Sample. A 1-Wasserstein distributional shift " +
                    "metric on adjacent return windows anticipates regime transitions."
                }
                actions={<StatusBadge status={result ? "live" : "idle"} />}
            />

            {/* Top control bar */}
            <Panel title="Simulation parameters" className="mb-6">
                <div className="grid grid-cols-2 lg:grid-cols-12 gap-3 items-end">
                    <div className="lg:col-span-2">
                        <label className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 block mb-1.5">
                            Ticker
                        </label>
                        <input
                            type="text"
                            value={ticker}
                            onChange={(e) => setTicker(e.target.value.toUpperCase())}
                            data-testid="sandbox-ticker"
                            className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                        />
                    </div>
                    <div className="lg:col-span-2">
                        <label className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 block mb-1.5">
                            Start date
                        </label>
                        <input
                            type="date"
                            value={startDate}
                            onChange={(e) => setStartDate(e.target.value)}
                            data-testid="sandbox-start"
                            className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                        />
                    </div>
                    <div className="lg:col-span-2">
                        <label className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 block mb-1.5">
                            End date
                        </label>
                        <input
                            type="date"
                            value={endDate}
                            onChange={(e) => setEndDate(e.target.value)}
                            data-testid="sandbox-end"
                            className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                        />
                    </div>
                    <div className="lg:col-span-2">
                        <label className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 block mb-1.5">
                            Capital
                        </label>
                        <input
                            type="number"
                            min={100}
                            value={capital}
                            onChange={(e) => setCapital(e.target.value)}
                            data-testid="sandbox-capital"
                            className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                        />
                    </div>
                    <div className="lg:col-span-1">
                        <label className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 block mb-1.5">
                            γ base
                        </label>
                        <input
                            type="number"
                            min={0.1}
                            step={0.1}
                            value={gamma}
                            onChange={(e) => setGamma(e.target.value)}
                            data-testid="sandbox-gamma"
                            className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                        />
                    </div>
                    <div className="lg:col-span-1">
                        <label className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 block mb-1.5">
                            Regimes
                        </label>
                        <select
                            value={nRegimes}
                            onChange={(e) => setNRegimes(e.target.value)}
                            data-testid="sandbox-regimes"
                            className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                        >
                            <option value={2}>2</option>
                            <option value={3}>3</option>
                        </select>
                    </div>
                    <div className="lg:col-span-1">
                        <label className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 block mb-1.5">
                            Train win
                        </label>
                        <input
                            type="number"
                            min={120}
                            max={1260}
                            value={trainWindow}
                            onChange={(e) => setTrainWindow(e.target.value)}
                            data-testid="sandbox-trainwin"
                            className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                        />
                    </div>
                    <div className="lg:col-span-1">
                        <label className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 block mb-1.5">
                            Refit /N
                        </label>
                        <input
                            type="number"
                            min={1}
                            max={120}
                            value={refitEvery}
                            onChange={(e) => setRefitEvery(e.target.value)}
                            data-testid="sandbox-refit"
                            className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                        />
                    </div>
                    <div className="lg:col-span-1">
                        <label className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 block mb-1.5">
                            W-win
                        </label>
                        <input
                            type="number"
                            min={20}
                            max={252}
                            value={wassWindow}
                            onChange={(e) => setWassWindow(e.target.value)}
                            data-testid="sandbox-wasswin"
                            className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                        />
                    </div>
                    <div className="lg:col-span-2">
                        <button
                            type="button"
                            onClick={run}
                            disabled={loading}
                            data-testid="sandbox-run-button"
                            className="w-full inline-flex items-center justify-center gap-2 px-4 py-2 border border-[#00E5C055] bg-[#00E5C012] text-[11px] font-mono uppercase tracking-[0.2em] text-[#00E5C0] hover:bg-[#00E5C022] disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                        >
                            {loading ? <Loader2 size={12} className="animate-spin" /> : <PlayCircle size={12} />}
                            {loading ? "Walk-forward…" : "Run Simulation"}
                        </button>
                    </div>
                </div>
            </Panel>

            {error ? (
                <div
                    data-testid="sandbox-error"
                    className="mb-6 border border-[#FF4D5E55] bg-[#FF4D5E12] px-4 py-3 text-[11px] font-mono text-[#FF4D5E]"
                >
                    {error}
                </div>
            ) : null}

            {bestConcentration?.return_concentration_flag === "HIGH" ? (
                <div
                    data-testid="sandbox-concentration-warning"
                    className="mb-6 border border-[#FFB020]/40 bg-[#FFB020]/[0.06] px-4 py-3 text-[11px] font-mono text-[#FFB020]/90 leading-relaxed"
                >
                    ⚠ Il rendimento migliore ({bestConcentration.label}) ha concentrazione ALTA: i top-5 giorni
                    spiegano {bestConcentration.top5_pct_of_return?.toFixed(0) ?? "—"}% del rendimento log totale.
                    Non è un segnale di skill sistematica — dipende da una manciata di giorni, non riproducibile a comando.
                </div>
            ) : null}

            {/* Summary tiles */}
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-6">
                <SummaryTile
                    icon={TrendingUp}
                    label="OOS Bars · Window"
                    value={result?.n_oos_bars ?? "—"}
                    hint={result ? `${result.start_date} → ${result.end_date}` : ""}
                />
                <SummaryTile
                    icon={Network}
                    label="HMM refits"
                    value={regimes?.n_refits ?? "—"}
                    hint={
                        regimes?.fallback
                            ? "FALLBACK 1-state"
                            : regimes
                            ? `every ${regimes.refit_every} bars · train win ${regimes.train_window}`
                            : ""
                    }
                    color={regimes?.fallback ? PALETTE.warn : PALETTE.blue}
                />
                <SummaryTile
                    icon={Activity}
                    label="High-vol days (OOS)"
                    value={highVolFrac == null ? "—" : `${(highVolFrac * 100).toFixed(1)}%`}
                    hint={result ? `Δγ × ${regimes?.regime_multipliers?.high_vol ?? "—"}` : ""}
                    color={PALETTE.warn}
                />
                <SummaryTile
                    icon={Sparkles}
                    label="Wasserstein peak"
                    value={wassMax == null ? "—" : wassMax.toFixed(3)}
                    hint={wassMean == null ? "" : `mean ${wassMean.toFixed(3)} · 1-W / σ`}
                    color={PALETTE.purple}
                />
            </div>

            {/* Chart + table */}
            <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 mb-6">
                <div className="xl:col-span-7">
                    <Panel
                        title="OOS Equity Curves"
                        subtitle="walk-forward · grey band = predicted high-vol regime"
                        testId="equity-panel"
                    >
                        <EquityChart result={result} />
                    </Panel>
                    <div className="mt-4">
                        <Panel
                            title="Wasserstein Shift Metric"
                            subtitle={`1-Wasserstein / σ · window ${result?.wasserstein_window ?? "—"} bars · anticipates regime break`}
                            testId="wasserstein-panel"
                        >
                            <WassersteinChart result={result} />
                        </Panel>
                    </div>
                </div>
                <div className="xl:col-span-5">
                    <Panel
                        title="OOS Performance Comparison"
                        subtitle="walk-forward · best per metric in teal · rf 4%"
                        bodyClassName="!p-0"
                        testId="metrics-panel"
                    >
                        <MetricsTable result={result} />
                    </Panel>
                </div>
            </div>

            {/* Risk Manager agent */}
            <RiskManagerPanel result={result} ticker={ticker} />

            <div className="mt-6 text-[10px] font-mono text-slate-600 leading-relaxed border-t border-[#1B2335] pt-4">
                <Activity size={10} className="inline-block mr-1.5 align-middle text-[#FFB020]" />
                Backtest sandbox · Informational only · Does not connect to any live execution venue.
            </div>
        </div>
    );
}

function SummaryTile({ icon: Icon, label, value, hint, color = PALETTE.accent }) {
    return (
        <div className="border border-[#1B2335] bg-[#0A0F1C] p-4 flex flex-col gap-1">
            <div className="flex items-center gap-2 text-[9px] font-mono uppercase tracking-[0.22em] text-slate-500">
                <Icon size={12} style={{ color }} />
                {label}
            </div>
            <div className="text-xl font-mono" style={{ color }}>
                {value}
            </div>
            {hint ? <div className="text-[10px] font-mono text-slate-600">{hint}</div> : null}
        </div>
    );
}
