import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { preferences } from "../../lib/astraLive";
import { liveView } from "./AstraLiveOverlay";
import PairedSignalBar from "./PairedSignalBar";

jest.mock("../../lib/api", () => ({ apiClient: { get: jest.fn() } }));
jest.mock("../../lib/chartStreamBase", () => ({ chartStreamBase: "/api" }));

const session = "2026-12-17";
const at = time => Date.parse(session + "T" + time + "+05:30");
const now = at("10:26:26");
const scope = { symbol: "SENSEX", session };
const option = { kind: "option", instrument_key: "BSE_FO|456", underlying_key: "BSE_INDEX|SENSEX",
  expiry: session, strike: 84000, option_type: "CE" };
const plan = { entry: 103, entry_basis: "Closed option candle", tick_paise: 5, stop: 93,
  targets: [{ price: 123, portion_bps: 5000 }], trail: "Protect entry after a partial." };
const signal = { ...scope, id: "live", signal_id: "live", strategy: "S1", kind: "signal",
  reason: "OBSERVATION_ONLY", decision_ms: at("10:25:20"), expiry: session, mode: "strict",
  instrument_key: option.instrument_key, contract_key: option.instrument_key + "|" + session,
  strike: option.strike, side: "CE", premium: plan.entry, spot: 84053, stop: plan.stop, plan };
const arm = { ...signal, id: "arm", signal_id: null, strategy: "S6", kind: "armed", side: "PE", reason: "ARMED",
  instrument_key: "BSE_FO|457", contract_key: "BSE_FO|457|" + session, plan: null, stop: null };
const bid = { signal_id: signal.id, contract_key: signal.contract_key, status: "OBSERVING", active: true,
  samples: 1, events: [], gaps: 0, quote_ms: now - 600, received_ms: now - 400, through_ms: now,
  last_bid: 104, low_bid: 104, high_bid: 104, mae: 0, mfe: 1 };

function view(events = [signal], update = bid, filters = {}, clock = now) {
  const data = { ...scope, status: "ENABLED", as_of_ms: clock, expiry: session, events,
    tick_updates: update && { [signal.id]: update } };
  const bars = events.map(e => ({ time: Math.floor(e.decision_ms / 60000) * 60 }));
  const projection = liveView(data, { ...scope, timeframe: "1m" }, scope, bars, clock, preferences(filters));
  return { ...projection, enabled: true, select: jest.fn(), session, allEvents: events, decisions: [arm] };
}

let root, host;
const onShowSignals = jest.fn(), onOpenChain = jest.fn();
beforeEach(() => {
  window.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); jest.clearAllMocks(); });
function render(layer, props) {
  act(() => root.render(<PairedSignalBar layer={layer} option={option} now={now}
    onOpenChain={onOpenChain} onShowSignals={onShowSignals} {...props} />));
  return host.textContent;
}
const click = label => act(() => Array.from(host.querySelectorAll("button")).find(b => b.textContent.startsWith(label)).click());

test("an invalidated tick must not restore a still-armed S6 watch in the footer", () => {
  const layer = view([signal, arm]);
  expect(render(layer)).toContain("Watch · 84000 PE");
  layer.signals.push({ event: { ...arm, id: "expired", chartOnly: true, kind: "invalidated",
    decision_ms: now - 100, reason: "PAIR_CONDITION_LOST" } });
  expect(render(layer)).not.toContain("Watch · 84000 PE");
  expect(host.textContent).toContain("Reference₹103.00");
});

test("a fresh tick watch stays accessible alongside the existing unrelated trade plan", () => {
  const layer = view();
  layer.signals.push({ event: { ...arm, id: "tick", chartOnly: true, strategy: "S5", kind: "watch" } });
  expect(render(layer)).toContain("Watch · 84000 PE");
  expect(host.textContent).toContain("S5 · Tick watch");
  expect(host.textContent).toContain("Reference₹103.00");
  click("Watch");
  expect(layer.select).toHaveBeenCalledWith("tick");
  layer.signals[1].event.kind = "invalidated";
  expect(render(layer)).not.toContain("Watch · 84000 PE");
});

