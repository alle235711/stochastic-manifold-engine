/** GlobalRegimeCard — the Elfo's global decision and the global features. */

import React from "react";

import { Panel, PALETTE } from "../quant/shared/primitives";
import MetricLabel from "./MetricLabel";
import { fmtNum } from "../../lib/agentMonitorV2";

const REGIME_TONE = { RISK_ON: PALETTE.accent, NEUTRAL: PALETTE.text, RISK_OFF: PALETTE.warn,
    HALT_REQUEST: PALETTE.danger };

function Feat({ k, f, meta }) {
    return (
        <div className="flex items-center justify-between gap-2" data-testid={`global-${k}`}>
            <MetricLabel k={k} meta={meta} className="text-slate-400">{k}</MetricLabel>
            <span className="text-slate-100">
                {f?.value == null ? <span className="text-slate-500">null ({f?.status || "n/d"})</span>
                    : `${fmtNum(f.value, 2)} (${f.label})`}
            </span>
        </div>
    );
}

export default function GlobalRegimeCard({ overview, meta }) {
    const g = overview?.global || {};
    const feats = g.features || {};
    return (
        <Panel testId="agent-global-card" title="Regime globale" subtitle="Decisione dell'Elfo (chiamata globale) e feature globali">
            <div className="font-mono text-[11px] space-y-2">
                <div className="flex items-baseline gap-3">
                    <MetricLabel k={g.regime || "NEUTRAL"} meta={meta} showLabel={false} />
                    <span className="text-xl" style={{ color: REGIME_TONE[g.regime] || PALETTE.muted }}
                        data-testid="agent-regime">
                        {g.regime || "—"}
                    </span>
                    <span className="text-slate-400">
                        <MetricLabel k="GROSS_MULTIPLIER" meta={meta}>moltiplicatore</MetricLabel>{" "}
                        <span className="text-slate-100" data-testid="agent-gross">{g.gross_multiplier ?? "—"}</span>
                    </span>
                </div>
                {g.fallback ? (
                    <div className="text-[#FFB020]" data-testid="agent-elfo-fallback">
                        Elfo in fallback: {g.fallback} (book B in HOLD dove previsto)
                    </div>
                ) : null}
                {g.summary ? <p className="text-slate-300 leading-relaxed" data-testid="agent-elfo-summary">{g.summary}</p> : null}
                <div className="grid gap-1 pt-1 border-t border-[#1B2335]">
                    <Feat k="MODE_STRESS" f={feats.MODE_STRESS} meta={meta} />
                    <Feat k="GAP_Z" f={feats.GAP_Z} meta={meta} />
                </div>
            </div>
        </Panel>
    );
}
