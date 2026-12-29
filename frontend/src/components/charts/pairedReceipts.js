// Both readers validate their own response first. Only ASTRA's visible rows can
// supply a paired Live marker. The detailed S5 journal can veto an inconsistent
// projection, never supply a filtered, late or missing ASTRA decision.
const fields = ["id", "strategy", "kind", "symbol", "session", "decision_ms",
  "instrument_key", "expiry", "strike", "side", "spot", "premium"];

function matchesReceipt(event, original) {
  const key = original.instrument_key + "|" + original.expiry;
  return event.strategy === "S5" && event.mode === "strict" && event.signal_id === original.id &&
    event.contract_key === key && (original.evidence?.contract_key ?? key) === key &&
    fields.every(field => event[field] === original[field]);
}

export function resolvePairedReceipts(view, local, peer) {
  if (!view.signals.length || (!local && !peer)) return view;
  const visible = new Map(view.signals.map(({ event }) => [event.id, event]));
  const rejected = new Set();
  for (const source of [local, peer]) {
    for (const original of source || []) {
      if (original.kind !== "signal") continue;
      const event = visible.get(original.id);
      if (event && !matchesReceipt(event, original)) rejected.add(original.id);
    }
  }
  if (!rejected.size) return view;
  return {
    ...view, message: "S5 receipt mismatch. Check the journal.",
    rejectedAt: Math.max(view.rejectedAt ?? 0, ...Array.from(rejected, id => visible.get(id).decision_ms)),
    signals: view.signals.filter(({ event }) => !rejected.has(event.id)),
    lifecycle: view.lifecycle?.filter(({ event }) => !rejected.has(event.signal_id)),
    updates: view.updates && new Map([...view.updates].filter(([id]) => !rejected.has(id))),
  };
}

// Carry an ID (or the exact group of IDs) across ordinary refreshes, without
// attaching a pin to a changed decision or to a different chart clock.
export function selectionKey(signals, selection) {
  const ids = Array.isArray(selection) ? selection : [selection];
  const keys = [];
  for (const id of ids) {
    const event = signals.find(row => row.event.id === id)?.event;
    if (!event) return null;
    const key = [event.mode, event.variant, ...fields.map(field => event[field])];
    if (event.strategy === "S7") key.push(event.observed_ms, event.stop, event.target, event.target2, event.details?.spot_invalidation);
    keys.push(key);
  }
  return keys.length ? JSON.stringify(keys) : null;
}