test("the active 1m price check can be inspected without replacing a verified plan", () => {
  const layer = view();
  const early = { ...arm, id: "minute", chartOnly: true, strategy: "S2", kind: "early", valid_until_ms: now + 1 };
  layer.signals.push({ event: early }, { event: { ...arm, id: "tick", chartOnly: true, strategy: "S5", kind: "watch" } });
  expect(render(layer)).toContain("1m EARLY · 84000 PE");
  expect(host.textContent).toContain("Reference₹103.00");
  click("1m EARLY");
  expect(layer.select).toHaveBeenCalledWith("minute");
  expect(render(layer, { now: now + 1 })).toContain("Watch · 84000 PE");
});

test("directional persistence is descriptive and a missing current path cannot inherit an older state", () => {
  const layer = view();
  const master = { observation_only: true, signal_id: signal.id, regime: { state: "TREND_DOWN", path: { state: "TREND_UP" } } };
  expect(render({ ...layer, master })).toContain("ASTRA · Uptrend");
  expect(host.querySelector(".paired-astra-brand b").title).toContain("15-minute directional persistence");
  expect(host.textContent).toContain("Reference₹103.00");
  master.regime.path = { state: "UNKNOWN" };
  expect(render({ ...layer, master })).not.toMatch(/Uptrend|Downtrend/);
  delete master.regime.path;
  expect(render({ ...layer, master })).toContain("ASTRA · Downtrend");
});

test("master chooses one eligible signal within a minute without overriding the bid guard or a hidden filter", () => {
  const peer = { ...signal, id: "late", signal_id: "late", strategy: "S2", decision_ms: signal.decision_ms + 5 };
  const master = { observation_only: true, signal_id: signal.id, regime: { state: "TREND_UP" } };
  const layer = { ...view([signal, peer, arm]), master };
  expect(render(layer)).toContain("ASTRA · Uptrend");
  expect(host.textContent).toContain("Reference₹103.00");
  expect(host.textContent).toContain("Watch · 84000 PE");
  expect(render({ ...view([peer]), master })).toContain("Master observation outside view");
  expect(render({ ...view([signal], null), master })).not.toContain("Reference₹");
  expect(render({ ...layer, error: "offline" })).not.toContain("Uptrend");
});

test("a current bid on the exact dated option shows observation terms alongside an independent Watch", () => {
  const layer = view([signal, arm]);
  const text = render(layer);
  expect(text).toContain("Observation only");
  expect(text).toContain("Observed · 84000 CE");
  expect(text).toContain("S1 · Strict · 10:25:20 IST");
  expect(text).toContain("Reference₹103.00Stop₹93.00Target₹123.00");
  expect(text).toContain("Tick bid10:26:25.400");
  expect(text).toContain("Watch · 84000 PE");
  expect(text).not.toMatch(/BUY|confirmed/i);
  click("Why");
  expect(layer.select).toHaveBeenCalledWith(signal.id);
  click("Watch");
  expect(layer.select).toHaveBeenCalledWith(arm.id);
  click("Signals");
  expect(onShowSignals).toHaveBeenCalledTimes(1);
  expect(host.querySelector("a").getAttribute("href")).toBe("/journal?lane=astra");
});

test("a disputed newest signal never revives a previous plan or conceals an independent Watch", () => {
  const layer = { ...view([signal, arm]), rejectedAt: now - 1, message: "S5 receipt mismatch" };
  expect(render(layer)).toContain("S5 receipt mismatch");
  expect(host.textContent).toContain("Watch · 84000 PE");
  expect(host.textContent).not.toMatch(/Observed|₹/);
  click("Why");
  expect(layer.select).toHaveBeenCalledWith(arm.id);
  expect(render({ ...layer, rejectedAt: signal.decision_ms - 1 })).toContain("Reference₹103.00");
});

test.each([null, { expiry: "2026-12-24" }, { strike: 84100 }, { instrument_key: "BSE_FO|7" },
  { option_type: "PE" }, { underlying_key: "NSE_INDEX|Nifty 50" }])("mismatched or absent option %j keeps the receipt only", change => {
  const layer = view();
  const text = render(layer, { option: change && { ...option, ...change } });
  expect(text).not.toContain("₹");
  click("Option chain");
  expect(onOpenChain).toHaveBeenCalledTimes(1);
  click("Why");
  expect(layer.select).toHaveBeenCalledWith(signal.id);
});

test.each([{ replaying: true }, { historyOnly: true }])("historical contexts %j never inherit live terms", props => {
  const text = render(view([signal, arm]), props);
  expect(text).toContain("Historical");
  expect(text).not.toMatch(/Observed|Watch|₹|Why/);
});

