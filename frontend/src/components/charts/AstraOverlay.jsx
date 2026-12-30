import { useEffect, useState } from "react";
import { KEY, restore, text } from "../../lib/astraReplay";
import { journalTime, validMs } from "../../lib/s5JournalTime";
import { validSessionDate, validVenueKey } from "../../lib/s5Observation";
import { priceText, readable } from "./chartPresentation";
import { s5Window } from "./S5Observations";

const positive = value => Number.isFinite(value) && value > 0;
const contract = ["instrument_key", "contract_key", "expiry", "side", "strike"];
const sameContract = (a, b) => contract.every(key => a[key] === b[key]);
const link = id => "/journal?" + new URLSearchParams({ lane: "astra", event: id });
const stamp = ms => journalTime(ms, true);
const isTrail = row => row.kind === "status" && row.reason === "TRAIL_RAISED";
const orderedClock = row => validMs(row.quote_ms) && validMs(row.received_ms) &&
  row.quote_ms <= row.received_ms && row.received_ms <= row.decision_ms;
const freshQuote = row => orderedClock(row) && row.decision_ms - 2000 <= row.quote_ms;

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

// Consume the simulator's receipt order. Sorting a broken sequence first
// could turn an orphaned exit into a trade or move a trail before its fill.
function acceptReceipt(group, row) {
  if (!group || group.closed || row.decision_ms < group.last) return false;
  const { signal } = group;
  if (row.strategy !== signal.strategy || !sameContract(row, signal) || row.dte !== signal.dte) return false;
  if (row.kind === "unfilled") {
    if (group.traded) return false;
    group.closed = true;
  } else if (isTrail(row)) {
    if (!group.traded || !positive(row.stop)) return false;
  } else if (["fill", "partial", "exit"].includes(row.kind)) {
    if (group.traded ? row.kind === "fill" : row.kind !== "fill") return false;
    // A sale requires a subsequent executable quote, even on the same candle.
    const previous = group.traded ?? signal.decision_ms;
    if (!positive(row.premium) || row.decision_ms <= previous ||
        (row.quote_ms != null && row.quote_ms <= previous)) return false;
    group.traded = row.decision_ms;
    group.closed = row.kind === "exit";
  } else return false;
  group.last = row.decision_ms;
  return true;
}

export function astraView(saved, subject, bars, now, replay, historyCandle) {
  const lifecycle = [];
  const scope = s5Window(subject, now, replay, historyCandle);
  if (!scope) return { lifecycle, message: "Waiting for a confirmed chart time." };
  const { result, tape } = saved;
  const { symbol, as_of_ms: cursor } = scope;
  if (cursor != null && scope.session !== result.session) return { lifecycle, message: "Different replay session." };
  const terms = pinnedTerms(tape, result, symbol);
  if (!terms) return { lifecycle, message: "No matching dated contracts for this index." };
  // Live charts can contain prior sessions. Only use the exact historical
  // candle, and never move a boundary event to the previous completed bar.
  const cutoff = Math.min(result.through_ms, cursor ?? now);
  const step = subject.timeframe === "5m" ? 300000 : 60000;
  const times = new Set(bars.map(bar => bar.time));
  const signals = [];
  const groups = new Map();
  let missing = false;
  for (const event of result.receipts) {
    if (event.symbol !== symbol || !text(event.id) || !validMs(event.decision_ms) || event.decision_ms > cutoff) continue;
    // Older receipts can omit book evidence. Structural trails do not require a fresh bid.
    if ((event.quote_ms != null || event.received_ms != null) &&
        !(isTrail(event) ? orderedClock(event) : freshQuote(event))) continue;
    const time = Math.floor(event.decision_ms / step) * step / 1000;
    if (event.kind !== "signal") {
      const group = groups.get(event.signal_id);
      if (!acceptReceipt(group, event)) continue;
      if (!times.has(time)) { missing = true; continue; }
      group.rows.push(event);
      if (subject.option && event.kind !== "unfilled") {
        lifecycle.push({ event, time, price: isTrail(event) ? event.stop : event.premium });
      }
      continue;
    }
    if (event.signal_id !== event.id || !positive(event.spot) || !positive(event.premium)) continue;
    const term = terms.get(event.contract_key);
    if (!term || !sameContract(event, term)) continue;
    if (subject.option && (subject.instrument_key !== event.instrument_key || subject.expiry !== event.expiry ||
        subject.option_type !== event.side || subject.strike !== event.strike)) continue;
    if (!times.has(time)) { missing = true; continue; }
    signals.push({ event, time, price: subject.option ? event.premium : event.spot });
    groups.set(event.id, { signal: event, last: event.decision_ms, rows: [] });
  }
  signals.sort((a, b) => a.event.decision_ms - b.event.decision_ms);
  lifecycle.sort((a, b) => a.event.decision_ms - b.event.decision_ms);
  return { signals, lifecycle, groups, cutoff, message: missing ? "Some decision candles are outside the loaded chart."
    : signals.length ? "" : "No matching signals through this cutoff." };
}

