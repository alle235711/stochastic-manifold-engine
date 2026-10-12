/**
 * MetricLabel — a metric name with its "(?)" help button. The button opens a
 * Radix tooltip on hover and on keyboard focus, with the glossary entry
 * (lib/agentGlossary): what it is, how to read it, unit, the threshold text
 * read from /api/agent/meta, source model and limits.
 */

import React from "react";
import { HelpCircle } from "lucide-react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { glossaryEntry, thresholdText } from "../../lib/agentGlossary";

export default function MetricLabel({ k, meta, children, className = "", showLabel = true }) {
    const entry = glossaryEntry(k);
    const label = children ?? entry?.label ?? k;
    const threshold = thresholdText(entry, meta);
    return (
        <span
            className={`inline-flex items-center gap-1 ${className}`}
            data-glossary-key={k}
            data-glossary-missing={entry ? undefined : "true"}
        >
            {showLabel ? <span>{label}</span> : null}
            {entry ? (
                <Tooltip>
                    <TooltipTrigger asChild>
                        <button
                            type="button"
                            aria-label={`Spiegazione: ${entry.label}`}
                            data-testid={`help-${k}`}
                            className="text-slate-500 hover:text-[#00E5C0] focus:text-[#00E5C0] focus:outline-none focus-visible:ring-1 focus-visible:ring-[#00E5C0]"
                        >
                            <HelpCircle size={11} aria-hidden="true" />
                        </button>
                    </TooltipTrigger>
                    <TooltipContent
                        side="top"
                        className="max-w-xs rounded-none border border-[#2A3550] bg-[#0A0F1C] p-3 text-[11px] leading-relaxed text-slate-200"
                    >
                        <div className="font-mono text-[#00E5C0] mb-1">{entry.label}</div>
                        <p>{entry.what}</p>
                        {entry.howToRead ? <p className="mt-1 text-slate-400">{entry.howToRead}</p> : null}
                        {threshold ? (
                            <p className="mt-1 font-mono text-[10px] text-[#FFB020]" data-testid={`threshold-${k}`}>
                                Soglie: {threshold}
                            </p>
                        ) : null}
                        {entry.unit ? <p className="mt-1 text-[10px] text-slate-500">Unità: {entry.unit}</p> : null}
                        {entry.source ? <p className="text-[10px] text-slate-500">Fonte: {entry.source}</p> : null}
                        {entry.limits ? <p className="text-[10px] text-slate-500">Limiti: {entry.limits}</p> : null}
                    </TooltipContent>
                </Tooltip>
            ) : null}
        </span>
    );
}