test("stale, missing, delayed and invalid observations stay inspectable without reference levels", () => {
  for (const layer of [
    { ...view(), through: now - 15001 }, { ...view(), error: "Offline" },
    view([signal], { ...bid, quote_ms: now - 5001 }), view([signal], { ...bid, status: "CLOSED", active: false }),
    view([signal], { ...bid, contract_key: "BSE_FO|7|" + session }), view([signal], null),
    view([{ ...signal, arbitration: "SIDE_CONFLICT" }]), view([{ ...signal, plan: { ...plan, tick_paise: null } }]),
    view([{ ...signal, plan: { ...plan, targets: [] } }]),
    view([{ ...signal, details: { recovered_history: true } }]), { ...view(), gaps: [signal] },
  ]) {
    expect(render(layer)).not.toContain("₹");
    click("Why");
    expect(layer.select).toHaveBeenCalledWith(signal.id);
  }
});

test("a newer filtered signal does not let an older leg masquerade as the current plan", () => {
  const other = { ...signal, id: "other", signal_id: "other", strategy: "S2", decision_ms: now - 1000 };
  const text = render(view([signal, other], bid, { strategies: ["S1"] }));
  expect(text).toContain("Newer observation outside view");
  expect(text).not.toContain("₹");
});

test("a NIFTY sampled bid is identified separately from a tick and expires after one minute", () => {
  const leg = { ...option, underlying_key: "NSE_INDEX|Nifty 50", instrument_key: "NSE_FO|7", strike: 25000 };
  const event = { ...signal, symbol: "NIFTY", strike: leg.strike, instrument_key: leg.instrument_key,
    contract_key: leg.instrument_key + "|" + session };
  const data = { ...scope, symbol: "NIFTY", status: "ENABLED", as_of_ms: now, events: [event],
    chart_updates: { live: { ...bid, contract_key: event.contract_key, through_ms: now - 60000 } } };
  const bars = [{ time: at("10:25:00") / 1000 }];
  const projection = liveView(data, { symbol: "NIFTY", timeframe: "1m" }, data, bars, now, preferences());
  const layer = { ...projection, session, enabled: true, allEvents: [event] };
  expect(render(layer, { option: leg })).toContain("Sampled bid10:25:26");
  expect(render(layer, { option: leg, now: now + 1 })).not.toContain("₹");
});

test("a filtered-out opposing receipt still blocks terms", () => {
  const other = { ...arm, id: "other", signal_id: "other", kind: "signal", reason: "OBSERVATION_ONLY" };
  const text = render(view([signal, other], bid, { direction: "CE" }));
  expect(text).toContain("Side conflict");
  expect(text).not.toMatch(/₹|84000 PE/);
});

test("equivalent visible modes use one eligible Strict reference and keep both raw rows", () => {
  const local = { ...signal, mode: "local_ws_v1", id: "ws", signal_id: "ws", decision_ms: signal.decision_ms + 100 };
  const events = [signal, local];
  const data = { ...scope, status: "ENABLED", as_of_ms: now, expiry: session, events,
    tick_updates: { live: bid, ws: { ...bid, signal_id: "ws" } } };
  const getView = filters => ({ ...liveView(data, { ...scope, timeframe: "1m" }, scope,
    [{ time: at("10:25:00") / 1000 }], now, preferences(filters)), enabled: true, session, allEvents: events });
  const both = getView();
  expect(both.signals.map(row => row.event)).toEqual(events);
  expect(render(both)).toContain("S1 · Strict");
  expect(render(getView({ mode: "local_ws_v1" }))).toContain("S1 · Local WS");
  expect(render({ ...both, gaps: [{ ...signal }] })).toContain("S1 · Local WS");
});

test("an earlier active opposing bid vetoes even when hidden by filters, missing bars or option scope", () => {
  const other = { ...signal, id: "other", signal_id: "other", side: "PE", decision_ms: at("10:20:00"),
    instrument_key: "BSE_FO|457", contract_key: "BSE_FO|457|" + session };
  const events = [other, signal];
  const data = { ...scope, status: "ENABLED", as_of_ms: now, expiry: session, events,
    tick_updates: { live: bid, other: { ...bid, signal_id: "other", contract_key: other.contract_key } } };
  for (const subject of [{ ...scope, timeframe: "1m" }, { ...scope, ...option, option: true, timeframe: "1m" }]) {
    const view = liveView(data, subject, scope, [{ time: at("10:25:00") / 1000 }], now, preferences({ direction: "CE" }));
    expect(view.updates.has("other")).toBe(false);
    expect(view.signals.map(row => row.event.id)).toEqual(["live"]);
    const result = render({ ...view, session, enabled: true, allEvents: events });
    expect(result).toContain("Side conflict");
    expect(result).not.toMatch(/₹|84000 PE/);
  }
});

