/**
 * NeuralOperatorsPage — HG-GFNO + non-stationary GP (nogp.v1) of a universe
 * (GET /api/neural-operator-gp/analysis): hybrid-Laplacian spectrum and its
 * history, GFT band shares, covariance summary, per-asset values, Granger
 * predictive directions, caveats. Inference only from a CLI-trained
 * checkpoint: without the ML extra or a checkpoint the payload is degraded,
 * which is the expected state until the training runs locally.
 *
 * The page shows only fields the backend actually returns
 * (lib/neuralOperators.js lists them); a requested view whose data is not in
 * the payload says so ("non presente nel payload"). Descriptive research
 * output, not a signal: no statistic is recomputed here.
 */

import React, { memo, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
    ResponsiveContainer,
    LineChart,
    BarChart,
    AreaChart,
    Area,
    Line,
    Bar,
    XAxis,
    YAxis,
    CartesianGrid,
    Tooltip,
    Legend,
    ReferenceLine,
} from "recharts";
import { ShieldAlert, TriangleAlert } from "lucide-react";

import {
    PageHeader,
    Panel,
    StatTile,
    StatusBadge,
    UnvalidatedModelBadge,
    PALETTE,
} from "../../components/quant/shared/primitives";
import { LoadingBlock, ErrorBlock } from "../../components/quant/predict/PredictShared";
import { axisCommon, tooltipStyle, gridStroke, MONO } from "../../components/quant/shared/chartTheme";
import { SafeChart } from "../../components/quant/shared/ChartErrorBoundary";
import { SelectControl, RunButton, CaveatList } from "../../components/quant/shared/controls";
import { useTicker } from "../../context/TickerContext";
import { useLatestRequest } from "../../hooks/useLatestRequest";
import { fetchNeuralOperatorGP } from "../../lib/api";
import {
    ASSET_COLUMNS,
    MISSING_ASSET_COLUMNS,
    assetRows,
    bandShareRow,
    edgeRows,
    featureRows,
    historyRows,
    metaView,
    nogpView,
    presentAssetColumns,
    sortAssets,
    spectrumRows,
} from "../../lib/neuralOperators";

const isNum = (v) => v != null && Number.isFinite(Number(v));
const fmt = (v, d = 2) => (isNum(v) ? Number(v).toFixed(d) : "—");
const pct = (v, d = 1) => (isNum(v) ? `${(Number(v) * 100).toFixed(d)}%` : "—");
const txt = (v) => (v == null || v === "" ? "—" : String(v));
const yesNo = (v) => (v === true ? "sì" : v === false ? "no" : "—");

export const DISCLAIMER =
    "Le mappe spaziali e le superfici di covarianza sono ottenute per differenziazione automatica di modelli " +
    "stocastici addestrati (HG-GFNO + GP non stazionario). Sono descrittive, a scopo di ricerca accademica; " +
    "non sono segnali né consulenza.";
export const NEGATIVE_CONTROL =
    "Il controllo negativo non è superato: su dati stazionari la rete produce una falsa non-stazionarietà " +
    "(overfitting). Σ(x) e σ(x) non vanno interpretati.";
export const LAMBDA2_NOTE =
    "λ₂ non è un rilevatore di rotture: il test di cambio di regime non è stato superato (t = 2,78 < 4).";
export const NOT_IN_PAYLOAD = "non presente nel payload";

const LOOKBACK_OPTIONS = [504, 756, 1008, 1260].map((v) => ({ value: v, label: `${v}d` }));
const BAND_PARTS = [
    { key: "low", label: "bassa [0, 2/3)", color: PALETTE.accent },
    { key: "mid", label: "media [2/3, 4/3)", color: PALETTE.blue },
    { key: "high", label: "alta [4/3, 2]", color: PALETTE.purple },
];
const STATUS_LABELS = {
    ok: "ok", unavailable: "non disponibile", not_significant: "non significativo",
    not_identifiable: "non identificabile", degraded: "degradato",
};
const UNIT_DECIMALS = { eigenvalue: 4, fraction: 3, correlation: 3, p_value: 4 };
const legendStyle = { fontSize: 10, fontFamily: MONO };
const chartMargin = { top: 8, right: 16, bottom: 8, left: 4 };

