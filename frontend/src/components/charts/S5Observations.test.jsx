import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { apiClient } from "../../lib/api";
import { instrumentIdentity } from "../../lib/chartModel";
import { INDEX_SHORTCUTS } from "./chartPresentation";
import { s5Subject, s5View, s5Window } from "./S5Observations";
import ChartTile from "./ChartTile";

jest.mock("../../lib/api", () => ({ apiClient: { get: jest.fn(), post: jest.fn() } }));
jest.mock("./useChartData", () => instrument => ({ instrument, bars: mockBars, positions: [], warnings: [] }));
jest.mock("./useChartAnalysis", () => ({ __esModule: true, ...jest.requireActual("./useChartAnalysis"),
  default: () => ({ strategyIds: [] }) }));
jest.mock("./useBarReplay", () => () => mockReplay);
// Keep the existing chart journal's independent stream out of the S5 GET assertions.
jest.mock("./OptionSignalJournal", () => ({ useOptionSignalJournal: () => ({ items: [] }), CompactResearchState: () => null }));
jest.mock("./ChartCanvas", () => ({ s5Signals, onSelectS5 }) => <div>
  {s5Signals?.length > 1 && <button type="button" data-test="shared"
    onClick={() => onSelectS5(s5Signals.map(row => row.event.id))}>Shared</button>}
  {s5Signals?.map(({ event }) => <button key={event.id} type="button" data-test="s5"
    onClick={() => onSelectS5(event.id)}>{event.side}</button>)}
</div>);

const session = "2026-12-17";
const start = Date.parse(session + "T10:05:00+05:30");
const now = start + 70000;
const mockBars = [{ time: start / 1000 - 60 }, { time: start / 1000 }];
const index = INDEX_SHORTCUTS[2];
const option = { kind: "option", instrument_key: "BSE_FO|456", underlying_key: index.instrument_key,
  expiry: session, strike: 84000, option_type: "CE" };
const subject = (instrument, timeframe = "1m") => s5Subject(instrument, instrumentIdentity(instrument), timeframe);
const params = { symbol: "SENSEX", session };
const legacy = "s5-dte0-close-v1";
const receipt = { ...params, strategy: "S5", id: "s5-dte0-close-v1:SENSEX:2026-12-17:605:CE:signal", kind: "signal", reason: "trigger_crossed",
  decision_ms: start, bar_ms: start - 60000, dte: 0, side: "CE", expiry: session, strike: option.strike,
  instrument_key: option.instrument_key, spot: 84001, premium: 105, base: 74, trigger: 103 };
const snapshot = { ...params, version: legacy, mode: "observation", enabled: true, through_ms: start, events: [receipt] };
const v2 = "s5-current-close-v2";
const onExpiry = { ...snapshot, version: v2, expiry: session, dte: 0,
  events: [{ ...receipt, id: "s5-current-close-v2:SENSEX:2026-12-17:605:CE:signal" }] };
const prior = "2026-12-15";
const priorStart = Date.parse(prior + "T10:05:00+05:30");
const currentReceipt = { ...receipt, id: "s5-current-close-v2:SENSEX:2026-12-15:605:CE:signal",
  session: prior, decision_ms: priorStart, bar_ms: priorStart - 60000,
  dte: 2, evidence: { coverage: { options: { expected: 2, valid: 2, issues: {} } },
    capture: { requested: 2, received: 2, failed: 0, issues: {} } } };
const current = { ...snapshot, version: v2, session: prior, expiry: session, dte: 2,
  through_ms: priorStart, events: [currentReceipt] };

test("only supported indices and identified option contracts qualify", () => {
  expect(subject(INDEX_SHORTCUTS[0]).symbol).toBe("NIFTY");
  expect(subject(index, "5m").symbol).toBe("SENSEX");
  expect(subject(INDEX_SHORTCUTS[1])).toBeNull();
  expect(subject(index, "15m")).toBeNull();
  expect(subject({ ...option, underlying_key: null })).toBeNull();
  expect(s5Subject(option, instrumentIdentity({ ...option, expiry: "2026-12-24" }), "1m")).toBeNull();
});

