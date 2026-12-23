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