const Banner = ({ tone, icon: Icon, children, testId }) => {
    const c = tone === "warn" ? "#FFB020" : "#FF4D5E";
    return (
        <div role="note" data-testid={testId} className="border px-4 py-3 flex items-start gap-3"
            style={{ borderColor: `${c}66`, background: `${c}10` }}>
            <Icon size={16} className="mt-0.5 shrink-0" style={{ color: c }} aria-hidden="true" />
            <p className="text-[11px] font-mono leading-relaxed" style={{ color: `${c}E6` }}>{children}</p>
        </div>
    );
};

const Missing = ({ what, testId }) => (
    <div data-testid={testId} className="text-[11px] font-mono text-[#FFB020]/80">
        {what ? `${what}: ` : ""}{NOT_IN_PAYLOAD}.
    </div>
);

// ─────────────────────────────────────────────────────────────────────────────
// Degraded state
// ─────────────────────────────────────────────────────────────────────────────

const DegradedPanel = ({ view }) => (
    <Panel title="Stato degradato" subtitle="stato atteso finché il training non viene eseguito in locale" className="mb-6" testId="nogp-degraded">
        <div className="space-y-3 text-[11px] font-mono">
            <p className="text-[#FFB020]" data-testid="nogp-degraded-reason">{txt(view.reason)}</p>
            {view.cli ? (
                <div>
                    <div className="text-[10px] uppercase tracking-[0.2em] text-slate-500 mb-1">istruzione CLI dal payload (da backend/)</div>
                    <pre data-testid="nogp-cli" className="whitespace-pre-wrap break-all bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-slate-200">
                        {view.cli}
                    </pre>
                </div>
            ) : (
                <p data-testid="nogp-no-cli" className="text-slate-500">Il payload non contiene un comando di training per questo caso.</p>
            )}
            {view.symbols.length ? (
                <p data-testid="nogp-degraded-symbols" className="text-slate-500">
                    simboli richiesti: {view.symbols.length} ({view.symbols.slice(0, 12).join(", ")}{view.symbols.length > 12 ? ", …" : ""})
                </p>
            ) : null}
        </div>
    </Panel>
);

// ─────────────────────────────────────────────────────────────────────────────
// Topology of the hybrid Laplacian (date slider = local state, no request)
// ─────────────────────────────────────────────────────────────────────────────

const TopologyPanel = memo(function TopologyPanel({ spectrum, history, selected, onSelect }) {
    const sel = history[selected] || null;
    return (
        <Panel title="Topologia del Laplaciano ibrido" subtitle="L(t) = I − D^{-1/2}(A_s + γ Ã(t)) D^{-1/2} · media dell'ensemble" className="mb-6" testId="nogp-topology">
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
                <div data-testid="nogp-spectrum">
                    <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 mb-2">spettro λ_k all'ultima data</div>
                    {spectrum.length ? (
                        <SafeChart minHeight={240}>
                            <ResponsiveContainer width="100%" height={240}>
                                <BarChart data={spectrum} margin={chartMargin}>
                                    <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                    <XAxis dataKey="k" {...axisCommon} />
                                    <YAxis domain={[0, 2]} {...axisCommon} width={40} tickFormatter={(v) => fmt(v, 1)} />
                                    <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 4)} labelFormatter={(l) => `k = ${l}`} />
                                    <ReferenceLine y={2 / 3} stroke={PALETTE.borderStrong} strokeDasharray="3 3" />
                                    <ReferenceLine y={4 / 3} stroke={PALETTE.borderStrong} strokeDasharray="3 3" />
                                    <Bar dataKey="lambda" name="λ_k" fill={PALETTE.blue} isAnimationActive={false} />
                                </BarChart>
                            </ResponsiveContainer>
                        </SafeChart>
                    ) : <Missing what="spettro" testId="nogp-no-spectrum" />}
                </div>
                <div data-testid="nogp-gap-history">
                    <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 mb-2">λ₂(t) · gap spettrale nel tempo</div>
                    {history.length ? (
                        <>
                            <SafeChart minHeight={200}>
                                <ResponsiveContainer width="100%" height={200}>
                                    <LineChart data={history} margin={chartMargin}>
                                        <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                        <XAxis dataKey="date" {...axisCommon} minTickGap={32} />
                                        <YAxis {...axisCommon} width={52} domain={["auto", "auto"]} tickFormatter={(v) => fmt(v, 3)} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmt(v, 4)} />
                                        {sel && <ReferenceLine x={sel.date} stroke={PALETTE.warn} strokeDasharray="4 3" />}
                                        <Line dataKey="gap" name="λ₂(t)" stroke={PALETTE.accent} strokeWidth={2} dot={false} connectNulls={false} isAnimationActive={false} />
                                    </LineChart>
                                </ResponsiveContainer>
                            </SafeChart>
                            <label className="mt-3 flex items-center gap-3 text-[10px] font-mono uppercase tracking-wider text-slate-500">
                                data
                                <input
                                    type="range"
                                    data-testid="nogp-date-slider"
                                    aria-label="data dello storico"
                                    min={0}
                                    max={history.length - 1}
                                    step={1}
                                    value={Math.min(selected, history.length - 1)}
                                    onChange={(e) => onSelect(Number(e.target.value))}
                                    className="flex-1 accent-[#00E5C0]"
                                />
                            </label>
                            <div data-testid="nogp-date-readout" className="mt-1 text-[11px] font-mono text-slate-300">
                                {txt(sel?.date)} · λ₂ = {fmt(sel?.gap, 4)} · quota banda bassa = {pct(sel?.low, 1)}
                            </div>
                        </>
                    ) : <Missing what="storico di λ₂" testId="nogp-no-history" />}
                </div>
            </div>
            <div className="mt-6" data-testid="nogp-adjacency">
                <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 mb-2">matrice di adiacenza ibrida</div>
                <Missing what="matrice di adiacenza (Ā(t) non esportata dal servizio)" testId="nogp-no-adjacency" />
            </div>
            <p data-testid="nogp-lambda2-note" className="mt-4 text-[10px] font-mono text-[#FFB020]/90">{LAMBDA2_NOTE}</p>
        </Panel>
    );
});

