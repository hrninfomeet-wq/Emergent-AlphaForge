import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { apiClient } from "../../lib/api";
import { liveChartUrl, liveJournalUrl, preferences } from "../../lib/astraLive";
import { instrumentIdentity } from "../../lib/chartModel";
import { INDEX_SHORTCUTS } from "./chartPresentation";
import { s5Subject } from "./S5Observations";
import { liveView } from "./AstraLiveOverlay";
import { liveModel, watchFor } from "./astraInspection";
import AstraReceiptChart from "./AstraReceiptChart";
import ChartTile from "./ChartTile";

jest.mock("../../lib/api", () => ({ apiClient: { get: jest.fn(), post: jest.fn() } }));
jest.mock("./AstraExperiments", () => ({ useTestCalls: () => null }));
jest.mock("../../lib/chartStreamBase", () => ({ chartStreamBase: "/api" }));
jest.mock("./useChartData", () => instrument => ({ instrument, bars: mockBars, positions: [], warnings: [] }));
jest.mock("./useChartAnalysis", () => ({ __esModule: true, ...jest.requireActual("./useChartAnalysis"),
  default: () => ({ strategyIds: [] }) }));
jest.mock("./useBarReplay", () => () => ({ mode: "live" }));
jest.mock("./OptionSignalJournal", () => ({ useOptionSignalJournal: () => ({ items: [] }), CompactResearchState: () => null }));
jest.mock("./ChartCanvas", () => props => {
  mockCanvas(props);
  return <div data-canvas>{props.liveSignals?.map(({ event }) =>
    <button key={event.id} data-live onClick={() => props.onSelectLive?.(event.id)}>{event.id}</button>)}</div>;
});

const mockCanvas = jest.fn();
const session = "2026-12-17";
const start = Date.parse(session + "T10:27:00+05:30");
const now = start + 20000;
const mockBars = [-60, 0, 60].map(delta => ({ time: start / 1000 + delta, open: 102, high: 104, low: 101, close: 103 }));
const index = INDEX_SHORTCUTS[2];
const option = { kind: "option", instrument_key: "BSE_FO|456", underlying_key: index.instrument_key,
  expiry: session, strike: 84000, option_type: "CE" };
const subject = (instrument, tf = "1m") => s5Subject(instrument, instrumentIdentity(instrument), tf);
const params = { symbol: "SENSEX", session };
const event = { ...params, id: "test:live", signal_id: "test:live", strategy: "S1", kind: "signal", side: "CE",
  decision_ms: start + 10003, expiry: session, mode: "local_ws_v1", strike: option.strike,
  instrument_key: option.instrument_key, contract_key: option.instrument_key + "|" + session,
  premium: 103, spot: 84053, stop: 93, target: 123, reason: "OBSERVATION_ONLY" };
const data = { ...params, expiry: session, status: "ENABLED", events: [event], decisions: [], as_of_ms: event.decision_ms };
const history = { instrument: option, bars: mockBars, timeframe: "1m", candle_time: start / 1000 };

const watch = { ...event, kind: "watch", id: "w", signal_id: null, observation_only: true,
  strategy: "S5", mode: "strict", stop: null, target: null, spot: null,
  reason: "PREMIUM_ABOVE_TRIGGER", details: { trigger: 102, premium_basis: "Live option trade" } };
const shadow = { ...watch, kind: "shadow", id: "s", strategy: "S3", mode: "shadow", spot: event.spot,
  variant: "controlled_pullback", reason: "CONTROLLED_PULLBACK", observed_ms: now, details: { premium_basis: "Best ask" } };
const reversal = { ...shadow, id: "r", strategy: "S7", variant: "adaptive_reversal", reason: "ADAPTIVE_REVERSAL",
  premium: 100, stop: 89, target: 120, target2: 130, details: { premium_basis: "Best ask",
    drawdown_pct: 55, spot_invalidation: 84012, ce_oi_change: -300, pe_oi_change: 500, volume_ratio: 1.5,
    quote_ms: start + 10000, oi_ms: start, bid: 99.9, reference_high: 200, test_low: 90 } };
const early = { ...watch, kind: "early", id: "first-minute", strategy: "S2", reason: "VWAP_RECLAIM",
  closed_minute_ms: start, valid_until_ms: now + 60000, observed_ms: now, spot: event.spot,
  details: { trigger: 102, premium_basis: "Closed 1m premium", regime_state: "TREND_UP", efficiency_pct: 64.25 } };

test.each(["1m", "5m"])("%s: a sealed early close replaces only its own preview until the 5m decision", tf => {
  const time = start / 1000 - (tf === "5m" ? 120 : 0);
  const matching = { ...watch, strategy: early.strategy, reason: "VWAP_RECLAIM" };
  const feed = { ...data, events: [], early_events: [early], watch_events: [matching, { ...watch, id: "s5" }], as_of_ms: now };
  const view = (patch, filters, pane = index, clock = now, frame = null) =>
    liveView({ ...feed, ...patch }, subject(pane, tf), params, [{ time }], clock, preferences(filters), frame).signals;
  const ids = rows => rows.map(r => r.event.id).sort();
  expect(ids(view())).toEqual(["first-minute", "s5"]);
  expect(view({}, {}, option).find(row => row.event.id === early.id)).toMatchObject({
    price: early.premium, event: { chartOnly: true, earlyClose: true, kind: "early" } });
  expect(ids(view({}, { earlyMarkers: false }))).toEqual(["s5", "w"]);
  expect(ids(view({}, { kinds: [] }))).toEqual(["first-minute"]);
  expect(view({}, { mode: "local_ws_v1" })).toEqual([]);
  expect(view({}, { direction: "PE" })).toEqual([]);
  expect(view({}, {}, { ...option, strike: option.strike + 100 })).toEqual([]);
  expect(view({}, {}, index, early.valid_until_ms)).toEqual([]);
  const confirmed = { ...event, strategy: "S2", decision_ms: now, mode: "strict" };
  expect(ids(view({ events: [confirmed] }))).toEqual(["s5", confirmed.id]);
  expect(ids(view({ events: [confirmed] }, { kinds: ["armed"] }))).toEqual(["s5"]);
  const lost = { ...matching, kind: "invalidated", reason: "PREMIUM_LOST_TRIGGER", decision_ms: now + 1, premium: 99 };
  const frame = { ...params, as_of_ms: now + 2, watch_events: [lost] };
  const after = view({}, {}, option, now + 2, frame);
  expect(ids(after)).toEqual(["first-minute"]);
  expect(after[0].event.tickCaution).toEqual("PREMIUM_LOST_TRIGGER");
  expect(early.tickCaution).toBeUndefined();
});

