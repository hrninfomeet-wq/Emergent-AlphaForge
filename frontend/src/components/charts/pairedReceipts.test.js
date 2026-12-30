import { resolvePairedReceipts, selectionKey } from "./pairedReceipts";

const receipt = { id: "original", signal_id: "original", kind: "signal", mode: "strict", strategy: "S5",
  symbol: "SENSEX", session: "2026-12-24", decision_ms: 1798085770012, strike: 82700, side: "PE",
  expiry: "2026-12-24", instrument_key: "BSE_FO|824928", contract_key: "BSE_FO|824928|2026-12-24",
  premium: 234.05, spot: 82600 };
const original = { ...receipt, evidence: { contract_key: receipt.contract_key } };
const second = { ...receipt, id: "other", signal_id: "other", side: "CE", instrument_key: "BSE_FO|824929",
  contract_key: "BSE_FO|824929|2026-12-24" };
const project = (...events) => ({
  signals: events.map(event => ({ event, time: 1798085760, price: event.spot })),
  updates: new Map(events.map(event => [event.id, { samples: 1 }])),
  lifecycle: events.map(event => ({ time: 1798085820, event: { signal_id: event.id } })),
});

test("matching projections keep the original data and two legs at one point stay distinct", () => {
  const view = project(receipt, second);
  const result = resolvePairedReceipts(view, [original], [original, second]);
  expect(result).toBe(view);
  expect(result.signals.map(r => r.event.id)).toEqual(["original", "other"]);
  expect(result.updates.size).toBe(2);
  expect(result.lifecycle).toHaveLength(2);
});

test.each([
  { symbol: "NIFTY" }, { session: "2026-12-23" }, { decision_ms: receipt.decision_ms + 1 },
  { expiry: "2026-12-31" }, { instrument_key: "BSE_FO|899999" }, { strike: 82800 },
  { side: "CE" }, { premium: 999 }, { spot: 83000 }, { evidence: { contract_key: "BSE_FO|824928|2026-12-31" } },
])("rejects a reused ID with a different %j on either pane, including orphaned lifecycle marks", change => {
  const bad = { ...original, ...change };
  for (const sources of [[[bad], null], [[original], [bad]]]) {
    const view = project(receipt, second);
    const result = resolvePairedReceipts(view, ...sources);
    expect(result.rejectedAt).toBe(receipt.decision_ms);
    expect(result.signals.map(row => row.event.id)).toEqual(["other"]);
    expect(result.lifecycle.map(row => row.event.signal_id)).toEqual(["other"]);
    expect([...result.updates.keys()]).toEqual(["other"]);
    expect(view.updates.size).toBe(2);
    expect(view.signals).toHaveLength(2);
  }
});

test("an opening, filtered observation or missing decision candle cannot supply a row", () => {
  const view = project();
  expect(resolvePairedReceipts(view, [original], [original]).signals).toEqual([]);
  const opening = { ...receipt, id: "opening", signal_id: null, kind: "setup" };
  const setup = project(opening);
  expect(resolvePairedReceipts(setup, [{ ...opening, kind: "opening" }])).toBe(setup);
  expect(selectionKey(view.signals, receipt.id)).toBeNull();
});

test("an S7 pin cannot inherit a changed stop, target or observation clock", () => {
  const row = { ...receipt, strategy: "S7", kind: "shadow", signal_id: null, observed_ms: receipt.decision_ms,
    stop: 210, target: 280, target2: 300, details: { spot_invalidation: 82650 } };
  const key = patch => selectionKey(project({ ...row, ...patch }).signals, row.id);
  for (const patch of [{ stop: 211 }, { target: 281 }, { target2: 301 }, { observed_ms: row.observed_ms + 1 },
    { details: { spot_invalidation: 82645 } }]) expect(key(patch)).not.toEqual(key());
});

test("a pin survives a normal refresh, never a changed leg, filtered group or clock", () => {
  const ids = [receipt.id, second.id];
  const key = selectionKey(project(receipt, second).signals, ids);
  expect(key).toBeTruthy();
  expect(selectionKey(project({ ...second }, { ...receipt }).signals, ids)).toBe(key);
  expect(selectionKey(project(receipt).signals, ids)).toBeNull();
  expect(selectionKey(project(receipt, { ...second, side: "PE" }).signals, ids)).not.toBe(key);
  expect(selectionKey(project(receipt, { ...second, decision_ms: second.decision_ms - 1 }).signals, ids)).not.toBe(key);
  expect(selectionKey(project(receipt, { ...second, mode: "local_ws_v1" }).signals, ids)).not.toBe(key);
  expect(selectionKey(project(receipt, { ...second, variant: "study" }).signals, ids)).not.toBe(key);
});
