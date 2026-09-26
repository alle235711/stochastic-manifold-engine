/**
 * QuantAdvisorPage — AI Quant Advisor.
 *
 * Streams a Gemini analysis built on the FULL systemic context for one
 * ticker (geometry/convergence, screener, unified predictive engine,
 * support-probability matrix, regime detection, sandbox backtest, Ensemble
 * SDE forecast, pure technical pivot levels, configured risk-alert rules,
 * and — opt-in via the "modelli geometrici sperimentali" toggle — the 5
 * experimental R&D geometry models) via POST /api/quant-agent/advisor (SSE).
 * Calibrated for a ~1000 EUR retail account using limit buy + take-profit
 * orders (see ADVISOR_SYSTEM_INSTRUCTION in backend/services/quant_agent.py).
 *
 * Shows the raw module numbers (composite_score/signal, support levels,
 * Fokker-Planck VaR, SDE scenarios/particle-filter weights, and the
 * ParameterField jump law λⱼ/μ_J/σ_J with its sentiment deformation ψ)
 * alongside the streamed text, not just the narrative.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ShieldAlert, Sparkles, Loader2 } from "lucide-react";

import { PageHeader, Panel, SentimentSlider, StatusBadge, StatTile, sentimentTone } from "../../components/quant/shared/primitives";
import { SignalPill } from "../../components/quant/predict/PredictShared";
import { useTicker } from "../../context/TickerContext";
import {
    fetchQuantAgentStatus,
    fetchPredictUnified,
    fetchSupportMatrix,
    fetchEnsembleSdeForecast,
    streamQuantAdvisor,
} from "../../lib/api";

const fmt = (v, d = 2) => (v == null || Number.isNaN(Number(v)) ? "—" : Number(v).toFixed(d));
const fmtPct = (v, d = 0) => (v == null || Number.isNaN(Number(v)) ? "—" : `${(100 * Number(v)).toFixed(d)}%`);

/** Pick the support/resistance levels closest to current price from the raw matrix. */
function nearestLevels(matrixResult, currentPrice) {
    if (!matrixResult || !currentPrice) return { support: null, resistance: null };
    const levels = matrixResult.levels || [];
    const horizons = matrixResult.T_horizons || [];
    const tIdx = horizons.findIndex((h) => Number(h) === 5);
    const hIdx = tIdx >= 0 ? tIdx : 0;
    const PKM = matrixResult.P_KM || [];

    let support = null;
    let resistance = null;
    levels.forEach((lvl, i) => {
        const bounce = PKM[i] ? PKM[i][hIdx] : null;
        const entry = { level: lvl, bounce, n_touches: (matrixResult.n_touches || [])[i] };
        if (lvl < currentPrice && (!support || lvl > support.level)) support = entry;
        if (lvl > currentPrice && (!resistance || lvl < resistance.level)) resistance = entry;
    });
    return { support, resistance };
}