test("a failed 1m close or missing input invalidates the experimental marker without reviving an old watch", () => {
  const update = now + 60000;
  for (const reason of ["PRICE_CLOSE_FAILED", "EARLY_DATA_GAP"]) {
    const failed = { ...early, id: "failed", kind: "invalidated", reason, premium: null, closed_minute_ms: start + 60000,
      decision_ms: early.decision_ms + 60000, observed_ms: update, valid_until_ms: update + 60000 };
    const feed = { ...data, events: [], as_of_ms: update, early_events: [failed, early] };
    const view = prefs => liveView(feed, subject(index), params, mockBars, update, preferences(prefs)).signals;
    expect(view().map(r => r.event.id)).toEqual(["failed"]);
    expect(view({ kinds: ["armed"] })).toEqual([]);
    expect(view({ earlyMarkers: false })).toEqual([]);
  }
});

test("only an eligible HTTP close can produce a 1m marker", () => {
  const feed = { ...data, events: [], as_of_ms: now };
  const frame = { ...params, as_of_ms: now + 1, early_events: [early], watch_events: [early] };
  const view = row => liveView({ ...feed, early_events: [row] }, subject(option), params, mockBars,
    now + 1, preferences(), frame).signals;
  expect(view(null)).toEqual([]);
  for (const patch of [{ strategy: "S5" }, { kind: "watch" }, { signal_id: "bad" }, { observation_only: false },
    { decision_ms: now + 1 }, { closed_minute_ms: start + 5 }, { closed_minute_ms: start + 60000 },
    { valid_until_ms: null }, { observed_ms: now + 1 }, { details: { trigger: 200 } }, { plan: {} },
    { symbol: "NIFTY" }, { expiry: "2026-12-18" }, { contract_key: "X" }]) expect(view({ ...early, ...patch })).toEqual([]);
  expect(liveView({ ...feed, early_events: [early] }, subject(option), { ...params, as_of_ms: now },
    mockBars, now, preferences()).signals).toEqual([]);
});

test("the optional S3 1m shadow remains distinct and yields to an identical 5m shadow", () => {
  const fast = { ...shadow, id: "fast", variant: "controlled_pullback_1m", reason: "CONTROLLED_PULLBACK_1M" };
  const ids = rows => liveView({ ...data, events: [], shadow_events: rows, as_of_ms: now }, subject(option),
    params, mockBars, now, preferences()).signals.map(r => r.event.id);
  expect(ids([fast])).toEqual(["fast"]);
  expect(liveModel({ ...fast, chartOnly: true }, true).note).toContain("5m resumption block was still forming");
  expect(ids([fast, shadow])).toEqual(["s"]);
  expect(ids([{ ...fast, reason: shadow.reason }])).toEqual([]);
});

test.each(["1m", "5m"])("%s: tick transitions replace previews without carrying them into historical cursors", tf => {
  const time = start / 1000 - (tf === "5m" ? 120 : 0);
  const feed = { ...data, events: [], watch_events: [watch] };
  const frame = { ...params, as_of_ms: now, watch_events: [watch] };
  const invalid = { ...watch, kind: "invalidated", id: "x", reason: "PREMIUM_LOST_TRIGGER", decision_ms: now };
  const view = (changes, prefs = {}, delayed = false, scope = params, pane = index, clock = now) =>
    liveView(feed, subject(pane, tf), scope, [{ time }], clock, preferences(prefs), { ...frame, ...changes }, delayed);
  expect(view().signals).toEqual([{ event: { ...watch, chartOnly: true }, time, price: null }]);
  expect(view({}, {}, false, params, option).signals[0].price).toEqual(watch.premium);
  expect(view().through).toEqual(feed.as_of_ms);
  expect(view({ watch_events: [invalid, watch] }).signals.map(row => row.event.id)).toEqual(["x"]);
  expect(view({ watch_events: [{ ...invalid, reason: "QUOTE_GAP", premium: null }] }, {}, false, params, option)
    .signals[0]).toMatchObject({ price: null, event: { kind: "invalidated", reason: "QUOTE_GAP" } });
  expect(view({ watch_events: [invalid, watch] }, { kinds: ["armed"] }).signals).toEqual([]);
  expect(view({ watch_events: [] }).signals).toEqual([]);
  expect(view({}, { kinds: ["signal"] }).signals).toEqual([]);
  expect(view({}, {}, true).signals).toEqual([]);
  expect(view({}, {}, false, params, index, now + 5000).signals).toEqual([]);
  expect(view({}, {}, false, { ...params, as_of_ms: now }).signals).toEqual([]);
  for (const patch of [{ symbol: "NIFTY" }, { session: "2026-12-16" }, { as_of_ms: now + 1 }])
    expect(view(patch).signals).toEqual([]);
});

test("a committed same-contract signal supersedes the watch even when signal markers are hidden", () => {
  const feed = { ...data, events: [{ ...event, strategy: "S5", mode: "strict", decision_ms: now }],
    watch_events: [watch], as_of_ms: now };
  const view = prefs => liveView(feed, subject(option), params, mockBars, now, preferences(prefs));
  expect(view().signals.map(row => row.event.kind)).toEqual(["signal"]);
  expect(view({ kinds: ["armed"] }).signals).toEqual([]);
  expect(feed.events).toHaveLength(1);
});

test("expiry shadow stays isolated from the master and respects observed time, scope, filters and contract", () => {
  const feed = { ...data, events: [], master: { signal_id: null }, shadow_events: [shadow], as_of_ms: now };
  const view = (row, prefs, pane = option, cutoff = now) =>
    liveView({ ...feed, shadow_events: [row] }, subject(pane), { ...params, as_of_ms: cutoff },
      mockBars, now, preferences(prefs));
  expect(view(shadow).signals[0]).toMatchObject({ event: { chartOnly: true, kind: "shadow" }, price: shadow.premium });
  expect(view(shadow, {}, index).signals[0].price).toBe(shadow.spot);
  expect(view(shadow).master).toBe(feed.master);
  expect(view(shadow).updates.size).toBe(0);
  expect(view(shadow, {}, option, now - 1).signals).toEqual([]);
  for (const prefs of [{ direction: "PE" }, { strategies: ["S1"] }, { mode: "strict" }, { shadowMarkers: false }])
    expect(view(shadow, prefs).signals).toEqual([]);
  for (const patch of [{ strike: 84500 }, { option_type: "PE" }, { instrument_key: "BSE_FO|999" }])
    expect(view(shadow, {}, { ...option, ...patch }).signals).toEqual([]);
  for (const patch of [{ strategy: "S4" }, { variant: "compression" }, { mode: "strict" }, { signal_id: "x" },
    { observed_ms: null }, { decision_ms: now + 1 }, { observation_only: false }, { kind: "signal" },
    { plan: {} }, { session: "2026-12-18" }, { expiry: "2026-12-18" }, { symbol: "NIFTY" },
    { instrument_key: "NSE_FO|456", contract_key: "NSE_FO|456|" + session }])
    expect(view({ ...shadow, ...patch }, {}, index).signals).toEqual([]);
});

