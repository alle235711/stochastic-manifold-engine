/**
 * PredictShared.jsx
 * ────────────────────────────────────────────────────────────────────────────
 * Shared presentational primitives for the Predictive Mathematics Engine pages.
 * Matches the institutional dark terminal vocabulary (flat 1px borders, mono
 * data, teal accent) used across the rest of the quant desk.
 */

import React from "react";
import { RefreshCw } from "lucide-react";

import { CommittedSlider, PALETTE, SentimentSlider, sentimentTone, toneColor } from "../shared/primitives";

export const SIGNAL_META = {
    STRONG_LONG: { color: "#00E5C0", label: "STRONG LONG" },
    LONG: { color: "#22D3A8", label: "LONG" },
    FLAT: { color: "#64748B", label: "FLAT" },
    SHORT: { color: "#FFB020", label: "SHORT" },
    STRONG_SHORT: { color: "#FF4D5E", label: "STRONG SHORT" },
};

export const ACTION_META = {
    LONG: { color: "#00E5C0", label: "LONG" },
    FLAT: { color: "#64748B", label: "FLAT" },
    SHORT: { color: "#FF4D5E", label: "SHORT" },
};

export const REGIME_META = {
    TRENDING: { color: "#00E5C0", label: "TRENDING" },
    MEAN_REVERTING: { color: "#4F8BFF", label: "MEAN-REVERTING" },
    CHAOTIC: { color: "#FF4D5E", label: "CHAOTIC" },
};

export const SINGULARITY_META = {
    REGULAR: { color: "#00E5C0", label: "REGULAR" },
    POLE: { color: "#FFB020", label: "POLE" },
    TOPOLOGICAL_BREAK: { color: "#FF4D5E", label: "TOPOLOGICAL BREAK" },
    ESSENTIAL_SINGULARITY: { color: "#A78BFA", label: "ESSENTIAL SINGULARITY" },
};

export const signalColor = (s) => (SIGNAL_META[s] || SIGNAL_META.FLAT).color;

const fmtNum = (v, d = 2) =>
    v == null || Number.isNaN(Number(v)) ? "—" : Number(v).toFixed(d);

/** Big primary signal pill (STRONG_LONG … STRONG_SHORT). */
export const SignalPill = ({ signal = "FLAT", score, testId }) => {
    const cfg = SIGNAL_META[signal] || SIGNAL_META.FLAT;
    return (
        <div
            data-testid={testId}
            className="inline-flex flex-col items-center justify-center px-8 py-5 border"
            style={{ color: cfg.color, borderColor: `${cfg.color}66`, background: `${cfg.color}12` }}
        >
            <span className="text-3xl sm:text-4xl font-mono font-semibold tracking-tight leading-none">
                {cfg.label}
            </span>
            {score != null ? (
                <span className="mt-2 text-[11px] font-mono uppercase tracking-[0.25em] text-slate-400">
                    composite {fmtNum(score, 3)}
                </span>
            ) : null}
        </div>
    );
};

/** Compact action pill (LONG / FLAT / SHORT). */
export const ActionPill = ({ action = "FLAT", size = "md", testId }) => {
    const cfg = ACTION_META[action] || ACTION_META.FLAT;
    const pad = size === "lg" ? "px-6 py-3 text-2xl" : "px-3 py-1.5 text-sm";
    return (
        <span
            data-testid={testId}
            className={`inline-flex items-center gap-2 font-mono font-semibold tracking-wide border ${pad}`}
            style={{ color: cfg.color, borderColor: `${cfg.color}66`, background: `${cfg.color}12` }}
        >
            {cfg.label}
        </span>
    );
};

/** Generic colored tag (regime / singularity). */
export const Tag = ({ color = "#64748B", label, testId }) => (
    <span
        data-testid={testId}
        className="inline-flex items-center gap-1.5 px-2.5 py-1 text-[10px] font-mono uppercase tracking-[0.2em] border"
        style={{ color, borderColor: `${color}55`, background: `${color}12` }}
    >
        <span className="w-1.5 h-1.5 rounded-full" style={{ background: color }} />
        {label}
    </span>
);

export const RegimePill = ({ regime = "TRENDING", testId }) => {
    const cfg = REGIME_META[regime] || REGIME_META.TRENDING;
    return <Tag color={cfg.color} label={cfg.label} testId={testId} />;
};

export const SingularityPill = ({ type = "REGULAR", testId }) => {
    const cfg = SINGULARITY_META[type] || SINGULARITY_META.REGULAR;
    return <Tag color={cfg.color} label={cfg.label} testId={testId} />;
};

