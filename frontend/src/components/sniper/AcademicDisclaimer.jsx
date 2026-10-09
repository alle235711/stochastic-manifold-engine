/**
 * AcademicDisclaimer — fixed, non-dismissable notice of the Intraday Sniper
 * room (shown at the top of the page and again under the signals table).
 * The text is the same as the backend `disclaimer` field.
 */

import React from "react";
import { ShieldAlert } from "lucide-react";

import { DISCLAIMER_TEXT } from "../../lib/sniper";

const AcademicDisclaimer = ({ testId = "sniper-disclaimer", compact = false }) => (
    <div
        role="note"
        data-testid={testId}
        className={`border border-[#FFB020]/40 bg-[#FFB020]/[0.06] px-4 ${compact ? "py-2" : "py-3"} flex items-start gap-3`}
    >
        <ShieldAlert size={compact ? 14 : 16} className="mt-0.5 shrink-0 text-[#FFB020]" aria-hidden="true" />
        <p className={`${compact ? "text-[10px]" : "text-[11px]"} font-mono text-[#FFB020]/90 leading-relaxed`}>
            {DISCLAIMER_TEXT}
        </p>
    </div>
);

export default AcademicDisclaimer;
