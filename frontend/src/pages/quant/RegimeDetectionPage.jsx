/**
 * Regime Detection — live composition of existing engines
 * (/api/regime/detect): Gaussian-HMM volatility regime of the ticker
 * (Bayesian posterior at the last bar, Viterbi timeline) and the persistence
 * topology (Vietoris–Rips H₀/H₁ entropy) of its basket's correlation network.
 * Wasserstein drift and a Naive-Bayes classifier are not implemented and are
 * declared as such.
 */

import React, { useState } from "react";

import {
    PageHeader,
    Panel,
    StatTile,
    Gauge,
    StatusBadge,
    PALETTE,
} from "../../components/quant/shared/primitives";
import DataSourceBadge from "../../components/quant/shared/DataSourceBadge";
import { LoadingBlock, ErrorBlock, DegradedBanner } from "../../components/quant/predict/PredictShared";
import { SelectControl, RunButton, CaveatList } from "../../components/quant/shared/controls";
import AnalystGuidePanel from "../../components/quant/shared/AnalystGuidePanel";
import { useTicker } from "../../context/TickerContext";
import { useLatestRequest } from "../../hooks/useLatestRequest";
import { fetchRegimeDetect } from "../../lib/api";

const fmt = (v, d = 2) => (v == null || !Number.isFinite(Number(v)) ? "—" : Number(v).toFixed(d));
const pct = (v, d = 0) => (v == null || !Number.isFinite(Number(v)) ? "—" : `${(Number(v) * 100).toFixed(d)}%`);

/** Correlation colour: +1 teal, 0 navy, −1 red (diverging). */
function corrColor(rho) {
    if (rho >= 0) return `rgba(0,229,192,${0.1 + rho * 0.8})`;
    return `rgba(255,77,94,${0.1 + Math.abs(rho) * 0.8})`;
}

const LABEL_IT = { low_vol: "bassa volatilità", mid_vol: "volatilità intermedia", high_vol: "alta volatilità", single: "stato unico" };
const labelIt = (l) => LABEL_IT[l] || (l && l.startsWith("mid_") ? `intermedio ${l.slice(4)}` : l || "—");
const stateColor = (label) =>
    label === "high_vol" ? PALETTE.danger : label === "low_vol" ? PALETTE.accent : PALETTE.blue;

const NSTATES_OPTIONS = [2, 3, 4].map((v) => ({ value: v, label: `${v} stati` }));
const LOOKBACK_OPTIONS = [252, 504, 1008].map((v) => ({ value: v, label: `${v}d` }));
const NOT_IMPL_IT = { wasserstein_drift: "drift di Wasserstein fra diagrammi", naive_bayes_classifier: "classificatore Naive Bayes" };

