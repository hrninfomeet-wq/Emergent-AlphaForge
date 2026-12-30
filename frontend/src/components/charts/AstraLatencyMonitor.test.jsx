import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { apiClient } from "../../lib/api";
import AstraLatencyMonitor from "./AstraLatencyMonitor";

jest.mock("../../lib/api", () => ({ apiClient: { get: jest.fn(), post: jest.fn() } }));
jest.mock("../../lib/chartStreamBase", () => ({ chartStreamBase: "/api" }));
jest.mock("./ChartCanvas", () => function Canvas({ liveLatency, liveSignals, bars, positions, tradingDisabled }) {
  return <div data-plot={liveLatency.source} data-contract={liveLatency.contract} data-points={bars.length}
    data-trading={!tradingDisabled} data-positions={positions.length}>{liveSignals.map(r => r.event.id).join(",")}</div>;
});

const session = "2026-12-22", start = Date.parse(session + "T11:36:00+05:30");
const instruments = { NIFTY: "NSE_INDEX|Nifty 50", SENSEX: "BSE_INDEX|SENSEX" };
const key = symbol => symbol === "NIFTY" ? "NSE_FO|145" : "BSE_FO|345";
const event = symbol => ({ symbol, session, id: symbol + "-signal", signal_id: symbol + "-signal",
  strategy: "S5", kind: "signal", mode: "strict", side: "CE", instrument_key: key(symbol),
  expiry: session, contract_key: key(symbol) + "|" + session, strike: symbol === "NIFTY" ? 25000 : 82400,
  decision_ms: start + 10000, spot: symbol === "NIFTY" ? 25015 : 82420, premium: 147, reason: "OBSERVATION_ONLY" });
const bar = { time: start / 1000, open: 142, high: 151, low: 138, close: 147 };
const feed = (symbol, events = [event(symbol)]) => ({ symbol, session, events, expiry: session,
  status: "ENABLED", decisions: [], as_of_ms: Date.now() });
const response = ({ symbol, instrument_key }) => ({ instrument_key, timeframe: "1m", bars: [bar],
  as_of_ms: Date.now(), ...(instrument_key === instruments[symbol] ? {} : { expiry: session, side: "CE", strike: event(symbol).strike }) });
const monitor = "/option-engine/lab/monitor-bars", signals = "/option-engine/lab/signals";

let root, host;
const pane = (symbol, kind) => host.querySelector('[data-symbol="' + symbol + '"][data-pane="' + kind + '"]');
const mount = () => act(async () => root.render(<AstraLatencyMonitor />));
const advance = ms => act(async () => { jest.advanceTimersByTime(ms); });
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.useFakeTimers();
  jest.setSystemTime(start + 15000);
  host = document.createElement("div");
  root = createRoot(host);
  apiClient.get.mockImplementation(async (url, { params }) => ({
    data: url === signals ? feed(params.symbol) : response(params),
  }));
});
afterEach(async () => {
  await act(async () => root.unmount());
  expect(apiClient.get.mock.calls.every(([url]) => [monitor, signals].includes(url))).toBe(true);
  expect(apiClient.post).not.toHaveBeenCalled();
  jest.restoreAllMocks();
  jest.resetAllMocks();
  jest.useRealTimers();
});

test("the four monitor panes use isolated exact live scopes and poll passive bars only while visible", async () => {
  const hidden = jest.spyOn(document, "hidden", "get").mockReturnValue(false);
  const storage = jest.spyOn(Storage.prototype, "setItem");
  await mount();
  expect(host.querySelectorAll('[data-plot="monitor"]')).toHaveLength(4);
  expect(host.querySelectorAll('[data-trading="false"][data-positions="0"]')).toHaveLength(4);
  for (const symbol of Object.keys(instruments)) {
    expect(pane(symbol, "index").dataset.instrument).toBe(instruments[symbol]);
    expect(pane(symbol, "option").dataset.contract).toBe(event(symbol).contract_key);
    for (const kind of ["index", "option"]) expect(pane(symbol, kind).textContent).toContain(event(symbol).id);
  }
  const polls = () => apiClient.get.mock.calls.filter(([url]) => url === monitor);
  expect(polls()).toHaveLength(4);
  await advance(2000);
  expect(polls()).toHaveLength(8);
  hidden.mockReturnValue(true);
  await act(async () => document.dispatchEvent(new Event("visibilitychange")));
  expect(polls().every(([, options]) => options.signal.aborted)).toBe(true);
  await advance(8000);
  expect(polls()).toHaveLength(8);
  expect(storage).not.toHaveBeenCalled();
});

test("no pin before a real option and no chart substitution on wrong strike, old bars or later timestamps", async () => {
  apiClient.get.mockImplementation(async (url, { params }) => {
    if (url === signals) return { data: feed(params.symbol, params.symbol === "NIFTY" ? [] : [event(params.symbol)]) };
    const data = response(params);
    if (data.side) data.strike += 100;
    else data.bars = [{ ...bar, time: bar.time - 86400 }, { ...bar, time: bar.time + 60 }];
    return { data };
  });
  await mount();
  expect(pane("NIFTY", "option").dataset.status).toBe("unselected");
  expect(pane("SENSEX", "option").dataset.status).toBe("unavailable");
  for (const plot of host.querySelectorAll("[data-plot]")) {
    expect(plot.dataset.points).toBe("0");
    expect(plot.textContent).toBe("");
  }
});

test("a sealed early observation prewarms its exact option even if the index candle is delayed", async () => {
  apiClient.get.mockImplementation(async (url, { params }) => {
    const { symbol, instrument_key } = params;
    if (url === signals) return { data: { ...feed(symbol, []), early_events: [
      { ...event(symbol), id: "minute-" + symbol, kind: "early", strategy: "S2", signal_id: null,
        observation_only: true, closed_minute_ms: start, valid_until_ms: start + 80000,
        reason: "VWAP_RECLAIM", details: { trigger: 145 } },
    ] } };
    const data = response(params);
    if (instrument_key === instruments[symbol]) data.bars = [{ ...bar, time: bar.time - 60 }];
    return { data };
  });
  await mount();
  expect(pane("SENSEX", "index").dataset.status).toBe("bar delayed");
  expect(pane("SENSEX", "index").dataset.events).toBe("0");
  expect(pane("SENSEX", "option").dataset.events).toBe("1");
  expect(pane("SENSEX", "option").textContent).toContain("minute-SENSEX");
});