test.each(["1m", "5m"])("%s: S7 honours exact expiry, candle, receipt clock and separate chart filters", tf => {
  const time = start / 1000 - (tf === "5m" ? 120 : 0);
  const expiry = "2026-12-24";
  const row = { ...reversal, expiry, contract_key: option.instrument_key + "|" + expiry };
  const instrument = { ...option, expiry };
  const feed = { ...data, expiry, events: [], as_of_ms: now, master: { signal_id: null }, session_strategies: [] };
  const view = (patch, prefs, pane = instrument, cutoff = now, bars = [{ time }]) =>
    liveView({ ...feed, shadow_events: [{ ...row, ...patch }] }, subject(pane, tf), { ...params, as_of_ms: cutoff },
      bars, now, preferences(prefs));
  expect(view().signals).toEqual([{ time, price: row.premium, event: { ...row, chartOnly: true } }]);
  expect(view({}, { strategies: [], shadowMarkers: false }, index).signals[0].price).toBe(row.spot);
  expect(view().master).toBe(feed.master);
  expect(view().updates.size).toBe(0);
  expect(view({}, {}, instrument, now - 1).signals).toEqual([]);
  expect(view({}, {}, instrument, now, [{ time: time + 60 }]).signals).toEqual([]);
  for (const prefs of [{ adaptiveMarkers: false }, { direction: "PE" }, { mode: "strict" }, { symbols: ["NIFTY"] }])
    expect(view({}, prefs).signals).toEqual([]);
  for (const patch of [{ strike: 84500 }, { option_type: "PE" }, { instrument_key: "BSE_FO|999" }, { expiry: session }])
    expect(view({}, {}, { ...instrument, ...patch }).signals).toEqual([]);
  for (const patch of [{ strategy: "S3" }, { variant: "compression" }, { mode: "strict" }, { signal_id: "x" },
    { observed_ms: null }, { observed_ms: start }, { decision_ms: now + 1 }, { observation_only: false },
    { kind: "signal" }, { plan: {} }, { spot: null }, { premium: null }, { stop: 100 }, { stop: 0 },
    { target: 100 }, { target2: 120 }, { target2: null }, { target2: Infinity }, { details: {} },
    { reason: "CONTROLLED_PULLBACK" }, { instrument_key: "NSE_FO|456", contract_key: "NSE_FO|456|" + expiry }])
    expect(view(patch, {}, index).signals).toEqual([]);
});

test("S7 coexists with S3 and other decisions without leaking onto NIFTY or another contract", () => {
  const put = { ...reversal, id: "put", instrument_key: "BSE_FO|999", contract_key: "BSE_FO|999|" + session, side: "PE" };
  const feed = { ...data, shadow_events: [shadow, reversal, put, reversal], as_of_ms: now };
  const ids = (pane, prefs) => liveView(feed, subject(pane), params, mockBars, now, preferences(prefs)).signals.map(r => r.event.id);
  expect(ids(index)).toEqual([event.id, "s", "r", "put"]);
  expect(ids(option)).toEqual([event.id, "s", "r"]);
  expect(ids(index, { adaptiveMarkers: false })).toEqual([event.id, "s"]);
  expect(ids(index, { direction: "PE" })).toEqual(["put"]);
  const symbol = "NIFTY";
  const other = { ...reversal, symbol, instrument_key: "NSE_FO|456", contract_key: "NSE_FO|456|" + session };
  expect(liveView({ ...feed, symbol, events: [], shadow_events: [other] }, subject(INDEX_SHORTCUTS[0]),
    { ...params, symbol }, mockBars, now, preferences()).signals).toEqual([]);
});

test("partial consensus never promotes a direction but leaves early Watches visible", () => {
  const watch = { ...event, strategy: "S6", kind: "armed", id: "watch", signal_id: null };
  const partial = { ...data, events: [watch, event], master_decisions: [
    { signal_ids: [event.id], decision_ms: event.decision_ms, pending: true }] };
  const view = liveView(partial, subject(option), params, mockBars, now, preferences());
  expect(view.signals.map(r => r.event)).toEqual([watch]);
  expect(view.message).toMatch(/Waiting for ASTRA/);
  expect(view.rejectedAt).toBe(event.decision_ms);
});

test("a hidden opposing receipt vetoes the marker and Why at its own decision time only", () => {
  const opposing = { ...event, strategy: "S5", mode: "strict", side: "PE", decision_ms: now,
    instrument_key: "BSE_FO|455", contract_key: "BSE_FO|455|" + session, id: "pe", signal_id: "pe" };
  const both = { ...data, events: [event, opposing], as_of_ms: now };
  const view = as_of_ms => liveView(both, subject(option), { ...params, as_of_ms }, mockBars, now,
    preferences({ direction: "CE" })).signals;
  expect(view(now - 1)[0].event.arbitration).toBeUndefined();
  expect(view(now)).toHaveLength(1);
  expect(view(now)[0].event.arbitration).toBe("SIDE_CONFLICT");
  expect(event.arbitration).toBeUndefined();
});

test.each(["1m", "5m"])("%s uses the correct scale, decision bucket, filters and inclusive knowledge cutoff", tf => {
  const time = start / 1000 - (tf === "5m" ? 120 : 0);
  const view = (instrument, cutoff = now, prefs = preferences()) => liveView(data, subject(instrument, tf),
    { ...params, as_of_ms: cutoff }, [{ time }], now, prefs).signals;
  expect(view(index)).toEqual([{ event, price: event.spot, time }]);
  expect(view(option, event.decision_ms)).toEqual([{ event, price: event.premium, time }]);
  expect(view(option, event.decision_ms - 1)).toEqual([]);
  expect(view(option, now, preferences({ mode: "strict" }))).toEqual([]);
  expect(view(index, now, preferences({ direction: "PE" }))).toEqual([]);
  for (const change of [{ expiry: "2026-12-24" }, { strike: 84100 }, { instrument_key: "BSE_FO|222" }, { option_type: "PE" }])
    expect(view({ ...option, ...change })).toEqual([]);
});

