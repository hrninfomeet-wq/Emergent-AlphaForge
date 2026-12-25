import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { optionId } from "../../lib/pairedContract";
import { resolvePairedReceipts, selectionKey } from "./pairedReceipts";
import { matchesAstra, useAstraLive, useAstraPreferences } from "../../lib/astraLive";
import { bidEvidence, conflictedSignals, pendingSignals } from "../../lib/astraDecision";
import { observationSource } from "../../lib/astraVariants";
import { journalTime } from "../../lib/s5JournalTime";
import { s5Window } from "./S5Observations";
import { readable } from "./chartPresentation";
import { chartStage, watchFor } from "./astraInspection";
import { chartAnnotations } from "./astraAnnotations";

const price = n => Number.isFinite(n) && n > 0;
const stamp = ms => journalTime(ms, true);
const stage = e => e.kind !== "signal" ? (e.chartOnly ? chartStage(e) : readable(e.kind)) + " " + e.side
  : (e.arbitration === "SIDE_CONFLICT" || e.reason === "SIDE_CONFLICT" ? "Conflict " : "BUY ") + e.side;
export const optionMatches = (event, contract) => event.instrument_key === contract.instrument_key &&
  event.expiry === contract.expiry && event.side === contract.option_type && event.strike === contract.strike;

// useAstraLive validates scope, event shape, unique IDs, dates and venue on receipt.
// Project only the decision's own observation. An adjacent candle, a new quote or a
// matching strike in a different expiry cannot establish the original chart point.
export function liveView(data, subject, scope, bars, now, prefs, tickFrame, tickDelayed = false) {
  const blank = message => ({ signals: [], message });
  if (!subject || !scope) return blank("Waiting for a chart time.");
  if (!data || data.symbol !== scope.symbol || data.symbol !== subject.symbol || data.session !== scope.session)
    return blank("Waiting for this session.");
  if (data.status !== "ENABLED") return blank("Live observations disabled.");
  if (subject.option && data.expiry && subject.expiry !== data.expiry)
    return blank("Outside the recorded current expiry.");
  const cutoff = Math.min(now, scope.as_of_ms ?? now);
  const step = subject.timeframe === "5m" ? 300000 : 60000;
  const through = Math.min(data.as_of_ms, cutoff);
  // A stream frame can update bids and previews, never a decision or historical cursor.
  const frame = scope.as_of_ms == null && tickFrame?.symbol === scope.symbol &&
    tickFrame.session === scope.session && tickFrame.as_of_ms > data.as_of_ms &&
    tickFrame.as_of_ms <= cutoff ? tickFrame : null;
  const streaming = frame?.tick_updates;
  const updates = new Map(), lifecycle = [];
  const { rows, activeIds, tickTracking } = bidEvidence(data, through, watchFor, streaming, tickFrame?.as_of_ms);
  const conflicts = conflictedSignals(data, through, activeIds);
  const pending = pendingSignals(data, through);
  const signals = [], times = new Set(bars.map(b => b.time));
  let missing = false, waiting = 0;
  for (const raw of data.events) {
    if (raw.decision_ms > through || !matchesAstra(raw, prefs) ||
        (subject.option && !optionMatches(raw, subject))) continue;
    if (raw.kind === "signal" && pending.has(raw.id) && !conflicts.has(raw.id)) {
      waiting = Math.max(raw.decision_ms, waiting);
      continue;
    }
    const time = Math.floor(raw.decision_ms / step) * step / 1000;
    const value = subject.option ? raw.premium : raw.spot;
    if (!times.has(time) || !price(value)) { missing = true; continue; }
    // Card, marker and price guides use a view copy. The journal stays immutable.
    const event = raw.kind === "signal" && conflicts.has(raw.id) ? { ...raw, arbitration: "SIDE_CONFLICT" } : raw;
    signals.push({ event, time, price: value });
  }
  for (const event of chartAnnotations(data, through, frame, now, prefs, tickDelayed, scope.as_of_ms != null)) {
    if (subject.option && !optionMatches(event, subject)) continue;
    const time = Math.floor(event.decision_ms / step) * step / 1000;
    if (!times.has(time)) continue;
    // Timed annotations sit outside the candle. A missing spot stays unknown.
    signals.push({ event, time, price: subject.option ? event.premium : event.spot ?? null });
  }
  signals.sort((a, b) => a.event.decision_ms - b.event.decision_ms);
  if (data.chart_updates || data.tick_updates || streaming) {
    for (const { event } of signals) {
      if (event.chartOnly || conflicts.has(event.id)) continue;
      const update = rows.get(event.id);
      if (!update) continue;
      if (update.ticks && update.active && scope.as_of_ms == null) {
        update.delayed = tickDelayed;
        update.stale = update.received_ms != null && now - update.received_ms > 5000;
      }
      updates.set(event.id, update);
      if (!subject.option) continue;
      let trailIndex;
      for (const mark of update.events) {
        const time = Math.floor(mark.decision_ms / step) * step / 1000;
        if (!times.has(time)) continue;
        const point = { time, price: mark.price, event: { ...mark, signal_id: event.id } };
        // Keep all touches and the last trail dot per candle, even on a fast tape.
        if (update.ticks && mark.kind === "trail") {
          if (lifecycle[trailIndex]?.time === time) { lifecycle[trailIndex] = point; continue; }
          trailIndex = lifecycle.length;
        }
        lifecycle.push(point);
      }
    }
  }
  const hold = waiting && !signals.some(row => row.event.kind === "signal" && row.event.decision_ms > waiting);
  return { signals, through, updates, activeIds, tickTracking, lifecycle, master: data.master,
    ...(hold ? { rejectedAt: waiting } : {}), message: hold
      ? (through - waiting <= 60000 ? "Waiting for ASTRA checks" : "Incomplete ASTRA checks") : missing
    ? "Some receipts lack a matching candle or price." : signals.length ? "" : "No matching observations." };
}

