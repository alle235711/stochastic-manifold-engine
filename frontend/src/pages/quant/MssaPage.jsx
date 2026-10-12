/**
 * MssaPage — Multichannel Singular Spectrum Analysis of the ticker's peer
 * basket (GET /api/mssa/analysis): block trajectory matrix, thin SVD,
 * trend / oscillatory / noise separation against a Monte Carlo AR(1) null,
 * w-correlation, per-channel reconstructions and shares, the causal
 * structural-break indicator and the read-only mssa.v1 vector.
 * Descriptive / advisory, not a trading signal. The page recomputes no
 * statistic: lib/mssa.js only reshapes the payload.
 */

import React, { memo, useCallback, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
    ResponsiveContainer,
    ComposedChart,
    LineChart,
    BarChart,
    Line,
    Bar,
    Cell,
    XAxis,
    YAxis,
    CartesianGrid,
    Tooltip,
    Legend,
    ReferenceLine,
    ReferenceArea,
} from "recharts";

import {
    PageHeader,
    Panel,
    StatTile,
    StatusBadge,
    UnvalidatedModelBadge,
    RnDBanner,
    Legend as SwatchLegend,
    PALETTE,
} from "../../components/quant/shared/primitives";
import { LoadingBlock, ErrorBlock, DegradedBanner } from "../../components/quant/predict/PredictShared";
import { axisCommon, tooltipStyle, gridStroke, MONO } from "../../components/quant/shared/chartTheme";
import { SafeChart } from "../../components/quant/shared/ChartErrorBoundary";
import HeatmapCanvas from "../../components/quant/shared/HeatmapCanvas";
import { SelectControl, RunButton, CaveatList } from "../../components/quant/shared/controls";
import { useTicker } from "../../context/TickerContext";
import { useLatestRequest } from "../../hooks/useLatestRequest";
import { fetchMssaAnalysis } from "../../lib/api";
import { viridisRgb, viridisGradient } from "../../lib/colorScales";
import {
    mssaSummary,
    screeRows,
    energyRows,
    wcorrMatrix,
    breakRows,
    alarmSegments,
    channelRows,
    reconstructionRows,
    featureRows,
    breakBadge,
    rankMarkers,
} from "../../lib/mssa";

const isNum = (v) => v != null && Number.isFinite(Number(v));
const fmt = (v, d = 2) => (isNum(v) ? Number(v).toFixed(d) : "—");
const pct = (v, d = 1) => (isNum(v) ? `${(Number(v) * 100).toFixed(d)}%` : "—");
const sci = (v, d = 2) => (isNum(v) ? Number(v).toExponential(d) : "—");
const txt = (v) => (v == null || v === "" ? "—" : String(v));
const fmtPeriod = (r) => (r.periodInfinite ? "∞" : fmt(r.period, 1));

const PEER_OPTIONS = [5, 10, 15, 20, 30].map((v) => ({ value: v, label: `${v} asset` }));
const LOOKBACK_OPTIONS = [252, 504, 756, 1260].map((v) => ({ value: v, label: `${v}d` }));
const L_OPTIONS = [21, 42, 63, 84].map((v) => ({ value: v, label: `L=${v}` }));
const N_OPTIONS = [126, 252, 504].map((v) => ({ value: v, label: `N=${v}` }));
const TRANSFORM_OPTIONS = [
    { value: "log_price", label: "log-prezzo" },
    { value: "log_return", label: "log-rendimento" },
];
const STANDARDIZE_OPTIONS = [
    { value: "zscore", label: "z-score" },
    { value: "scale", label: "solo scala" },
    { value: "demean", label: "solo media" },
    { value: "none", label: "nessuna" },
];
const SURROGATE_OPTIONS = [
    { value: 0, label: "euristica energia" },
    ...[99, 199, 499, 999].map((v) => ({ value: v, label: `${v} surrogati` })),
];
const RANK_OPTIONS = [1, 2, 3, 4, 5].map((v) => ({ value: v, label: `r=${v}` }));
// "default" sends no alpha: the backend default (0.05) applies, request unchanged
const ALPHA_OPTIONS = [
    { value: "default", label: "α default" },
    ...[0.01, 0.05, 0.1].map((v) => ({ value: v, label: `α=${v}` })),
];
const BADGE_META = {
    alarm: { text: "ALLARME", color: PALETTE.danger },
    elevated: { text: "ELEVATO", color: PALETTE.warn },
    normal: { text: "NORMALE", color: PALETTE.muted },
    na: { text: "N/D", color: PALETTE.muted },
};
export const WILDI_NOTE =
    "L'Holding Time e il dilemma accuratezza-liscezza appartengono alla M-SSA di Wildi (Smooth Sign Accuracy, " +
    "arXiv 2602.13722), un metodo diverso non implementato in questo backend.";

const KIND_META = {
    trend: { label: "trend", color: PALETTE.blue },
    oscillatory: { label: "oscillatoria", color: PALETTE.accent },
    signal_other: { label: "altro segnale", color: PALETTE.purple },
    noise: { label: "rumore", color: PALETTE.muted },
};
const ENERGY_PARTS = [
    { key: "trend", label: "trend", color: KIND_META.trend.color },
    { key: "osc", label: "oscillazioni", color: KIND_META.oscillatory.color },
    { key: "other", label: "altro segnale", color: KIND_META.signal_other.color },
    { key: "noise", label: "rumore", color: KIND_META.noise.color },
];
const STRUCTURE_LABELS = { weak: "debole", moderate: "moderata", strong: "forte" };
const BREAK_LABELS = { alarm: "allarme", elevated: "elevato", normal: "normale" };
const NOISE_METHOD_LABELS = {
    montecarlo: "Monte Carlo AR(1)",
    cumulative_energy: "euristica energia",
    frozen: "k* congelato (EOD)",
};
const STATUS_LABELS = {
    ok: "ok",
    not_significant: "non significativo",
    not_identifiable: "non identificabile",
    unavailable: "non disponibile",
    disabled: "disabilitato",
};
const UNIT_LABELS = { fraction: "frazione", count: "conteggio", bars: "barre", ratio: "rapporto", robust_z: "z robusto", flag: "flag" };
const UNIT_DECIMALS = { fraction: 3, count: 0, bars: 1, ratio: 3, robust_z: 2, flag: 0 };
const TRANSFORM_TEXT = { log_price: "log-prezzo", log_return: "log-rendimento" };
const legendStyle = { fontSize: 10, fontFamily: MONO };
const chartMargin = { top: 8, right: 16, bottom: 8, left: 4 };