test("resumption after a recorded bid gap never silently reinstates levels", () => {
  expect(render(view([signal], { ...bid, gaps: 1, gap_reason: "DISCONNECTED" }))).not.toContain("₹");
});

test("a missing tick row cannot silently substitute a minute observation for trade levels", () => {
  const data = { ...scope, status: "ENABLED", as_of_ms: now, expiry: session, events: [signal],
    tick_updates: {}, chart_updates: { live: bid } };
  const projection = liveView(data, { ...scope, timeframe: "1m" }, scope, [{ time: at("10:25:00") / 1000 }],
    now, preferences());
  expect(render({ ...projection, session, enabled: true, allEvents: [signal] })).not.toContain("₹");
});

test("pins, cancelled arms, data gaps and conflicting arms cannot appear as Watch", () => {
  const invalid = { ...arm, id: "end", kind: "invalidated", reason: "ARM_INVALIDATED", decision_ms: now - 1 };
  for (const layer of [
    view([{ ...arm, kind: "setup", reason: "PAIR_PINNED" }]),
    view([arm, invalid], null, { kinds: ["armed"] }), view([{ ...arm, arbitration: "SIDE_CONFLICT" }]),
    { ...view([arm]), gaps: [arm] }, { ...view([arm]), decisions: [] },
    { ...view([arm]), decisions: [invalid] }, { ...view([arm]), error: "Offline" },
  ]) expect(render(layer)).not.toContain("Watch");
});

test("S6 requires the next five-minute cut and expires at the second", () => {
  const second = { ...arm, reason: "WAIT_SNAPBACK", decision_ms: at("10:30:20") };
  const text = (time, decision) => render({ ...view([arm], null, {}, at(time)), decisions: [decision] }, { now: at(time) });
  expect(text("10:30:25", arm)).not.toContain("Watch");
  expect(text("10:30:25", second)).toContain("Watch");
  expect(text("10:35:00", second)).not.toContain("Watch");
});

test("Watch requires a future S6 check inside the live admission window", () => {
  for (const [clock, visible] of [["11:50:20", true], ["11:55:20", false], ["13:20:20", false],
    ["13:25:20", true], ["14:05:20", true], ["14:10:20", false]]) {
    const time = at(clock);
    const receipt = { ...arm, decision_ms: time };
    const layer = { ...view([receipt], null, {}, time), decisions: [receipt] };
    expect(render(layer, { now: time }).includes("Watch")).toBe(visible);
  }
});

test("rule-specific objectives never turn a spot target or a trailing exit into a premium target", () => {
  const trailing = { ...plan, targets: [] };
  expect(render(view([{ ...signal, strategy: "S5", plan: trailing }]))).toContain("Trailing stop");
  expect(render(view([{ ...signal, strategy: "S6", plan: { ...trailing, spot_target: 84152 } }])))
    .toContain("Spot target84,152.00 pts");
  const s4 = { ...plan, entry_basis: "Best ask", targets: [...plan.targets, { price: 147, portion_bps: 2500 }] };
  const receipt = { ...signal, strategy: "S4", plan: s4 };
  expect(render(view([receipt]))).toContain("Target 1₹123.00Target 2₹147.00");
  const mark = { kind: "target", id: "live:tick:1", stage: 1, price: 123, bid: 124,
    quote_ms: now - 600, received_ms: now - 400, decision_ms: now - 100 };
  const touched = { ...bid, events: [mark, { ...mark, id: "live:tick:2", kind: "trail", price: 103 }],
    low_bid: 124, high_bid: 124, last_bid: 124, mfe: 21 };
  const text = render(view([receipt], touched));
  expect(text).toContain("Trail₹103.00Target 2₹147.00");
  expect(text).not.toContain("₹123.00");
});

test("off, waiting for data, no matching receipts and historical cursor remain distinct", () => {
  expect(render({ enabled: false })).toContain("ASTRA Live off");
  expect(render({ enabled: true, signals: [], loading: true })).toContain("Checking observations");
  expect(render(view([]))).toContain("No matching observations");
  expect(render({ ...view(), historical: true })).toContain("Historical view");
});
