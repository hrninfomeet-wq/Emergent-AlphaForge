import { act } from "react";
import { createRoot } from "react-dom/client";
import { apiClient } from "./api";
import { liveChartUrl, liveJournalUrl, matchesAstra, preferences, useAstraLive, validLive } from "./astraLive";
import AstraAlerts, { newSignals } from "../components/AstraAlerts";
import { toast } from "sonner";

jest.mock("./api", () => ({ apiClient: { get: jest.fn() } }));
jest.mock("./chartStreamBase", () => ({ chartStreamBase: "/market/api" }));
jest.mock("sonner", () => ({ toast: jest.fn() }));
jest.mock("react-router-dom", () => ({ useNavigate: jest.fn() }), { virtual: true });

const query = { symbol: "SENSEX", session: "2026-12-23" };
const stamp = Date.parse(query.session + "T10:27:10.053+05:30");
const id = "s5-current-close-v2:SENSEX:2026-12-23:627:PE:signal";
const signal = { ...query, strategy: "S5", mode: "strict", kind: "signal", id, signal_id: id,
  decision_ms: stamp, reason: "CLOSE_AT_OR_ABOVE_150_PERCENT", strike: 82400, spot: 82382.54,
  premium: 296, side: "PE", expiry: "2026-12-24", contract_key: "BSE_FO|825285|2026-12-24",
  instrument_key: "BSE_FO|825285" };
const data = { ...query, status: "ENABLED", events: [signal], as_of_ms: stamp, expiry: signal.expiry, decisions: [] };
const fixed = { ...signal, strategy: "S6", mode: "local_ws_v1", variant: "fixed_cash_v1", id: "cash", signal_id: "cash" };
const daily = { ...fixed, variant: "daily_cash_v1", id: "daily", signal_id: "daily" };
const prior = { ...fixed, strategy: "S2", variant: "preopen_cycle_v1", id: "prior", signal_id: "prior" };

test("only SENSEX supports fixed cash, with a BSE contract even on a non-expiry session", () => {
  const check = (row, scope = query) => validLive({ ...data, ...scope, events: [row], decisions: [row] }, scope);
  const nifty = { ...query, symbol: "NIFTY" };
  const contract = { symbol: "NIFTY", instrument_key: "NSE_FO|15", contract_key: "NSE_FO|15|" + signal.expiry };
  expect(check(fixed)).toBe(true);
  expect(check({ ...fixed, ...contract }, nifty)).toBe(false);
  expect(check({ ...fixed, ...contract, symbol: "SENSEX" })).toBe(false);
  expect(check(daily)).toBe(true);
  expect(check({ ...daily, ...contract }, nifty)).toBe(true);
  expect(check({ ...daily, symbol: "NIFTY" }, nifty)).toBe(false);
  expect(check({ ...daily, ...contract, symbol: "SENSEX" })).toBe(false);
  expect(check({ ...prior, ...contract }, nifty)).toBe(true);
  expect(check(prior)).toBe(true);
  expect(check({ ...prior, variant: undefined })).toBe(true);
  expect(validLive({ ...data, events: [signal, fixed, prior], decisions: [fixed, prior] }, query)).toBe(true);
  for (const row of [{ ...fixed, variant: undefined }, { ...fixed, variant: null }, { ...prior, variant: "other" },
    { ...fixed, symbol: "NIFTY" },
    { ...daily, strategy: "S2" }, { ...daily, mode: "strict" },
    { ...prior, variant: fixed.variant }, { ...fixed, variant: prior.variant }, { ...fixed, mode: "strict" },
    { ...prior, mode: "strict" }, ...["S1", "S3", "S4", "S5"].map(strategy => ({ ...prior, strategy }))]) {
    expect(validLive({ ...data, decisions: [row] }, query)).toBe(false);
    expect(validLive({ ...data, events: [row] }, query)).toBe(false);
  }
});