const label = (map, key) => (key == null ? "—" : map[key] || String(key));

// ─────────────────────────────────────────────────────────────────────────────
// Scree plot
// ─────────────────────────────────────────────────────────────────────────────

const ScreeTooltip = ({ active, payload }) => {
    if (!active || !payload?.length) return null;
    const r = payload[0].payload;
    return (
        <div style={tooltipStyle} className="px-3 py-2 space-y-0.5">
            <div>k = {r.k} · {(KIND_META[r.kind] || KIND_META.noise).label}{r.inSignal ? " · in S" : ""}</div>
            <div>λ = {sci(r.lambda, 3)} · quota {pct(r.share, 2)}</div>
            {r.tested ? (
                <>
                    <div>quantile nullo = {sci(r.nullQ, 3)}</div>
                    <div>p_own = {fmt(r.pOwn, 3)} (test)</div>
                    <div>p_data = {fmt(r.pData, 3)} (diagnostico)</div>
                </>
            ) : (
                <div>non testata</div>
            )}
            <div>periodo = {fmtPeriod(r)} barre</div>
            <div style={{ color: PALETTE.muted }}>p_data è solo diagnostico, non decide</div>
        </div>
    );
};

const ScreePanel = memo(function ScreePanel({ rows, alpha, hasNull, nClassified }) {
    const table = useMemo(() => {
        const tested = rows.filter((r) => r.tested);
        return tested.length ? tested : rows.slice(0, nClassified || 0);
    }, [rows, nClassified]);
    const qLabel = `quantile nullo (1−α)${isNum(alpha) ? ` = ${pct(1 - alpha, 0)}` : ""}`;
    const legendItems = [
        ...Object.values(KIND_META).map((k) => ({ label: k.label, color: k.color })),
        ...(hasNull ? [{ label: qLabel, color: PALETTE.warn }] : []),
        { label: "componente in S", color: PALETTE.text },
    ];
    return (
        <Panel
            title="Scree plot · autovalori λ_k di C = TTᵀ/K"
            subtitle={hasNull
                ? "asse logaritmico · barre colorate per tipo · linea = quantile del nullo AR(1) · p_data è solo diagnostico, non decide"
                : "asse logaritmico · barre colorate per tipo · rango da euristica energetica, nessun test"}
            className="mb-6"
            testId="mssa-scree"
        >
            <SafeChart minHeight={300}>
                <ResponsiveContainer width="100%" height={300}>
                    <ComposedChart data={rows} margin={chartMargin}>
                        <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                        <XAxis dataKey="k" {...axisCommon} />
                        <YAxis scale="log" type="number" domain={[(lo) => lo / 2, (hi) => hi * 2]} allowDataOverflow
                            {...axisCommon} width={60} tickFormatter={(v) => sci(v, 0)} />
                        <Tooltip content={<ScreeTooltip />} />
                        <Bar dataKey="lambdaPlot" name="λ_k" isAnimationActive={false} stroke={PALETTE.surface} strokeWidth={1}>
                            {rows.map((r) => <Cell key={r.k} fill={(KIND_META[r.kind] || KIND_META.noise).color} />)}
                        </Bar>
                        {hasNull && (
                            <Line dataKey="nullQ" name={qLabel} stroke={PALETTE.warn} strokeDasharray="5 3" strokeWidth={2}
                                dot={false} connectNulls={false} isAnimationActive={false} />
                        )}
                        <Line dataKey="signalMark" name="in S" stroke="none" activeDot={false} legendType="circle"
                            dot={{ r: 4, fill: PALETTE.text, stroke: PALETTE.surface, strokeWidth: 2 }} isAnimationActive={false} />
                    </ComposedChart>
                </ResponsiveContainer>
            </SafeChart>
            <div className="mt-3"><SwatchLegend items={legendItems} /></div>
            <div className="mt-4 overflow-x-auto">
                <table className="w-full text-[11px] font-mono" data-testid="mssa-scree-table">
                    <thead className="text-slate-500 text-left">
                        <tr>
                            <th className="pb-1 pr-3">k</th><th className="pb-1 pr-3">λ</th><th className="pb-1 pr-3">q (1−α)</th>
                            <th className="pb-1 pr-3">p_own</th><th className="pb-1 pr-3">p_data</th>
                            <th className="pb-1 pr-3">tipo</th><th className="pb-1">periodo (barre)</th>
                        </tr>
                    </thead>
                    <tbody>
                        {table.map((r) => (
                            <tr key={r.k} className="border-b border-[#141B2A]">
                                <td className="py-0.5 pr-3" style={{ color: r.inSignal ? PALETTE.accent : undefined }}>
                                    {r.k}{r.inSignal ? " ∈ S" : ""}
                                </td>
                                <td className="py-0.5 pr-3 text-slate-200">{sci(r.lambda, 3)}</td>
                                <td className="py-0.5 pr-3 text-slate-200">{sci(r.nullQ, 3)}</td>
                                <td className="py-0.5 pr-3 text-slate-200">{fmt(r.pOwn, 3)}</td>
                                <td className="py-0.5 pr-3 text-slate-400">{fmt(r.pData, 3)}</td>
                                <td className="py-0.5 pr-3" style={{ color: (KIND_META[r.kind] || KIND_META.noise).color }}>
                                    {(KIND_META[r.kind] || KIND_META.noise).label}
                                </td>
                                <td className="py-0.5 text-slate-200">{fmtPeriod(r)}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
        </Panel>
    );
});

// ─────────────────────────────────────────────────────────────────────────────
// Energy
// ─────────────────────────────────────────────────────────────────────────────

const EnergyPanel = memo(function EnergyPanel({ energy, rows, threshold }) {
    const e = energy[0] || {};
    return (
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 mb-6">
            <Panel title="Ripartizione dell'energia" subtitle="η trend + η oscillazioni + η altro = η segnale · η rumore = 1 − η segnale" testId="mssa-energy">
                <SafeChart minHeight={120}>
                    <ResponsiveContainer width="100%" height={120}>
                        <BarChart data={energy} layout="vertical" margin={chartMargin}>
                            <XAxis type="number" domain={[0, 1]} {...axisCommon} tickFormatter={(v) => pct(v, 0)} />
                            <YAxis type="category" dataKey="label" {...axisCommon} width={28} />
                            <Tooltip contentStyle={tooltipStyle} formatter={(v) => pct(v, 2)} cursor={false} />
                            {ENERGY_PARTS.map((p) => (
                                <Bar key={p.key} dataKey={p.key} name={p.label} stackId="eta" fill={p.color}
                                    stroke={PALETTE.surface} strokeWidth={2} isAnimationActive={false} />
                            ))}
                        </BarChart>
                    </ResponsiveContainer>
                </SafeChart>
                <div data-testid="mssa-energy-legend" className="mt-3 flex flex-wrap gap-4 text-[11px] font-mono text-slate-400">
                    {ENERGY_PARTS.map((p) => (
                        <span key={p.key} className="flex items-center gap-2">
                            <span className="w-3 h-3 rounded-sm" style={{ background: p.color }} />
                            {p.label} <strong className="text-slate-200">{pct(e[p.key], 1)}</strong>
                        </span>
                    ))}
                </div>
            </Panel>
            <Panel title="Quote per componente e curva cumulativa" subtitle="η_k = λ_k / Σλ · curva = somma progressiva delle quote riportate">
                <SafeChart minHeight={220}>
                    <ResponsiveContainer width="100%" height={220}>
                        <ComposedChart data={rows} margin={chartMargin}>
                            <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                            <XAxis dataKey="k" {...axisCommon} />
                            <YAxis domain={[0, 1]} {...axisCommon} width={44} tickFormatter={(v) => pct(v, 0)} />
                            <Tooltip contentStyle={tooltipStyle} formatter={(v) => pct(v, 2)} labelFormatter={(l) => `k = ${l}`} />
                            <Legend wrapperStyle={legendStyle} />
                            {isNum(threshold) && (
                                <ReferenceLine y={threshold} stroke={PALETTE.warn} strokeDasharray="4 3"
                                    label={{ value: `soglia euristica ${pct(threshold, 0)}`, fill: PALETTE.warn, fontSize: 9, position: "insideBottomRight" }} />
                            )}
                            <Bar dataKey="share" name="quota η_k (colore = tipo)" fill={PALETTE.muted} isAnimationActive={false}>
                                {rows.map((r) => <Cell key={r.k} fill={(KIND_META[r.kind] || KIND_META.noise).color} />)}
                            </Bar>
                            <Line dataKey="cumShare" name="quota cumulata" stroke={PALETTE.accent} strokeWidth={2} dot={false}
                                connectNulls={false} isAnimationActive={false} />
                        </ComposedChart>
                    </ResponsiveContainer>
                </SafeChart>
            </Panel>
        </div>
    );
});

// ─────────────────────────────────────────────────────────────────────────────
// Structural-break badge (status row)
// ─────────────────────────────────────────────────────────────────────────────

const BreakBadge = ({ badge }) => {
    const m = BADGE_META[badge.state] || BADGE_META.na;
    return (
        <span data-testid="mssa-break-badge" data-state={badge.state}
            className="inline-flex items-center gap-2 px-2 py-0.5 border text-[10px] font-mono tracking-[0.12em]"
            style={{ color: m.color, borderColor: `${m.color}66`, background: `${m.color}12` }}
            title={badge.state === "na" ? badge.reason : `z = ${fmt(badge.z, 2)} · z_in = ${fmt(badge.zIn, 1)}`}>
            <span>STRUCTURAL BREAK · {m.text}</span>
            {badge.state === "na" && <span data-testid="mssa-break-badge-reason" className="normal-case tracking-normal">({badge.reason})</span>}
            {badge.state !== "na" && <span className="text-slate-500 tracking-normal">z = {fmt(badge.z, 2)} · z_in = {fmt(badge.zIn, 1)}</span>}
            <span className="text-slate-500 normal-case tracking-normal">soglie non calibrate</span>
        </span>
    );
};

// ─────────────────────────────────────────────────────────────────────────────
// Signal rank <-> explained energy (the trade-off of the existing controls)
// ─────────────────────────────────────────────────────────────────────────────

const RankEnergyPanel = memo(function RankEnergyPanel({ rows, markers, etaSignal, alpha, nSurrogates, L }) {
    const { kStar, sBoundary } = markers;
    const same = kStar != null && sBoundary != null && kStar === sBoundary;
    const atK = rows.find((r) => r.k === kStar) || null;
    return (
        <Panel
            title="Rango del segnale ↔ energia spiegata"
            subtitle="curva cumulativa delle quote η_k (spectrum.energy_share) · marcatori su k* e sul confine di S"
            className="mb-6"
            testId="mssa-rank-energy"
        >
            <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
                <div className="xl:col-span-2">
                    <SafeChart minHeight={240}>
                        <ResponsiveContainer width="100%" height={240}>
                            <LineChart data={rows} margin={chartMargin}>
                                <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                <XAxis dataKey="k" {...axisCommon} />
                                <YAxis domain={[0, 1]} {...axisCommon} width={44} tickFormatter={(v) => pct(v, 0)} />
                                <Tooltip contentStyle={tooltipStyle} formatter={(v) => pct(v, 2)} labelFormatter={(l) => `k = ${l}`} />
                                {kStar != null && kStar > 0 && (
                                    <ReferenceLine x={kStar} stroke={PALETTE.accent} strokeDasharray="5 3"
                                        label={{ value: same ? `k* = ${kStar} = confine di S` : `k* = ${kStar}`, fill: PALETTE.accent, fontSize: 9, position: "insideTopRight" }} />
                                )}
                                {sBoundary != null && !same && (
                                    <ReferenceLine x={sBoundary} stroke={PALETTE.warn} strokeDasharray="2 3"
                                        label={{ value: `confine di S = ${sBoundary}`, fill: PALETTE.warn, fontSize: 9, position: "insideBottomRight" }} />
                                )}
                                <Line dataKey="cumShare" name="Σ_{j ≤ k} η_j" stroke={PALETTE.accent} strokeWidth={2}
                                    dot={{ r: 2 }} connectNulls={false} isAnimationActive={false} />
                            </LineChart>
                        </ResponsiveContainer>
                    </SafeChart>
                    <div data-testid="mssa-rank-markers" className="mt-2 text-[11px] font-mono text-slate-400">
                        k* = <strong className="text-slate-200">{txt(kStar)}</strong>
                        {" · "}confine di S = <strong className="text-slate-200">{txt(sBoundary)}</strong>
                        {" · "}quota cumulata a k* = <strong className="text-slate-200">{pct(atK?.cumShare, 1)}</strong>
                        {" · "}η segnale = <strong className="text-slate-200">{pct(etaSignal, 1)}</strong>
                    </div>
                </div>
                <div data-testid="mssa-rank-levers" className="space-y-2 text-[11px] font-mono text-slate-400 leading-relaxed">
                    <p className="text-slate-300">Il compromesso: meno componenti in S danno una ricostruzione più liscia; più componenti, più fedeltà al dato e più rumore.</p>
                    <p><strong className="text-slate-200">surrogati</strong> (ora {txt(nSurrogates)}): con 0 il rango viene dall'euristica dell'energia cumulata; con più surrogati il test Monte Carlo contro il nullo AR(1) decide quali componenti entrano in S, con p-value meno granulari.</p>
                    <p><strong className="text-slate-200">α</strong> (ora {isNum(alpha) ? fmt(alpha, 2) : "—"}): livello del test a sequenza fissa; α più piccolo ammette meno componenti, quindi un segnale più liscio.</p>
                    <p><strong className="text-slate-200">L</strong> (ora {txt(L)}): finestra di embedding; L più grande risolve periodi più lunghi e separa meglio le componenti, con meno colonne K nella matrice di traiettoria.</p>
                </div>
            </div>
            <p data-testid="mssa-wildi-note" className="mt-4 text-[10px] font-mono text-[#FFB020]/90">{WILDI_NOTE}</p>
        </Panel>
    );
});

// ─────────────────────────────────────────────────────────────────────────────
// Reconstruction (channel switch is local: no new request)
// ─────────────────────────────────────────────────────────────────────────────

const ReconstructionPanel = memo(function ReconstructionPanel({ res }) {
    const rec = res?.reconstruction || null;
    const channels = useMemo(() => rec?.channels || [], [rec]);
    const [channel, setChannel] = useState(null);
    const active = channels.includes(channel) ? channel : (channels[0] ?? null);
    const rows = useMemo(() => (rec ? reconstructionRows(res, active) : []), [res, rec, active]);
    const options = useMemo(() => channels.map((c) => ({ value: c, label: c })), [channels]);

    if (!rec) {
        return (
            <Panel title="Ricostruzione per canale" className="mb-6">
                <div data-testid="mssa-no-reconstruction" className="text-[11px] font-mono text-[#FFB020]/80">
                    Ricostruzione non presente nel payload (include_reconstruction disattivato o versione del backend precedente).
                </div>
            </Panel>
        );
    }
    const units = rec.units || res?.params?.transform;
    const standardized = res?.params?.standardize && res.params.standardize !== "none";
    const unitText = `unità: ${TRANSFORM_TEXT[units] || txt(units)}${standardized ? " standardizzato riportato in scala trasformata" : " in scala trasformata"}`;
    return (
        <Panel
            title="Ricostruzione per canale · finestra di analisi"
            subtitle={unitText}
            className="mb-6"
            testId="mssa-reconstruction"
            actions={<SelectControl label="canale" value={active ?? ""} options={options} onChange={setChannel} testId="mssa-channel-select" />}
        >
            <div className="mb-2 text-[10px] font-mono text-slate-500">
                canale: <strong data-testid="mssa-recon-channel" className="text-slate-200">{txt(active)}</strong>
                {" · "}rumore = y − segnale (complemento esatto della decomposizione)
                {res?.k_signal === 0 && (
                    <span data-testid="mssa-empty-signal" className="text-[#FFB020]/80">
                        {" · "}S vuoto (k* = 0): segnale e trend coincidono con il livello μ del canale
                    </span>
                )}
            </div>
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
                <SafeChart minHeight={260}>
                    <ResponsiveContainer width="100%" height={260}>
                        <LineChart data={rows} margin={chartMargin}>
                            <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                            <XAxis dataKey="date" {...axisCommon} minTickGap={28} />
                            <YAxis {...axisCommon} width={56} domain={["auto", "auto"]} tickFormatter={(v) => fmt(v, 3)} />
                            <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 5)} />
                            <Legend wrapperStyle={legendStyle} />
                            <Line dataKey="y" name="y osservato" stroke="#94A3B8" strokeWidth={1} dot={false} isAnimationActive={false} />
                            <Line dataKey="signal" name="segnale" stroke={PALETTE.accent} strokeWidth={2} dot={false} isAnimationActive={false} />
                            <Line dataKey="trend" name="trend" stroke={PALETTE.blue} strokeWidth={2} strokeDasharray="6 3" dot={false} isAnimationActive={false} />
                        </LineChart>
                    </ResponsiveContainer>
                </SafeChart>
                <SafeChart minHeight={260}>
                    <ResponsiveContainer width="100%" height={260}>
                        <LineChart data={rows} margin={chartMargin}>
                            <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                            <XAxis dataKey="date" {...axisCommon} minTickGap={28} />
                            <YAxis {...axisCommon} width={56} tickFormatter={(v) => fmt(v, 3)} />
                            <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 5)} />
                            <Legend wrapperStyle={legendStyle} />
                            <ReferenceLine y={0} stroke={PALETTE.borderStrong} />
                            <Line dataKey="osc" name="oscillazioni" stroke={PALETTE.accent} strokeWidth={2} dot={false} isAnimationActive={false} />
                            <Line dataKey="noise" name="rumore" stroke={PALETTE.muted} strokeWidth={1} dot={false} isAnimationActive={false} />
                        </LineChart>
                    </ResponsiveContainer>
                </SafeChart>
            </div>
        </Panel>
    );
});

