/**
 * PredictiveDashboardPage — Unified composite signal from the predictive
 * engine: Drift Consensus (Fokker-Planck + HJB, averaged — same underlying
 * ParameterField, not independent) · Heat-Kernel · Holomorphic (the only
 * term independent of the geometry parameter chain). This is the entry
 * point of the Predictive Mathematics Engine.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Sigma, Gauge as GaugeIcon, Flame, Atom, ArrowUpRight } from "lucide-react";

import { PageHeader, Panel, StatusBadge, StatTile } from "../../components/quant/shared/primitives";
import {
    DegradedBanner,
    LoadingBlock,
    ErrorBlock,
    PredictControls,
    SignalPill,
    CompositeBar,
    ActionPill,
    RegimePill,
    ParameterFieldPanel,
} from "../../components/quant/predict/PredictShared";
import { useHorizon } from "../../context/HorizonContext";
import { useTicker } from "../../context/TickerContext";
import { fetchPredictUnified } from "../../lib/api";

const fmt = (v, d = 2) => (v == null || Number.isNaN(Number(v)) ? "—" : Number(v).toFixed(d));

const MODULES = [
    { key: "fokker_planck", name: "Fokker-Planck", icon: Sigma, color: "#00E5C0", path: "/predict/fokker-planck" },
    { key: "hjb", name: "HJB Policy", icon: GaugeIcon, color: "#4F8BFF", path: "/predict/hjb" },
    { key: "heat_kernel", name: "Heat Kernel", icon: Flame, color: "#FFB020", path: "/predict/heat-kernel" },
    { key: "holomorphic", name: "Holomorphic", icon: Atom, color: "#A78BFA", path: "/predict/holomorphic" },
];

// Fokker-Planck and HJB both derive from the same ParameterField (kappa, theta,
// sigma_const, lambda_j) and are averaged into drift_consensus_term before being
// weighted — see backend/routes/predict.py _synthesize() methodology_note.
const DRIFT_CONSENSUS_KEYS = ["fokker_planck", "hjb"];

// Fallback only, used before the first live /predict/unified payload arrives
// (data.weights is the source of truth once loaded). MUST be kept in sync
// manually with backend/routes/predict.py _synthesize()'s `w = {...}`.
const DEFAULT_WEIGHTS = { drift_consensus: 0.50, heat_kernel: 0.20, holomorphic: 0.30 };

/** Diverging contribution bar in [-maxAbs, +maxAbs]. */
const ContribBar = ({ value, color }) => {
    const maxAbs = 0.4;
    const v = Math.max(-maxAbs, Math.min(maxAbs, Number(value) || 0));
    const pct = ((v + maxAbs) / (2 * maxAbs)) * 100;
    return (
        <div className="relative h-3 bg-[#0A0F1C] border border-[#1B2335]">
            <div className="absolute top-0 bottom-0 left-1/2 w-px bg-[#2A3550]" />
            <div
                className="absolute top-0 bottom-0 transition-all duration-500"
                style={{
                    background: color,
                    opacity: 0.7,
                    left: v >= 0 ? "50%" : `${pct}%`,
                    width: `${Math.abs(pct - 50)}%`,
                }}
            />
        </div>
    );
};