test("NIFTY has no substitute for a missing exact minute or observed price", () => {
  const instrument = INDEX_SHORTCUTS[0], symbol = "NIFTY";
  const receipt = { ...event, symbol, instrument_key: "NSE_FO|7", contract_key: "NSE_FO|7|" + session, spot: 25000 };
  const points = (e, bars = mockBars) => liveView({ ...data, symbol, events: [e] }, subject(instrument),
    { symbol, session }, bars, now, preferences()).signals;
  expect(points(receipt)[0].price).toBe(25000);
  expect(points(receipt, [mockBars[0], mockBars[2]])).toEqual([]);
  expect(points({ ...receipt, spot: null })).toEqual([]);
});

let root, host;
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  root = createRoot(host);
  jest.spyOn(Date, "now").mockReturnValue(now);
  apiClient.get.mockImplementation(path => Promise.resolve({ data: path === "/charts/history/around" ? history : data }));
});
afterEach(async () => { await act(async () => root.unmount()); jest.restoreAllMocks(); jest.clearAllMocks(); });

test("an opted-in build shows the live layer on supported charts and respects a manual switch off", async () => {
  const previous = process.env.REACT_APP_ASTRA_LIVE_DEFAULT;
  process.env.REACT_APP_ASTRA_LIVE_DEFAULT = "1";
  const renderTile = async (instrument, timeframe) => act(async () => root.render(
    <ChartTile tile={{ instrument, timeframe, configs: [] }} index={0} now={now}
      active trading={{}} tradingRows={[]} onData={jest.fn()} onActivate={jest.fn()} />));
  const liveSwitch = () => host.querySelector('[aria-label="ASTRA Live"]');
  try {
    await renderTile(index, "15m");
    expect(liveSwitch()).toBeNull();
    expect(apiClient.get).not.toHaveBeenCalled();
    await renderTile(index, "1m");
    expect(liveSwitch().checked).toBe(true);
    expect(host.querySelector("[data-live]")).toBeTruthy();
    expect(host.querySelector('[aria-label="ASTRA Replay"]').checked).toBe(false);
    await renderTile(option, "5m");
    expect(liveSwitch().checked).toBe(true);
    await act(async () => liveSwitch().click());
    await renderTile(option, "1m");
    expect(liveSwitch().checked).toBe(false);
    expect(host.querySelector("[data-live]")).toBeNull();
    expect(apiClient.post).not.toHaveBeenCalled();
  } finally {
    if (previous === undefined) delete process.env.REACT_APP_ASTRA_LIVE_DEFAULT;
    else process.env.REACT_APP_ASTRA_LIVE_DEFAULT = previous;
  }
});

test("live markers are opt-in and inspection links the same receipt without using any order path", async () => {
  const trading = { mode: "live", instant: true, requestChange: jest.fn(), prepare: jest.fn(), confirm: jest.fn() };
  await act(async () => root.render(<ChartTile tile={{ instrument: index, timeframe: "1m", configs: [] }} index={0}
    now={now} active trading={trading} tradingRows={[]} onData={jest.fn()} onActivate={jest.fn()} />));
  expect(apiClient.get).not.toHaveBeenCalled();
  const toggle = host.querySelector('[aria-label="ASTRA Live"]');
  expect(toggle.checked).toBe(false);
  await act(async () => toggle.click());
  expect(apiClient.get).toHaveBeenCalledWith("/option-engine/lab/signals", expect.objectContaining({ params }));
  await act(async () => host.querySelector("[data-live]").click());
  expect(host.textContent).toContain("Local WS");
  expect(host.textContent).toContain("10:27:10.003 IST");
  const urls = [...host.querySelectorAll("a")].map(a => a.getAttribute("href"));
  expect(urls).toEqual(expect.arrayContaining([liveJournalUrl(event), liveChartUrl(event, "option")]));
  expect(apiClient.post).not.toHaveBeenCalled();
  for (const action of [trading.requestChange, trading.prepare, trading.confirm]) expect(action).not.toHaveBeenCalled();
  await act(async () => toggle.click());
  expect(host.querySelector("[data-live]")).toBeNull();
});

function pairedS5() {
  const version = "s5-current-close-v2";
  const id = version + ":SENSEX:" + session + ":627:CE:signal";
  const s5 = { ...event, strategy: "S5", mode: "strict", dte: 0, id, signal_id: id,
    bar_ms: start - 60000, base: 68, trigger: 102 };
  const snapshot = { ...params, mode: "observation", version, expiry: session, dte: 0,
    enabled: true, through_ms: now, events: [s5] };
  const pair = { research: document.createElement("div"), footer: document.createElement("div"),
    inspector: document.createElement("div"), option, liveChoice: true, panel: "signals" };
  function Tile({ enabled, clock }) {
    const [inspection, setInspection] = React.useState(null);
    return <ChartTile tile={{ instrument: index, timeframe: "1m", configs: [] }} index={0}
      pair={{ ...pair, liveChoice: enabled, inspection, setInspection, pane: 0 }} now={clock} active
      trading={{}} tradingRows={[]} onData={jest.fn()} onActivate={jest.fn()} />;
  }
  const render = (enabled = true, clock = now) => act(async () => root.render(<Tile enabled={enabled} clock={clock} />));
  const toggleS5 = () => act(async () => pair.research.querySelector('[aria-label="S5 current expiry observations"]').click());
  const canvas = () => mockCanvas.mock.lastCall[0];
  return { id, s5, snapshot, pair, render, toggleS5, canvas };
}

test("paired inspector identifies S3 shadow without a BUY, links, journal receipt or order", async () => {
  const { pair, render, canvas } = pairedS5();
  apiClient.get.mockResolvedValue({ data: { ...data, events: [], shadow_events: [shadow], as_of_ms: now } });
  await render();
  expect(canvas().liveSignals.map(row => row.event.id)).toEqual(["s"]);
  await act(async () => host.querySelector("[data-live]").click());
  expect(pair.inspector.textContent).toContain("S3 · Controlled pullback");
  expect(pair.inspector.textContent).toContain("SHADOW CE");
  expect(pair.inspector.textContent).toContain("The breakout held");
  expect(pair.inspector.textContent).not.toMatch(/BUY|CHoCH|Entry reference|Stop|Target/);
  expect(pair.inspector.querySelector("a")).toBeNull();
  expect(pair.footer.textContent).not.toMatch(/Observed|Watch|Reference/);
  expect(apiClient.post).not.toHaveBeenCalled();
});

