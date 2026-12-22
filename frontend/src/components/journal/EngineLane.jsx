import { Fragment, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ChevronDown, ChevronRight, RefreshCw, History } from "lucide-react";
import { apiClient } from "@/lib/api";
import { fmtNum, tsToIstDate } from "@/lib/fmt";
import { journalTime, validMs } from "@/lib/s5JournalTime";
import { availability, reasonText, s5Arbitration, s5ReceiptScope, s5Series, thresholdText, validS5Events, validSessionDate } from "@/lib/s5Observation";

const symbols = ["NIFTY", "SENSEX"];
const statuses = { opening: "Opening", signal: "Signal", skip: "Skipped", status: "Status" };
const field = "block mt-1 h-8 rounded-md border border-input bg-bg-2 px-2 text-xs text-foreground";
const action = "inline-flex h-8 items-center gap-1.5 rounded-md border border-input bg-bg-2 px-3 text-xs hover:bg-accent";

function Evidence({ event, audit, onReplay, onOpen }) {
  const decision = s5Arbitration(audit, event);
  const details = useRef(null);
  useEffect(() => { details.current?.scrollIntoView?.({ block: "nearest" }); }, [event.id]);

  return <div ref={details} className="space-y-3 p-3 text-xs" aria-label="Decision evidence" role="region">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span className="font-semibold">{event.symbol} · {event.strategy} · {event.session} · {journalTime(event.decision_ms, true)} IST</span>
      {event.evidence?.opening_id && <button type="button" className={action} onClick={onOpen}>View opening reference</button>}
      <button type="button" className={action} onClick={onReplay}><History size={14} /> Replay through decision</button>
    </div>
    <dl className="flex flex-wrap gap-x-6 gap-y-2">
      {[
        ["Bar (IST)", journalTime(event.bar_ms, true)], ["Expiry", event.expiry],
        ["DTE", event.dte], ["Spot", fmtNum(event.spot)], ["Premium (₹)", fmtNum(event.premium)],
        ["Base", fmtNum(event.base)], ["Threshold", thresholdText(event.trigger)], ["Contract", event.instrument_key],
      ].map(([name, value]) => <div key={name}>
        <dt className="text-muted-foreground">{name}</dt>
        <dd className="mt-0.5 font-mono">{value ?? "—"}</dd>
      </div>)}
    </dl>
    {availability(event).map(group => <p key={group.label}>{group.label}
      {Object.entries(group.issues).map(([key, issue]) =>
        <span className="block" key={key}>{key} · {reasonText(issue)}</span>)}</p>)}
    {decision && <p className="font-medium">{reasonText(decision.reason)}</p>}
    {event.evidence?.capture?.fallback === "TICK_TAPE_UNPROVEN" &&
      <p>Stored quote updates cannot prove a complete traded minute. No substitution made.</p>}
    <details key={event.id}>
      <summary className="cursor-pointer text-muted-foreground">Receipt ID and source data</summary>
      <p className="my-2 break-all text-muted-foreground">Event {event.id} · {event.reason}</p>
      {decision && <pre className="whitespace-pre-wrap break-words">{JSON.stringify(decision, null, 2)}</pre>}
      <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-words rounded-md bg-background p-3 text-[11px]">
        {Object.keys(event.evidence ?? {}).length ? JSON.stringify(event.evidence, null, 2) : "No additional evidence recorded."}
      </pre>
    </details>
  </div>;
}