function inspection(view, focus) {
  if (!focus || !view.signals?.length) return { context: [] };
  const ids = new Set(Array.isArray(focus) ? focus : [focus]);
  const points = [...view.signals, ...view.lifecycle].filter(({ event }) => ids.has(event.id));
  const owners = new Set(points.map(({ event }) => event.signal_id));
  if (owners.size !== 1) {
    return { choices: view.signals.filter(({ event }) => owners.has(event.id)), context: [] };
  }
  const receipt = points[0].event;
  const { signal: detail, rows } = view.groups.get(receipt.signal_id);
  // Keep both S4 partials, the latest trail and any explicitly inspected earlier trail.
  const latestTrail = rows.filter(isTrail).at(-1);
  const context = rows.filter(row => !isTrail(row) || row === latestTrail || ids.has(row.id));
  return { detail, receipt, context };
}

function receiptText(row) {
  const trail = row.kind === "status";
  const parts = [trail ? "Trail" : row.kind, stamp(row.decision_ms)];
  if (trail) {
    parts.push("Stop ₹" + priceText(row.stop));
    // A trail can be raised by structural evidence without a recent premium quote.
    if (positive(row.bid) && freshQuote(row)) parts.push("Bid ₹" + priceText(row.bid));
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

export function useAstraOverlay(subject, bars, now, replay, historyCandle, pair) {
  const [localEnabled, setLocalEnabled] = useState(false);
  const enabled = pair ? pair.replayChoice : localEnabled;
  const setEnabled = pair?.setReplayChoice || setLocalEnabled;
  const [snapshot, setSnapshot] = useState(null);
  const [selected, select] = useState(null);
  const [marker, hover] = useState(null);
  const [chip, hoverChip] = useState(null);
  // A pinned decision stays open while scanning the paired candles.
  const hovered = pair ? null : chip ?? marker;
  useEffect(() => {
    if (!enabled) return undefined;
    const refresh = event => {
      if (event?.type === "storage" && event.key != null && event.key !== KEY) return;
      select(null);
      hover(null);
      hoverChip(null);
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
  const toggle = value => { setEnabled(value); select(null); hover(null); hoverChip(null); setSnapshot(null); };
  const saved = enabled ? snapshot?.saved : null;
  const view = saved ? astraView(saved, subject, bars, now, replay, historyCandle)
    : { lifecycle: [], message: snapshot?.warning || "No saved replay. Run a simulation in the journal." };
  const pinned = inspection(view, selected);
  const preview = hovered == null ? pinned : inspection(view, hovered);
  return { ...view, ...preview, enabled, toggle, select, selected, hover, hovered, hoverChip, pinned, session: saved?.result.session,
    synthetic: saved?.result.synthetic };
}

export function AstraStatus({ layer, children }) {
  const { session, synthetic, cutoff, signals, select } = layer;
  const { detail, choices, context } = layer.pinned;
  return <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-y border-slate-500/30 px-3 py-2 text-xs">
    <strong>ASTRA Replay · {synthetic ? "Synthetic" : "Offline"} · Simulation only</strong>
    {children}
    <span role="status">{session} {cutoff && `· Through ${stamp(cutoff)} IST`} {layer.message}</span>
    {!children && choices?.length > 1 && <span>Choose a receipt {choices.map(({ event }) =>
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
    {!children && detail && <>
      <span>{detail.symbol} · {detail.expiry} · {detail.strike} {detail.side} · {stamp(detail.decision_ms)} IST</span>
      <span>Spot {priceText(detail.spot)} pts · Premium ₹{priceText(detail.premium)}</span>
      {positive(detail.stop) && <span>Initial stop ₹{priceText(detail.stop)}</span>}
      <span>{readable(detail.reason)}</span>
      {context.map(row => <a key={row.id} className="underline" href={link(row.id)}>
        {receiptText(row)}
      </a>)}
    </>}
    {(!children || !detail) && <a className="rounded border px-2 py-1" href={detail ? link(detail.id) : "/journal?lane=astra"}>
      {detail ? "Open replay receipt" : "ASTRA journal"}
    </a>}
  </div>;
}