test("S7 click in the paired workspace exposes the best ask, two targets and stop without promoting a signal", async () => {
  const { pair, render, canvas } = pairedS5();
  apiClient.get.mockResolvedValue({ data: { ...data, events: [], shadow_events: [reversal], as_of_ms: now } });
  await render();
  expect(canvas().liveSignals.map(row => row.event.id)).toEqual(["r"]);
  await act(async () => host.querySelector("[data-live]").click());
  const card = pair.inspector;
  for (const text of ["S7 · Adaptive Reversal", "SHADOW BUY CE", "SENSEX 84000 CE", "Entry reference · Best ask₹100.00",
    "Stop₹89.00", "Target 1₹120.00", "Target 2₹130.00", "Spot invalidation84,012.00 pts", "No fills assumed.",
    "Premium drawdown · 55.00%", "Volume ratio · 1.50×", "CE OI change over 5m · -300", "PE OI change over 5m · 500",
    "Best bid · ₹99.90", "Prior premium high · ₹200.00", "Test low · ₹90.00", "Book time · 17 Dec, 10:27:10 IST"])
    expect(card.textContent).toContain(text);
  expect(card.textContent).not.toMatch(/Controlled pullback|Trail|Observed CE/);
  expect(card.querySelector("a")).toBeNull();
  expect(pair.footer.textContent).not.toMatch(/Observed|Watch|Reference/);
  expect(apiClient.post).not.toHaveBeenCalled();
  await render(false);
  expect(canvas().liveSignals).toEqual([]);
  expect(card.textContent).toBe("");
});

test("two S7 observations on one candle remain addressable by their original clock and ask", async () => {
  const { pair, render, canvas } = pairedS5();
  const next = { ...reversal, id: "second", decision_ms: start + 15000, premium: 101 };
  apiClient.get.mockResolvedValue({ data: { ...data, events: [], shadow_events: [reversal, next], as_of_ms: now } });
  await render();
  await act(async () => canvas().onSelectLive([reversal.id, next.id]));
  expect(pair.inspector.textContent).toContain("10:27:10.003 IST");
  expect(pair.inspector.textContent).toContain("10:27:15 IST");
  await act(async () => pair.inspector.querySelectorAll("button")[1].click());
  expect(pair.inspector.textContent).toContain("Entry reference · Best ask₹101.00");
  expect(pair.inspector.querySelector("code").textContent).toBe(next.id);
  expect(apiClient.post).not.toHaveBeenCalled();
});

test("early inspection exposes the trigger and regime only on click without a plan or alert", async () => {
  const { pair, render } = pairedS5();
  apiClient.get.mockResolvedValue({ data: { ...data, events: [], early_events: [early], as_of_ms: now } });
  await render();
  expect(pair.footer.textContent).toContain("1m EARLY");
  expect(pair.footer.textContent).not.toMatch(/Trigger|efficiency|Uptrend/);
  await act(async () => host.querySelector("[data-live]").click());
  for (const part of ["1m EARLY CE", "Experimental", "1m candle ended", "Trigger ₹102.00", "Uptrend",
    "Path efficiency 64.3%", "5m close"]) expect(pair.inspector.textContent).toContain(part);
  expect(pair.inspector.textContent).not.toMatch(/BUY|Entry reference|Stop|Target/);
  expect(pair.inspector.querySelector("a")).toBeNull();
  expect(apiClient.post).not.toHaveBeenCalled();
});

test("a hidden ASTRA S5 signal cannot return via the paired snapshot layer", async () => {
  const { s5, snapshot, pair, render, toggleS5, canvas } = pairedS5();
  apiClient.get.mockImplementation(path => Promise.resolve({ data: path === "/option-engine/snapshot"
    ? snapshot : { ...data, events: [s5] } }));
  const key = "alphaforge.astra.live.v1";
  const prior = localStorage.getItem(key);
  localStorage.setItem(key, JSON.stringify({ direction: "PE" }));
  try {
    await render();
    await toggleS5();
    expect(canvas().liveSignals).toEqual([]);
    expect(canvas().s5Signals).toEqual([]);
    expect(pair.footer.textContent).not.toContain("Why");
    expect(pair.research.querySelector('[aria-label="Inspect S5 observation"]')).toBeTruthy();
    await render(false);
    expect(canvas().s5Signals.map(r => r.event.id)).toEqual([s5.id]);
    expect(apiClient.post).not.toHaveBeenCalled();
  } finally {
    if (prior == null) localStorage.removeItem(key);
    else localStorage.setItem(key, prior);
  }
});

test("the paired marker and Why wait for ASTRA, then both inspect the same receipt", async () => {
  const { id, s5, snapshot, pair, render, toggleS5, canvas } = pairedS5();
  let deliver;
  apiClient.get.mockImplementation(path => path === "/option-engine/snapshot"
    ? Promise.resolve({ data: snapshot }) : new Promise(resolve => { deliver = resolve; }));
  await render();
  await toggleS5();
  expect(canvas().s5Signals).toEqual([]);
  expect(canvas().liveSignals).toEqual([]);
  expect(pair.footer.textContent).not.toContain("Why");
  await act(async () => deliver({ data: { ...data, events: [s5] } }));
  expect(canvas().s5Signals).toEqual([]);
  expect(canvas().liveSignals.map(r => r.event.id)).toEqual([id]);
  const clickHandler = canvas().onSelectLive;
  await render(true, now + 1000);
  expect(canvas().onSelectLive).toBe(clickHandler);
  await act(async () => host.querySelector("[data-live]").click());
  expect(pair.inspector.textContent).toContain(id);
  await act(async () => canvas().onSelectLive(null));
  expect(pair.inspector.textContent).toBe("");
  await act(async () => [...pair.footer.querySelectorAll("button")].find(b => b.textContent === "Why").click());
  expect(pair.inspector.textContent).toContain(id);
  expect(pair.footer.querySelector(".paired-astra-levels")).toBeNull();
  expect(apiClient.post).not.toHaveBeenCalled();
});

test("conflicting S5 evidence withdraws the paired marker, Why and any open inspection", async () => {
  const { s5, snapshot, pair, render, toggleS5, canvas } = pairedS5();
  apiClient.get.mockImplementation(path => Promise.resolve({ data: path === "/option-engine/snapshot"
    ? { ...snapshot, events: [{ ...s5, strike: s5.strike + 100 }] } : { ...data, events: [s5] } }));
  await render();
  await act(async () => host.querySelector("[data-live]").click());
  expect(pair.inspector.textContent).toContain(s5.id);
  await toggleS5();
  expect(canvas().liveSignals).toEqual([]);
  expect(canvas().s5Signals).toEqual([]);
  expect(pair.inspector.textContent).toBe("");
  expect(pair.footer.textContent).not.toContain("Why");
  expect(pair.footer.textContent).toMatch(/receipt mismatch/i);
  apiClient.get.mockRejectedValueOnce(new Error("Snapshot offline"));
  await render(true, now + 60000);
  expect(canvas().liveSignals).toEqual([]);
  expect(pair.inspector.textContent).toBe("");
  apiClient.get.mockResolvedValueOnce({ data: snapshot });
  await render(true, now + 120000);
  expect(canvas().liveSignals.map(row => row.event.id)).toEqual([s5.id]);
  expect(pair.inspector.textContent).toBe("");
  expect(apiClient.post).not.toHaveBeenCalled();
});