test("mid-session variant arrivals announce the observation source once and retain the exact ID", async () => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.useFakeTimers();
  jest.setSystemTime(stamp);
  const root = createRoot(document.createElement("div"));
  const key = "alphaforge.astra.live.v1";
  localStorage.setItem(key, JSON.stringify({ alerts: true, symbols: ["SENSEX"] }));
  try {
    apiClient.get.mockResolvedValueOnce({ data }).mockResolvedValue({ data: { ...data, events: [signal, fixed, prior, daily] } });
    await act(async () => root.render(<AstraAlerts />));
    expect(toast).not.toHaveBeenCalled();
    await act(async () => jest.advanceTimersByTime(5000));
    await act(async () => jest.advanceTimersByTime(5000));
    expect(toast).toHaveBeenCalledTimes(3);
    for (const [row, label] of [[fixed, "Fixed NSE cash"], [prior, "Prior days + WS"], [daily, "Daily NSE cash"]]) {
      expect(toast).toHaveBeenCalledWith(expect.stringContaining(row.strategy), expect.objectContaining({
        id: row.id, description: expect.stringContaining("Study · " + label + " · Observation only"),
      }));
    }
  } finally {
    act(() => root.unmount());
    localStorage.removeItem(key);
    jest.useRealTimers();
    delete global.IS_REACT_ACT_ENVIRONMENT;
  }
});

test("one exact dated ID, no forward cursor and no duplicate, mismatched or cross-mode rows", () => {
  expect(validLive(data, query)).toBe(true);
  expect(validLive(data, { ...query, as_of_ms: stamp - 1 })).toBe(false);
  expect(validLive({ ...data, events: [signal, signal] }, query)).toBe(false);
  for (const change of [{ instrument_key: "NSE_FO|825285" }, { decision_ms: stamp + 1 },
    { side: "XX" }, { signal_id: null }, { expiry: "2026-12-31" }, { mode: "local_ws_v1" }, { premium: 0 }]) {
    expect(validLive({ ...data, events: [{ ...signal, ...change }] }, query)).toBe(false);
  }
  const link = url => new URL(url, "https://offline.invalid").searchParams;
  expect(link(liveJournalUrl(signal)).get("live")).toBe(id);
  for (const view of ["option", "spot"]) {
    const chart = link(liveChartUrl(signal, view));
    expect(chart.get("astra")).toBe(id);
    expect(chart.get("as_of_ms")).toBe(String(stamp));
  }
});

test("alerts are opt-in, scoped, fresh, once per signal and independent of display filters", () => {
  const on = preferences({ alerts: true, strategies: [], alertStrategies: ["S5", "unknown"] });
  expect(matchesAstra(signal, on)).toBe(false);
  expect(on.alertStrategies).toEqual(["S5"]);
  for (const partial of [{ alerts: false }, { symbols: ["NIFTY"] }, { direction: "CE" },
    { mode: "local_ws_v1" }, { alertStrategies: ["S1"] }]) {
    const seen = new Set();
    expect(newSignals([signal], { ...on, ...partial }, seen, stamp)).toHaveLength(0);
    expect(newSignals([signal], on, seen, stamp)).toHaveLength(0);
  }
  expect(preferences().alerts).toBe(false);
  expect(newSignals([{ ...signal, kind: "setup" }], on, new Set(), stamp)).toHaveLength(0);
  for (const now of [stamp - 1, stamp + 60001]) expect(newSignals([signal], on, new Set(), now)).toHaveLength(0);
  const seen = new Set();
  expect(newSignals([signal, signal], on, seen, stamp + 60000)).toEqual([signal]);
  expect(newSignals([signal], on, seen, stamp + 60000)).toHaveLength(0);
});