// ─────────────────────────────────────────────────────────────────────────────
// w-correlation
// ─────────────────────────────────────────────────────────────────────────────

const WcorrPanel = memo(function WcorrPanel({ wc, signed }) {
    const [hover, setHover] = useState(null);
    const pixel = useCallback((r, c) => {
        const v = wc.abs[r * wc.cols + c];
        return Number.isFinite(v) ? viridisRgb(v) : null;
    }, [wc]);
    const hoverText = hover
        ? `ρ_w(${hover.row + 1}, ${hover.col + 1}) = ${fmt(signed?.[hover.row]?.[hover.col], 3)} · |ρ_w| = ${fmt(wc.abs[hover.row * wc.cols + hover.col], 3)}`
        : "passa il cursore sulla matrice: ρ_w(i, j)";
    return (
        <Panel title="w-correlazione |ρ_w(i, j)|" subtitle={`prime ${wc.rows} componenti elementari · prodotto scalare pesato di Hankel`} className="mb-6" testId="mssa-wcorr">
            <div className="flex flex-wrap gap-6 items-start">
                <div style={{ width: 300, maxWidth: "100%" }}>
                    <div className="flex justify-between mb-1 text-[9px] font-mono text-slate-600">
                        <span>j = 1</span><span>j = {wc.cols}</span>
                    </div>
                    <HeatmapCanvas rows={wc.rows} cols={wc.cols} pixel={pixel} height={300}
                        testId="mssa-wcorr-canvas" ariaLabel="matrice di w-correlazione" onHover={setHover} />
                    <div className="mt-1 text-[9px] font-mono text-slate-600">righe i = 1 … {wc.rows} (dall'alto)</div>
                </div>
                <div className="flex-1 min-w-[220px] space-y-3 text-[11px] font-mono text-slate-400">
                    <div className="flex items-center gap-3">
                        <span className="text-[9px] uppercase tracking-[0.2em] text-slate-600">|ρ_w|</span>
                        <div className="h-2 w-40" style={{ background: viridisGradient() }} />
                        <span className="text-[9px] text-slate-600">0 → 1</span>
                    </div>
                    <p data-testid="mssa-wcorr-legend">blocchi 2×2 ad alta correlazione = coppie oscillatorie</p>
                    <p className="text-slate-500">|ρ_w| ≈ 0 fuori diagonale indica componenti separabili; celle vuote = valore non definito.</p>
                    <p data-testid="mssa-wcorr-hover" className="text-slate-300">{hoverText}</p>
                </div>
            </div>
        </Panel>
    );
});

// ─────────────────────────────────────────────────────────────────────────────
// Structural break
// ─────────────────────────────────────────────────────────────────────────────

const BreakPanel = memo(function BreakPanel({ rows, segs, zIn, zOut, rank, unavailable }) {
    if (unavailable) {
        return (
            <Panel title="Structural break causale" className="mb-6">
                <div data-testid="mssa-no-breaks" className="text-[11px] font-mono text-[#FFB020]/80">
                    Serie di structural break non disponibile{typeof unavailable === "string" ? `: ${unavailable}` : " (storia insufficiente per finestra base + finestra di test)"}.
                </div>
            </Panel>
        );
    }
    const small = (key, name, color, testId) => (
        <SafeChart minHeight={160} testId={`${testId}-fallback`}>
            <ResponsiveContainer width="100%" height={160}>
                <LineChart data={rows} margin={chartMargin}>
                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                    <XAxis dataKey="date" {...axisCommon} minTickGap={36} />
                    <YAxis {...axisCommon} width={48} tickFormatter={(v) => fmt(v, 2)} />
                    <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 4)} />
                    <Line dataKey={key} name={name} stroke={color} strokeWidth={2} dot={false} connectNulls={false} isAnimationActive={false} />
                </LineChart>
            </ResponsiveContainer>
        </SafeChart>
    );
    return (
        <Panel
            title="Structural break causale"
            subtitle={`sottospazio dei primi r = ${txt(rank)} ST-EOF della finestra base vs finestra di test · S_t = (1−E_out)/(1−E_in)`}
            className="mb-6"
            testId="mssa-breaks"
        >
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
                <div data-testid="mssa-break-s">
                    <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 mb-2">S_t · riferimento 1</div>
                    <SafeChart minHeight={240}>
                        <ResponsiveContainer width="100%" height={240}>
                            <LineChart data={rows} margin={chartMargin}>
                                <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                <XAxis dataKey="date" {...axisCommon} minTickGap={36} />
                                <YAxis {...axisCommon} width={48} domain={["auto", "auto"]} tickFormatter={(v) => fmt(v, 2)} />
                                <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 4)} />
                                <ReferenceLine y={1} stroke={PALETTE.borderStrong} strokeDasharray="4 3" ifOverflow="extendDomain" />
                                <Line dataKey="S" name="S_t" stroke={PALETTE.blue} strokeWidth={2} dot={false} connectNulls={false} isAnimationActive={false} />
                            </LineChart>
                        </ResponsiveContainer>
                    </SafeChart>
                </div>
                <div data-testid="mssa-break-z">
                    <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 mb-2">
                        z robusto causale · z_in = {fmt(zIn, 1)} · z_out = {fmt(zOut, 1)} · aree = allarme
                    </div>
                    <SafeChart minHeight={240}>
                        <ResponsiveContainer width="100%" height={240}>
                            <ComposedChart data={rows} margin={chartMargin}>
                                <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                <XAxis dataKey="date" {...axisCommon} minTickGap={36} />
                                <YAxis {...axisCommon} width={48} tickFormatter={(v) => fmt(v, 1)} />
                                <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 3)} />
                                {segs.map((sg) => (
                                    <ReferenceArea key={`${sg.start}-${sg.end}`} x1={sg.start} x2={sg.end}
                                        fill={PALETTE.danger} fillOpacity={0.14} stroke="none" />
                                ))}
                                {isNum(zIn) && <ReferenceLine y={zIn} stroke={PALETTE.danger} strokeDasharray="5 3" ifOverflow="extendDomain" />}
                                {isNum(zOut) && <ReferenceLine y={zOut} stroke={PALETTE.warn} strokeDasharray="2 3" ifOverflow="extendDomain" />}
                                <Line dataKey="z" name="z" stroke={PALETTE.text} strokeWidth={1.5} dot={false} connectNulls={false} isAnimationActive={false} />
                            </ComposedChart>
                        </ResponsiveContainer>
                    </SafeChart>
                    <div data-testid="mssa-alarm-segments" className="mt-1 text-[10px] font-mono text-slate-500">
                        {segs.length === 0
                            ? "nessun intervallo di allarme nella finestra mostrata"
                            : `${segs.length} intervall${segs.length === 1 ? "o" : "i"} di allarme · ultimo: ${segs[segs.length - 1].start} → ${segs[segs.length - 1].end}`}
                    </div>
                </div>
                <div data-testid="mssa-break-delta">
                    <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 mb-2">Δ_t = E_in − E_out</div>
                    {small("delta", "Δ_t", PALETTE.purple, "mssa-break-delta")}
                </div>
                <div data-testid="mssa-break-dist">
                    <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 mb-2">d_t · distanza di proiezione dei sottospazi</div>
                    {small("dist", "d_t", PALETTE.accent, "mssa-break-dist")}
                </div>
            </div>
        </Panel>
    );
});

