import { useEffect, useState } from "react";
import { KEY, restore } from "../../lib/astraReplay";
import { journalTime } from "../../lib/s5JournalTime";
import { validSessionDate, validVenueKey } from "../../lib/s5Observation";
import { priceText, readable } from "./chartPresentation";
import { s5Window } from "./S5Observations";

const positive = value => Number.isFinite(value) && value > 0;
const contract = ["instrument_key", "contract_key", "expiry", "side", "strike"];
const sameContract = (a, b) => contract.every(key => a[key] === b[key]);
const link = id => "/journal?" + new URLSearchParams({ lane: "astra", event: id });
const stamp = ms => journalTime(ms, true);
const contextKinds = ["fill", "partial", "exit", "unfilled"];

// Never infer the option from price proximity, the current live chain, or a
// token alone. Require the saved master and simulation to agree on the front.
function pinnedTerms(tape, result, symbol) {
  const master = tape.masters?.[symbol];
  const lanes = result.health.filter(row => row.symbol === symbol);
  if (lanes.length !== 1 || master?.complete !== true || !Array.isArray(master.terms) ||
      !Array.isArray(master.expiries) || !master.expiries.every(validSessionDate)) return null;
  const expiry = master.expiries.filter(day => day >= result.session).sort()[0];
  if (!expiry || lanes[0].expiry !== expiry) return null;
  const byKey = new Map();
  for (const term of master.terms) {
    if (term?.expiry !== expiry || !validVenueKey(symbol, term.instrument_key) ||
        term.contract_key !== term.instrument_key + "|" + expiry || !positive(term.strike) ||
        !["CE", "PE"].includes(term.side) || byKey.has(term.contract_key)) return null;
    byKey.set(term.contract_key, term);
  }
  return byKey;
}

export function astraView(saved, subject, bars, now, replay, historyCandle) {
  const scope = s5Window(subject, now, replay, historyCandle);
  if (!scope) return { message: "Waiting for a confirmed chart time." };
  const { result, tape } = saved;
  const { symbol, as_of_ms: cursor } = scope;
  if (cursor != null && scope.session !== result.session) return { message: "Different replay session." };
  const terms = pinnedTerms(tape, result, symbol);
  if (!terms) return { message: "No matching dated contracts for this index." };
  // Live charts can contain prior sessions. Only use the exact historical
  // candle, and never move a boundary event to the previous completed bar.
  const cutoff = Math.min(result.through_ms, cursor ?? now);
  const step = subject.timeframe === "5m" ? 300000 : 60000;
  const times = new Set(bars.map(bar => bar.time));
  const signals = [];
  let missing = false;
  for (const event of result.receipts) {
    if (event.kind !== "signal" || event.signal_id !== event.id || event.symbol !== symbol ||
        event.decision_ms > cutoff || !positive(event.spot) || !positive(event.premium)) continue;
    const term = terms.get(event.contract_key);
    if (!term || !sameContract(event, term)) continue;
    if (subject.option && (subject.instrument_key !== event.instrument_key || subject.expiry !== event.expiry ||
        subject.option_type !== event.side || subject.strike !== event.strike)) continue;
    const time = Math.floor(event.decision_ms / step) * step / 1000;
    if (!times.has(time)) { missing = true; continue; }
    signals.push({ event, time, price: subject.option ? event.premium : event.spot });
  }
  signals.sort((a, b) => a.event.decision_ms - b.event.decision_ms);
  return { signals, cutoff, message: missing ? "Some decision candles are outside the loaded chart."
    : signals.length ? "" : "No matching signals through this cutoff." };
}

// Execution receipts often have only premium prices. Keep them in the
// inspector instead of projecting an option price onto an index axis.
function contextFor(result, signal, cutoff) {
  const latest = new Map();
  for (const row of result.receipts) {
    if (row.signal_id !== signal.id || row.symbol !== signal.symbol || row.strategy !== signal.strategy ||
        row.decision_ms < signal.decision_ms || row.decision_ms > cutoff || !sameContract(row, signal)) continue;
    if (contextKinds.includes(row.kind) || (row.kind === "status" && row.reason === "TRAIL_RAISED" && positive(row.stop))) {
      // S4 can have two distinct scale-outs. Keep each receipt but only the latest trail.
      latest.set(row.kind === "partial" ? "partial:" + row.id : row.kind, row);
    }
  }
  return [...latest.values()].sort((a, b) => a.decision_ms - b.decision_ms);
}

