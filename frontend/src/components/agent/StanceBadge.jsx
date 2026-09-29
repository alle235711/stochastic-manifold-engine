/** Stance as text + icon (never colour alone). */

import React from "react";
import { ArrowDown, ArrowUp, Check, Pause, Shield, X } from "lucide-react";

import { PALETTE, toneColor } from "../quant/shared/primitives";
import { STANCE_META } from "../../lib/agentMonitorV2";

const ICONS = { ArrowUp, ArrowDown, Check, Pause, Shield, X };

export default function StanceBadge({ stance, reason }) {
    if (!stance) return <span className="text-slate-600">—</span>;
    const meta = STANCE_META[stance] || { text: stance, icon: "Check", tone: "neutral" };
    const Icon = ICONS[meta.icon] || Check;
    const color = meta.tone === "muted" ? PALETTE.muted : toneColor(meta.tone);
    return (
        <span
            className="inline-flex items-center gap-1 font-mono text-[10px] uppercase tracking-wider"
            style={{ color }}
            data-testid={`stance-${stance}`}
            title={reason || undefined}
        >
            <Icon size={11} aria-hidden="true" />
            <span>{meta.text}</span>
        </span>
    );
}