test("two subscribers share one live request, show failures, cancel and pin history without polling", async () => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.useFakeTimers();
  jest.setSystemTime(stamp);
  const root = createRoot(document.createElement("div"));
  let latest;
  function Probe({ enabled, cursor }) {
    latest = useAstraLive({ ...query, as_of_ms: cursor }, enabled);
    return null;
  }
  try {
    apiClient.get.mockResolvedValue({ data });
    await act(async () => root.render(<Probe />));
    expect(apiClient.get).not.toHaveBeenCalled();
    await act(async () => root.render(<><Probe enabled /><Probe enabled /></>));
    expect(apiClient.get).toHaveBeenCalledTimes(1);
    const [url, request] = apiClient.get.mock.calls[0];
    expect(url).toBe("/option-engine/lab/signals");
    expect(request.params).toEqual(query);
    expect(latest.data).toBe(data);
    apiClient.get.mockRejectedValueOnce(new Error("offline"));
    await act(async () => jest.advanceTimersByTime(5000));
    expect(latest.error).toMatch(/stale/);
    expect(latest.data).toBe(data);
    await act(async () => jest.advanceTimersByTime(4000));
    expect(latest.error).toBe("");
    await act(async () => root.render(<Probe enabled cursor={stamp} />));
    expect(request.signal.aborted).toBe(true);
    expect(apiClient.get).toHaveBeenCalledTimes(4);
    await act(async () => jest.advanceTimersByTime(90000));
    expect(apiClient.get).toHaveBeenCalledTimes(4);
  } finally {
    act(() => root.unmount());
    jest.useRealTimers();
    delete global.IS_REACT_ACT_ENVIRONMENT;
  }
});