function receiptText(row) {
  const trail = row.kind === "status";
  const parts = [trail ? "Trail" : row.kind, stamp(row.decision_ms)];
  if (trail) {
    parts.push("Stop ₹" + priceText(row.stop));
    // A trail can be raised by structural evidence without a recent premium quote.
    if (positive(row.bid) && Number.isSafeInteger(row.quote_ms) && Number.isSafeInteger(row.received_ms) &&
        row.decision_ms - 2000 <= row.quote_ms && row.quote_ms <= row.received_ms &&
        row.received_ms <= row.decision_ms) parts.push("Bid ₹" + priceText(row.bid));
  } else if (positive(row.premium)) {
    parts.push("₹" + priceText(row.premium));
  } else if (positive(row.stop)) {
    parts.push("Stop ₹" + priceText(row.stop));
  }
  if (row.kind === "partial") {
    if (Number.isSafeInteger(row.qty) && row.qty > 0) parts.push(row.qty + " units");
    if (Number.isSafeInteger(row.remaining_qty) && row.remaining_qty > 0) {
      parts.push(row.remaining_qty + " units remaining");
    }
  }
  if (["fill", "partial"].includes(row.kind) && positive(row.target)) {
    parts.push("Next bid target ₹" + priceText(row.target));
  }
  return parts.join(" · ");
}

export function useAstraOverlay(subject, bars, now, replay, historyCandle) {
  const [enabled, setEnabled] = useState(false);
  const [snapshot, setSnapshot] = useState(null);
  const [selected, select] = useState(null);
  useEffect(() => {
    if (!enabled) return undefined;
    const refresh = event => {
      if (event?.type === "storage" && event.key != null && event.key !== KEY) return;
      select(null);
      setSnapshot(restore());
    };
    refresh();
    window.addEventListener("storage", refresh);
    window.addEventListener("astra-replay-changed", refresh);
    return () => {
      window.removeEventListener("storage", refresh);
      window.removeEventListener("astra-replay-changed", refresh);
    };
  }, [enabled]);
  const toggle = value => { setEnabled(value); select(null); setSnapshot(null); };
  const saved = enabled ? snapshot?.saved : null;
  const view = saved ? astraView(saved, subject, bars, now, replay, historyCandle)
    : { message: snapshot?.warning || "No saved replay. Run a simulation in the journal." };
  const detail = view.signals?.find(row => row.event.id === selected)?.event;
  const choices = Array.isArray(selected) && view.signals?.filter(row => selected.includes(row.event.id));
  const context = detail ? contextFor(saved.result, detail, view.cutoff) : [];
  return { ...view, enabled, toggle, select, detail, choices, context, session: saved?.result.session,
    synthetic: saved?.result.synthetic };
}

export function AstraStatus({ layer }) {
  const { session, synthetic, cutoff, signals, detail, choices, context, select } = layer;
  return <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-y border-slate-500/30 px-3 py-2 text-xs">
    <strong>ASTRA Replay · {synthetic ? "Synthetic" : "Offline"} · Simulation only</strong>
    <span role="status">{session} {cutoff && `· Through ${stamp(cutoff)} IST`} {layer.message}</span>
    {choices?.length > 1 && <span>Choose a receipt {choices.map(({ event }) =>
      <button key={event.id} type="button" className="rounded border px-2 py-1" onClick={() => select(event.id)}>
        {stamp(event.decision_ms)} · {event.strategy} · {event.strike} {event.side}
      </button>)}</span>}
    {!!signals?.length && <select aria-label="Inspect ASTRA replay signal" className="rounded border bg-background px-2 py-1"
      value={detail?.id || ""} onChange={e => select(e.target.value)}>
      <option value="">Inspect signal</option>
      {signals.map(({ event }) => <option key={event.id} value={event.id}>
        {stamp(event.decision_ms)} · {event.strategy} · {event.strike} {event.side}
      </option>)}
    </select>}
    {detail && <>
      <span>{detail.symbol} · {detail.expiry} · {detail.strike} {detail.side} · {stamp(detail.decision_ms)} IST</span>
      <span>Spot {priceText(detail.spot)} pts · Premium ₹{priceText(detail.premium)}</span>
      {positive(detail.stop) && <span>Initial stop ₹{priceText(detail.stop)}</span>}
      <span>{readable(detail.reason)}</span>
      {context.map(row => <a key={row.id} className="underline" href={link(row.id)}>
        {receiptText(row)}
      </a>)}
    </>}
    <a className="rounded border px-2 py-1" href={detail ? link(detail.id) : "/journal?lane=astra"}>
      {detail ? "Open replay receipt" : "ASTRA journal"}
    </a>
  </div>;
}
