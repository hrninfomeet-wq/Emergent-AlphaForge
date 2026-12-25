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
    prefs.symbols.includes(e.symbol) && prefs.strategies.includes(e.strategy) &&
    (prefs.direction === "all" || prefs.direction === e.side);
}

export function chartAnnotations(data, through, frame, now, prefs, delayed, historical) {
  const result = [], ids = new Set(data.events.map(e => e.id));
  const add = e => {
    if (ids.has(e.id)) return;
    ids.add(e.id);
    result.push({ ...e, chartOnly: true });
  };
  if (prefs.shadowMarkers !== false && prefs.mode === "all") {
    for (const e of list(data.shadow_events)) {
      if (scoped(e, data, through, prefs) && e.kind === "shadow" && e.mode === "shadow" &&
          e.strategy === "S3" && e.variant === "controlled_pullback" && e.expiry === e.session &&
          e.reason === "CONTROLLED_PULLBACK" && journalDay(e.observed_ms) === data.session &&
          e.decision_ms <= e.observed_ms && e.observed_ms <= through) add(e);
    }
  }
  // Tick previews are ephemeral. A full empty frame explicitly clears them.
  if (historical || !data.expiry) return result;
  const snapshot = frame?.watch_events !== undefined ? frame : data;
  const latest = new Map();
  for (const e of list(snapshot.watch_events)) {
    if (!scoped(e, data, Math.min(snapshot.as_of_ms, now), prefs) ||
        !["watch", "invalidated"].includes(e.kind) ||
        !validObservationBasis(e.mode, e.symbol, e.strategy, e.variant) ||
        (prefs.mode !== "all" && e.mode !== prefs.mode)) continue;
    const lane = JSON.stringify([e.strategy, e.contract_key, e.strike, e.side, e.mode, e.variant]);
    const prev = latest.get(lane);
    if (!prev || e.decision_ms > prev.decision_ms ||
        (e.decision_ms === prev.decision_ms && e.kind === "invalidated")) latest.set(lane, e);
  }
  for (const e of latest.values()) {
    if (!prefs.kinds.includes(e.kind === "watch" ? "armed" : "invalidated")) continue;
    if (e.kind === "watch" && (delayed || now - snapshot.as_of_ms >= 5000 ||
        (e.valid_until_ms != null && now >= e.valid_until_ms))) continue;
    // Even a filtered confirmation retires its preview. The fast channel can
    // never reintroduce an earlier Watch ahead of a committed observation.
    if (data.events.some(row => row.kind === "signal" && row.strategy === e.strategy && row.side === e.side &&
        row.decision_ms >= e.decision_ms && row.decision_ms <= through)) continue;
    add(e);
  }
  return result;
}