/** Horizontal composite bar mapping score ∈ [-1, +1] with a center axis. */
export const CompositeBar = ({ score = 0, testId }) => {
    const s = Math.max(-1, Math.min(1, Number(score) || 0));
    const pct = ((s + 1) / 2) * 100; // 0..100
    const color = s > 0.2 ? "#00E5C0" : s < -0.2 ? "#FF4D5E" : "#64748B";
    return (
        <div data-testid={testId} className="w-full">
            <div className="relative h-4 bg-[#0A0F1C] border border-[#1B2335]">
                {/* center line */}
                <div className="absolute top-0 bottom-0 left-1/2 w-px bg-[#2A3550]" />
                {/* fill from center toward marker */}
                <div
                    className="absolute top-0 bottom-0 transition-all duration-500"
                    style={{
                        background: `${color}55`,
                        left: s >= 0 ? "50%" : `${pct}%`,
                        width: `${Math.abs(pct - 50)}%`,
                    }}
                />
                {/* marker */}
                <div
                    className="absolute top-[-3px] bottom-[-3px] w-[3px] transition-all duration-500"
                    style={{ left: `calc(${pct}% - 1px)`, background: color, boxShadow: `0 0 8px ${color}` }}
                />
            </div>
            <div className="flex justify-between mt-1.5 text-[9px] font-mono uppercase tracking-[0.2em] text-slate-600">
                <span>strong short</span>
                <span>flat</span>
                <span>strong long</span>
            </div>
        </div>
    );
};

/** Degraded-mode warning banner (geometry fallbacks engaged). */
export const DegradedBanner = ({ warnings = [], message }) => (
    <div className="border border-[#FFB020]/40 bg-[#FFB020]/[0.06] px-4 py-3 flex items-start gap-3 mb-6">
        <span className="mt-0.5 w-2 h-2 rounded-full bg-[#FFB020] shrink-0 animate-pulse" />
        <div className="text-[11px] font-mono text-[#FFB020]/90 leading-relaxed">
            <div className="font-semibold tracking-wide">DEGRADED MODE — safe fallbacks engaged</div>
            <div className="mt-1 text-[#FFB020]/70">
                {message ||
                    "Upstream geometry output unavailable; the ParameterField is using neutral defaults. Forecasts remain numerically valid but less informative."}
            </div>
            {warnings?.length ? (
                <ul className="mt-1 list-disc list-inside text-[#FFB020]/60">
                    {warnings.slice(0, 4).map((w, i) => (
                        <li key={i}>{w}</li>
                    ))}
                </ul>
            ) : null}
        </div>
    </div>
);

/** Terminal-style loading skeleton. */
export const LoadingBlock = ({ label = "computing", testId }) => (
    <div data-testid={testId} className="border border-[#1B2335] bg-[#0E1422] p-10 flex flex-col items-center justify-center gap-4">
        <RefreshCw size={20} className="animate-spin text-[#00E5C0]" />
        <span className="text-[11px] font-mono uppercase tracking-[0.3em] text-slate-500">
            {label}
            <span className="animate-pulse">…</span>
        </span>
        <span className="text-[10px] font-mono text-slate-600">
            running geometry engine + PDE solver over live data
        </span>
    </div>
);

/** Terminal-style error output. */
export const ErrorBlock = ({ error, testId }) => (
    <div
        data-testid={testId}
        className="border border-[#FF4D5E]/40 bg-[#FF4D5E]/10 px-4 py-3 text-sm font-mono text-[#FF4D5E]"
    >
        &gt; ERROR: {String(error)}
    </div>
);

/** Shared header controls: horizon select + optional gamma slider + refresh. */
export const PredictControls = ({
    horizon,
    onHorizonChange,
    gamma,
    onGammaChange,
    sentiment,
    onSentimentChange,
    onRefresh,
    loading,
}) => (
    <div className="flex flex-wrap items-center gap-3">
        {onSentimentChange ? (
            <SentimentSlider value={sentiment} onCommit={onSentimentChange} testId="predict-sentiment-slider" />
        ) : null}
        {onGammaChange ? (
            <CommittedSlider
                testId="hjb-gamma-slider"
                label="γ risk"
                min={0.5}
                max={10}
                step={0.5}
                value={gamma}
                onCommit={onGammaChange}
                ariaLabel="Risk aversion gamma"
                sliderClassName="relative flex w-28 h-4 touch-none select-none items-center"
                valueClassName="w-8"
                trackStyle={{ background: PALETTE.border }}
                showRange
                rangeStyle={{ background: PALETTE.accent }}
                thumbColor={() => PALETTE.accent}
                valueColor={() => PALETTE.accent}
                format={(v) => Number(v).toFixed(1)}
            />
        ) : null}
        <select
            value={horizon}
            onChange={(e) => onHorizonChange(e.target.value)}
            data-testid="predict-horizon-select"
            className="bg-[#0A0F1C] border border-[#1B2335] text-[11px] font-mono uppercase tracking-wider px-3 py-2 text-slate-300"
        >
            <option value="short">Short</option>
            <option value="medium">Medium</option>
            <option value="long">Long</option>
        </select>
        <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            data-testid="predict-refresh-btn"
            className="flex items-center gap-2 px-3 py-2 border border-[#1B2335] text-[10px] font-mono uppercase tracking-wider text-slate-400 hover:text-white hover:border-slate-500 disabled:opacity-40 transition-colors"
        >
            <RefreshCw size={12} className={loading ? "animate-spin" : ""} />
            Run
        </button>
    </div>
);