function useInspection(pair, scope, timeframe, signals) {
  const local = useState(null);
  const { pane, hidden, inspection, setInspection } = pair || {};
  const owner = inspection && inspection.pane === pane;
  const context = pair && JSON.stringify([scope?.symbol, scope?.session, scope?.as_of_ms, timeframe, optionId(pair.option)]);
  const current = owner && !hidden && inspection.context === context &&
    selectionKey(signals, inspection.value) === inspection.key;
  useEffect(() => {
    if (owner && !current) setInspection(previous => previous === inspection ? null : previous);
  }, [owner, current, inspection, setInspection]);
  // ReceiptMarkers subscribes by callback identity. A fresh quote must not
  // detach the click target, even when the projected row objects are new.
  const latest = useRef(null);
  useLayoutEffect(() => { latest.current = { signals, context }; }, [signals, context]);
  const select = useCallback(value => {
    const key = value && selectionKey(latest.current.signals, value);
    setInspection(key ? { pane, context: latest.current.context, value, key } : null);
  }, [pane, setInspection]);
  return pair ? [current ? inspection.value : null, select] : local;
}

export function useLiveOverlay(subject, bars, now, replay, historyCandle, pair, s5Receipts) {
  // An installation can opt new live tiles in. Never start a historical
  // request from that default, or override the user's explicit tile choice.
  const [localChoice, setLocalChoice] = useState(null);
  const choice = pair ? pair.liveChoice : localChoice;
  const setEnabled = pair?.setLiveChoice || setLocalChoice;
  const enabled = choice ?? (process.env.REACT_APP_ASTRA_LIVE_DEFAULT === "1" &&
    !!subject && replay?.mode === "live" && !historyCandle);
  const [marker, hover] = useState(null);
  const [chip, hoverChip] = useState(null);
  // A pinned decision stays open while scanning the paired candles.
  const hovered = pair ? null : chip ?? marker;
  const [prefs] = useAstraPreferences();
  const scope = enabled && s5Window(subject, now, replay, historyCandle);
  const expired = scope && subject.option && subject.expiry < scope.session;
  const { data, loading, error, refresh, tickFrame, tickDelayed } = useAstraLive(scope || {}, !!scope && !expired, true);
  // The tile's clock runs once per second. A bid can arrive between renders.
  const clock = (data?.tick_updates || data?.watch_events || data?.early_events) &&
    scope && scope.as_of_ms == null ? Date.now() : now;
  const projected = expired ? { signals: [], message: "Option expired before this session." }
    : liveView(data, subject, scope, bars, clock, prefs, tickFrame, tickDelayed);
  const view = pair ? resolvePairedReceipts(projected, s5Receipts, scope?.as_of_ms ? null : pair.peerS5) : projected;
  const [selected, select] = useInspection(pair, scope, subject?.timeframe, view.signals);
  const focus = hovered ?? selected;
  const choices = Array.isArray(focus) && view.signals.filter(row => focus.includes(row.event.id));
  const detail = view.signals.find(row => row.event.id === focus)?.event;
  const toggle = value => { setEnabled(value); select(null); hover(null); hoverChip(null); };
  return { ...view, enabled, toggle, select, hover, hovered, hoverChip, detail, choices, selected, loading, error, refresh,
    allEvents: data?.events, decisions: data?.decisions, gaps: data?.view_gaps, sessionStrategies: data?.session_strategies, clock,
    option: subject?.option, session: scope?.session, historical: !!scope?.as_of_ms };
}

export function AstraLiveStatus({ layer, children }) {
  const { signals, loading, error, select, selected, through, historical } = layer;
  return <section aria-label="ASTRA Live observations"
    className="flex flex-wrap items-center gap-x-3 gap-y-2 border-y border-slate-500/30 px-3 py-2 text-xs">
    <strong>ASTRA Live · {historical ? "Historical cursor" : "Observation only"}</strong>
    {children}
    <span role="status">{layer.session} {through && "· As of " + stamp(through) + " IST"}{" "}
      {error ? "Refresh unavailable. Check the receipt time." : loading && !through ? "Checking observations…" : layer.message}
    </span>
    {error && <button type="button" className="rounded border px-2 py-1" onClick={() => layer.refresh()}>Retry</button>}
    {!!signals.length && <select aria-label="Inspect ASTRA Live signal"
      className="max-w-full rounded border bg-background px-2 py-1"
      value={signals.some(row => row.event.id === selected) ? selected : ""} onChange={e => select(e.target.value || null)}>
      <option value="">Inspect {signals.length} {signals.length === 1 ? "receipt" : "receipts"}</option>
      {signals.map(({ event: e }) => <option key={e.id} value={e.id}>
        {stamp(e.decision_ms)} · {e.strategy} · {e.strike} · {stage(e)} · {observationSource(e)}
      </option>)}
    </select>}
    <a className="underline underline-offset-2" href="/journal?lane=astra">Filters and alerts</a>
  </section>;
}
