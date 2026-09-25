/**
 * UnifiedSignalCard.jsx
 * ────────────────────────────────────────────────────────────────────────────
 * Compact, self-fetching summary of the Unified Predictive Signal
 * (/api/predict/unified). Designed to be dropped onto the Master Dashboard and
 * the Convergence Summary page. Every metric links to its dedicated standalone
 * predictive page. Live, resilient (degraded/error aware) — never crashes.
 */

import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { RefreshCw, ArrowUpRight, Sigma, Gauge as GaugeIcon, Flame, Atom } from "lucide-react";

import { Panel, StatusBadge } from "../shared/primitives";
import { SignalPill, CompositeBar, ActionPill, RegimePill } from "./PredictShared";
import { useTicker } from "../../../context/TickerContext";
import { useHorizon } from "../../../context/HorizonContext";
import { fetchPredictUnified } from "../../../lib/api";

const pct = (v) => (v == null || Number.isNaN(Number(v)) ? "—" : `${(Number(v) * 100).toFixed(0)}%`);

const MetricLink = ({ to, icon: Icon, color, label, children, testId }) => (
    <Link
        to={to}
        data-testid={testId}
        className="group border border-[#1B2335] bg-[#0A0F1C] p-3 flex flex-col gap-1.5 hover:border-[#2A3550] transition-colors"
    >
        <div className="flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-[9px] font-mono uppercase tracking-[0.2em] text-slate-500">
                <Icon size={11} style={{ color }} />
                {label}
            </span>
            <ArrowUpRight size={12} className="text-slate-600 group-hover:text-white transition-colors" />
        </div>
        <div className="text-base font-mono">{children}</div>
    </Link>
);

const UnifiedSignalCard = ({ ticker: tickerProp, className = "" }) => {
    const { symbol } = useTicker();
    const { horizon } = useHorizon();
    const ticker = (tickerProp || symbol || "AAPL").toUpperCase();

    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState(null);

    const load = useCallback(async () => {
        setLoading(true);
        setError(null);
        try {
            const res = await fetchPredictUnified(ticker, { horizon });
            setData(res?.result || null);
        } catch (err) {
            setError(err?.response?.data?.detail || err.message || "unreachable");
        } finally {
            setLoading(false);
        }
    }, [ticker, horizon]);

    useEffect(() => {
        load();
    }, [load]);

    const terms = data?.terms || {};
    const holo = data?.modules?.holomorphic;

    return (
        <Panel
            title="Unified Predictive Signal"
            subtitle={`composite of 4 predictive modules · ${ticker}`}
            testId="unified-signal-card"
            className={className}
            badge={data ? <StatusBadge status={data.degraded ? "mock" : "live"} /> : null}
            actions={
                <button
                    type="button"
                    onClick={load}
                    disabled={loading}
                    data-testid="unified-card-refresh"
                    className="flex items-center gap-1.5 px-2 py-1 border border-[#1B2335] text-[9px] font-mono uppercase tracking-wider text-slate-400 hover:text-white disabled:opacity-40 transition-colors"
                >
                    <RefreshCw size={11} className={loading ? "animate-spin" : ""} />
                </button>
            }
        >
            {error && !data ? (
                <div className="text-[11px] font-mono text-[#FF4D5E] py-2">&gt; predictive engine unreachable: {String(error)}</div>
            ) : loading && !data ? (
                <div className="flex items-center gap-3 py-6 justify-center text-[11px] font-mono uppercase tracking-[0.25em] text-slate-500">
                    <RefreshCw size={16} className="animate-spin text-[#00E5C0]" />
                    computing composite…
                </div>
            ) : data ? (
                <div className="grid grid-cols-1 lg:grid-cols-[260px_1fr] gap-5 items-center">
                    {/* signal + composite bar */}
                    <Link
                        to={`/predict?ticker=${ticker}`}
                        data-testid="unified-card-signal-link"
                        className="flex flex-col items-center gap-3 group"
                    >
                        <SignalPill signal={data.signal} score={data.composite_score} testId="unified-card-signal" />
                        <div className="w-full px-1">
                            <CompositeBar score={data.composite_score} />
                        </div>
                        <span className="text-[9px] font-mono uppercase tracking-[0.25em] text-slate-600 group-hover:text-[#00E5C0] transition-colors">
                            open full dashboard →
                        </span>
                    </Link>

                    {/* linked metric tiles */}
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                        <MetricLink to={`/predict/fokker-planck?ticker=${ticker}`} icon={Sigma} color="#00E5C0"
                            label="FP · P(up) t5" testId="unified-card-fp">
                            <span style={{ color: (terms.fp_prob_up_t5 ?? 0.5) >= 0.5 ? "#00E5C0" : "#FF4D5E" }}>
                                {pct(terms.fp_prob_up_t5)}
                            </span>
                        </MetricLink>

                        <MetricLink to={`/predict/hjb?ticker=${ticker}`} icon={GaugeIcon} color="#4F8BFF"
                            label="HJB · action" testId="unified-card-hjb">
                            <ActionPill action={terms.hjb_action || "FLAT"} />
                        </MetricLink>

                        <MetricLink to={`/predict/heat-kernel?ticker=${ticker}`} icon={Flame} color="#FFB020"
                            label="Heat · risk" testId="unified-card-heat">
                            <span style={{ color: (terms.cross_asset_risk ?? 0) > 0.5 ? "#FF4D5E" : "#E6EAF2" }}>
                                {pct(terms.cross_asset_risk)}
                            </span>
                        </MetricLink>

                        <MetricLink to={`/predict/holomorphic?ticker=${ticker}`} icon={Atom} color="#A78BFA"
                            label="Holo · regime" testId="unified-card-holo">
                            <RegimePill regime={holo?.regime || "TRENDING"} />
                        </MetricLink>
                    </div>
                </div>
            ) : null}
        </Panel>
    );
};

export default UnifiedSignalCard;