/** Compact, always-visible summary of the raw module numbers feeding the agent. */
function RawNumbersPanel({ ticker, unified, matrix, sde, loading }) {
    const fp = unified?.modules?.fokker_planck;
    const { support, resistance } = useMemo(
        () => nearestLevels(matrix?.result, unified?.current_price),
        [matrix, unified],
    );
    const scenarios = sde?.risk_scenarios;
    const modelWeights = sde?.particle_filter?.model_weights;
    const pf = unified?.parameter_field;
    const behavioral = pf?.behavioral;
    const psi = behavioral?.sentiment_index;

    return (
        <Panel title="Numeri grezzi (stesso input dell'agente)" testId="advisor-raw-numbers">
            {loading && !unified ? (
                <p className="text-[11px] font-mono text-slate-600">caricamento numeri grezzi…</p>
            ) : (
                <>
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                        <div className="flex flex-col items-start gap-2">
                            <span className="text-[10px] font-mono uppercase tracking-[0.25em] text-slate-500">
                                Composite · {ticker}
                            </span>
                            {unified ? (
                                <SignalPill signal={unified.signal} score={unified.composite_score} testId="advisor-signal-pill" />
                            ) : (
                                <span className="text-slate-600 font-mono text-[11px]">—</span>
                            )}
                        </div>
                        <StatTile
                            label="Support più vicino"
                            value={support ? fmt(support.level, 2) : "—"}
                            sub={support ? `KM bounce t+5 ${fmtPct(support.bounce)} · ${support.n_touches ?? 0} tocchi` : "nessun livello sotto prezzo"}
                            tone="positive"
                            testId="advisor-support-tile"
                        />
                        <StatTile
                            label="Resistenza più vicina"
                            value={resistance ? fmt(resistance.level, 2) : "—"}
                            sub={resistance ? `KM bounce t+5 ${fmtPct(resistance.bounce)} · ${resistance.n_touches ?? 0} tocchi` : "nessun livello sopra prezzo"}
                            tone="warning"
                            testId="advisor-resistance-tile"
                        />
                        <StatTile
                            label="Fokker-Planck VaR 95% t+5"
                            value={fp ? fmt(fp.var_95_t5, 2) : "—"}
                            sub={fp ? `E[prezzo t+5] ${fmt(fp.expected_price_t5, 2)} · spot ${fmt(unified.current_price, 2)}` : "—"}
                            tone="neutral"
                            testId="advisor-var-tile"
                        />
                    </div>
                    <div className="mt-4 pt-4 border-t border-[#1B2335] grid grid-cols-1 sm:grid-cols-2 gap-4">
                        <StatTile
                            label="SDE scenario bear / base / bull"
                            value={scenarios ? `${fmtPct(scenarios.bear?.return)} / ${fmtPct(scenarios.base?.return)} / ${fmtPct(scenarios.bull?.return)}` : "—"}
                            sub="Ensemble SDE — rendimento atteso all'orizzonte di forecast"
                            tone="neutral"
                            testId="advisor-sde-scenarios-tile"
                        />
                        <StatTile
                            label="Particle filter: GBM / OU / Jump"
                            value={modelWeights ? `${fmtPct(modelWeights.gbm)} / ${fmtPct(modelWeights.ou)} / ${fmtPct(modelWeights.jump)}` : "—"}
                            sub="peso assegnato a ciascun regime SDE — jump alto = comportamento a salti"
                            tone={modelWeights?.jump > 0.4 ? "warning" : "neutral"}
                            testId="advisor-sde-weights-tile"
                        />
                    </div>
                    <div className="mt-4 pt-4 border-t border-[#1B2335] grid grid-cols-1 sm:grid-cols-3 gap-4">
                        <StatTile
                            label="Salti Merton λⱼ · μ_J · σ_J"
                            value={pf ? `${fmt(pf.lambda_j, 2)} · ${fmtPct(pf.jump_mu, 1)} · ${fmtPct(pf.jump_sigma, 1)}` : "—"}
                            sub={pf ? `intensità annua · media e dev. std del log-salto Y — salto medio E[e^Y−1] ${fmtPct(pf.jump_mean_relative, 2)}` : "—"}
                            tone={sentimentTone(psi) === "negative" ? "negative" : "neutral"}
                            testId="advisor-jump-law-tile"
                        />
                        <StatTile
                            label="Sentiment ψ"
                            value={behavioral ? fmt(psi, 2) : "—"}
                            sub={behavioral
                                ? (behavioral.applied
                                    ? "deformazione attiva su κ, θ, λⱼ, μ_J, σ_J (−1 panico · +1 esuberanza)"
                                    : "neutro — ParameterField puramente geometrico")
                                : "—"}
                            tone={sentimentTone(psi)}
                            testId="advisor-sentiment-tile"
                        />
                        <StatTile
                            label="κ · θ (geometria → ψ)"
                            value={pf ? `${fmt(pf.kappa, 2)} · ${fmt(pf.theta, 2)}` : "—"}
                            sub={behavioral && behavioral.kappa_geom != null
                                ? `base geometrica κ₀ ${fmt(behavioral.kappa_geom, 2)} · θ₀ ${fmt(behavioral.theta_geom, 2)} · λ₀ ${fmt(behavioral.lambda_j_geom, 2)}`
                                : "—"}
                            tone="neutral"
                            testId="advisor-reversion-tile"
                        />
                    </div>
                </>
            )}
        </Panel>
    );
}