test("the two enabled observers share one S5 marker for the same receipt", async () => {
  const version = "s5-current-close-v2";
  const id = version + ":SENSEX:" + session + ":627:CE:signal";
  const s5 = { ...event, strategy: "S5", mode: "strict", dte: 0, id, signal_id: id,
    bar_ms: start - 60000, base: 68, trigger: 102 };
  const snapshot = { ...params, mode: "observation", version, expiry: session, dte: 0,
    enabled: true, through_ms: now, events: [s5] };
  apiClient.get.mockImplementation(path => Promise.resolve({ data: path === "/option-engine/snapshot"
    ? snapshot : { ...data, events: [s5] } }));
  await act(async () => root.render(<ChartTile tile={{ instrument: index, timeframe: "1m", configs: [] }} index={0}
    now={now} active trading={{}} tradingRows={[]} onData={jest.fn()} onActivate={jest.fn()} />));
  await act(async () => host.querySelector('[aria-label="ASTRA Live"]').click());
  expect(mockCanvas.mock.lastCall[0].liveSignals[0].event.id).toBe(id);
  await act(async () => host.querySelector('[aria-label="S5 current expiry observations"]').click());
  expect(mockCanvas.mock.lastCall[0].liveSignals[0].event.id).toBe(id);
  expect(mockCanvas.mock.lastCall[0].s5Signals).toEqual([]);
  await act(async () => host.querySelector('[aria-label="ASTRA Live"]').click());
  expect(mockCanvas.mock.lastCall[0].s5Signals[0].event.id).toBe(id);
});

test("moving from candle to chip keeps the preview open until leave, while an explicit pin survives leave", async () => {
  await act(async () => root.render(<ChartTile tile={{ instrument: index, timeframe: "1m", configs: [] }} index={0}
    now={now} active trading={{}} tradingRows={[]} onData={jest.fn()} onActivate={jest.fn()} />));
  await act(async () => host.querySelector('[aria-label="ASTRA Live"]').click());
  const chip = host.querySelector('[data-testid="astra-live-chip"]');
  const card = () => host.querySelector('[aria-label="ASTRA signal details"]');
  const mouse = type => chip.dispatchEvent(new MouseEvent(type, { bubbles: true }));
  const focus = id => mockCanvas.mock.lastCall[0].onHoverLive(id);
  expect(card()).toBeNull();
  await act(async () => focus(event.id));
  expect(card().textContent).toContain("BUY CE");
  await act(async () => { mouse("mouseover"); focus(null); });
  expect(card().textContent).toContain("Entry reference");
  expect(card().querySelector("a")).toBeNull();
  await act(async () => mouse("mouseout"));
  expect(card()).toBeNull();
  await act(async () => { mouse("mouseover"); chip.click(); });
  await act(async () => mouse("mouseout"));
  expect(card().querySelector("a").getAttribute("href")).toBe(liveChartUrl(event,"option"));
  await act(async () => document.dispatchEvent(new KeyboardEvent("keydown", { key:"Escape" })));
  expect(card()).toBeNull();
  await act(async () => { chip.dispatchEvent(new FocusEvent("focusin", {bubbles:true})); });
  expect(card()).toBeTruthy();
  await act(async () => { chip.dispatchEvent(new FocusEvent("focusout", {bubbles:true})); });
  expect(card()).toBeNull();
  expect(apiClient.post).not.toHaveBeenCalled();
});

test("sampled thresholds require exact contracts, original IDs, their own candle, valid order and a visible cutoff", () => {
  const e = { ...event, plan: { entry:103, entry_basis:"Closed option candle", stop:93, tick_paise:5,
    targets:[{price:115,portion_bps:5000}], trail:"Protect entry after a partial" } };
  const when = start + 68000;
  const point = { kind:"target", stage:1, id:e.id + ":watch:1", price:115, bid:116,
    quote_ms:when-400, received_ms:when-310, decision_ms:when };
  const update = { signal_id:e.id, contract_key:e.contract_key, through_ms:when, samples:1, gaps:0, status:"OBSERVING",
    events:[point, { ...point, id:e.id + ":watch:2", kind:"trail", price:103.1 }] };
  const feed = { ...data, events:[e], as_of_ms:when, chart_updates:{ [e.id]:update } };
  const visible = liveView(feed, subject(option), params, mockBars, when, preferences());
  expect(visible.lifecycle.map(p => p.price)).toEqual([115,103.1]);
  expect(visible.lifecycle.every(p => p.time === start/1000+60)).toBe(true);
  const model = liveModel(e,true,visible.updates.get(e.id));
  expect(model.trail).toBe(103.1);
  expect(model.note).toContain("Target touched.");
  expect(liveView(feed,subject(index),params,mockBars,when,preferences()).lifecycle).toEqual([]);
  expect(liveView(feed,subject(option),params,mockBars.slice(0,2),when,preferences()).lifecycle).toEqual([]);
  expect(liveView(feed,subject(option),params,mockBars,when-1,preferences()).lifecycle).toEqual([]);
  for (const patch of [{ signal_id:"another" }, { contract_key:"other" }, { events:[point,point] },
    { events:[{ ...point, price:114 }] }, { events:[{ ...point, bid:110 }] },
    { events:[{ ...point, quote_ms:when+1 }] }, { events:[{ ...point, decision_ms:when+1 }] }]) {
    expect(watchFor(e,{ [e.id]:{ ...update,...patch } },when).status).toBe("UNAVAILABLE");
  }
});

const confirmed = { ...event, details: { recovered_history: true },
  plan: { entry: 103, entry_basis: "Closed option candle", stop: 93, tick_paise: 5,
    targets: [{ price: 115, portion_bps: 5000 }], trail: "Protect entry after a partial" } };
const at = now - 100;
const touch = { kind: "target", stage: 1, id: event.id + ":tick:1", price: 115, bid: 116,
  quote_ms: at - 20, received_ms: at - 10, decision_ms: at };
const trail = { ...touch, kind: "trail", price: 103.1, id: event.id + ":tick:2" };
const tick = { signal_id: event.id, contract_key: event.contract_key, through_ms: at, samples: 2,
  last_bid: 116, quote_ms: touch.quote_ms, received_ms: touch.received_ms, high_bid: 116, low_bid: 102,
  mfe: 13, mae: 1, active: true, gaps: 0, gap_reason: null, status: "OBSERVING", events: [touch, trail] };
const minute = { ...tick, events: [{ ...touch, id: event.id + ":watch:1" }] };
const tickData = { ...data, as_of_ms: at, events: [confirmed], chart_updates: { [event.id]: minute },
  tick_updates: { [event.id]: tick } };