function EventList({ events, audit, kind, side, selected, receipt, update }) {
  if (receipt != null && !events.some(row => row.id === selected && row.kind === "signal" && s5ReceiptScope(row) === receipt)) {
    return <p role="alert" className="p-3 text-sm text-destructive">Linked observation unavailable for this contract and decision time.</p>;
  }
  const visible = events.filter(row => (!kind || row.kind === kind) && (!side || row.side === side))
    .sort((a, b) => b.decision_ms - a.decision_ms);
  return <>
    <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs text-muted-foreground">
      <span>{visible.length} of {events.length} events · Newest first</span>
      {selected && !visible.some(row => row.id === selected) &&
        <span role="status">Linked event unavailable in this view.</span>}
    </div>
    {!visible.length ? <p className="p-6 text-center text-sm text-muted-foreground">
      {events.length ? "No events match these filters." : "No events recorded for this session and time."}
    </p> : <div className="overflow-x-auto">
      <table aria-label="S5 events" className="w-full text-left text-xs [&_th]:p-3 [&_th]:font-medium [&_tr]:border-t [&_tr]:border-border">
        <thead className="bg-muted/50 text-muted-foreground">
          <tr>{["Decision (IST)", "Status", "Contract", "Premium (₹)", "Reason & evidence"].map(h => <th key={h}>{h}</th>)}</tr>
        </thead>
        <tbody>{visible.map(row => {
          const expanded = row.id === selected;
          const Icon = expanded ? ChevronDown : ChevronRight;
          return <Fragment key={row.id}>
            <tr className={`[&_td]:px-3 [&_td]:py-2.5 ${expanded ? "bg-primary/10" : "hover:bg-muted/40"}`}>
              <td className="font-mono">{journalTime(row.decision_ms, true)}</td>
              <td className={row.kind === "signal" ? "font-semibold text-primary" : "text-muted-foreground"}>{statuses[row.kind]}</td>
              <td className="whitespace-nowrap font-mono">{[row.strike, row.side].filter(v => v != null).join(" ") || "—"}</td>
              <td className="font-mono">{fmtNum(row.premium)}</td>
              <td><button type="button" className="flex items-center gap-1.5 text-left hover:underline"
                aria-expanded={expanded} onClick={() => update({ event: expanded ? null : row.id })}>
                <Icon size={14} className="shrink-0" />{reasonText(row.reason)}
              </button></td>
            </tr>
            {expanded && <tr className="bg-muted/30"><td colSpan={5}>
              <Evidence event={row} audit={audit} onReplay={() => update({ replay: "1", as_of_ms: row.decision_ms })}
                onOpen={() => update({ kind: null, side: null, event: row.evidence.opening_id })} />
            </td></tr>}
          </Fragment>;
        })}</tbody>
      </table>
    </div>}
  </>;
}

// Only the read scope belongs in the request. Changes to the selected row or
// the status and side filters stay local to the recorded set of events.
function EngineRead({ symbol, session, cursor, replay, ...filters }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    const params = { symbol, session };
    if (cursor != null) params.as_of_ms = cursor;
    const path = replay ? "/option-engine/replay" : "/option-engine/snapshot";
    apiClient.get(path, { params, signal: controller.signal }).then(({ data: result }) => {
      if (controller.signal.aborted) return;
      const series = s5Series(result, symbol, session, Math.min(cursor ?? Infinity, Date.now()));
      if (!series || !validS5Events(result, series)) {
        setError("Response did not match this S5 session or cursor.");
        return;
      }
      setData({ ...result, series });
    }).catch(err => {
      if (controller.signal.aborted) return;
      const detail = err.response?.data?.detail;
      setError(typeof detail === "string" && detail ? detail : "Check the connection and refresh.");
    });
    return () => controller.abort();
  }, [symbol, session, cursor, replay]);

  if (error) return <p role="alert" className="p-3 text-sm text-destructive">
    {replay ? "Replay unavailable" : "Snapshot unavailable"}. {error}
  </p>;
  if (!data) return <p role="status" className="p-4 text-sm">Loading {replay ? "replay" : "snapshot"}…</p>;
  return <>
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border bg-muted/40 px-3 py-2 text-xs">
      <span className="font-medium">{replay ? "Replay" : "Snapshot"} · {data.version}</span>
      {data.series.expiry && <span>Expiry {data.series.expiry} · DTE {data.series.dte}</span>}
      <span>{validMs(data.through_ms) ? `Through ${journalTime(data.through_ms, true)} IST` : "No recorded cutoff"}</span>
      {data.capture_summary && <span>Shortlist · {data.capture_summary.received} of {data.capture_summary.expected} bars
        {data.capture_summary.post_open === "pinned" && " · Selected CE and PE after opening"}
        {" · "}{data.capture_summary.complete} of {data.capture_summary.slots} minutes complete</span>}
      {!data.enabled && <span role="status">Observation disabled</span>}
      {replay && (data.verified === true
        ? <strong role="status" className="text-primary">Replay verified</strong>
        : data.events.length
          ? <strong role="alert" className="text-destructive">Replay unverified. Showing original events.</strong>
          : <strong role="status" className="text-muted-foreground">No verified receipts at this time.</strong>)}
    </div>
    <EventList events={data.events} audit={data.audit} {...filters} />
  </>;
}