describe("read-only bid stream", () => {
  const original = window.EventSource;
  const http = { ...data, tick_updates: {} };
  const snapshot = delta => ({ ...query, as_of_ms: stamp + delta, tick_updates: { [id]: { samples: delta } } });
  const streams = [];
  let root, chart, journal;
  function Probe({ ticks = true, scope = query }) {
    const value = useAstraLive(scope, true, ticks);
    if (ticks) chart = value;
    else journal = value;
    return null;
  }
  const advance = ms => act(async () => { jest.advanceTimersByTime(ms); });
  const send = (frame, source = streams[0]) => source.onmessage({ data: JSON.stringify(frame) });
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    jest.useFakeTimers();
    jest.setSystemTime(stamp + 1000);
    streams.length = 0;
    window.EventSource = jest.fn(url => {
      const channel = { url, close: jest.fn() };
      streams.push(channel);
      return channel;
    });
    root = createRoot(document.createElement("div"));
    apiClient.get.mockResolvedValue({ data: http });
  });
  afterEach(() => {
    act(() => root.unmount());
    jest.useRealTimers();
    if (original === undefined) delete window.EventSource;
    else window.EventSource = original;
    delete global.IS_REACT_ACT_ENVIRONMENT;
  });

  test("two tiles share a connection, coalesce bursts and leave journal reads and identity alone", async () => {
    await act(async () => root.render(<><Probe ticks={false} /><Probe /><Probe /></>));
    expect(apiClient.get).toHaveBeenCalledTimes(1);
    expect(streams.map(s => s.url)).toEqual(["/market/api/option-engine/lab/tick-stream?symbol=SENSEX&session=2026-12-23"]);
    const initial = journal;
    send(snapshot(10));
    send(snapshot(20));
    send(snapshot(15));
    expect(chart.tickFrame).toBeFalsy();
    await advance(200);
    expect(chart.tickFrame).toEqual(snapshot(20));
    expect(chart.data).toBe(http);
    expect(journal).toBe(initial);
    streams[0].onmessage({ data: "{" });
    for (const patch of [{ symbol: "NIFTY" }, { session: "2026-12-24" }, { as_of_ms: stamp + 10000 },
      { tick_updates: null }, { tick_updates: [] }, { as_of_ms: stamp + 19 }]) send({ ...snapshot(30), ...patch });
    await advance(200);
    expect(chart.tickFrame).toEqual(snapshot(20));
    // A late HTTP response must not roll the tick view back or advance the original receipt.
    apiClient.get.mockResolvedValueOnce({ data: { ...http, ...snapshot(19) } });
    await act(async () => chart.refresh());
    expect(chart.tickFrame).toEqual(snapshot(20));
    expect(chart.data.as_of_ms).toBe(stamp + 19);
    send(snapshot(25));
    apiClient.get.mockResolvedValueOnce({ data: { ...http, ...snapshot(35) } });
    await act(async () => chart.refresh());
    await advance(200);
    expect(chart.tickFrame).toBeFalsy();
    expect(chart.data.tick_updates).toEqual(snapshot(35).tick_updates);
    await act(async () => root.render(<><Probe ticks={false} /><Probe /></>));
    expect(streams[0].close).not.toHaveBeenCalled();
    await act(async () => root.render(<><Probe ticks={false} /></>));
    expect(streams[0].close).toHaveBeenCalledTimes(1);
    expect(journal.data.as_of_ms).toBe(stamp + 35);
  });

  test("disconnect keeps the last observation, HTTP retries normally and old sockets cannot publish", async () => {
    await act(async () => root.render(<Probe />));
    send(snapshot(10));
    await advance(200);
    act(() => streams[0].onerror());
    expect(chart.tickDelayed).toBe(true);
    expect(chart.error).toBe("");
    expect(streams).toHaveLength(1);
    send(snapshot(20));
    await advance(200);
    expect(chart.tickDelayed).toBe(false);
    apiClient.get.mockRejectedValueOnce(new Error("offline"));
    await act(async () => chart.refresh());
    expect(chart.error).toMatch(/stale/);
    act(() => { window.dispatchEvent(new Event("offline")); });
    expect(streams[0].close).toHaveBeenCalledTimes(1);
    expect(chart.tickFrame).toEqual(snapshot(20));
    await act(async () => { window.dispatchEvent(new Event("online")); });
    expect(streams).toHaveLength(2);
    send(snapshot(50), streams[0]);
    send(snapshot(40), streams[1]);
    await advance(200);
    expect(chart.tickFrame).toEqual(snapshot(40));
    expect(chart.tickDelayed).toBe(false);
    expect(chart.error).toBe("");
    send(snapshot(60), streams[1]);
    await act(async () => root.render(<Probe scope={{ ...query, as_of_ms: stamp }} />));
    await advance(5000);
    expect(streams[1].close).toHaveBeenCalledTimes(1);
    expect(chart.tickFrame).toBeFalsy();
    expect(streams).toHaveLength(2);
    expect(chart.data).toBe(http);
  });

  test("conserves chart connections until confirmation and releases them after tracking ends", async () => {
    apiClient.get.mockResolvedValueOnce({ data: { ...http, events: [] } });
    await act(async () => root.render(<Probe />));
    expect(streams).toHaveLength(0);
    await act(async () => chart.refresh());
    expect(streams).toHaveLength(1);
    apiClient.get.mockResolvedValueOnce({ data: { ...http, tick_updates: { [id]: { active: false } } } });
    await act(async () => chart.refresh());
    expect(streams[0].close).toHaveBeenCalled();
  });

  test("no socket for ordinary journal, disabled, old, historical or non-current session reads", async () => {
    await act(async () => root.render(<Probe ticks={false} />));
    apiClient.get.mockResolvedValueOnce({ data }).mockResolvedValueOnce({ data: { ...http, status: "DISABLED" } });
    await act(async () => root.render(<Probe key="old" />));
    await act(async () => chart.refresh());
    await act(async () => root.render(<Probe scope={{ ...query, as_of_ms: stamp }} />));
    jest.setSystemTime(stamp + 86400000);
    await act(async () => root.render(<Probe />));
    expect(streams).toHaveLength(0);
  });

  test("a closed stream waits for a valid HTTP read, and turning off tracking cancels pending deliveries", async () => {
    await act(async () => root.render(<Probe />));
    const initial = chart;
    send({ ...snapshot(5), tick_updates: {} });
    await advance(200);
    expect(chart).toBe(initial);
    streams[0].readyState = 2;
    act(() => streams[0].onerror());
    expect(streams[0].close).toHaveBeenCalledTimes(1);
    apiClient.get.mockRejectedValueOnce(new Error("Network unavailable"));
    await act(async () => chart.refresh());
    expect(streams).toHaveLength(1);
    expect(chart.tickDelayed).toBe(true);
    await act(async () => chart.refresh());
    expect(streams).toHaveLength(2);
    act(() => streams[1].onopen());
    expect(chart.tickDelayed).toBe(false);
    send(snapshot(50), streams[1]);
    apiClient.get.mockResolvedValueOnce({ data });
    await act(async () => chart.refresh());
    await advance(200);
    expect(streams[1].close).toHaveBeenCalledTimes(1);
    expect(chart.tickFrame).toBeNull();
    expect(chart.data).toBe(data);
  });
});