const projection = (patch, instrument = option, clock = now, scope = params, frame) => liveView(
  { ...tickData, ...patch }, subject(instrument), scope, mockBars, clock, preferences(), frame);
const viewed = view => liveModel(confirmed, true, view.updates.get(event.id));

test("ticks replace minute samples per signal, preserve tied target/trail/stop order and bind the original receipt", () => {
  const stop = { ...touch, id: event.id + ":tick:3", kind: "stop", price: 103.1, bid: 103 };
  const stopped = { ...tick, samples: 3, last_bid: 103, active: false, status: "STOP_TOUCHED", events: [touch, trail, stop] };
  const view = projection({ tick_updates: { [event.id]: stopped } });
  expect(view.lifecycle.map(p => p.event.id)).toEqual([touch.id, trail.id, stop.id]);
  expect(view.lifecycle.every(p => p.event.signal_id === event.id && p.time === start / 1000)).toBe(true);
  expect(view.signals).toEqual([{ event: confirmed, price: event.premium, time: start / 1000 }]);
  expect(viewed(view)).toMatchObject({ trail: 103.1, status: "Stop touched", bids: { high_bid: 116, last_bid: 103 } });
  expect(viewed(view).note).toContain("Target touched.");
  expect(viewed(view).note).not.toContain("Sampled");
  expect(projection({}, index).lifecycle).toEqual([]);
  expect(viewed(projection({}, index)).bids.low_bid).toBe(102);
  expect(projection({}, { ...option, option_type: "PE" }).updates.size).toBe(0);
  const older = projection({ tick_updates: {} });
  expect(older.lifecycle.map(p => p.event.id)).toEqual([event.id + ":watch:1"]);
  expect(viewed(older).note).toContain("Sampled bids only.");
});

test("bad tick annotations cannot replace the signal or fabricate a sample from the other source", () => {
  for (const patch of [{ signal_id: "other" }, { contract_key: "other" }, { events: minute.events },
    { events: [trail, trail] }, { through_ms: at + 1 }, { received_ms: at + 1 }, { quote_ms: event.decision_ms },
    { high_bid: 115 }, { low_bid: 104 }, { mfe: 14 }, { mae: -1 }, { active: 1 }, { active: false }, { gaps: -1 },
    { last_bid: 115.99 }, { events: [touch, { ...trail, quote_ms: touch.quote_ms - 1 }] },
    { events: [{ ...touch, quote_ms: at }] }, { samples: 0 }, { events: [touch, { ...trail, price: 92 }] },
    { status: "UNAVAILABLE" }]) {
    const view = projection({ tick_updates: { [event.id]: { ...tick, ...patch } } });
    expect(view.signals[0].event).toBe(confirmed);
    expect(view.lifecycle).toEqual([]);
    expect(viewed(view).status).toBe("Tracking unavailable");
    expect(viewed(view).trail).toBeUndefined();
    expect(viewed(view).note).not.toContain("Sampled");
  }
});

test("multiple trail moves retain every observation and draw one trail dot per candle", () => {
  const signal = { ...confirmed, strategy: "S5", mode: "strict", plan: { ...confirmed.plan, targets: [] } };
  const first = { ...trail, id: event.id + ":tick:1", price: 103, bid: 150 };
  const second = { ...trail, price: 160, bid: 200 };
  const row = { ...tick, low_bid: 150, high_bid: 200, last_bid: 200, mfe: 97, mae: 0, events: [first, second] };
  const view = projection({ events: [signal], tick_updates: { [event.id]: row } });
  const model = liveModel(signal, true, view.updates.get(event.id));
  expect(model.bids.events).toEqual([first, second]);
  expect(model.trail).toBe(160);
  expect(view.lifecycle.map(point => point.price)).toEqual([160]);
});

test("stream frames advance only the live bid and never cross a historical cursor or an index boundary", () => {
  const feed = { ...tickData, as_of_ms: at - 1, chart_updates: {}, tick_updates: {} };
  const frame = { ...params, as_of_ms: at, tick_updates: tickData.tick_updates };
  const current = projection(feed, option, now, params, frame);
  expect(current.through).toBe(at - 1);
  expect(viewed(current).trail).toBe(103.1);
  expect(projection(feed, option, now, { ...params, as_of_ms: at }, frame).updates.size).toBe(0);
  expect(projection(feed, option, now, params, { ...frame, symbol: "NIFTY" }).updates.size).toBe(0);
  expect(projection({}, option, now, { ...params, as_of_ms: at - 1 }).lifecycle).toEqual([]);
  expect(viewed(projection({}, option, now + 10000, { ...params, as_of_ms: at })).status).toBe("Trail raised");
});

test("a saved tick row omitted from the active tracker cannot be replaced by a sampled bid", () => {
  const frame = { ...params, as_of_ms: now, tick_updates: {} };
  const saved = projection({}, option, now, params, frame);
  expect(viewed(saved).trail).toBe(103.1);
  expect(viewed(saved).bids.samples).toBe(2);
  const unavailable = projection({ tick_updates: { [event.id]: { status: "UNAVAILABLE" } } }, option, now, params, frame);
  expect(viewed(unavailable).status).toBe("Tracking unavailable");
  expect(unavailable.lifecycle).toEqual([]);
});

test("stale, gap, closed and awaiting states distinguish the last verified bid from the current status", () => {
  const inspect = patch => viewed(projection({ tick_updates: { [event.id]: { ...tick, ...patch } } }));
  expect(viewed(projection({}, option, tick.received_ms + 5000)).status).toBe("Trail raised");
  expect(viewed(projection({}, option, tick.received_ms + 5001)).status).toBe("Stale bid");
  const gap = inspect({ status: "BID_GAP", gaps: 1, gap_reason: "QUOTE_SILENCE" });
  expect(gap).toMatchObject({ status: "Bid unavailable", trail: 103.1, bids: { last_bid: 116 } });
  expect(gap.note).toContain("1 bid gap. QUOTE SILENCE.");
  expect(inspect({ status: "CLOSED", active: false }).status).toBe("Tracking closed");
  const empty = { samples: 0, quote_ms: null, received_ms: null, last_bid: null, high_bid: null, low_bid: null,
    mfe: null, mae: null, events: [] };
  expect(inspect({ ...empty, status: "AWAITING_BID" }).status).toBe("Awaiting bid");
  expect(inspect({ ...empty, status: "BID_GAP", gaps: 1, gap_reason: "INVALID_BOOK" }).status).toBe("Bid unavailable");
});