export default function EngineLane() {
  const [query, setQuery] = useSearchParams();
  const [refresh, setRefresh] = useState(0);
  const symbol = query.get("symbol") || "NIFTY";
  const session = query.get("session") || tsToIstDate(Date.now());
  const cursor = query.has("as_of_ms") ? Number(query.get("as_of_ms")) : null;
  const replay = query.get("replay") === "1";
  const kind = query.get("kind") || "";
  const side = query.get("side") || "";
  const valid = symbols.includes(symbol) && validSessionDate(session) &&
    ["event", "symbol", "session", "as_of_ms", "receipt"].every(key => query.getAll(key).length <= 1) &&
    (cursor == null || (validMs(cursor) && String(cursor) === query.get("as_of_ms") && tsToIstDate(cursor) === session));

  function update(changes) {
    const next = new URLSearchParams(query);
    if (Object.hasOwn(changes, "event")) next.delete("receipt");
    for (const [key, value] of Object.entries({ symbol, session, ...changes })) {
      if (value == null || value === "") next.delete(key);
      else next.set(key, String(value));
    }
    setQuery(next, { replace: true });
  }
  const changeScope = changes => update({ event: null, replay: null, as_of_ms: null, ...changes });

  return <section aria-label="Engine journal" className="overflow-hidden rounded-lg border border-border bg-card">
    <div className="flex flex-wrap items-center gap-3 px-3 pt-3">
      <h2 className="text-sm font-semibold">S5 current expiry</h2>
      <span className="text-xs text-muted-foreground">Observation only · Read-only journal</span>
    </div>
    <div className="flex flex-wrap items-end gap-2 border-b border-border p-3 text-xs">
      <label>Symbol<select className={field} value={symbol} onChange={e => changeScope({ symbol: e.target.value })}>
        {symbols.map(name => <option key={name}>{name}</option>)}
      </select></label>
      <label>Session (IST)<input type="date" className={field} value={session}
        onChange={e => changeScope({ session: e.target.value })} /></label>
      <label>Status<select className={field} value={kind} onChange={e => update({ kind: e.target.value, event: null })}>
        <option value="">All statuses</option>
        {Object.entries(statuses).map(([key, label]) => <option value={key} key={key}>{label}</option>)}
      </select></label>
      <label>Side<select className={field} value={side} onChange={e => update({ side: e.target.value, event: null })}>
        <option value="">All sides</option><option>CE</option><option>PE</option>
      </select></label>
      <div className="ml-auto flex flex-wrap gap-2">
        {(replay || cursor != null) && <button type="button" className={action}
          onClick={() => update({ replay: null, as_of_ms: null })}>Back to snapshot</button>}
        {(!replay || cursor != null) && <button type="button" className={action}
          onClick={() => update({ replay: "1", as_of_ms: null })}><History size={14} /> Replay session</button>}
        <button type="button" className={action} onClick={() => setRefresh(n => n + 1)}><RefreshCw size={14} /> Refresh</button>
      </div>
    </div>
    {valid ? <EngineRead key={[symbol, session, cursor, replay, refresh].join("/")} symbol={symbol}
      session={session} cursor={cursor} replay={replay} kind={kind} side={side} selected={query.get("event")}
      receipt={query.get("receipt")} update={update} />
      : <p role="alert" className="p-3 text-sm">Choose NIFTY or SENSEX and a valid IST session and cursor.</p>}
  </section>;
}