// ─────────────────────────────────────────────────────────────────────────────
// Channels and mssa.v1 vector
// ─────────────────────────────────────────────────────────────────────────────

const MiniBar = ({ value, max, color, digits = 3 }) => {
    const w = isNum(value) && max > 0 ? Math.max(0, Math.min(100, (Number(value) / max) * 100)) : 0;
    return (
        <div className="flex items-center gap-2">
            <div className="h-1.5 w-16 bg-[#0A0F1C] border border-[#1B2335]">
                <div className="h-full" style={{ width: `${w}%`, background: color }} />
            </div>
            <span className="text-slate-200">{fmt(value, digits)}</span>
        </div>
    );
};

const ChannelsPanel = memo(function ChannelsPanel({ rows, dropped }) {
    const maxOf = (k) => rows.reduce((m, r) => (isNum(r[k]) && r[k] > m ? r[k] : m), 0);
    const maxLoad = maxOf("loading");
    const maxContrib = maxOf("contrib");
    return (
        <Panel title="Canali" subtitle="ordinati per c_m (contributo al residuo del break)" testId="mssa-channels-panel">
            <div className="overflow-x-auto">
                <table className="w-full text-[11px] font-mono" data-testid="mssa-channels">
                    <thead className="text-slate-500 text-left">
                        <tr>
                            <th className="pb-1 pr-3">ticker</th>
                            <th className="pb-1 pr-3" title="quota di segnale del canale">ζ segnale</th>
                            <th className="pb-1 pr-3" title="carico relativo sul modo 1, media 1">ℓ modo 1</th>
                            <th className="pb-1" title="quota del residuo del break, Σ c_m = 1">c_m break</th>
                        </tr>
                    </thead>
                    <tbody>
                        {rows.map((r) => (
                            <tr key={r.ticker} className="border-b border-[#141B2A]">
                                <td className="py-1 pr-3 text-slate-300">{r.ticker}</td>
                                <td className="py-1 pr-3"><MiniBar value={r.zeta} max={1} color={PALETTE.accent} /></td>
                                <td className="py-1 pr-3"><MiniBar value={r.loading} max={maxLoad} color={PALETTE.blue} /></td>
                                <td className="py-1"><MiniBar value={r.contrib} max={maxContrib} color={PALETTE.warn} /></td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
            <div data-testid="mssa-dropped" className="mt-3 text-[10px] font-mono text-slate-500">
                {dropped.length ? `canali scartati: ${dropped.join(", ")}` : "nessun canale scartato"}
            </div>
        </Panel>
    );
});

const FeaturesPanel = memo(function FeaturesPanel({ rows, contentHash }) {
    return (
    <Panel title="Vettore mssa.v1" subtitle="sola lettura · adapter opt-in, non collegato al ciclo Elfo v2" testId="mssa-features-panel">
        <table className="w-full text-[11px] font-mono" data-testid="mssa-features">
            <thead className="text-slate-500 text-left">
                <tr><th className="pb-1 pr-3">nome</th><th className="pb-1 pr-3">valore</th><th className="pb-1 pr-3">unità</th><th className="pb-1">stato</th></tr>
            </thead>
            <tbody>
                {rows.map((r) => (
                    <tr key={r.name} className="border-b border-[#141B2A]">
                        <td className="py-0.5 pr-3 text-slate-400">{r.name}</td>
                        <td className="py-0.5 pr-3 text-slate-200">{fmt(r.value, UNIT_DECIMALS[r.unit] ?? 3)}</td>
                        <td className="py-0.5 pr-3 text-slate-500">{label(UNIT_LABELS, r.unit)}</td>
                        <td className="py-0.5" style={{ color: r.status === "ok" ? PALETTE.muted : PALETTE.warn }}>{label(STATUS_LABELS, r.status)}</td>
                    </tr>
                ))}
            </tbody>
        </table>
        <div className="mt-3 text-[10px] font-mono text-slate-500 break-all">
            content_hash: <span data-testid="mssa-content-hash" className="text-slate-300">{txt(contentHash)}</span>
        </div>
        <div className="mt-1 text-[10px] font-mono text-[#FFB020]/80">adapter opt-in, non collegato al ciclo Elfo v2</div>
    </Panel>
    );
});

// ─────────────────────────────────────────────────────────────────────────────
// Page
// ─────────────────────────────────────────────────────────────────────────────

const MssaPage = () => {
    const { symbol } = useTicker();
    const [searchParams] = useSearchParams();
    const ticker = (searchParams.get("ticker") || symbol || "SPY").toUpperCase();

    const [nPeers, setNPeers] = useState(15);
    const [lookback, setLookback] = useState(504);
    const [L, setL] = useState(63);
    const [analysisLength, setAnalysisLength] = useState(252);
    const [transform, setTransform] = useState("log_price");
    const [standardize, setStandardize] = useState("zscore");
    const [nSurrogates, setNSurrogates] = useState(199);
    const [breakRank, setBreakRank] = useState(3);
    const [alphaSel, setAlphaSel] = useState("default");
    const alpha = alphaSel === "default" ? undefined : alphaSel;

    const { data: payload, loading, error, reload } = useLatestRequest(
        () => fetchMssaAnalysis(ticker, {
            nPeers, lookbackDays: lookback, L, analysisLength, transform, standardize, nSurrogates, breakRank, alpha,
        }),
        [ticker, nPeers, lookback, L, analysisLength, transform, standardize, nSurrogates, breakRank, alpha],
    );
    const res = payload?.result || null;
    const degraded = res && res.status === "degraded";
    const ok = res && res.status === "ok";

    const s = useMemo(() => (ok ? mssaSummary(res) : null), [ok, res]);
    const scree = useMemo(() => (ok ? screeRows(res) : []), [ok, res]);
    const energy = useMemo(() => (ok ? energyRows(res) : []), [ok, res]);
    const wc = useMemo(() => (ok ? wcorrMatrix(res) : null), [ok, res]);
    const brk = useMemo(() => (ok ? breakRows(res) : []), [ok, res]);
    const segs = useMemo(() => alarmSegments(brk), [brk]);
    const chans = useMemo(() => (ok ? channelRows(res) : []), [ok, res]);
    const feats = useMemo(() => (ok ? featureRows(res) : []), [ok, res]);
    const badge = useMemo(() => (ok ? breakBadge(res) : null), [ok, res]);
    const markers = useMemo(() => (ok ? rankMarkers(res) : { kStar: null, sBoundary: null }), [ok, res]);

    const hasNull = scree.some((r) => r.nullQ != null);
    const noiseLabel = label(NOISE_METHOD_LABELS, s?.noiseMethod);
    const breaksUnavailable = ok && (res.meta?.breaks_error || !res.breaks || brk.length === 0)
        ? (res.meta?.breaks_error || true)
        : false;
    const breakTone = s?.alarm === 1 ? "negative" : s?.breakLabel === "elevated" ? "warning" : "neutral";
    const threshold = s?.noiseMethod === "cumulative_energy" ? res?.params?.energy_threshold : null;

    return (
        <div data-testid="mssa-page">
            <PageHeader
                kicker="Dinamica non-stazionaria · Analisi spettrale multicanale"
                title="M-SSA"
                accent="Hankel · SVD"
                description="Singular Spectrum Analysis multicanale del basket: matrice di traiettoria a blocchi, decomposizione SVD, separazione trend / oscillazioni / rumore contro un nullo AR(1) Monte Carlo e indicatore causale di structural break."
                actions={
                    <div className="flex flex-wrap items-center gap-3">
                        <SelectControl label="basket" value={nPeers} options={PEER_OPTIONS} onChange={setNPeers} testId="mssa-peers-select" />
                        <SelectControl label="finestra" value={lookback} options={LOOKBACK_OPTIONS} onChange={setLookback} testId="mssa-lookback-select" />
                        <SelectControl label="L" value={L} options={L_OPTIONS} onChange={setL} testId="mssa-l-select" />
                        <SelectControl label="N analisi" value={analysisLength} options={N_OPTIONS} onChange={setAnalysisLength} testId="mssa-n-select" />
                        <SelectControl label="trasformazione" value={transform} options={TRANSFORM_OPTIONS} onChange={setTransform} testId="mssa-transform-select" />
                        <SelectControl label="standardizzazione" value={standardize} options={STANDARDIZE_OPTIONS} onChange={setStandardize} testId="mssa-standardize-select" />
                        <SelectControl label="surrogati" value={nSurrogates} options={SURROGATE_OPTIONS} onChange={setNSurrogates} testId="mssa-surrogates-select" />
                        <SelectControl label="α" value={alphaSel} options={ALPHA_OPTIONS} onChange={setAlphaSel} testId="mssa-alpha-select" />
                        <SelectControl label="rango break" value={breakRank} options={RANK_OPTIONS} onChange={setBreakRank} testId="mssa-rank-select" />
                        <RunButton onClick={reload} disabled={loading} testId="mssa-run-btn" />
                    </div>
                }
            />

            <div className="mb-4 flex flex-wrap items-center gap-4 text-[11px] font-mono text-slate-500">
                <span>Ancora: <strong className="text-slate-200">{ticker}</strong></span>
                {payload?.basket && (
                    <span data-testid="mssa-basket" className="truncate max-w-[60ch]">basket: {payload.basket.join(", ")}</span>
                )}
                {ok && s && (
                    <>
                        <span data-testid="mssa-dates">
                            {txt(s.firstDate)} → {txt(s.lastDate)} · analisi dal {txt(s.analysisStart)} (N = {txt(s.N)})
                        </span>
                        <span data-testid="mssa-noise-method">rango: {noiseLabel}</span>
                        <span>SVD: {txt(s.svdDriver)}</span>
                    </>
                )}
                {res && <StatusBadge status={degraded ? "mock" : "beta"} />}
                {badge && <BreakBadge badge={badge} />}
                <UnvalidatedModelBadge />
            </div>

            {ok && s?.calibrationStatus === "uncalibrated" && (
                <div data-testid="mssa-uncalibrated">
                    <RnDBanner>
                        calibration_status: uncalibrated — soglie del break (z_in, z_out), rango r, N e L sono preset dichiarati,
                        non calibrati con un ARL₀ pre-registrato. Lettura descrittiva del basket, non un segnale operativo.
                    </RnDBanner>
                </div>
            )}

            {error && <div className="mb-6"><ErrorBlock error={error} testId="mssa-error" /></div>}
            {degraded && (
                <div data-testid="mssa-degraded">
                    <DegradedBanner warnings={res.warnings} message={res.reason} />
                </div>
            )}
            {loading && !res && (
                <LoadingBlock label={nSurrogates > 0 ? "Monte Carlo SSA in corso" : "M-SSA in corso (euristica energia)"} testId="mssa-loading" />
            )}

            {ok && s && (
                <>
                    <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-4 mb-6">
                        <StatTile label="k* · segnale" value={txt(s.kSignal)} sub={`componenti in S · ${noiseLabel}`} tone="accent" testId="mssa-k-tile" />
                        <StatTile label="η segnale" value={pct(s.etaSignal)} sub={`struttura ${label(STRUCTURE_LABELS, s.structureLabel)}`} testId="mssa-eta-signal-tile" />
                        <StatTile label="η trend" value={pct(s.etaTrend)} sub="componenti con periodo > L" testId="mssa-eta-trend-tile" />
                        <StatTile label="η oscillazioni" value={pct(s.etaOsc)}
                            sub={isNum(s.dominantPeriod) ? `periodo dominante ${fmt(s.dominantPeriod, 1)} barre` : "nessuna coppia in S"} testId="mssa-eta-osc-tile" />
                        <StatTile label="η rumore" value={pct(s.etaNoise)} sub="1 − η segnale" testId="mssa-eta-noise-tile" />
                        <StatTile label="Break S_t · z" value={`${fmt(s.breakS, 2)} · ${fmt(s.breakZ, 2)}`}
                            sub={`${label(BREAK_LABELS, s.breakLabel)} · z_in = ${fmt(s.zIn, 1)}`} tone={breakTone} testId="mssa-break-tile" />
                        <StatTile label="Distanza sottospazio" value={fmt(s.subspaceDist, 3)} sub="d_t ∈ [0, 1] · angoli principali" testId="mssa-dist-tile" />
                    </div>

                    <ScreePanel rows={scree} alpha={s.alpha} hasNull={hasNull} nClassified={res.spectrum?.n_classified} />
                    <EnergyPanel energy={energy} rows={scree} threshold={threshold} />
                    <RankEnergyPanel rows={scree} markers={markers} etaSignal={s.etaSignal} alpha={s.alpha}
                        nSurrogates={s.nSurrogates ?? nSurrogates} L={s.L ?? L} />
                    <ReconstructionPanel res={res} />
                    {wc && wc.rows > 0 && <WcorrPanel wc={wc} signed={res.wcorr} />}
                    <BreakPanel rows={brk} segs={segs} zIn={s.zIn} zOut={s.zOut} rank={s.breakRank} unavailable={breaksUnavailable} />

                    <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 mb-6">
                        <ChannelsPanel rows={chans} dropped={res.meta?.dropped || []} />
                        <FeaturesPanel rows={feats} contentHash={res.features?.content_hash} />
                    </div>

                    <Panel title="Avvertenze del modello">
                        <CaveatList caveats={res.caveats} warnings={res.warnings} testId="mssa-caveats" />
                    </Panel>
                </>
            )}
        </div>
    );
};

export default MssaPage;
