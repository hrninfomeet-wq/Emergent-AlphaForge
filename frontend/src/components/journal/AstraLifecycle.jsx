import { useMemo, useState } from "react";
import { groupLifecycles, replayOutcome } from "@/lib/astraPerformance";
import { fmtNum } from "@/lib/fmt";
import { journalTime } from "@/lib/s5JournalTime";
import { reasonText } from "@/lib/s5Observation";

const money = n => "₹" + fmtNum(n);
const time = t => journalTime(t, true);
const titles = {
  signal: "Signal", fill: "Entry filled", partial: "Partial exit", exit: "Final exit", unfilled: "Unfilled",
};
const status = {
  TRAIL_RAISED: "Stop raised", WHOLE_LOT_ONLY: "Partial below one lot", TARGET_PENDING: "Partial exit requested",
  STOP_PENDING: "Stop triggered", TIME_EXIT_PENDING: "Time exit requested", FEED_GAP_PENDING: "Feed interrupted",
  DAILY_HALT_PENDING: "Daily halt",
};

function Event({ row }) {
  const request = row.kind === "status" && row.reason?.endsWith("_PENDING");
  const title = titles[row.kind] || (Object.hasOwn(status, row.reason) ? status[row.reason] : "Update");
  const facts = [];
  if (Number.isFinite(row.premium)) facts.push((row.kind === "signal" ? "Ask " : "Price ") + money(row.premium));
  if (row.kind === "status" && Number.isFinite(row.bid) && Number.isSafeInteger(row.quote_ms) &&
      row.decision_ms - 2000 <= row.quote_ms && row.quote_ms <= row.received_ms && row.received_ms <= row.decision_ms) {
    facts.push("Bid " + money(row.bid));
  }
  if (Number.isSafeInteger(row.qty)) facts.push((request ? "Requested " : "") + row.qty + " units");
  if (Number.isFinite(row.stop)) facts.push("Stop " + money(row.stop));
  if (Number.isFinite(row.target)) facts.push("Next bid target " + money(row.target));
  if (Number.isFinite(row.net)) facts.push("Net " + money(row.net));
  return <li className="grid gap-1 border-t border-border py-2 sm:grid-cols-[7rem_1fr]">
    <span className="font-mono text-muted-foreground">{time(row.decision_ms)}</span>
    <div>
      <span className="font-medium">{title}</span>
      {row.reason && !(row.kind === "status" && Object.hasOwn(status, row.reason)) &&
        <span className="ml-2 text-muted-foreground">{reasonText(row.reason)}</span>}
      {facts.length > 0 && <p className="mt-1 tabular-nums">{facts.join(" · ")}</p>}
    </div>
  </li>;
}

function Timeline({ group }) {
  const { state, partials } = replayOutcome(group);
  if (state === "inconsistent") return <p role="alert">Inconsistent receipts. Recheck the dated contract and quantities.</p>;
  let remaining = 0, pending = false;
  for (const r of group.rows) {
    if (r.kind === "fill") remaining = r.qty;
    if (r.kind === "partial" || r.kind === "exit") remaining -= r.qty;
    if (r.kind === "status" && r.reason?.endsWith("_PENDING")) pending = true;
    if (r.kind === "partial" || r.reason === "WHOLE_LOT_ONLY") pending = false;
  }
  const stage = state === "open" ? (pending ? "Exit pending" : partials ? "Partially exited" : "Open")
    : { closed: "Closed", pending: "Entry pending", unfilled: "Unfilled" }[state];
  return <>
    <div className="flex flex-wrap items-baseline gap-2">
      <strong>{stage}</strong>
      {state === "open" && <span>{remaining} units open</span>}
      <span className="break-all font-mono text-muted-foreground">{group.signal.id}</span>
    </div>
    {state === "open" && pending && <p>Awaiting a later eligible bid. The exit remains unresolved.</p>}
    <ol aria-label="Lifecycle events" className="max-h-72 overflow-auto">
      {group.rows.map(row => <Event row={row} key={row.id} />)}
    </ol>
  </>;
}

export default function AstraLifecycle({ result }) {
  const [selection, select] = useState("");
  const [expanded, setExpanded] = useState(false);
  const groups = useMemo(() => result?.verified && Array.isArray(result.receipts)
    ? groupLifecycles(result) : [], [result]);
  if (!groups.length) return null;
  const chosen = groups.find(g => g.signal.id === selection) || groups[0];
  return <details aria-label="Hypothetical signal lifecycle" className="rounded-md border border-border text-xs"
    onToggle={e => setExpanded(e.currentTarget.open)}>
    <summary className="cursor-pointer p-3 font-medium">Signal lifecycle · Hypothetical replay</summary>
    {expanded && <div className="space-y-2 border-t border-border p-3">
      <label className="flex flex-wrap items-center gap-2">
        <span>Signal · {result.session} IST</span>
        <select aria-label="Lifecycle signal" value={chosen.signal.id} onChange={e => select(e.target.value)}
          className="h-8 max-w-full rounded-md border border-input bg-background px-2 text-foreground">
          {groups.map(({ signal: s }) => <option key={s.id} value={s.id}>
            {time(s.decision_ms)} · {s.symbol} · {s.strategy} · {s.strike} {s.side} · {s.expiry}
          </option>)}
        </select>
      </label>
      <Timeline group={chosen} />
    </div>}
  </details>;
}