test.each(["1m", "5m"])("%s anchors on decision time with the correct series price, once per ID", timeframe => {
  for (const [instrument, price] of [[index, receipt.spot], [option, receipt.premium]]) {
    const target = subject(instrument, timeframe);
    const view = s5View(snapshot, target, params, mockBars, now);
    expect(view.signals).toEqual([{ event: receipt, time: start / 1000, price }]);
    const gap = s5View(snapshot, target, params, [{ time: start / 1000 - (timeframe === "5m" ? 300 : 60) }], now);
    expect(gap.signals).toEqual([]);
    expect(gap.message).toMatch(/missing decision candle/i);
  }
});

test.each([snapshot, onExpiry])("rejects duplicate IDs and mismatched decision clocks for $version", data => {
  const event = data.events[0];
  const view = events => s5View({ ...data, events }, subject(index), params, mockBars, now);
  expect(view([event, { ...event }]).signals).toEqual([]);
  expect(view([event, { ...event, premium: 999 }]).signals).toEqual([]);
  for (const patch of [{ id: event.id.replace(":605:", ":604:") }, { id: event.id.replace(":CE:", ":PE:") },
    { id: event.id.replace("SENSEX", "NIFTY") }, { bar_ms: start - 120000 },
    { evidence: { option: { received_ms: start + 1 } } }, { evidence: { capture: {
      requested: 2, received: 2, failed: 0, issues: {}, sealed_ms: start + 1 } } }]) {
    expect(view([{ ...event, ...patch }]).signals).toEqual([]);
  }
});

test("legacy DTE0 rejects recycled keys, wrong side, missing prices, non-DTE0 and future receipts", () => {
  const mismatches = [{ strike: 83900 }, { side: "PE" }, { expiry: "2026-12-24" }, { instrument_key: "BSE_FO|457" },
    { dte: 1 }, { dte: null }, { strategy: "S6" }, { symbol: "NIFTY" }, { session: "2026-12-16" },
    { decision_ms: now + 1 }, { spot: null }, { premium: 0 }];
  for (const patch of mismatches) {
    expect(s5View({ ...snapshot, events: [{ ...receipt, ...patch }] }, subject(option), params, mockBars, now).signals).toEqual([]);
  }
  for (const patch of [{ enabled: false }, { mode: "live" }, { symbol: "NIFTY" }, { session: "2026-12-16" }]) {
    expect(s5View({ ...snapshot, ...patch }, subject(index), params, mockBars, now).signals).toBeUndefined();
  }
});

test("the selected session is in IST and date jumps stop before the next candle", () => {
  const live = { mode: "live" };
  expect(s5Window(subject(index), Date.parse("2026-12-16T19:30:00Z"), live)).toEqual(params);
  expect(s5Window(subject(index), now + 86400000, live, mockBars[1])).toEqual({ ...params, as_of_ms: start + 59999 });
  expect(s5Window(subject(index), start + 1000, live, mockBars[1])).toBeNull();
  expect(s5Window(subject(index), now, { mode: "picking" })).toBeNull();
  expect(s5View(snapshot, subject(index), { ...params, as_of_ms: start - 1 }, mockBars, now).signals).toBeUndefined();
});

test("an index rejects a receipt with an option token from another venue", () => {
  const wrongVenue = { ...receipt, instrument_key: "NSE_FO|456" };
  expect(s5View({ ...snapshot, events: [wrongVenue] }, subject(index), params, mockBars, now).signals).toEqual([]);
});

test.each(["1m", "5m"])("%s uses the recorded current expiry and rejects earlier and later series on DTE2", timeframe => {
  const scope = { ...params, session: prior };
  const bars = [{ time: priorStart / 1000 }];
  const view = instrument => s5View(current, subject(instrument, timeframe), scope, bars, priorStart + 10000);
  expect(view(index).signals[0].price).toBe(receipt.spot);
  expect(view(option).signals[0].price).toBe(receipt.premium);
  for (const patch of [{ expiry: "2026-12-16" }, { expiry: "2026-12-24" }, { option_type: "PE" },
    { instrument_key: "BSE_FO|457" }, { strike: 84100 }]) {
    expect(view({ ...option, ...patch }).signals).toEqual([]);
  }
});

