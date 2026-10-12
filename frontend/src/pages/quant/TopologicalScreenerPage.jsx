/**
 * TopologicalScreenerPage.jsx
 * ────────────────────────────────────────────────────────────────────────────
 * Module 3 — Topological Quant Screener (EXPLORATORY).
 *
 * Renders:
 *   • basket editor + lookback/top-k controls
 *   • Betti & persistence-entropy banner (M0 + M1 aggregates)
 *   • Recharts scatter plot of the H0/H1 persistence diagram
 *   • Glassmorphism table of the M2 ranking (eccentricity, mean distance,
 *     closeness, spectral centrality, composite outlier z-score)
 *   • "Analizza con Quant Agent" panel that POSTs to /api/quant-agent/analyze
 *     (auto-injects the M3 screener context) and renders Gemini's reply
 *
 * Strictly informational — the screener does NOT modify any existing signal
 * or order logic.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
    Activity,
    Atom,
    ChevronDown,
    ChevronUp,
    Layers,
    Loader2,
    Network,
    RefreshCw,
    Sparkles,
    Sigma,
} from "lucide-react";
import {
    CartesianGrid,
    Legend,
    ReferenceLine,
    ResponsiveContainer,
    Scatter,
    ScatterChart,
    Tooltip,
    XAxis,
    YAxis,
    ZAxis,
} from "recharts";

import { PageHeader, Panel, PALETTE, StatusBadge } from "../../components/quant/shared/primitives";
import {
    fetchQuantAgentStatus,
    fetchScreenerFull,
    fetchScreenerTierC,
    streamQuantAgentAnalyze,
} from "../../lib/api";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const DEFAULT_BASKET = [
    "PLTR", "SOFI", "MARA", "RIOT", "SOXL", "TQQQ", "SPY",
    "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA",
    "QQQ", "IWM",
];

const fmt = (v, d = 4) => (v == null || Number.isNaN(Number(v)) ? "—" : Number(v).toFixed(d));
const fmtZ = (v) => (v == null || Number.isNaN(Number(v)) ? "—" : (Number(v) >= 0 ? "+" : "") + Number(v).toFixed(3));

function ScoreBar({ value, max = 2, color = PALETTE.accent }) {
    const v = Number.isFinite(value) ? value : 0;
    const pct = Math.max(0, Math.min(100, ((v + max) / (2 * max)) * 100));
    return (
        <div className="relative h-1.5 w-24 bg-[#0A0F1C] border border-[#1B2335]">
            <div
                className="absolute top-0 bottom-0"
                style={{
                    left: v < 0 ? `${pct}%` : "50%",
                    width: `${Math.abs(pct - 50)}%`,
                    background: color,
                    opacity: 0.75,
                }}
            />
            <div className="absolute top-0 bottom-0 left-1/2 w-px bg-[#2A3550]" />
        </div>
    );
}

// ---------------------------------------------------------------------------
// Persistence diagram (Recharts)
// ---------------------------------------------------------------------------

function buildDiagramSeries(m1, n_points) {
    if (!m1 || !m1.diagrams_summary) return { h0: [], h1: [], maxDeath: 1.5 };
    const series = { h0: [], h1: [], maxDeath: 1.5 };
    const collect = (key, payload, color) => {
        const top = (payload?.top_k || []).slice(0, 12);
        // top_k carries finite + the one ∞ bar (death=null).
        top.forEach((b) => {
            if (b.death == null) return;     // skip the ∞ feature (renders separately)
            series[key].push({
                birth: Number(b.birth),
                death: Number(b.death),
                lifespan: Number(b.lifespan),
                color,
            });
            if (Number(b.death) > series.maxDeath) series.maxDeath = Number(b.death);
        });
    };
    collect("h0", m1.diagrams_summary.H0, PALETTE.accent);
    collect("h1", m1.diagrams_summary.H1, PALETTE.purple);
    // Pad slightly above max death for the diagonal line.
    series.maxDeath = Math.min(series.maxDeath * 1.1 + 0.05, 3);
    return series;
}

const DiagramTooltip = ({ active, payload }) => {
    if (!active || !payload || !payload.length) return null;
    const p = payload[0].payload;
    return (
        <div className="border border-[#1B2335] bg-[#0A0F1C]/95 backdrop-blur px-3 py-2 text-[11px] font-mono">
            <div className="text-slate-400">birth: <span className="text-slate-100">{fmt(p.birth)}</span></div>
            <div className="text-slate-400">death: <span className="text-slate-100">{fmt(p.death)}</span></div>
            <div className="text-slate-400">lifespan: <span style={{ color: p.color }}>{fmt(p.lifespan)}</span></div>
        </div>
    );
};

function PersistenceDiagram({ m1, n_points }) {
    const { h0, h1, maxDeath } = useMemo(
        () => buildDiagramSeries(m1, n_points),
        [m1, n_points],
    );

    if (!m1) {
        return (
            <div className="h-[280px] flex items-center justify-center text-[11px] font-mono text-slate-600">
                no persistence data
            </div>
        );
    }

    return (
        <div className="h-[280px]">
            <ResponsiveContainer width="100%" height="100%">
                <ScatterChart margin={{ top: 10, right: 20, bottom: 32, left: 10 }}>
                    <CartesianGrid stroke="#1B2335" strokeDasharray="2 4" />
                    <XAxis
                        type="number"
                        dataKey="birth"
                        name="birth"
                        domain={[0, maxDeath]}
                        tick={{ fill: "#64748B", fontSize: 10, fontFamily: "JetBrains Mono, monospace" }}
                        label={{ value: "birth ε", position: "insideBottom", offset: -10, fill: "#64748B", fontSize: 10 }}
                    />
                    <YAxis
                        type="number"
                        dataKey="death"
                        name="death"
                        domain={[0, maxDeath]}
                        tick={{ fill: "#64748B", fontSize: 10, fontFamily: "JetBrains Mono, monospace" }}
                        label={{ value: "death ε", angle: -90, position: "insideLeft", fill: "#64748B", fontSize: 10 }}
                    />
                    <ZAxis dataKey="lifespan" range={[40, 240]} />
                    <Tooltip cursor={{ stroke: "#2A3550" }} content={<DiagramTooltip />} />
                    <ReferenceLine
                        segment={[{ x: 0, y: 0 }, { x: maxDeath, y: maxDeath }]}
                        stroke="#2A3550"
                        strokeDasharray="3 3"
                    />
                    <Legend
                        wrapperStyle={{ fontFamily: "JetBrains Mono, monospace", fontSize: 10, color: "#64748B" }}
                    />
                    <Scatter name="H₀ components" data={h0} fill={PALETTE.accent} />
                    <Scatter name="H₁ cycles" data={h1} fill={PALETTE.purple} />
                </ScatterChart>
            </ResponsiveContainer>
        </div>
    );
}

// ---------------------------------------------------------------------------
// M2 Ranking table (glassmorphism)
// ---------------------------------------------------------------------------

const HEADERS = [
    { key: "ticker", label: "TICKER", width: "12%", align: "left" },
    { key: "outlier_score", label: "OUTLIER Z", width: "18%", align: "right" },
    { key: "eccentricity", label: "ECCENTRICITY", width: "14%", align: "right" },
    { key: "mean_distance", label: "MEAN DIST", width: "14%", align: "right" },
    { key: "closeness", label: "CLOSENESS", width: "14%", align: "right" },
    { key: "spectral_centrality", label: "SPECTRAL CENT", width: "16%", align: "right" },
];

function RankingTable({ m2, selected, onSelect }) {
    const [sortKey, setSortKey] = useState("outlier_score");
    const [sortDir, setSortDir] = useState("desc");

    const sorted = useMemo(() => {
        if (!m2?.rows) return [];
        const dir = sortDir === "asc" ? 1 : -1;
        return [...m2.rows].sort((a, b) => {
            if (sortKey === "ticker") return dir * String(a.ticker).localeCompare(b.ticker);
            return dir * (Number(a[sortKey]) - Number(b[sortKey]));
        });
    }, [m2, sortKey, sortDir]);

    const toggleSort = (k) => {
        if (sortKey === k) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
        else { setSortKey(k); setSortDir(k === "ticker" ? "asc" : "desc"); }
    };

    if (!m2?.rows?.length) {
        return <div className="text-[11px] font-mono text-slate-600 py-6 text-center">no ranking data</div>;
    }

    return (
        <div
            data-testid="screener-ranking-table"
            className="relative overflow-hidden"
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
                        {HEADERS.map((h) => (
                            <th
                                key={h.key}
                                onClick={() => toggleSort(h.key)}
                                className="px-3 py-2.5 uppercase tracking-[0.18em] text-slate-500 cursor-pointer hover:text-slate-200 select-none"
                                style={{ textAlign: h.align, width: h.width }}
                            >
                                {h.label}
                                {sortKey === h.key ? (
                                    <span className="ml-1 text-[#00E5C0]">{sortDir === "asc" ? "↑" : "↓"}</span>
                                ) : null}
                            </th>
                        ))}
                    </tr>
                </thead>
                <tbody>
                    {sorted.map((row) => {
                        const isSel = row.ticker === selected;
                        return (
                            <tr
                                key={row.ticker}
                                onClick={() => onSelect(row.ticker)}
                                data-testid={`screener-row-${row.ticker}`}
                                className={`border-b border-[#1B233544] cursor-pointer transition-colors ${
                                    isSel ? "bg-[#00E5C012]" : "hover:bg-[#0A0F1C66]"
                                }`}
                            >
                                <td className="px-3 py-2 text-left">
                                    <span className={isSel ? "text-[#00E5C0]" : "text-slate-100"}>
                                        {row.ticker}
                                    </span>
                                </td>
                                <td className="px-3 py-2 text-right">
                                    <div className="flex items-center justify-end gap-2">
                                        <ScoreBar
                                            value={row.outlier_score}
                                            color={row.outlier_score >= 0 ? PALETTE.warn : PALETTE.blue}
                                        />
                                        <span className="text-slate-200 w-12 inline-block">
                                            {fmtZ(row.outlier_score)}
                                        </span>
                                    </div>
                                </td>
                                <td className="px-3 py-2 text-right text-slate-300">{fmt(row.eccentricity)}</td>
                                <td className="px-3 py-2 text-right text-slate-300">{fmt(row.mean_distance)}</td>
                                <td className="px-3 py-2 text-right text-slate-300">{fmt(row.closeness, 5)}</td>
                                <td className="px-3 py-2 text-right text-slate-300">{fmt(row.spectral_centrality, 5)}</td>
                            </tr>
                        );
                    })}
                </tbody>
            </table>
        </div>
    );
}

// ---------------------------------------------------------------------------
// Aggregates banner (M0 + M1)
// ---------------------------------------------------------------------------

function MetricTile({ icon: Icon, label, value, hint, color = PALETTE.accent, testId, signalBadge = false, badgeLabel, badgeTitle, children }) {
    return (
        <div
            data-testid={testId}
            className="border border-[#1B2335] bg-[#0A0F1C] p-4 flex flex-col gap-1"
        >
            <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-[9px] font-mono uppercase tracking-[0.22em] text-slate-500">
                    <Icon size={12} style={{ color }} />
                    {label}
                </div>
                {signalBadge ? (
                    <span
                        className="shrink-0 text-[8px] font-mono uppercase tracking-[0.14em] px-1.5 py-0.5 border border-[#FFB02055] text-[#FFB020] bg-[#FFB02010]"
                        title={badgeTitle || "No statistical validation of predictive power has been performed on this metric"}
                    >
                        {badgeLabel || "Unvalidated · descriptive only"}
                    </span>
                ) : null}
            </div>
            <div className="text-xl font-mono" style={{ color }}>
                {value}
            </div>
            {hint ? (
                <div className="text-[10px] font-mono text-slate-600">{hint}</div>
            ) : null}
            {children}
        </div>
    );
}

function tierCBadgeLabel(tierC, isSynthetic) {
    if (!tierC || isSynthetic) {
        return {
            label: "Unvalidated · descriptive only",
            title: isSynthetic
                ? "Tier C requires live market data"
                : "No statistical validation of predictive power has been performed on this metric",
        };
    }
    const { relationship_strength: rs, status } = tierC;
    if (status === "skipped_synthetic_data") {
        return { label: "Unvalidated · descriptive only", title: tierC.reason || "Synthetic data — Tier C skipped" };
    }
    if (status === "timeout") {
        return { label: "Unvalidated · descriptive only", title: "Tier C timed out before completing — partial or no result" };
    }
    if (rs === "insufficient_sample" || rs === "no_data") {
        return {
            label: "Unvalidated · descriptive only",
            title: rs === "insufficient_sample"
                ? `Insufficient aligned observations (N=${tierC.sample_size ?? "—"})`
                : "Tier C not run or no data",
        };
    }
    if (rs === "none_detected") {
        return { label: "Tested · no relationship found (1y sample)", title: "On-demand Tier C — see detail panel" };
    }
    if (rs === "weak") {
        return { label: "Tested · weak relationship (1y sample) — see detail", title: "On-demand Tier C — see detail panel" };
    }
    if (rs === "moderate") {
        return { label: "Tested · moderate relationship (1y sample) — see detail", title: "On-demand Tier C — see detail panel" };
    }
    return { label: "Unvalidated · descriptive only", title: "Tier C result unavailable" };
}

function TierCDetailPanel({ tierC }) {
    if (!tierC || tierC.status === "skipped_synthetic_data") return null;
    const fmtP = (v) => (v == null || Number.isNaN(Number(v)) ? "—" : Number(v).toFixed(4));
    const gr = tierC.granger || {};
    return (
        <div
            data-testid="tier-c-detail"
            className="mt-2 border border-[#1B2335] bg-[#070B14] p-3 text-[10px] font-mono text-slate-400 space-y-2"
        >
            <div className="text-[#FFB020] border-b border-[#1B233544] pb-2">
                Based on a 1-year on-demand sample. Short-window result — not a long-term statistical guarantee.
            </div>
            <div>
                Pearson r = {fmtP(tierC.pearson)} (p = {fmtP(tierC.pearson_p)})
                {" · "}
                Spearman ρ = {fmtP(tierC.spearman)} (p = {fmtP(tierC.spearman_p)})
            </div>
            <div>
                Granger (entropy → vol):{" "}
                {[1, 3, 5].map((lag) => {
                    const g = gr[`lag_${lag}`] || {};
                    return `lag ${lag}: F=${fmtP(g.f_stat)} p=${fmtP(g.p_value)}`;
                }).join(" · ")}
            </div>
            <div>
                Event study: N events = {tierC.event_study?.n_events ?? "—"}
                {tierC.event_study?.mean_entropy_pre_event != null ? (
                    <> · pre-event mean = {fmtP(tierC.event_study.mean_entropy_pre_event)}</>
                ) : null}
                {tierC.event_study?.baseline_mean != null ? (
                    <> · baseline = {fmtP(tierC.event_study.baseline_mean)} ± {fmtP(tierC.event_study.baseline_std)}</>
                ) : null}
                {tierC.event_study?.t_p_value != null ? (
                    <> · t-test p = {fmtP(tierC.event_study.t_p_value)}</>
                ) : null}
                {tierC.event_study?.status ? (
                    <> · status: {tierC.event_study.status}</>
                ) : null}
            </div>
            <div className="text-slate-600">
                N = {tierC.sample_size ?? "—"} aligned obs · strength = {tierC.relationship_strength ?? "—"}
                {tierC.elapsed_seconds != null ? ` · ${tierC.elapsed_seconds}s` : ""}
            </div>
        </div>
    );
}

function H1EntropyTile({
    m1,
    selected,
    lookbackDays,
    isSynthetic,
    tierC,
    tierCLoading,
    tierCExpanded,
    onRunTierC,
    onToggleDetail,
}) {
    const { label: badgeLabel, title: badgeTitle } = tierCBadgeLabel(tierC, isSynthetic);
    const showDetail = tierCExpanded && tierC && !["no_data"].includes(tierC.relationship_strength);

    return (
        <MetricTile
            icon={Atom}
            label="H₁ Entropy"
            value={m1?.aggregates ? fmt(m1.aggregates.h1_entropy, 3) : "—"}
            hint={m1?.diagrams_summary?.H1 ? `${m1.diagrams_summary.H1.n_features} cycles` : ""}
            testId="metric-h1-entropy"
            signalBadge
            badgeLabel={badgeLabel}
            badgeTitle={badgeTitle}
        >
            <button
                type="button"
                onClick={onRunTierC}
                disabled={tierCLoading || isSynthetic || !selected}
                data-testid="tier-c-run-button"
                className="mt-1 text-left text-[9px] font-mono uppercase tracking-[0.16em] text-[#00E5C0] hover:text-[#00E5C0CC] disabled:opacity-40 disabled:cursor-not-allowed"
            >
                {tierCLoading ? (
                    <span className="inline-flex items-center gap-1">
                        <Loader2 size={10} className="animate-spin" />
                        Running Tier C test…
                    </span>
                ) : (
                    "Test against volatility →"
                )}
            </button>
            {tierC && (tierC.relationship_strength === "weak" || tierC.relationship_strength === "moderate" || tierC.relationship_strength === "none_detected") ? (
                <button
                    type="button"
                    onClick={onToggleDetail}
                    data-testid="tier-c-toggle-detail"
                    className="mt-1 inline-flex items-center gap-1 text-[9px] font-mono uppercase tracking-[0.14em] text-slate-500 hover:text-slate-300"
                >
                    {tierCExpanded ? <ChevronUp size={10} /> : <ChevronDown size={10} />}
                    {tierCExpanded ? "Hide detail" : "Show detail"}
                </button>
            ) : null}
            {showDetail ? <TierCDetailPanel tierC={tierC} /> : null}
            {tierCExpanded && tierC && tierC.status === "timeout" ? (
                <div className="mt-2 text-[10px] font-mono text-[#FFB020]">
                    Tier C timed out — result may be partial (N={tierC.sample_size ?? "—"}).
                </div>
            ) : null}
        </MetricTile>
    );
}

// ---------------------------------------------------------------------------
// Quant Agent panel — SSE streaming + preset prompts
// ---------------------------------------------------------------------------

const PROMPT_PRESETS = [
    {
        id: "commentary",
        label: "Topological commentary",
        build: (t) =>
            `Provide a rigorous topological commentary on ${t} relative to the basket. ` +
            `Reference Betti invariants, persistence entropy and the M2 ranking. ` +
            `State clearly that no statistical validation of predictive power has been performed. ≤6 sentences.`,
    },
    {
        id: "peer-cluster",
        label: "Compare to peer cluster",
        build: (t) =>
            `Identify ${t}'s closest peers in the corr-distance manifold and explain in what sense they cluster. ` +
            `Quantify with spectral centrality and mean distance. Descriptive only — not a validated signal. ≤5 sentences.`,
    },
    {
        id: "outlier",
        label: "Explain outlier z",
        build: (t) =>
            `Decompose ${t}'s composite outlier z-score: which of the three components (eccentricity, ` +
            `mean distance, closeness) drives it most, and what does that mean structurally? ` +
            `Do not imply predictive power. ≤5 sentences.`,
    },
    {
        id: "regime",
        label: "Describe topology",
        build: (t) =>
            `Describe the current topological structure (H0/H1, entropy, Betti numbers) of the basket ` +
            `and where ${t} sits relative to it. Note clearly that no statistical validation of predictive ` +
            `power has been performed on this signal yet. ≤5 sentences.`,
    },
];

function QuantAgentPanel({ selected, lookbackDays, m2, tierC }) {
    const [status, setStatus] = useState(null);
    const [query, setQuery] = useState("");
    const [streaming, setStreaming] = useState(false);
    const [text, setText] = useState("");
    const [meta, setMeta] = useState(null);
    const [error, setError] = useState(null);
    const controllerRef = React.useRef(null);

    useEffect(() => {
        fetchQuantAgentStatus()
            .then(setStatus)
            .catch(() => setStatus({ configured: false, model: null }));
    }, []);

    useEffect(() => {
        if (selected && !query) {
            setQuery(PROMPT_PRESETS[0].build(selected));
        }
    }, [selected, query]);

    const stop = useCallback(() => {
        if (controllerRef.current) {
            controllerRef.current.abort();
            controllerRef.current = null;
        }
        setStreaming(false);
    }, []);

    const run = useCallback(
        (overrideQuery) => {
            if (!selected) return;
            stop();
            const q = (overrideQuery ?? query ?? "").trim() || `Analyze ${selected}.`;
            setStreaming(true);
            setError(null);
            setText("");
            setMeta(null);
            controllerRef.current = streamQuantAgentAnalyze(
                {
                    ticker: selected,
                    query: q,
                    lookback_days: lookbackDays,
                    tier_c: tierC || undefined,
                },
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
                        controllerRef.current = null;
                    } else if (ev.type === "error") {
                        setError(ev.message || "stream error");
                        setStreaming(false);
                        controllerRef.current = null;
                    }
                },
            );
        },
        [selected, query, lookbackDays, stop, tierC],
    );

    useEffect(() => () => stop(), [stop]);

    const onPreset = useCallback(
        (preset) => {
            if (!selected) return;
            const q = preset.build(selected);
            setQuery(q);
            run(q);
        },
        [selected, run],
    );

    const targetRow = m2?.rows?.find((r) => r.ticker === selected);

    return (
        <Panel
            title="Quant Agent · Gemini"
            subtitle={status?.model ? `model · ${status.model} · streaming SSE` : "model · —"}
            badge={<StatusBadge status={status?.configured ? "live" : "error"} />}
            testId="quant-agent-panel"
        >
            <div className="flex flex-col gap-3">
                <div className="flex items-center justify-between gap-3">
                    <div className="text-[11px] font-mono text-slate-400">
                        Primary ticker:{" "}
                        <span className="text-[#00E5C0]">{selected || "—"}</span>
                        {targetRow ? (
                            <span className="text-slate-600 ml-3">
                                outlier z {fmtZ(targetRow.outlier_score)} · centrality {fmt(targetRow.spectral_centrality, 4)}
                            </span>
                        ) : null}
                    </div>
                    <div className="flex items-center gap-2">
                        {streaming ? (
                            <button
                                type="button"
                                onClick={stop}
                                data-testid="agent-stop-button"
                                className="inline-flex items-center gap-2 px-3 py-2 border border-[#FF4D5E55] bg-[#FF4D5E12] text-[11px] font-mono uppercase tracking-[0.2em] text-[#FF4D5E] hover:bg-[#FF4D5E22] transition-colors"
                            >
                                <Loader2 size={12} className="animate-spin" />
                                Stop
                            </button>
                        ) : (
                            <button
                                type="button"
                                onClick={() => run()}
                                disabled={!selected || !status?.configured}
                                data-testid="agent-analyze-button"
                                className="inline-flex items-center gap-2 px-4 py-2 border border-[#00E5C055] bg-[#00E5C012] text-[11px] font-mono uppercase tracking-[0.2em] text-[#00E5C0] hover:bg-[#00E5C022] disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                            >
                                <Sparkles size={12} />
                                Analyze with Quant Agent
                            </button>
                        )}
                    </div>
                </div>

                <textarea
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    rows={3}
                    placeholder="Ask the agent about the selected ticker…"
                    data-testid="agent-query-input"
                    className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-[#2A3550]"
                />

                <div className="flex flex-wrap gap-2" data-testid="agent-presets">
                    {PROMPT_PRESETS.map((p) => (
                        <button
                            key={p.id}
                            type="button"
                            onClick={() => onPreset(p)}
                            disabled={!selected || streaming || !status?.configured}
                            data-testid={`preset-${p.id}`}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 border border-[#1B2335] hover:border-[#00E5C055] hover:text-[#00E5C0] text-[10px] font-mono uppercase tracking-[0.18em] text-slate-400 transition-colors disabled:opacity-40 disabled:cursor-not-allowed disabled:hover:border-[#1B2335] disabled:hover:text-slate-400"
                        >
                            <Sparkles size={10} />
                            {p.label}
                        </button>
                    ))}
                </div>

                {error ? (
                    <div
                        data-testid="agent-error"
                        className="border border-[#FF4D5E55] bg-[#FF4D5E12] px-3 py-2 text-[11px] font-mono text-[#FF4D5E]"
                    >
                        {error}
                    </div>
                ) : null}

                {(text || streaming) ? (
                    <div
                        data-testid="agent-response"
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
                                {meta.model} · {meta.timestamp_utc}
                                {meta.screener_status ? ` · screener ${meta.screener_status}` : ""}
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

export default function TopologicalScreenerPage() {
    const [basketText, setBasketText] = useState(DEFAULT_BASKET.join(", "));
    const [lookbackDays, setLookbackDays] = useState(252);
    const [topK, setTopK] = useState(5);
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);
    const [selected, setSelected] = useState("SPY");
    const [tierCByTicker, setTierCByTicker] = useState({});
    const [tierCLoading, setTierCLoading] = useState(false);
    const [tierCExpanded, setTierCExpanded] = useState(false);
    const [tierCError, setTierCError] = useState(null);

    const basket = useMemo(
        () => basketText.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean),
        [basketText],
    );

    const load = useCallback(async () => {
        setLoading(true); setError(null);
        try {
            const out = await fetchScreenerFull({
                basket,
                lookback_days: lookbackDays,
                top_k: topK,
            });
            setData(out);
            if (out?.status === "ok" && out?.m2?.labels?.length) {
                if (!out.m2.labels.includes(selected)) setSelected(out.m2.labels[0]);
            }
        } catch (err) {
            setError(err?.response?.data?.detail || err.message || "screener unreachable");
            setData(null);
        } finally {
            setLoading(false);
        }
    }, [basket, lookbackDays, topK, selected]);

    // Mount-only fetch (later runs come from the Run button): the ref holds the
    // first render's load, so editing the basket or selecting a row never refetches.
    const initialLoad = useRef(load);
    useEffect(() => {
        initialLoad.current();
    }, []);

    useEffect(() => {
        setTierCExpanded(false);
    }, [selected]);

    const m0 = data?.m0;
    const m1 = data?.m1;
    const m2 = data?.m2;
    const ok = data?.status === "ok";

    const betti = m0?.tier_b_math_sanity?.betti;
    const dataSource = m0?.data_source ?? m1?.data_source ?? m2?.data_source;
    const isSynthetic = dataSource === "synthetic_fallback";
    const tierC = tierCByTicker[selected] || null;

    const runTierC = useCallback(async () => {
        if (!selected || isSynthetic) return;
        setTierCLoading(true);
        setTierCError(null);
        try {
            const result = await fetchScreenerTierC({ ticker: selected, lookback_days: lookbackDays });
            setTierCByTicker((prev) => ({ ...prev, [selected]: result }));
            setTierCExpanded(true);
        } catch (err) {
            setTierCError(err?.response?.data?.detail || err.message || "Tier C failed");
        } finally {
            setTierCLoading(false);
        }
    }, [selected, lookbackDays, isSynthetic]);

    return (
        <div className="px-6 py-8 max-w-[1480px] mx-auto" data-testid="screener-page">
            <PageHeader
                kicker="Module 3 · Exploratory"
                title="Topological"
                accent="Quant Screener"
                description={
                    "Cross-sectional correlation-distance manifold + persistent homology + spectral centrality. " +
                    "Strictly informational — no signal, no order routing."
                }
                actions={
                    <div className="flex items-center gap-2">
                        <StatusBadge status={ok ? "live" : "error"} />
                        <button
                            type="button"
                            onClick={load}
                            disabled={loading}
                            data-testid="screener-refresh-button"
                            className="inline-flex items-center gap-2 px-3 py-1.5 border border-[#1B2335] hover:border-[#2A3550] text-[11px] font-mono uppercase tracking-[0.2em] text-slate-300 disabled:opacity-50"
                        >
                            {loading ? <Loader2 size={11} className="animate-spin" /> : <RefreshCw size={11} />}
                            Refresh
                        </button>
                    </div>
                }
            />

            {/* Controls */}
            <Panel title="Basket · Window" className="mb-6">
                <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
                    <div className="lg:col-span-9">
                        <label className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 block mb-1.5">
                            Basket (comma-separated)
                        </label>
                        <input
                            type="text"
                            value={basketText}
                            onChange={(e) => setBasketText(e.target.value)}
                            data-testid="basket-input"
                            className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                        />
                    </div>
                    <div className="lg:col-span-2">
                        <label className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 block mb-1.5">
                            Lookback days
                        </label>
                        <input
                            type="number"
                            min={60}
                            max={1260}
                            value={lookbackDays}
                            onChange={(e) => setLookbackDays(parseInt(e.target.value || "252", 10))}
                            data-testid="lookback-input"
                            className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                        />
                    </div>
                    <div className="lg:col-span-1">
                        <label className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 block mb-1.5">
                            Top-k
                        </label>
                        <input
                            type="number"
                            min={1}
                            max={20}
                            value={topK}
                            onChange={(e) => setTopK(parseInt(e.target.value || "5", 10))}
                            data-testid="topk-input"
                            className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                        />
                    </div>
                </div>
            </Panel>

            {/* Error banner */}
            {error ? (
                <div
                    data-testid="screener-error"
                    className="mb-6 border border-[#FF4D5E55] bg-[#FF4D5E12] px-4 py-3 text-[11px] font-mono text-[#FF4D5E]"
                >
                    {error}
                </div>
            ) : null}

            {/* Synthetic data warning — always visible when fallback path was used */}
            {isSynthetic ? (
                <div
                    data-testid="screener-synthetic-banner"
                    role="alert"
                    className="mb-6 border-2 border-[#FFB020] bg-[#FFB02018] px-4 py-4 text-[12px] font-mono text-[#FFB020]"
                >
                    <span className="font-semibold">⚠ Live market data unavailable</span>
                    {" — showing illustrative synthetic data. Metrics below are not derived from real market prices."}
                </div>
            ) : null}

            {/* Aggregates */}
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-6">
                <MetricTile
                    icon={Network}
                    label="Basket · n"
                    value={m2?.n_points ?? "—"}
                    hint={m0 ? `${m0.rows} aligned days · ${dataSource ?? "—"}` : ""}
                    testId="metric-basket-size"
                />
                <MetricTile
                    icon={Layers}
                    label="Betti β₀ / β₁"
                    value={betti ? `${betti.b0_at_inf} / ${betti.b1_count}` : "—"}
                    hint={betti ? `β₀(0) = ${betti.b0_at_zero}` : ""}
                    color={PALETTE.blue}
                    testId="metric-betti"
                    signalBadge
                />
                <MetricTile
                    icon={Sigma}
                    label="H₀ Entropy"
                    value={m1?.aggregates ? fmt(m1.aggregates.h0_entropy, 3) : "—"}
                    hint={m1?.aggregates ? `amplitude ${fmt(m1.aggregates.total_amplitude, 2)}` : ""}
                    color={PALETTE.accent}
                    testId="metric-h0-entropy"
                    signalBadge
                />
                <H1EntropyTile
                    m1={m1}
                    selected={selected}
                    lookbackDays={lookbackDays}
                    isSynthetic={isSynthetic}
                    tierC={tierC}
                    tierCLoading={tierCLoading}
                    tierCExpanded={tierCExpanded}
                    onRunTierC={runTierC}
                    onToggleDetail={() => setTierCExpanded((v) => !v)}
                />
            </div>

            {/* Persistence diagram + ranking */}
            <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 mb-6">
                <div className="xl:col-span-5">
                    <Panel
                        title="Persistence Diagram · H₀ / H₁"
                        subtitle="birth vs death · ε filtration"
                        testId="persistence-diagram"
                    >
                        <PersistenceDiagram m1={m1} n_points={m2?.n_points} />
                        {m2?.summary ? (
                            <div className="mt-2 grid grid-cols-2 gap-2 text-[10px] font-mono text-slate-500">
                                <div>most outlier · <span className="text-[#FFB020]">{m2.summary.most_outlier}</span></div>
                                <div>most central · <span className="text-[#00E5C0]">{m2.summary.most_central}</span></div>
                            </div>
                        ) : null}
                    </Panel>
                </div>
                <div className="xl:col-span-7">
                    <Panel
                        title="Cross-Sectional Ranking · M2"
                        subtitle="click row → set agent target"
                        bodyClassName="!p-0"
                        testId="ranking-panel"
                    >
                        <RankingTable m2={m2} selected={selected} onSelect={setSelected} />
                    </Panel>
                </div>
            </div>

            {/* Quant agent */}
            {tierCError ? (
                <div
                    data-testid="tier-c-error"
                    className="mb-4 border border-[#FF4D5E55] bg-[#FF4D5E12] px-3 py-2 text-[11px] font-mono text-[#FF4D5E]"
                >
                    Tier C: {tierCError}
                </div>
            ) : null}
            <QuantAgentPanel selected={selected} lookbackDays={lookbackDays} m2={m2} tierC={tierC} />

            {/* Footer disclaimer */}
            <div className="mt-6 text-[10px] font-mono text-slate-600 leading-relaxed border-t border-[#1B2335] pt-4">
                <Activity size={10} className="inline-block mr-1.5 align-middle text-[#FFB020]" />
                Informational module only · Does not feed any HJB policy, signal, or order execution layer.
            </div>
        </div>
    );
}
