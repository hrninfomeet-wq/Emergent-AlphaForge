import { useState } from "react";
import { liveJournalUrl } from "@/lib/astraLive";
import { STRATEGIES, onDay, text } from "@/lib/astraReplay";
import { observationSource, validObservationBasis, variantLabel } from "@/lib/astraVariants";
import { journalTime } from "@/lib/s5JournalTime";

const describe = value => text(value) ? value.replaceAll("_", " ").toLowerCase() : "unavailable";
const stamp = ms => journalTime(ms, true);
const flags = items => Array.isArray(items) ? items.filter(text).map(describe).join(" · ") : "";
const scope = (ms, day, until) => onDay(ms, day) && ms <= until;

function Decisions({ rows }) {
  return <ol className="divide-y divide-border">
    {rows.map(({ item, event, when, market, symbol }, index) => <li key={item.signal_id || index} className="py-2">
      <div className="flex flex-wrap items-center gap-x-2 font-mono tabular-nums">
        <span>{stamp(when)} IST</span>
        <strong>{symbol} · {item.strategy} {item.side}</strong>
        <span className={item.reason === "WOULD_SELECT" ? "font-semibold text-primary" : "text-muted-foreground"}>
          {describe(item.reason)}
        </span>
        {event && <a className="ml-auto text-primary hover:underline" href={liveJournalUrl(event)}>Original signal</a>}
      </div>
      <div className="break-all text-muted-foreground">{item.contract_key}</div>
      {market && <p className="text-muted-foreground">{market}</p>}
      {item.signal_id && <p className="break-all font-mono text-muted-foreground">{item.signal_id}</p>}
    </li>)}
  </ol>;
}

function Lane({ data, lane }) {
  const { session, symbol, as_of_ms: until } = data;
  const { latest, mode } = lane;
  const title = observationSource({ mode });
  if (lane.status === "UNAVAILABLE") return <p className="text-warning">{title} · Comparison unavailable. Raw observations remain separate.</p>;
  if (lane.status !== "VERIFIED" || !scope(latest?.recorded_ms, session, until) ||
      !scope(latest?.decision_ms, session, latest.recorded_ms) || latest.expiry !== data.expiry ||
      !Array.isArray(lane.decisions)) return <p>{title} · No verified comparison at this time.</p>;
  const events = new Map(data.events.filter(e => e.kind === "signal" && e.mode === mode).map(e => [e.id, e]));
  const rows = [];
  for (const item of lane.decisions) {
    if (!text(item?.signal_id) || !STRATEGIES.includes(item.strategy) ||
        !validObservationBasis(mode, symbol, item.strategy, item.variant) ||
        !scope(item.recorded_ms, session, latest.recorded_ms) || !scope(item.source_ms, session, item.recorded_ms) ||
        !["PE", "CE"].includes(item.side) || !text(item.contract_key) || !item.contract_key.endsWith("|" + data.expiry) ||
        !text(item.reason)) return <p className="text-warning">{title} · Invalid comparison.</p>;
    const event = events.get(item.signal_id);
    if (event && (event.decision_ms !== item.source_ms || event.strategy !== item.strategy ||
        event.side !== item.side || event.contract_key !== item.contract_key || event.variant !== item.variant)) {
      return <p className="text-warning">{title} · Signal identity mismatch.</p>;
    }
    const market = [flags(item.flags), variantLabel(item.basket_variant)].filter(Boolean).join(" · ");
    rows.push({ item, event, when: item.recorded_ms, market, symbol });
  }
  const metrics = latest.metrics;
  return <div className="space-y-1.5 border-t border-border p-2">
    <p className="font-medium">{title} · {stamp(latest.recorded_ms)} IST</p>
    {Number.isInteger(lane.compared_minutes) && Number.isInteger(lane.raw_minutes) &&
      <p className={lane.compared_minutes === lane.raw_minutes ? "text-muted-foreground" : "text-warning"}>
        Compared {lane.compared_minutes}/{lane.raw_minutes} recorded minutes
      </p>}
    <p>{flags(latest.flags) || "No active regime"} {variantLabel(latest.basket_variant)}</p>
    {latest.issue && <p className="text-warning">Directional evidence · {describe(latest.issue)}</p>}
    {metrics && scope(metrics.received_ms, session, latest.decision_ms) &&
      [metrics.above, metrics.vix_bps, metrics.range_bps, metrics.gap_bps].every(Number.isFinite) &&
      <p className="text-muted-foreground">At {stamp(metrics.received_ms)} IST · VIX {metrics.vix_bps / 100} · Above VWAP {metrics.above}/5 · Range {metrics.range_bps} bp · Gap {metrics.gap_bps} bp</p>}
    <div className="grid grid-cols-[auto_1fr_1fr] gap-x-2 gap-y-1 text-muted-foreground">
      <span>Policy</span><span>CE</span><span>PE</span>
      {STRATEGIES.filter(k => latest.eligibility?.[k]).map(k => <div className="contents" key={k}>
        <strong>{k}</strong><span>{describe(latest.eligibility[k].CE)}</span><span>{describe(latest.eligibility[k].PE)}</span>
      </div>)}
    </div>
    <p>Compared {rows.length} · Would select {rows.filter(r => r.item.reason === "WOULD_SELECT").length}</p>
    {Array.isArray(lane.unmatched) && lane.unmatched.length > 0 &&
      <p className="text-warning">No comparison for {lane.unmatched.length} raw signals.</p>}
    <Decisions rows={rows.reverse()} />
  </div>;
}

export function LiveShadow({ data }) {
  const [open, setOpen] = useState(false);
  const study = data.shadow;
  if (study?.version !== "astra-shadow-v1" || !Array.isArray(study.lanes) || !study.lanes.length) return null;
  return <details className="rounded-md border border-border" aria-label={data.symbol + " shadow decisions"}
    onToggle={e => setOpen(e.currentTarget.open)}>
    <summary className="cursor-pointer p-2 font-semibold">Shadow decisions · Observation only</summary>
    {open && <>
      <p className="px-2 pb-2 text-muted-foreground">Eligibility describes the regime only. Signals also need a setup and a fresh book. Comparison times follow the original decisions.</p>
      {study.lanes.filter(l => ["strict", "local_ws_v1"].includes(l?.mode)).map(l =>
        <Lane key={l.mode} data={data} lane={l} />)}
    </>}
  </details>;
}

export function ReplayRouting({ result }) {
  const [open, setOpen] = useState(false);
  if (!Array.isArray(result.routing)) return null;
  const rows = open ? result.routing.flatMap(cut => cut.decisions.map(item => ({
    item, symbol: cut.symbol, when: cut.decision_ms,
    market: [flags(cut.flags), "Priority " + cut.priority.join(" › ")].filter(Boolean).join(" · "),
  }))) : [];
  return <details className="border-t border-border" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary className="cursor-pointer px-4 py-3 font-semibold">Replay routing · {result.routing.length} candidate times</summary>
    {open && <div className="px-4 pb-3">
      <p className="text-muted-foreground">Replay candidates before position limits, simulated fills and costs. Selection does not guarantee an entry.</p>
      <Decisions rows={rows} />
    </div>}
  </details>;
}