// ─────────────────────────────────────────────────────────────────────────────
// GFT band energies
// ─────────────────────────────────────────────────────────────────────────────

const BandsPanel = memo(function BandsPanel({ history, bands, selectedDate }) {
    const hasLow = history.some((r) => r.low != null);
    return (
        <Panel title="Energie GFT per banda" subtitle="quote dell'energia di y_t nella base del Laplaciano · bande in λ: [0, 2/3), [2/3, 4/3), [4/3, 2]" className="mb-6" testId="nogp-bands">
            <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
                <div className="xl:col-span-2" data-testid="nogp-bands-history">
                    {hasLow ? (
                        <>
                            <SafeChart minHeight={220}>
                                <ResponsiveContainer width="100%" height={220}>
                                    <AreaChart data={history} margin={chartMargin}>
                                        <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                                        <XAxis dataKey="date" {...axisCommon} minTickGap={32} />
                                        <YAxis domain={[0, 1]} {...axisCommon} width={44} tickFormatter={(v) => pct(v, 0)} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={(v) => pct(v, 1)} />
                                        <Legend wrapperStyle={legendStyle} />
                                        {selectedDate && <ReferenceLine x={selectedDate} stroke={PALETTE.warn} strokeDasharray="4 3" />}
                                        <Area dataKey="low" name="bassa" stackId="bands" stroke={PALETTE.accent} fill={PALETTE.accent} fillOpacity={0.45} isAnimationActive={false} connectNulls={false} />
                                        <Area dataKey="rest" name="media + alta (= 1 − bassa)" stackId="bands" stroke={PALETTE.muted} fill={PALETTE.muted} fillOpacity={0.3} isAnimationActive={false} connectNulls={false} />
                                    </AreaChart>
                                </ResponsiveContainer>
                            </SafeChart>
                            <p className="mt-2 text-[10px] font-mono text-slate-500">
                                Nel tempo il payload riporta solo la quota della banda bassa; le bande media e alta separate: {NOT_IN_PAYLOAD} (l'area superiore è il complemento 1 − bassa).
                            </p>
                        </>
                    ) : <Missing what="quote per banda nel tempo" testId="nogp-no-band-history" />}
                </div>
                <div data-testid="nogp-bands-last">
                    <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500 mb-2">ultima data · tre bande</div>
                    {bands ? (
                        <>
                            <SafeChart minHeight={120}>
                                <ResponsiveContainer width="100%" height={120}>
                                    <BarChart data={[bands]} layout="vertical" margin={chartMargin}>
                                        <XAxis type="number" domain={[0, 1]} {...axisCommon} tickFormatter={(v) => pct(v, 0)} />
                                        <YAxis type="category" dataKey="label" {...axisCommon} width={20} tick={false} />
                                        <Tooltip contentStyle={tooltipStyle} formatter={(v) => pct(v, 1)} cursor={false} />
                                        {BAND_PARTS.map((p) => (
                                            <Bar key={p.key} dataKey={p.key} name={p.label} stackId="b" fill={p.color} isAnimationActive={false} />
                                        ))}
                                    </BarChart>
                                </ResponsiveContainer>
                            </SafeChart>
                            <div className="mt-2 space-y-1 text-[11px] font-mono text-slate-400">
                                {BAND_PARTS.map((p) => (
                                    <div key={p.key} className="flex items-center gap-2">
                                        <span className="w-3 h-3 rounded-sm" style={{ background: p.color }} />
                                        {p.label} <strong className="text-slate-200" data-testid={`nogp-band-${p.key}`}>{pct(bands[p.key], 1)}</strong>
                                    </div>
                                ))}
                            </div>
                        </>
                    ) : <Missing what="quote per banda" testId="nogp-no-bands" />}
                </div>
            </div>
        </Panel>
    );
});

// ─────────────────────────────────────────────────────────────────────────────
// Paciorek–Schervish field (per-asset columns present in the payload)
// ─────────────────────────────────────────────────────────────────────────────

const KernelFieldPanel = memo(function KernelFieldPanel({ rows }) {
    const [sortKey, setSortKey] = useState(null);
    const cols = useMemo(() => presentAssetColumns(rows), [rows]);
    const sorted = useMemo(() => sortAssets(rows, sortKey), [rows, sortKey]);
    const absent = [...MISSING_ASSET_COLUMNS, ...(rows.length ? ASSET_COLUMNS.filter((c) => !cols.includes(c)).map((c) => c.label) : [])];
    return (
        <Panel title="Campo non stazionario del kernel di Paciorek–Schervish" subtitle="valori per asset presenti nel payload (ultima data)" className="mb-6" testId="nogp-kernel-field">
            {rows.length === 0 ? <Missing what="valori per asset" testId="nogp-no-assets" /> : (
                <div className="overflow-x-auto">
                    <table className="w-full text-[11px] font-mono" data-testid="nogp-assets">
                        <thead className="text-slate-500 text-left">
                            <tr>
                                <th className="pb-1 pr-3">asset</th>
                                {cols.map((c) => (
                                    <th key={c.key} className="pb-1 pr-3" title={c.title}>
                                        <button type="button" className="underline decoration-dotted" data-testid={`nogp-sort-${c.key}`}
                                            onClick={() => setSortKey(sortKey === c.key ? null : c.key)}>
                                            {c.label}{sortKey === c.key ? " ↓" : ""}
                                        </button>
                                    </th>
                                ))}
                            </tr>
                        </thead>
                        <tbody>
                            {sorted.map((r) => (
                                <tr key={r.ticker} className="border-b border-[#141B2A]" data-testid="nogp-asset-row">
                                    <td className="py-0.5 pr-3 text-slate-300">{r.ticker}</td>
                                    {cols.map((c) => (
                                        <td key={c.key} className="py-0.5 pr-3 text-slate-200">{fmt(r[c.key], c.digits)}</td>
                                    ))}
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
            <p data-testid="nogp-missing-columns" className="mt-3 text-[10px] font-mono text-slate-500">
                Colonne richieste e assenti: {absent.join(", ")}: {NOT_IN_PAYLOAD}.
            </p>
        </Panel>
    );
});

// ─────────────────────────────────────────────────────────────────────────────
// Granger directions, evaluation, nogp.v1 vector
// ─────────────────────────────────────────────────────────────────────────────

const DirectionsPanel = ({ edges, directions, warnings }) => (
    <Panel title="Direzioni Granger" subtitle="direzioni predittive, non causali · archi dopo FDR (Benjamini–Hochberg)" className="mb-6" testId="nogp-directions">
        {directions == null ? (
            <div className="space-y-1">
                <Missing what="direzioni" testId="nogp-no-directions" />
                {warnings.filter((w) => /direction/i.test(w)).map((w) => (
                    <p key={w} className="text-[10px] font-mono text-slate-500">{w}</p>
                ))}
            </div>
        ) : edges.length === 0 ? (
            <p data-testid="nogp-no-edges" className="text-[11px] font-mono text-slate-500">Nessun arco sopravvive alla correzione FDR.</p>
        ) : (
            <div className="overflow-x-auto">
                <table className="w-full text-[11px] font-mono" data-testid="nogp-edges">
                    <thead className="text-slate-500 text-left">
                        <tr>
                            <th className="pb-1 pr-3">sorgente</th><th className="pb-1 pr-3">destinazione</th>
                            <th className="pb-1 pr-3">q</th><th className="pb-1 pr-3" title="R² parziale">effetto</th>
                            <th className="pb-1 pr-3">attribuzione</th><th className="pb-1">lag / max</th>
                        </tr>
                    </thead>
                    <tbody>
                        {edges.map((e) => (
                            <tr key={e.id} className="border-b border-[#141B2A]" data-testid="nogp-edge-row">
                                <td className="py-0.5 pr-3 text-slate-200">{txt(e.source)}</td>
                                <td className="py-0.5 pr-3 text-slate-200">{txt(e.target)}</td>
                                <td className="py-0.5 pr-3 text-slate-200">{fmt(e.q, 4)}</td>
                                <td className="py-0.5 pr-3 text-slate-200">{fmt(e.effect, 4)}</td>
                                <td className="py-0.5 pr-3 text-slate-200">{fmt(e.attribution, 4)}</td>
                                <td className="py-0.5 text-slate-400">{fmt(e.lag, 0)} / {fmt(e.maxLag, 0)}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
                {directions?.note ? <p className="mt-2 text-[10px] font-mono text-slate-500">{directions.note}</p> : null}
            </div>
        )}
    </Panel>
);

const EvaluationPanel = ({ evaluated }) => (
    <Panel title="Valutazione fuori campione" subtitle="log-verosimiglianza e varianza GMV contro le baseline, test HAC" className="mb-6" testId="nogp-evaluation">
        <Missing what="eval_report (metriche, t e p HAC)" testId="nogp-no-eval" />
        <p className="mt-2 text-[10px] font-mono text-slate-500">
            Il servizio non inoltra eval_report nella risposta; il checkpoint dichiara una valutazione eseguita: <span data-testid="nogp-evaluated">{yesNo(evaluated)}</span>.
        </p>
    </Panel>
);

const FeaturesPanel = ({ rows, contentHash }) => (
    <Panel title="Vettore nogp.v1" subtitle="sola lettura · adapter opt-in, non collegato al ciclo Elfo v2" className="mb-6" testId="nogp-features">
        {rows.length === 0 ? <Missing what="vettore nogp.v1" testId="nogp-no-features" /> : (
            <>
                <table className="w-full text-[11px] font-mono">
                    <thead className="text-slate-500 text-left">
                        <tr><th className="pb-1 pr-3">nome</th><th className="pb-1 pr-3">valore</th><th className="pb-1 pr-3">unità</th><th className="pb-1">stato</th></tr>
                    </thead>
                    <tbody>
                        {rows.map((r) => (
                            <tr key={r.name} className="border-b border-[#141B2A]">
                                <td className="py-0.5 pr-3 text-slate-400">{r.name}</td>
                                <td className="py-0.5 pr-3 text-slate-200">{fmt(r.value, UNIT_DECIMALS[r.unit] ?? 3)}</td>
                                <td className="py-0.5 pr-3 text-slate-500">{txt(r.unit)}</td>
                                <td className="py-0.5" style={{ color: r.status === "ok" ? PALETTE.muted : PALETTE.warn }}>{STATUS_LABELS[r.status] || txt(r.status)}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
                <div className="mt-2 text-[10px] font-mono text-slate-500 break-all">content_hash: {txt(contentHash)}</div>
            </>
        )}
    </Panel>
);

// ─────────────────────────────────────────────────────────────────────────────
// Page
// ─────────────────────────────────────────────────────────────────────────────

const NeuralOperatorsPage = () => {
    const { symbol } = useTicker();
    const [searchParams] = useSearchParams();
    const ticker = (searchParams.get("ticker") || symbol || "SPY").toUpperCase();
    const [lookback, setLookback] = useState(504);
    const [selected, setSelected] = useState(null);

    const { data: payload, loading, error, reload } = useLatestRequest(
        () => fetchNeuralOperatorGP(ticker, { lookbackDays: lookback }),
        [ticker, lookback],
    );
    const view = useMemo(() => nogpView(payload), [payload]);
    const res = payload?.result || null;
    const ok = view.status === "ok";

    const meta = useMemo(() => metaView(ok ? res : null), [ok, res]);
    const spectrum = useMemo(() => (ok ? spectrumRows(res) : []), [ok, res]);
    const history = useMemo(() => (ok ? historyRows(res) : []), [ok, res]);
    const bands = useMemo(() => (ok ? bandShareRow(res) : null), [ok, res]);
    const assets = useMemo(() => (ok ? assetRows(res) : []), [ok, res]);
    const edges = useMemo(() => (ok ? edgeRows(res) : []), [ok, res]);
    const feats = useMemo(() => (ok ? featureRows(res) : []), [ok, res]);

    // date cursor over the payload's history: local state, never a request
    const idx = history.length ? Math.min(selected ?? history.length - 1, history.length - 1) : 0;
    const selectedDate = history[idx]?.date ?? null;

    return (
        <div data-testid="nogp-page">
            <PageHeader
                kicker="Analisi spettrale · Apprendimento statistico"
                title="Operatori Neurali"
                accent="GP non stazionari"
                description="HG-GFNO sul grafo ibrido di correlazione e processo gaussiano con kernel non stazionario di Paciorek–Schervish: spettro del Laplaciano, energie per banda, covarianza implicita e direzioni predittive. Solo inferenza da un checkpoint addestrato via CLI."
                actions={
                    <div className="flex flex-wrap items-center gap-3">
                        <SelectControl label="finestra" value={lookback} options={LOOKBACK_OPTIONS} onChange={setLookback} testId="nogp-lookback-select" />
                        <RunButton onClick={reload} disabled={loading} testId="nogp-run-btn" />
                    </div>
                }
            />

            <div className="mb-4"><Banner tone="danger" icon={ShieldAlert} testId="nogp-disclaimer">{DISCLAIMER}</Banner></div>
            <div className="mb-6"><Banner tone="warn" icon={TriangleAlert} testId="nogp-negative-control">{NEGATIVE_CONTROL}</Banner></div>

            <div className="mb-6 flex flex-wrap items-center gap-4 text-[11px] font-mono text-slate-500">
                <span>Asset di riferimento: <strong className="text-slate-200">{ticker}</strong></span>
                {ok && (
                    <span data-testid="nogp-dates">{txt(meta.firstDate)} → {txt(meta.lastDate)} · checkpoint {txt(meta.checkpoint)} · addestrato al {txt(meta.trainedAsOf)}</span>
                )}
                {ok && meta.calibrationStatus && <span>calibrazione: {meta.calibrationStatus}</span>}
                {res && <StatusBadge status={ok ? "beta" : "mock"} />}
                <UnvalidatedModelBadge />
            </div>

            {error && <div className="mb-6"><ErrorBlock error={error} testId="nogp-error" /></div>}
            {loading && !res && <LoadingBlock label="inferenza dal checkpoint nogp.v1" testId="nogp-loading" />}
            {view.status === "degraded" && <DegradedPanel view={view} />}

            {ok && (
                <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-4 mb-6" data-testid="nogp-tiles">
                    <StatTile label="asset · seed" value={`${fmt(meta.nAssets, 0)} · ${fmt(meta.nSeeds, 0)}`} sub="universo · ensemble" testId="nogp-assets-tile" />
                    <StatTile label="λ₂ · gap spettrale" value={fmt(meta.spectralGap, 4)} sub="ultima data" tone="accent" testId="nogp-gap-tile" />
                    <StatTile label="rango effettivo" value={fmt(meta.effectiveRank, 2)} sub={`rapporto ${pct(meta.effectiveRankRatio, 1)}`} testId="nogp-rank-tile" />
                    <StatTile label="correlazione implicita" value={fmt(meta.meanImpliedCorr, 3)} sub="media fuori diagonale" testId="nogp-corr-tile" />
                    <StatTile label="parametri / osservazioni" value={fmt(meta.paramsPerObservation, 3)} sub="rischio di overfitting" tone="warning" testId="nogp-ppo-tile" />
                    <StatTile label="data in-sample" value={yesNo(meta.inSample)} sub="dentro il pannello di training" testId="nogp-insample-tile" />
                </div>
            )}

            {(res || error) && (
                <>
                    <TopologyPanel spectrum={spectrum} history={history} selected={idx} onSelect={setSelected} />
                    <BandsPanel history={history} bands={bands} selectedDate={selectedDate} />
                    <KernelFieldPanel rows={assets} />
                    <DirectionsPanel edges={edges} directions={ok ? res.directions : null} warnings={view.warnings} />
                    <EvaluationPanel evaluated={meta.evaluated} />
                    <FeaturesPanel rows={feats} contentHash={ok ? res.features?.content_hash : null} />
                    <Panel title="Avvertenze del modello" testId="nogp-caveats-panel">
                        {view.caveats.length || view.warnings.length
                            ? <CaveatList caveats={view.caveats} warnings={view.warnings} testId="nogp-caveats" />
                            : <Missing what="avvertenze" testId="nogp-no-caveats" />}
                    </Panel>
                </>
            )}
        </div>
    );
};

export default NeuralOperatorsPage;