test("v2 requires a real pinned date, exact DTE and a matching contract on opening and signal receipts", () => {
  const day = onExpiry;
  const check = data => s5View(data, subject(index), params, mockBars, now).signals;
  expect(check(day)).toHaveLength(1);
  for (const patch of [{ expiry: undefined }, { expiry: null, dte: null }, { dte: 1 }, { dte: undefined },
    { expiry: "2026-12-16" }, { expiry: "2026-12-24", dte: 0 }, { expiry: "2026-12-32", dte: 1 }]) {
    expect(check({ ...day, ...patch })?.length || 0).toBe(0);
  }
  for (const kind of ["opening", "signal"]) {
    for (const patch of [{ expiry: "2026-12-24" }, { dte: 1 }, { instrument_key: "NSE_FO|1" },
      { bar_ms: start - 86400000 }, { side: "PUT" }, { strike: "84000" }]) {
      const bad = { ...day.events[0], id: day.events[0].id.replace(":signal", ":" + kind), kind, ...patch };
      expect(check({ ...day, events: [bad] })).toEqual([]);
    }
  }
});

let host, root, mockReplay;
const trading = { requestChange: jest.fn(), prepare: jest.fn(), confirm: jest.fn() };
const render = (time = now, instrument = index) => act(async () => {
  root.render(<ChartTile tile={{ instrument, timeframe: "1m", configs: [] }} index={0} now={time}
    active trading={{ ...trading, instant: true, mode: "live" }} tradingRows={[]} onData={jest.fn()} onActivate={jest.fn()} />);
});
const toggle = () => act(async () => { host.querySelector('[aria-label="S5 current expiry observations"]').click(); });
const marker = () => host.querySelector('[data-test="s5"]');
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  root = createRoot(host);
  mockReplay = { mode: "live" };
  apiClient.get.mockResolvedValue({ data: snapshot });
});
afterEach(async () => { await act(async () => root.unmount()); jest.clearAllMocks(); });

test("repeat inspection with a mock Instant Order enabled never calls the trading surface", async () => {
  await render();
  expect(apiClient.get).not.toHaveBeenCalled();
  await toggle();
  await render(now + 1000);
  expect(apiClient.get).toHaveBeenCalledTimes(1);
  expect(apiClient.get).toHaveBeenCalledWith("/option-engine/snapshot", expect.objectContaining({ params }));
  await act(async () => { marker().click(); marker().click(); });
  expect(host.textContent).toContain("trigger crossed");
  expect(host.textContent).toContain("Premium ₹105.00");
  const url = new URL(host.querySelector("a").href);
  expect(url.pathname).toBe("/journal");
  expect(Object.fromEntries(url.searchParams)).toEqual({ lane: "engine", symbol: "SENSEX", session,
    event: receipt.id, as_of_ms: String(start), receipt: "BSE_FO|456|2026-12-17|84000|CE|0|" + start });
  expect(apiClient.post).not.toHaveBeenCalled();
  for (const callback of Object.values(trading)) expect(callback).not.toHaveBeenCalled();
  apiClient.get.mockResolvedValueOnce({ data: { ...snapshot, events: [{ ...receipt,
    id: receipt.id.replace(":signal", ":skip"), kind: "skip", reason: "receipt_gap" }] } });
  await render(now + 60000);
  expect(apiClient.get).toHaveBeenCalledTimes(2);
  expect(marker()).toBeNull();
  expect(host.textContent).toContain("Skipped · receipt gap");
  await toggle();
  await render(now + 120000);
  expect(apiClient.get).toHaveBeenCalledTimes(2);
});

test("a shared index mark requires an explicit leg before linking to an exact current receipt", async () => {
  const put = { ...onExpiry.events[0], side: "PE", instrument_key: "BSE_FO|789",
    id: "s5-current-close-v2:SENSEX:2026-12-17:605:PE:signal" };
  apiClient.get.mockResolvedValueOnce({ data: { ...onExpiry, events: [...onExpiry.events, put] } });
  await render();
  await toggle();
  await act(async () => { host.querySelector('[data-test="shared"]').click(); });
  expect(host.querySelector("a")).toBeNull();
  await act(async () => { [...host.querySelectorAll("button")].find(el => el.textContent === "84000 PE").click(); });
  const link = new URL(host.querySelector("a").href);
  expect(link.searchParams.get("event")).toBe(put.id);
  expect(link.searchParams.get("receipt")).toBe("BSE_FO|789|2026-12-17|84000|PE|0|" + start);
  await render(now, option);
  expect(host.querySelector("a")).toBeNull();
  expect(host.querySelectorAll('[data-test="s5"]')).toHaveLength(1);
  expect(marker().textContent).toBe("CE");
  expect(apiClient.post).not.toHaveBeenCalled();
  for (const callback of Object.values(trading)) expect(callback).not.toHaveBeenCalled();
});

