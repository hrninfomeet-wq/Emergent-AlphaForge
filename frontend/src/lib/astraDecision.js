import { journalDay, validMs } from "./s5JournalTime";

const minute = ms => Math.floor(ms / 60000);
const positive = n => Number.isFinite(n) && n > 0;
export const fresh = (ms, now, age) => validMs(ms) && ms <= now && now - ms <= age;
export const conflict = event => event.reason === "SIDE_CONFLICT" || event.arbitration === "SIDE_CONFLICT";

// Only the presentation groups equivalent strict and WS receipts. A named
// research variant remains a distinct study. Never replace either journal ID.
export const decisionKey = e => JSON.stringify([e.symbol, e.session, minute(e.decision_ms),
  e.strategy, e.variant, e.contract_key, e.strike, e.side]);

export const hasGap = (event, gaps, now) => Array.isArray(gaps) && gaps.some(g =>
  g?.strategy === event.strategy && g.mode === event.mode &&
  g.decision_ms >= event.decision_ms && g.decision_ms <= now);

export function pendingSignals(data, through) {
  const ids = new Set();
  for (const row of Array.isArray(data?.master_decisions) ? data.master_decisions : []) {
    if (row?.pending !== true || !validMs(row.decision_ms) || row.decision_ms > through ||
        !Array.isArray(row.signal_ids)) continue;
    for (const id of row.signal_ids) ids.add(id);
  }
  return ids;
}

// The full index votes before projecting either pane. Older servers lack the
// master view, so raw contradictions remain vetoes on every client version.
export function conflictedSignals(data, through, activeIds) {
  const result = new Set(), byMinute = new Map(), activeSince = new Map();
  const signals = data.events.filter(e => e.kind === "signal" && e.decision_ms <= through &&
    e.symbol === data.symbol && e.session === data.session);
  for (const e of signals) {
    const at = minute(e.decision_ms);
    const prior = byMinute.get(at);
    byMinute.set(at, conflict(e) || (prior && prior !== e.side) ? "CONFLICT" : e.side);
    if (activeIds?.has(e.id))
      activeSince.set(e.side, Math.min(activeSince.get(e.side) ?? Infinity, e.decision_ms));
  }
  for (const row of Array.isArray(data.master_decisions) ? data.master_decisions : []) {
    if (row?.reason !== "SIDE_CONFLICT" || !validMs(row.decision_ms) || row.decision_ms > through ||
        !Array.isArray(row.signal_ids)) continue;
    for (const id of row.signal_ids) result.add(id);
  }
  for (const e of signals) {
    if (byMinute.get(minute(e.decision_ms)) === "CONFLICT" ||
        activeSince.get(e.side === "CE" ? "PE" : "CE") <= e.decision_ms) result.add(e.id);
  }
  return result;
}

// Observe before applying symbol-pane, chart, direction or strategy filters.
// Hidden events have veto power only. Opening references and Watches never vote.
export function decisionBlock(event, layer, now) {
  if (event.kind !== "signal" || !event.id || event.signal_id !== event.id ||
      !["CE", "PE"].includes(event.side) || !positive(event.strike) || !positive(event.premium) ||
      !positive(event.spot) || event.contract_key !== event.instrument_key + "|" + event.expiry ||
      event.session !== journalDay(event.decision_ms) || event.decision_ms > now ||
      event.details?.recovered_history) return "Levels unavailable";
  if (hasGap(event, layer.gaps, now)) return "Observation gap";
  if (conflict(event) || layer.conflicts?.has(event.id)) return "Side conflict";
  let superseded = false;
  for (const other of layer.allEvents) {
    if (other.kind !== "signal" || other.symbol !== event.symbol || other.session !== event.session ||
        other.decision_ms > now || other === event) continue;
    const sameCut = minute(other.decision_ms) === minute(event.decision_ms);
    if ((sameCut && conflict(other)) || (other.side !== event.side &&
        (other.decision_ms >= event.decision_ms || sameCut || layer.activeIds?.has(other.id))))
      return "Side conflict";
    if (other.contract_key === event.contract_key && (other.side !== event.side || other.strike !== event.strike))
      return "Contract conflict";
    const selected = sameCut && layer.master?.observation_only && layer.master.signal_id === event.id;
    if (!selected && other.decision_ms > event.decision_ms && decisionKey(other) !== decisionKey(event)) superseded = true;
  }
  return superseded ? "Newer observation outside view" : null;
}

// Validate lifecycles for the full index before projecting the visible markers.
// A newer live stream frame can supply bids, never new signals or a new cursor.
export function bidEvidence(data, through, watchFor, streaming, streamTime) {
  const rows = new Map(), activeIds = new Set();
  for (const event of data.events) {
    if (event.kind !== "signal" || event.decision_ms > through) continue;
    const live = streaming && Object.hasOwn(streaming, event.id);
    const ticks = live || (data.tick_updates && Object.hasOwn(data.tick_updates, event.id));
    const update = ticks ? watchFor(event, live ? streaming : data.tick_updates, live ? streamTime : through, true)
      : watchFor(event, data.chart_updates, through);
    if (!update) continue;
    rows.set(event.id, update);
    if (update.status === "OBSERVING" || update.active === true) activeIds.add(event.id);
  }
  return { rows, activeIds, tickTracking: Object.hasOwn(data, "tick_updates") };
}

export function bidBlock(update, now, tickTracking) {
  // A sampled observation remains inspectable in the journal but cannot
  // replace missing live tick evidence on a tracking-enabled feed.
  if (tickTracking && !update?.ticks) return "No verified bid";
  if (update?.status === "STOP_TOUCHED") return "Stop touched";
  if (update?.status === "CLOSED") return "Tracking closed";
  if (update?.gaps > 0) return "Bid gap";
  if (update?.status !== "OBSERVING" || !Number.isSafeInteger(update.samples) || update.samples < 1)
    return "No verified bid";
  if (update.delayed || update.stale || !fresh(update.through_ms, now, 60000) ||
      (update.ticks && (!update.active || !fresh(update.quote_ms, now, 5000)))) return "Bid delayed";
  return null;
}
