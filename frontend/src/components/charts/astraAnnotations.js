import { validObservationBasis } from "../../lib/astraVariants";
import { journalDay } from "../../lib/s5JournalTime";
import { validSessionDate, validVenueKey } from "../../lib/s5Observation";

const price = n => Number.isFinite(n) && n > 0;
const list = rows => Array.isArray(rows) ? rows : [];

// Optional chart data fails independently of the live journal. Never accept a
// signal, plan or substitute contract through either observation-only channel.
function scoped(e, data, cutoff, prefs) {
  return e?.observation_only === true && e.signal_id == null && e.plan == null &&
    typeof e.id === "string" && e.id.length > 0 && typeof e.reason === "string" && e.reason.length > 0 &&
    e.symbol === data.symbol && e.session === data.session && journalDay(e.decision_ms) === data.session &&
    e.decision_ms <= cutoff && validSessionDate(e.expiry) && e.expiry >= e.session &&
    (!data.expiry || e.expiry === data.expiry) && validVenueKey(e.symbol, e.instrument_key) &&
    e.contract_key === e.instrument_key + "|" + e.expiry && price(e.strike) &&
    (price(e.premium) || (e.kind === "invalidated" && e.premium == null)) &&
    (e.spot == null || price(e.spot)) && ["CE", "PE"].includes(e.side) &&
    prefs.symbols.includes(e.symbol) &&
    (e.strategy === "S7" ? e.kind === "shadow" && prefs.adaptiveMarkers !== false : prefs.strategies.includes(e.strategy)) &&
    (prefs.direction === "all" || prefs.direction === e.side);
}

function shadowMatch(e, data, through, prefs) {
  if (!scoped(e, data, through, prefs) || e.kind !== "shadow" || e.mode !== "shadow" ||
      journalDay(e.observed_ms) !== data.session || e.decision_ms > e.observed_ms || e.observed_ms > through) return false;
  // S7 is a separate chart study, never a selectable live strategy or a signal plan.
  if (e.strategy === "S7") return e.symbol === "SENSEX" && e.variant === "adaptive_reversal" &&
    e.reason === "ADAPTIVE_REVERSAL" && e.details?.premium_basis === "Best ask" && price(e.spot) &&
    price(e.stop) && price(e.target) && price(e.target2) &&
    e.stop < e.premium && e.premium < e.target && e.target < e.target2;
  return prefs.shadowMarkers !== false && e.strategy === "S3" && e.expiry === e.session &&
    ((e.variant === "controlled_pullback" && e.reason === "CONTROLLED_PULLBACK") ||
      (e.variant === "controlled_pullback_1m" && e.reason === "CONTROLLED_PULLBACK_1M"));
}

// A tick or a stale, unsealed minute cannot manufacture a 1m close.
function sealed(e, through) {
  const end = e.closed_minute_ms;
  return ["S1", "S2", "S6"].includes(e.strategy) &&
    journalDay(end) === e.session && end % 60000 === 0 && end % 300000 !== 0 &&
    end <= e.decision_ms && e.decision_ms < end + 20000 &&
    (e.observed_ms == null || (journalDay(e.observed_ms) === e.session &&
      e.decision_ms <= e.observed_ms && e.observed_ms <= through)) &&
    journalDay(e.valid_until_ms) === e.session && e.valid_until_ms > e.decision_ms && e.valid_until_ms <= end + 80000 &&
    (e.kind === "invalidated" || (price(e.details?.trigger) && e.premium >= e.details.trigger));
}

function latestByLane(rows, data, cutoff, prefs, kind) {
  const latest = new Map();
  for (const e of list(rows)) {
    if (!scoped(e, data, cutoff, prefs) || ![kind, "invalidated"].includes(e.kind) ||
        !validObservationBasis(e.mode, e.symbol, e.strategy, e.variant) ||
        (prefs.mode !== "all" && e.mode !== prefs.mode) || (kind === "early" && !sealed(e, cutoff))) continue;
    const lane = JSON.stringify([e.strategy, e.contract_key, e.strike, e.side, e.mode, e.variant]);
    const prev = latest.get(lane);
    if (!prev || e.decision_ms > prev.decision_ms ||
        (e.decision_ms === prev.decision_ms && e.kind === "invalidated")) latest.set(lane, e);
  }
  return latest;
}

export function chartAnnotations(data, through, frame, now, prefs, delayed, historical) {
  const result = [], ids = new Set(data.events.map(e => e.id));
  const add = e => {
    if (ids.has(e.id)) return;
    ids.add(e.id);
    result.push({ ...e, chartOnly: true });
  };
  if (prefs.mode === "all") {
    const shadows = list(data.shadow_events).filter(e => shadowMatch(e, data, through, prefs));
    for (const e of shadows) {
      if (e.variant === "controlled_pullback_1m" && shadows.some(other =>
        other.variant === "controlled_pullback" && other.contract_key === e.contract_key &&
        other.side === e.side && Math.floor(other.decision_ms / 60000) === Math.floor(e.decision_ms / 60000))) continue;
      add(e);
    }
  }
  // Tick previews are ephemeral. A full empty frame explicitly clears them.
  if (historical || !data.expiry) return result;
  const snapshot = frame?.watch_events !== undefined ? frame : data;
  const ticks = latestByLane(snapshot.watch_events, data, Math.min(snapshot.as_of_ms, now), prefs, "watch");
  // Even a filtered confirmation retires that strategy's provisional markers.
  const superseded = e => data.events.some(row => row.kind === "signal" && row.strategy === e.strategy &&
    row.side === e.side && row.decision_ms >= e.decision_ms && row.decision_ms <= through);
  if (prefs.earlyMarkers !== false) {
    const closed = latestByLane(data.early_events, data, through, prefs, "early");
    for (const [lane, e] of closed) {
      if (superseded(e) || ids.has(e.id) || now >= e.valid_until_ms) continue;
      const tick = ticks.get(lane);
      if (e.kind === "invalidated") {
        if (tick?.kind === "watch" && tick.decision_ms > e.decision_ms) continue;
        if (prefs.kinds.includes("invalidated")) add({ ...e, earlyClose: true });
      } else {
        // A later tick can warn about the setup without erasing the closed evidence.
        const lost = tick?.kind === "invalidated" && tick.decision_ms >= e.closed_minute_ms;
        add({ ...e, earlyClose: true, tickCaution: lost ? tick.reason : delayed ? "QUOTE_GAP" : null });
      }
      ticks.delete(lane);
    }
  }
  for (const e of ticks.values()) {
    if (!prefs.kinds.includes(e.kind === "watch" ? "armed" : "invalidated")) continue;
    if (e.kind === "watch" && (delayed || now - snapshot.as_of_ms >= 5000 ||
        (e.valid_until_ms != null && now >= e.valid_until_ms))) continue;
    if (superseded(e)) continue;
    add(e);
  }
  return result;
}
