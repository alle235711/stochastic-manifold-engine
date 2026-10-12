/**
 * SignalsTable — history of the simulated signals (New York time,
 * direction, fill, TP, SL, outcome, R, net bps, ambiguous flag, source).
 */

import React from "react";

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../ui/table";
import { Panel } from "../quant/shared/primitives";
import { signalRows } from "../../lib/sniper";

const HEAD = ["Ora NY", "Direzione", "Fill", "TP", "SL", "Esito", "R", "Netto", "Ambiguo", "Sorgente"];

const SignalsTable = ({ history }) => {
    const rows = signalRows(history);
    return (
        <Panel title="Storico dei segnali" subtitle="esiti first-touch · barre 1m quando disponibili" testId="sniper-signals-table">
            {rows.length === 0 ? (
                <p data-testid="sniper-no-history" className="text-[11px] font-mono text-slate-500">Nessun segnale registrato.</p>
            ) : (
                <div className="overflow-x-auto">
                    <Table className="font-mono text-[11px]">
                        <TableHeader>
                            <TableRow className="border-[#1B2335]">
                                {HEAD.map((h) => (
                                    <TableHead key={h} className="text-[10px] uppercase tracking-wider text-slate-500">{h}</TableHead>
                                ))}
                            </TableRow>
                        </TableHeader>
                        <TableBody>
                            {rows.map((r) => (
                                <TableRow key={r.id} data-testid="sniper-signal-row" className="border-[#1B2335]">
                                    <TableCell className="text-slate-300">{r.time}</TableCell>
                                    <TableCell className={r.side === "LONG" ? "text-[#00E5C0]" : "text-[#FF4D5E]"}>{r.side}</TableCell>
                                    <TableCell>{r.fill}</TableCell>
                                    <TableCell>{r.tp}</TableCell>
                                    <TableCell>{r.sl}</TableCell>
                                    <TableCell>{r.outcome}</TableCell>
                                    <TableCell>{r.r}</TableCell>
                                    <TableCell>{r.netBps}</TableCell>
                                    <TableCell title={r.ambiguous ? "TP e SL nella stessa barra: risolto come SL (conservativo)" : undefined}>
                                        {r.ambiguous ? "sì" : "—"}
                                    </TableCell>
                                    <TableCell>{r.source}{r.bars !== "—" ? ` · ${r.bars}` : ""}</TableCell>
                                </TableRow>
                            ))}
                        </TableBody>
                    </Table>
                </div>
            )}
        </Panel>
    );
};

export default SignalsTable;