const PredictiveDashboardPage = () => {
    const { symbol } = useTicker();
    const { horizon } = useHorizon();
    const [searchParams] = useSearchParams();
    const ticker = (searchParams.get("ticker") || symbol || "AAPL").toUpperCase();

    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);
    const [localHorizon, setLocalHorizon] = useState(horizon);
    const [gamma, setGamma] = useState(2.0);
    // Committed sentiment ψ (the slider commits on release/key press only).
    const [sentiment, setSentiment] = useState(0);
    // Monotone request id: a slower response for a superseded (ticker, horizon,
    // γ, ψ) must never overwrite the latest one.
    const requestSeq = useRef(0);

    const load = useCallback(async () => {
        const seq = ++requestSeq.current;
        setLoading(true);
        setError(null);
        try {
            const res = await fetchPredictUnified(ticker, { horizon: localHorizon, gamma, sentimentIndex: sentiment });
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

    const contributions = data?.contributions || {};
    const terms = data?.terms || {};
    const modules = useMemo(() => data?.modules || {}, [data]);   // stable for moduleSummaries
    // Live weights from the payload (source of truth); DEFAULT_WEIGHTS only
    // covers the brief window before the first response arrives.
    const weights = data?.weights || DEFAULT_WEIGHTS;
    const driftConsensusPct = (weights.drift_consensus * 100).toFixed(0);
    const driftSubPct = ((weights.drift_consensus / 2) * 100).toFixed(0);
    const heatPct = (weights.heat_kernel * 100).toFixed(0);
    const holoPct = (weights.holomorphic * 100).toFixed(0);
    const modulePct = { heat_kernel: heatPct, holomorphic: holoPct };

    const moduleSummaries = useMemo(() => ({
        fokker_planck: modules.fokker_planck
            ? `E[t+5] ${fmt(modules.fokker_planck.expected_price_t5)} · P↑ ${(100 * (modules.fokker_planck.prob_up_t5 ?? 0)).toFixed(0)}%`
            : "—",
        hjb: modules.hjb ? `action ${modules.hjb.optimal_action} · conf ${(100 * (modules.hjb.confidence ?? 0)).toFixed(0)}%` : "—",
        heat_kernel: modules.heat_kernel ? `risk ${(100 * (modules.heat_kernel.cross_asset_risk_score ?? 0)).toFixed(0)}%` : "—",
        holomorphic: modules.holomorphic ? `${modules.holomorphic.regime} · ${modules.holomorphic.singularity_type}` : "—",
    }), [modules]);

    return (
        <div data-testid="predictive-dashboard-page">
            <PageHeader
                kicker="Motore Predittivo · Composite"
                title="Unified Predictive"
                accent="Signal"
                description={`Drift Consensus (Fokker-Planck + HJB, mediati — stesso parameter field) ${driftConsensusPct}% · Heat-Kernel ${heatPct}% · Holomorphic (indipendente) ${holoPct}% — condizionati dai 5 modelli geometrici. Output descrittivo — interpreta tu il segnale.`}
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
                {data?.current_price != null && <span>Spot: <strong className="text-slate-200">{fmt(data.current_price)}</strong></span>}
                {data?.dispersion_label && (
                    <span title="Dispersione tra i 5 modelli di geometria — ALTO = disaccordo, non conferma">
                        Dispersion: <strong className="text-slate-200">{data.dispersion_label}</strong>
                    </span>
                )}
                {data && <StatusBadge status={data.degraded ? "mock" : "live"} />}
                {data?.parameter_field?.behavioral?.applied && (
                    <span data-testid="unified-counterfactual-badge" className="text-[#FFB020]"
                        title="Coefficienti SDE/PDE deformati dal sentiment ψ impostato: scenario ipotetico, non la stima geometrica di base.">
                        scenario controfattuale · ψ = {fmt(data.parameter_field.behavioral.sentiment_index, 1)}
                    </span>
                )}
            </div>

            {error && <div className="mb-6"><ErrorBlock error={error} testId="unified-error" /></div>}
            {data?.degraded && <DegradedBanner warnings={data.parameter_field?.warnings} />}
            {loading && !data && <LoadingBlock label="running unified predictive engine" testId="unified-loading" />}

            {data && (
                <>
                    {/* hero signal */}
                    <div className="grid grid-cols-1 lg:grid-cols-5 gap-6 mb-6">
                        <Panel title="Composite signal" className="lg:col-span-2" testId="unified-signal-panel">
                            <div className="flex flex-col items-center gap-5 py-2">
                                <SignalPill signal={data.signal} score={data.composite_score} testId="unified-signal-pill" />
                                <div className="w-full px-2">
                                    <CompositeBar score={data.composite_score} testId="unified-composite-bar" />
                                </div>
                            </div>
                        </Panel>

                        <Panel title="Module contributions" className="lg:col-span-3">
                            <div className="space-y-4">
                                {/* Drift Consensus group: FP + HJB share the same ParameterField
                                    (kappa, theta, sigma_const, lambda_j) and are averaged into
                                    drift_consensus_term before being weighted — they are NOT two
                                    independent confirming signals. */}
                                <div
                                    className="border border-[#1B2335] bg-[#0A0F1C] p-3 space-y-3"
                                    title="Fokker-Planck e HJB condividono la stessa stima di base (drift/volatilità, dallo stesso parameter field) e vengono mediati insieme prima di essere pesati."
                                >
                                    <div className="flex items-center justify-between">
                                        <span className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500">
                                            Drift Consensus
                                        </span>
                                        <span className="text-[9px] font-mono text-slate-600">{driftConsensusPct}%</span>
                                    </div>
                                    {MODULES.filter((m) => DRIFT_CONSENSUS_KEYS.includes(m.key)).map((m) => (
                                        <div key={m.key} className="grid grid-cols-[120px_1fr_64px] items-center gap-3">
                                            <div className="flex items-center gap-2">
                                                <m.icon size={13} style={{ color: m.color }} />
                                                <div className="flex flex-col leading-tight">
                                                    <span className="text-[11px] font-mono text-slate-300">{m.name}</span>
                                                    <span className="text-[8px] font-mono text-slate-600">
                                                        FP + HJB, averaged · {driftSubPct}%
                                                    </span>
                                                </div>
                                            </div>
                                            <ContribBar value={contributions[m.key]} color={m.color} />
                                            <span className="text-[11px] font-mono text-right" style={{ color: m.color }}>
                                                {contributions[m.key] != null ? (contributions[m.key] >= 0 ? "+" : "") + Number(contributions[m.key]).toFixed(3) : "—"}
                                            </span>
                                        </div>
                                    ))}
                                </div>

                                {MODULES.filter((m) => !DRIFT_CONSENSUS_KEYS.includes(m.key)).map((m) => (
                                    <div key={m.key} className="grid grid-cols-[120px_1fr_64px] items-center gap-3">
                                        <div className="flex items-center gap-2">
                                            <m.icon size={13} style={{ color: m.color }} />
                                            <span className="text-[11px] font-mono text-slate-300">{m.name}</span>
                                            <span className="text-[9px] font-mono text-slate-600">{modulePct[m.key]}%</span>
                                        </div>
                                        <ContribBar value={contributions[m.key]} color={m.color} />
                                        <span className="text-[11px] font-mono text-right" style={{ color: m.color }}>
                                            {contributions[m.key] != null ? (contributions[m.key] >= 0 ? "+" : "") + Number(contributions[m.key]).toFixed(3) : "—"}
                                        </span>
                                    </div>
                                ))}
                            </div>
                        </Panel>
                    </div>

                    {/* term summary tiles */}
                    <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
                        <StatTile label="FP · P(up) t+5" value={`${(100 * (terms.fp_prob_up_t5 ?? 0)).toFixed(0)}%`}
                            tone={(terms.fp_prob_up_t5 ?? 0.5) >= 0.5 ? "positive" : "negative"} testId="unified-fp-tile" />
                        <div className="border border-[#1B2335] bg-[#0E1422] p-4 sm:p-5 flex flex-col justify-between min-h-[112px]">
                            <div className="text-[10px] font-mono uppercase tracking-[0.25em] text-slate-500">HJB · action</div>
                            <div className="mt-2"><ActionPill action={terms.hjb_action || "FLAT"} testId="unified-hjb-tile" /></div>
                        </div>
                        <StatTile label="Heat · cross-asset risk" value={`${(100 * (terms.cross_asset_risk ?? 0)).toFixed(0)}%`}
                            tone={(terms.cross_asset_risk ?? 0) > 0.5 ? "negative" : "neutral"} testId="unified-heat-tile" />
                        <StatTile label="Holo · P(singularity)" value={`${(100 * (terms.singularity_probability ?? 0)).toFixed(0)}%`}
                            tone={(terms.singularity_probability ?? 0) > 0.3 ? "warning" : "neutral"} testId="unified-holo-tile" />
                    </div>

                    {/* module deep-dive cards */}
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
                        {MODULES.map((m) => (
                            <Link
                                key={m.key}
                                to={`${m.path}?ticker=${ticker}${sentiment !== 0 ? `&sentiment_index=${sentiment}` : ""}`}
                                data-testid={`unified-module-link-${m.key}`}
                                className="group border border-[#1B2335] bg-[#0E1422] p-5 flex flex-col gap-3 hover:border-[#2A3550] transition-colors"
                            >
                                <div className="flex items-center justify-between">
                                    <m.icon size={16} style={{ color: m.color }} />
                                    <ArrowUpRight size={14} className="text-slate-600 group-hover:text-white transition-colors" />
                                </div>
                                <div className="text-[12px] font-mono text-slate-200">{m.name}</div>
                                <div className="text-[10px] font-mono text-slate-500 leading-relaxed">{moduleSummaries[m.key]}</div>
                            </Link>
                        ))}
                    </div>

                    {/* regime + parameter field */}
                    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                        <Panel title="Market regime (holomorphic)">
                            <div className="flex flex-col items-start gap-3 py-1">
                                {modules.holomorphic ? (
                                    <>
                                        <RegimePill regime={modules.holomorphic.regime} />
                                        <div className="text-[11px] font-mono text-slate-500 leading-relaxed">
                                            ζ = {fmt(modules.holomorphic.zeta_score, 3)} · disk {fmt(modules.holomorphic.disk_radius, 3)} · winding {modules.holomorphic.winding_number}
                                        </div>
                                    </>
                                ) : <span className="text-slate-600 font-mono text-[11px]">—</span>}
                            </div>
                        </Panel>
                        <Panel title="Parameter field · geometry → SDE" className="lg:col-span-2">
                            <ParameterFieldPanel field={data.parameter_field} />
                        </Panel>
                    </div>
                </>
            )}
        </div>
    );
};

export default PredictiveDashboardPage;