test("a pinned chart displays bid observations and recovery evidence with the original journal and chart links", async () => {
  apiClient.get.mockResolvedValueOnce({ data: tickData });
  const trading = { mode: "live", instant: true, requestChange: jest.fn(), prepare: jest.fn(), confirm: jest.fn() };
  await act(async () => root.render(<ChartTile tile={{ instrument: option, timeframe: "1m", configs: [] }} index={0}
    now={now} active trading={trading} tradingRows={[]} onData={jest.fn()} onActivate={jest.fn()} />));
  await act(async () => host.querySelector('[aria-label="ASTRA Live"]').click());
  await act(async () => host.querySelector("[data-live]").click());
  const card = host.querySelector('[aria-label="ASTRA signal details"]');
  for (const text of ["Observation only", "Recovered history", "Tick bids · 2", "Last ₹116.00", "Peak ₹116.00",
    "Low ₹102.00", "MFE 13.00 pts", "MAE 1.00 pts", "₹103.10", "Quote 10:27:19.880 IST", "No fills assumed."])
    expect(card.textContent).toContain(text);
  expect(card.textContent).not.toMatch(/Sampled bids|Entry filled|Simulation only/);
  expect([...card.querySelectorAll("a")].map(a => a.getAttribute("href"))).toEqual([
    liveChartUrl(event, "spot"), liveJournalUrl(event)]);
  expect(mockCanvas.mock.lastCall[0].guideModel.trail).toBe(103.1);
  expect(apiClient.post).not.toHaveBeenCalled();
  for (const action of [trading.requestChange, trading.prepare, trading.confirm]) expect(action).not.toHaveBeenCalled();
});

test("a pinned marker gets its trail between polls, keeps evidence on disconnect and closes with its tile", async () => {
  const original = window.EventSource;
  const stream = { close: jest.fn() };
  window.EventSource = jest.fn(() => stream);
  jest.useFakeTimers();
  jest.setSystemTime(now);
  try {
    apiClient.get.mockResolvedValueOnce({ data: { ...data, events: [confirmed], tick_updates: {} } });
    await act(async () => root.render(<ChartTile tile={{ instrument: option, timeframe: "1m", configs: [] }} index={0}
      now={now} active trading={{}} tradingRows={[]} onData={jest.fn()} onActivate={jest.fn()} />));
    const toggle = host.querySelector('[aria-label="ASTRA Live"]');
    await act(async () => toggle.click());
    await act(async () => host.querySelector("[data-live]").click());
    const card = host.querySelector('[aria-label="ASTRA signal details"]');
    expect(card.textContent).toContain("At signal time");
    const frame = { ...params, as_of_ms: now + 25,
      tick_updates: { [event.id]: { ...tick, through_ms: now + 10, last_bid: 115.5, samples: 3 } } };
    act(() => {
      jest.advanceTimersByTime(30);
      stream.onmessage({ data: JSON.stringify(frame) });
      jest.advanceTimersByTime(200);
    });
    expect(card.textContent).toContain("Last ₹115.50");
    expect(card.textContent).toContain("Peak ₹116.00");
    expect(card.textContent).toContain("Trail raised");
    expect(mockCanvas.mock.lastCall[0].guideModel.trail).toBe(103.1);
    expect(mockCanvas.mock.lastCall[0].liveSignals[0].event).toBe(confirmed);
    act(() => { window.dispatchEvent(new Event("offline")); });
    expect(card.textContent).toContain("Bid stream interrupted");
    expect(card.textContent).toContain("Last ₹115.50");
    await act(async () => toggle.click());
    expect(host.querySelector('[aria-label="ASTRA signal details"]')).toBeNull();
    expect(stream.close).toHaveBeenCalledTimes(1);
    expect(apiClient.get).toHaveBeenCalledTimes(1);
    expect(apiClient.post).not.toHaveBeenCalled();
  } finally {
    jest.useRealTimers();
    if (original === undefined) delete window.EventSource;
    else window.EventSource = original;
  }
});

const open = async (view = "option", mutate) => {
  const query = new URL(liveChartUrl(event, view), "https://astra.invalid").searchParams;
  mutate?.(query);
  await act(async () => root.render(<AstraReceiptChart query={query} />));
};
test.each([["S6", "fixed_cash_v1", "Fixed NSE cash"], ["S6", "daily_cash_v1", "Daily NSE cash"],
  ["S2", "preopen_cycle_v1", "Prior days + WS"]])(
  "%s receipt charts preserve the variant and exact dated BSE option", async (strategy, variant, label) => {
    const row = { ...event, strategy, variant };
    apiClient.get.mockResolvedValueOnce({ data: { ...data, events: [row] } });
    await open();
    expect(host.textContent).toContain("Study · " + label);
    expect(mockCanvas.mock.lastCall[0].liveSignals[0].event).toEqual(row);
    expect(apiClient.post).not.toHaveBeenCalled();
  });
test.each(["spot", "option"])("journal %s link resolves the exact ID and strips later bars", async view => {
  const isOption = view === "option";
  const instrument = isOption ? option : index;
  apiClient.get.mockResolvedValueOnce({ data }).mockResolvedValueOnce({ data: { ...history, instrument } });
  await open(view);
  expect(apiClient.get).toHaveBeenCalledTimes(2);
  expect(apiClient.get.mock.calls[0][1].params).toEqual({ ...params, as_of_ms: event.decision_ms });
  expect(apiClient.get.mock.calls[1][1].params).toEqual({ instrument_key: instrument.instrument_key, timeframe: "1m", at: start / 1000 });
  expect(mockCanvas.mock.lastCall[0]).toMatchObject({ tradingDisabled: true, replaying: true, bars: mockBars.slice(0, 2),
    liveSignals: [{ time: start / 1000, price: isOption ? event.premium : event.spot, event }] });
  expect(apiClient.post).not.toHaveBeenCalled();
});
test.each([{ instrument: { ...option, expiry: "2026-12-24" } }, { bars: [mockBars[0], mockBars[2]] }])(
  "missing or mismatched history keeps the receipt without painting a substitute", async patch => {
    apiClient.get.mockResolvedValueOnce({ data }).mockResolvedValueOnce({ data: { ...history, ...patch } });
    await open();
    expect(mockCanvas).not.toHaveBeenCalled();
    expect(host.textContent).toContain("Retry history");
    expect(host.textContent).toContain(event.id);
  });
test("invalid dates or ambiguous duplicate IDs never load history", async () => {
  await open("option", query => query.append("astra", "other"));
  await open("option", query => query.set("session", "2026-12-10"));
  expect(apiClient.get).not.toHaveBeenCalled();
  await open("option", query => query.set("astra", "unmatched"));
  expect(apiClient.get).toHaveBeenCalledTimes(1);
  expect(mockCanvas).not.toHaveBeenCalled();
});