const QuantAdvisorPage = () => {
    const { symbol } = useTicker();
    const ticker = (symbol || "AAPL").toUpperCase();

    const [capitalEur, setCapitalEur] = useState(1000);
    const [commissionPerTradeEur, setCommissionPerTradeEur] = useState(null);
    const [query, setQuery] = useState("");
    const [includeRdModels, setIncludeRdModels] = useState(false);
    // Committed sentiment ψ: drives both the raw-numbers unified fetch and the advisor stream.
    const [sentiment, setSentiment] = useState(0);
    const [status, setStatus] = useState(null);
    const [streaming, setStreaming] = useState(false);
    const [text, setText] = useState("");
    const [meta, setMeta] = useState(null);
    const [error, setError] = useState(null);
    const controllerRef = useRef(null);

    const [unified, setUnified] = useState(null);
    const [matrix, setMatrix] = useState(null);
    const [sde, setSde] = useState(null);
    const [rawLoading, setRawLoading] = useState(false);
    const [unifiedLoading, setUnifiedLoading] = useState(false);

    useEffect(() => {
        fetchQuantAgentStatus()
            .then((s) => {
                setStatus(s);
                // Default sourced from the backend (services.backtester.
                // DEFAULT_COMMISSION_PER_TRADE_EUR) so it stays in sync
                // without hardcoding the value here.
                if (s?.default_commission_per_trade_eur != null) {
                    setCommissionPerTradeEur(s.default_commission_per_trade_eur);
                }
            })
            .catch(() => setStatus({ configured: false, model: null }));
    }, []);

    // Sentiment-independent raw numbers: refetched only when the ticker changes.
    useEffect(() => {
        let cancelled = false;
        setRawLoading(true);
        Promise.all([
            fetchSupportMatrix(ticker).catch(() => null),
            fetchEnsembleSdeForecast(ticker, "2y", {
                forecast_horizon: 6, n_paths: 1000, n_particles: 300, rolling_window: 60,
            }).catch(() => null),
        ]).then(([matrixRes, sdeRes]) => {
            if (cancelled) return;
            setMatrix(matrixRes || null);
            setSde(sdeRes?.result || null);
            setRawLoading(false);
        });
        return () => {
            cancelled = true;
        };
    }, [ticker]);

    // Unified predictive engine: depends on ψ. The cleanup flag discards the
    // response of a superseded (ticker, ψ) request.
    useEffect(() => {
        let cancelled = false;
        setUnifiedLoading(true);
        fetchPredictUnified(ticker, { sentimentIndex: sentiment })
            .catch(() => null)
            .then((predictRes) => {
                if (cancelled) return;
                setUnified(predictRes?.result || null);
                setUnifiedLoading(false);
            });
        return () => {
            cancelled = true;
        };
    }, [ticker, sentiment]);

    const stop = useCallback(() => {
        if (controllerRef.current) {
            controllerRef.current.abort();
            controllerRef.current = null;
        }
        setStreaming(false);
    }, []);

    const run = useCallback(() => {
        if (!ticker) return;
        stop();
        setStreaming(true);
        setError(null);
        setText("");
        setMeta(null);
        controllerRef.current = streamQuantAdvisor(
            {
                ticker,
                query: query.trim() || undefined,
                capital_eur: capitalEur || undefined,
                include_rd_models: includeRdModels,
                commission_per_trade_eur: commissionPerTradeEur != null ? commissionPerTradeEur : undefined,
                sentiment_index: sentiment,
            },
            (ev) => {
                if (ev.type === "context") {
                    setMeta({
                        model: ev.model,
                        timestamp_utc: ev.timestamp_utc,
                        modules_ok: ev.modules_ok,
                        modules_total: ev.modules_total,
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
    }, [ticker, query, capitalEur, commissionPerTradeEur, includeRdModels, sentiment, stop]);

    useEffect(() => () => stop(), [stop]);

    return (
        <div data-testid="quant-advisor-page">
            <div
                data-testid="advisor-disclaimer-banner"
                className="border border-[#FF4D5E]/40 bg-[#FF4D5E]/[0.06] px-4 py-3 flex items-start gap-3 mb-6"
            >
                <ShieldAlert size={16} className="text-[#FF4D5E] shrink-0 mt-0.5" />
                <p className="text-[11px] font-mono text-[#FF4D5E]/90 leading-relaxed">
                    Questo non è consulenza finanziaria. Le analisi sono generate da modelli
                    matematici sperimentali e da un LLM — usa il tuo giudizio.
                </p>
            </div>

            <PageHeader
                kicker="AI Advisor · Gemini"
                title="Quant Advisor"
                accent="Full Context"
                description="Aggrega TUTTI i moduli (geometria, screener, motore predittivo unificato, support-matrix, regime, sandbox backtest) per un'analisi calibrata su un conto di trading da ~1000 EUR con ordini a limite. Ogni suggerimento operativo è ancorato a numeri specifici dei moduli — mai opinione scollegata dai dati."
            />

            <div className="mb-6 flex flex-wrap items-center gap-4 text-[11px] font-mono text-slate-500">
                <span>Ticker: <strong className="text-slate-200">{ticker}</strong></span>
                <StatusBadge status={status?.configured ? "live" : "error"} />
                {status?.model ? <span>model · {status.model}</span> : null}
            </div>

            <RawNumbersPanel ticker={ticker} unified={unified} matrix={matrix} sde={sde} loading={rawLoading || unifiedLoading} />

            <Panel title="Quant Advisor · Gemini" className="mt-6" testId="advisor-query-panel">
                <div className="flex flex-col gap-3">
                    <div className="flex flex-wrap items-end gap-3">
                        <label className="flex flex-col gap-1">
                            <span className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500">
                                Capitale (EUR)
                            </span>
                            <input
                                type="number"
                                min={1}
                                value={capitalEur}
                                onChange={(e) => setCapitalEur(Number(e.target.value) || 0)}
                                data-testid="advisor-capital-input"
                                className="w-32 bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                            />
                        </label>
                        <label className="flex flex-col gap-1">
                            <span
                                className="text-[10px] font-mono uppercase tracking-[0.2em] text-slate-500"
                                title="Se sei dentro un pacchetto di ordini scontati/gratuiti del tuo broker, imposta 0 o il costo ridotto - l'analisi userà questo valore per stimare costi e backtest."
                            >
                                Costo per ordine (EUR)
                            </span>
                            <input
                                type="number"
                                min={0}
                                step={0.01}
                                value={commissionPerTradeEur ?? ""}
                                onChange={(e) => setCommissionPerTradeEur(e.target.value === "" ? null : Number(e.target.value))}
                                data-testid="advisor-commission-input"
                                title="Se sei dentro un pacchetto di ordini scontati/gratuiti del tuo broker, imposta 0 o il costo ridotto - l'analisi userà questo valore per stimare costi e backtest."
                                className="w-32 bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 focus:outline-none focus:border-[#2A3550]"
                            />
                        </label>
                        <label
                            className="flex items-center gap-2 text-[10px] font-mono uppercase tracking-[0.2em] text-slate-400 cursor-pointer select-none"
                            title="Aggiunge Clique/Sheaf/Affine/Hodge/Quantum al contesto — sperimentali, nessuna validazione statistica di potere predittivo. Più lento (~30s in più)."
                        >
                            <input
                                type="checkbox"
                                checked={includeRdModels}
                                onChange={(e) => setIncludeRdModels(e.target.checked)}
                                data-testid="advisor-rd-toggle"
                                className="accent-[#FFB020] w-3.5 h-3.5"
                            />
                            Includi modelli geometrici sperimentali (più lento, analisi più approfondita)
                        </label>
                        <SentimentSlider value={sentiment} onCommit={setSentiment} disabled={streaming} testId="advisor-sentiment-slider" />
                        <div className="flex-1" />
                        {streaming ? (
                            <button
                                type="button"
                                onClick={stop}
                                data-testid="advisor-stop-button"
                                className="inline-flex items-center gap-2 px-3 py-2 border border-[#FF4D5E55] bg-[#FF4D5E12] text-[11px] font-mono uppercase tracking-[0.2em] text-[#FF4D5E] hover:bg-[#FF4D5E22] transition-colors"
                            >
                                <Loader2 size={12} className="animate-spin" />
                                Stop
                            </button>
                        ) : (
                            <button
                                type="button"
                                onClick={run}
                                disabled={!ticker || !status?.configured}
                                data-testid="advisor-analyze-button"
                                className="inline-flex items-center gap-2 px-4 py-2 border border-[#00E5C055] bg-[#00E5C012] text-[11px] font-mono uppercase tracking-[0.2em] text-[#00E5C0] hover:bg-[#00E5C022] disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                            >
                                <Sparkles size={12} />
                                Analizza
                            </button>
                        )}
                    </div>

                    {sentiment !== 0 ? (
                        <div
                            data-testid="advisor-counterfactual-note"
                            className="border border-[#FFB020]/40 bg-[#FFB020]/[0.06] px-3 py-2 text-[11px] font-mono text-[#FFB020]/90"
                        >
                            Scenario controfattuale ψ = {sentiment > 0 ? "+" : ""}{sentiment.toFixed(1)}: il motore predittivo usa
                            coefficienti deformati dal sentiment impostato, non la stima geometrica di base. L'analisi non viene
                            registrata nel journal di validazione empirica.
                        </div>
                    ) : null}

                    <textarea
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        rows={3}
                        placeholder="Chiedi qualcosa di specifico, o lascia vuoto per un'analisi generale"
                        data-testid="advisor-query-input"
                        className="w-full bg-[#0A0F1C] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-[#2A3550]"
                    />

                    {!status?.configured ? (
                        <div
                            data-testid="advisor-not-configured"
                            className="border border-[#FFB020]/40 bg-[#FFB020]/[0.06] px-3 py-2 text-[11px] font-mono text-[#FFB020]/90"
                        >
                            Quant Agent non configurato (GEMINI_API_KEY mancante sul backend).
                        </div>
                    ) : null}

                    {error ? (
                        <div
                            data-testid="advisor-error"
                            className="border border-[#FF4D5E55] bg-[#FF4D5E12] px-3 py-2 text-[11px] font-mono text-[#FF4D5E]"
                        >
                            {error}
                        </div>
                    ) : null}

                    {(text || streaming) ? (
                        <div
                            data-testid="advisor-response"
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
                                    {meta.modules_ok != null ? ` · moduli ${meta.modules_ok}/${meta.modules_total}` : ""}
                                </div>
                            ) : null}
                        </div>
                    ) : null}
                </div>
            </Panel>
        </div>
    );
};

export default QuantAdvisorPage;