const fmtPct = (v, d = 2) =>
    v == null || Number.isNaN(Number(v)) ? "—" : `${(100 * Number(v)).toFixed(d)}%`;
const fmtPctSigned = (v, d = 2) =>
    v == null || Number.isNaN(Number(v)) ? "—" : `${Number(v) >= 0 ? "+" : ""}${fmtPct(v, d)}`;

/** Parameter-field debug panel (mu / sigma / jump law / kappa / theta + inputs + sentiment). */
export const ParameterFieldPanel = ({ field }) => {
    if (!field) return null;
    const inputs = field.inputs || {};
    const behavioral = field.behavioral || null;
    const psi = behavioral?.sentiment_index;
    const rows = [
        ["μ (drift @ price)", fmtNum(field.mu, 4)],
        ["σ (annual vol)", fmtNum(field.sigma, 4)],
        ["σ base", fmtNum(field.sigma_base, 4)],
        ["λⱼ (jump intensity)", fmtNum(field.lambda_j, 4)],
        ["μ_J (log-jump mean)", fmtPctSigned(field.jump_mu, 2)],
        ["σ_J (log-jump std)", fmtPct(field.jump_sigma, 2)],
        ["E[e^Y − 1] (mean jump)", fmtPctSigned(field.jump_mean_relative, 2)],
        ["κ (reversion)", fmtNum(field.kappa, 4)],
        ["θ (long-run mean)", fmtNum(field.theta, 2)],
    ];
    const behavioralRows = behavioral
        ? [
            ["ψ (sentiment)", fmtNum(psi, 2)],
            ["deformation", behavioral.applied ? "active" : "inactive"],
            ["κ₀ (geometric)", fmtNum(behavioral.kappa_geom, 4)],
            ["θ₀ (geometric)", fmtNum(behavioral.theta_geom, 2)],
            ["λ₀ (geometric)", fmtNum(behavioral.lambda_j_geom, 4)],
        ]
        : [];
    const geoRows = [
        ["obstruction H¹", fmtNum(inputs.obstruction_index, 3)],
        ["convergence σ", fmtNum(inputs.convergence_score, 3)],
        ["max β₁", fmtNum(inputs.max_beta1, 2)],
        ["affine Δ", inputs.affine_discriminant != null ? Number(inputs.affine_discriminant).toExponential(2) : "—"],
        ["λ_max (RMT)", fmtNum(inputs.lambda_max, 3)],
        ["n_signal", inputs.n_signal ?? "—"],
    ];
    return (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div>
                <div className="text-[10px] font-mono uppercase tracking-[0.25em] text-slate-500 mb-3">
                    SDE / PDE parameters
                </div>
                <div className="space-y-1.5">
                    {rows.map(([k, v]) => (
                        <div key={k} className="flex justify-between text-[12px] font-mono border-b border-[#141B2A] pb-1">
                            <span className="text-slate-500">{k}</span>
                            <span className="text-slate-200">{v}</span>
                        </div>
                    ))}
                </div>
            </div>
            <div>
                <div className="text-[10px] font-mono uppercase tracking-[0.25em] text-slate-500 mb-3">
                    Geometry inputs (read-only)
                </div>
                <div className="space-y-1.5">
                    {geoRows.map(([k, v]) => (
                        <div key={k} className="flex justify-between text-[12px] font-mono border-b border-[#141B2A] pb-1">
                            <span className="text-slate-500">{k}</span>
                            <span className="text-slate-200">{v}</span>
                        </div>
                    ))}
                </div>
                {behavioralRows.length > 0 && (
                    <>
                        <div className="text-[10px] font-mono uppercase tracking-[0.25em] text-slate-500 mt-5 mb-3">
                            Behavioral deformation (ψ)
                        </div>
                        <div className="space-y-1.5" data-testid="parameter-field-behavioral">
                            {behavioralRows.map(([k, v]) => (
                                <div key={k} className="flex justify-between text-[12px] font-mono border-b border-[#141B2A] pb-1">
                                    <span className="text-slate-500">{k}</span>
                                    <span style={{ color: k.startsWith("ψ") ? toneColor(sentimentTone(psi)) : undefined }}
                                          className={k.startsWith("ψ") ? "" : "text-slate-200"}>
                                        {v}
                                    </span>
                                </div>
                            ))}
                        </div>
                    </>
                )}
            </div>
        </div>
    );
};