test("a minute refresh keeps the confirmed marker mounted while its request is in flight", async () => {
  await render();
  await toggle();
  const first = marker();
  expect(first).not.toBeNull();
  let finish;
  apiClient.get.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  await render(now + 60000);
  expect(marker()).toBe(first);
  await act(async () => { finish({ data: snapshot }); });
  expect(marker()).toBe(first);
});

test("pending replay and rewind suppress live responses and never request an unbounded snapshot", async () => {
  let resolve;
  apiClient.get.mockReturnValueOnce(new Promise(done => { resolve = done; }));
  await render();
  await toggle();
  const { signal } = apiClient.get.mock.calls[0][1];
  mockReplay = { mode: "replaying", cursor: start / 1000, loading: true };
  await render();
  expect(signal.aborted).toBe(true);
  await act(async () => { resolve({ data: snapshot }); });
  expect(marker()).toBeNull();
  expect(apiClient.get).toHaveBeenCalledTimes(1);
  const frame = clock => ({ cursor: clock / 1000 - 60, clock_ms: clock, bars: mockBars });
  mockReplay = { mode: "replaying", cursor: start / 1000, frame: frame(start + 60000) };
  await render();
  expect(apiClient.get.mock.calls[1][1].params).toEqual({ ...params, as_of_ms: start + 60000 });
  expect(marker()).not.toBeNull();
  await act(async () => { marker().click(); });
  expect(host.querySelector("a").getAttribute("href")).toContain("&as_of_ms=" + (start + 60000));
  mockReplay = { mode: "replaying", cursor: start / 1000 - 120, frame: frame(start - 60000) };
  await render();
  expect(apiClient.get.mock.calls[2][1].params).toEqual({ ...params, as_of_ms: start - 60000 });
  expect(marker()).toBeNull();
});

test("the inspector shows recorded expiry, trading DTE and input availability without an order request", async () => {
  mockReplay = { mode: "replaying", cursor: priorStart / 1000, frame: {
    cursor: priorStart / 1000, clock_ms: priorStart + 60000, bars: [{ time: priorStart / 1000 }] } };
  apiClient.get.mockResolvedValueOnce({ data: current });
  await render(now, option);
  await toggle();
  await act(async () => { marker().click(); });
  expect(host.textContent).toContain("Expiry 2026-12-17 · DTE 2");
  expect(host.textContent).toContain("2 of 2 option bars usable");
  expect(host.textContent).toContain("2 of 2 received");
  expect(host.querySelector("a").getAttribute("href")).toContain("session=2026-12-15");
  expect(new URL(host.querySelector("a").href).searchParams.get("event")).toBe(currentReceipt.id);
  expect(host.querySelector("a").getAttribute("href")).toContain("&as_of_ms=" + (priorStart + 60000));
  expect(apiClient.post).not.toHaveBeenCalled();
  for (const callback of Object.values(trading)) expect(callback).not.toHaveBeenCalled();
});

test("a later option pane on expiry day stays empty even when the key is recycled", async () => {
  apiClient.get.mockResolvedValueOnce({ data: onExpiry });
  await render(now, { ...option, expiry: "2026-12-24" });
  await toggle();
  expect(apiClient.get).toHaveBeenCalledTimes(1);
  expect(host.textContent).toContain("outside the recorded current expiry");
  expect(marker()).toBeNull();
});

test("expired contracts avoid a request and a disabled engine shows a reason without markers", async () => {
  await render(now, { ...option, expiry: "2026-12-10" });
  await toggle();
  expect(apiClient.get).not.toHaveBeenCalled();
  expect(host.textContent).toContain("expired before");
  apiClient.get.mockResolvedValueOnce({ data: { ...snapshot, enabled: false } });
  await render(now, option);
  expect(host.textContent).toContain("Engine disabled");
  expect(marker()).toBeNull();
});