const RegimeDetectionPage = () => {
    const { symbol } = useTicker();
    const ticker = (symbol || "SPY").toUpperCase();
    const [nStates, setNStates] = useState(3);
    const [lookback, setLookback] = useState(504);

    const { data: payload, loading, error, reload } = useLatestRequest(
        () => fetchRegimeDetect(ticker, { nStates, lookbackDays: lookback }),
        [ticker, nStates, lookback],
    );
    const res = payload?.result || null;
    const degraded = res && res.status === "degraded";
    const ok = res && res.status === "ok" && res.hmm;
    const hmm = ok ? res.hmm : null;
    const topo = ok ? res.topology : null;
    const topoOk = topo && topo.status === "ok";
    const active = hmm ? hmm.states.find((s) => s.index === hmm.active_state) : null;

    return (
        <div data-testid="regime-detection-page">
            <PageHeader
                kicker="Regime · HMM + topologia"
                title="Regime"
                accent="Detection"
                description="Regime di volatilità del ticker da un Hidden Markov Model gaussiano (log-rendimenti e volatilità realizzata) e topologia persistente della rete di correlazione del basket."
                actions={
                    <div className="flex flex-wrap items-center gap-3">
                        <SelectControl label="HMM" value={nStates} options={NSTATES_OPTIONS}
                            onChange={setNStates} testId="regime-nstates-select" />
                        <SelectControl label="storia" value={lookback} options={LOOKBACK_OPTIONS}
                            onChange={setLookback} testId="regime-lookback-select" />
                        <RunButton onClick={reload} disabled={loading} testId="regime-run-btn" />
                        <DataSourceBadge source={error ? "error" : "live"} />
                        <StatusBadge status="beta" />
                        <AnalystGuidePanel model="regime" />
                    </div>
                }
            />

            {error && <div className="mb-6"><ErrorBlock error={error} testId="regime-error" /></div>}
            {degraded && (
                <div data-testid="regime-degraded">
                    <DegradedBanner warnings={res.warnings} message={res.reason} />
                </div>
            )}
            {loading && !res && <LoadingBlock label="fitting HMM + persistence" testId="regime-loading" />}

            {ok && (
                <>
                    <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
                        <StatTile label="Regime attivo" value={labelIt(hmm.active_label)}
                            sub={`posterior ${pct(active?.posterior)} · al ${res.as_of}`} tone="info" testId="regime-active-tile" />
                        <StatTile label="P(alta volatilità)" value={pct(hmm.p_high_vol)}
                            sub="posterior all'ultima barra" tone={hmm.p_high_vol > 0.6 ? "negative" : "warning"} testId="regime-phigh-tile" />
                        <StatTile label="Entropia di persistenza" value={topoOk ? fmt(topo.h0_entropy, 2) : "—"}
                            sub={topoOk ? `H₀ · H₁ = ${fmt(topo.h1_entropy, 2)}` : "topologia non disponibile"} tone="accent" testId="regime-entropy-tile" />
                        <StatTile label="Modello HMM" value={`${hmm.n_states} stati`}
                            sub={`${hmm.n_obs} osservazioni · ${hmm.converged ? "convergente" : "non convergente"}`} testId="regime-model-tile" />
                    </div>

                    <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
                        <Panel title="Matrice di correlazione del basket" subtitle="ρ(i,j) — input della filtrazione di Vietoris–Rips"
                            className="xl:col-span-2" testId="corr-matrix"
                            badge={topoOk ? <DataSourceBadge source={topo.data_source === "live" ? "live" : "mock"} /> : null}>
                            {topoOk ? (
                                <div className="overflow-x-auto">
                                    <table className="border-collapse font-mono text-[10px]">
                                        <thead>
                                            <tr>
                                                <th className="p-1.5" />
                                                {topo.labels.map((a) => (
                                                    <th key={a} className="p-1.5 text-slate-500 font-normal text-center min-w-[42px]">{a}</th>
                                                ))}
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {topo.labels.map((a, i) => (
                                                <tr key={a}>
                                                    <td className="p-1.5 text-slate-500 text-right pr-2">{a}</td>
                                                    {topo.corr[i].map((rho, j) => (
                                                        <td key={j} className="text-center p-1.5 min-w-[42px]"
                                                            style={{ background: i === j ? "rgba(255,255,255,0.06)" : corrColor(rho) }}
                                                            title={`ρ(${topo.labels[i]}, ${topo.labels[j]}) = ${fmt(rho, 2)}`}>
                                                            <span className="text-white/85">{fmt(rho, 2)}</span>
                                                        </td>
                                                    ))}
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                    <div className="mt-3 text-[10px] font-mono text-slate-500">
                                        finestra {topo.start_date} → {topo.end_date}
                                        {topo.dropped?.length ? ` · esclusi: ${topo.dropped.join(", ")}` : ""}
                                    </div>
                                </div>
                            ) : (
                                <div data-testid="regime-topology-unavailable" className="text-[11px] font-mono text-[#FFB020]/80">
                                    Topologia non disponibile: {topo?.reason || "n/d"}
                                </div>
                            )}
                        </Panel>

                        <Panel title="Posterior degli stati HMM" subtitle="stati ordinati per volatilità realizzata" testId="regime-gauge">
                            <div className="flex flex-col items-center">
                                <Gauge value={hmm.p_high_vol ?? 0} label="P(alta volatilità)" />
                            </div>
                            <div className="mt-4 space-y-2">
                                {hmm.states.map((s) => (
                                    <div key={s.index} className="text-[11px] font-mono" data-testid={`regime-state-${s.index}`}>
                                        <div className="flex items-center justify-between mb-1">
                                            <span className="text-slate-400">{labelIt(s.label)}</span>
                                            <span className="text-slate-200">{pct(s.posterior)}</span>
                                        </div>
                                        <div className="h-1.5 bg-[#1B2335]">
                                            <div className="h-full" style={{ width: `${(s.posterior || 0) * 100}%`, background: stateColor(s.label) }} />
                                        </div>
                                        <div className="mt-0.5 text-[10px] text-slate-600">
                                            vol ann. {pct(s.mean_realized_vol_ann, 1)} · rend. medio {fmt((s.mean_log_return_daily || 0) * 1e4, 1)} bp/g
                                        </div>
                                    </div>
                                ))}
                            </div>
                        </Panel>
                    </div>

                    <Panel title="Timeline dei regimi" subtitle={`ultime ${hmm.timeline.length} sedute · percorso di Viterbi`} className="mt-6" testId="regime-timeline">
                        <div className="flex items-end gap-[2px] h-20">
                            {hmm.timeline.map((d) => (
                                <div key={d.date} className="flex-1 h-full transition-opacity hover:opacity-80"
                                    style={{ background: stateColor(d.label), opacity: 0.35 + 0.65 * (d.state / Math.max(1, hmm.n_states - 1)) }}
                                    title={`${d.date} · ${labelIt(d.label)}`} />
                            ))}
                        </div>
                        <div className="flex flex-wrap items-center gap-6 mt-4 text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500">
                            <span className="flex items-center gap-2"><span className="w-3 h-3" style={{ background: PALETTE.accent }} /> bassa vol</span>
                            <span className="flex items-center gap-2"><span className="w-3 h-3" style={{ background: PALETTE.blue }} /> intermedia</span>
                            <span className="flex items-center gap-2"><span className="w-3 h-3" style={{ background: PALETTE.danger }} /> alta vol</span>
                            <span className="ml-auto text-slate-600 normal-case tracking-normal">{hmm.timeline[0]?.date} → {hmm.timeline[hmm.timeline.length - 1]?.date}</span>
                        </div>
                    </Panel>

                    <div className="grid grid-cols-1 xl:grid-cols-2 gap-6 mt-6">
                        <Panel title="Matrice di transizione" subtitle="P(stato j domani | stato i oggi)">
                            <table className="text-[11px] font-mono" data-testid="regime-transitions">
                                <tbody>
                                    {hmm.transition_matrix.map((row, i) => (
                                        <tr key={i}>
                                            <td className="pr-3 text-slate-500">{labelIt(hmm.states[i]?.label)}</td>
                                            {row.map((p, j) => (
                                                <td key={j} className="px-2 py-0.5 text-slate-200">{fmt(p, 3)}</td>
                                            ))}
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </Panel>
                        <Panel title="Limiti e parti non implementate">
                            <div data-testid="regime-not-implemented" className="mb-3 text-[11px] font-mono text-slate-400">
                                Non implementati: {(res.not_implemented || []).map((k) => NOT_IMPL_IT[k] || k).join(" · ")}
                            </div>
                            <CaveatList caveats={res.caveats} warnings={res.warnings} testId="regime-caveats" />
                        </Panel>
                    </div>
                </>
            )}
        </div>
    );
};

export default RegimeDetectionPage;
