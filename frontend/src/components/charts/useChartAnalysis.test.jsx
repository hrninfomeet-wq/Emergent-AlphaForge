import React, { act } from "react";
import { createRoot } from "react-dom/client";
import useChartAnalysis from "./useChartAnalysis";
import { chartAnalysisApi as api } from "../../lib/chartAnalysisApi";
import { defaultAnalysisSettings } from "../../lib/chartAnalysisSettings";
jest.mock("../../lib/chartAnalysisApi", () => ({ chartAnalysisApi: { catalog: jest.fn(), observe: jest.fn(), results: jest.fn() } }));
const nifty = { instrument_key: "NSE_INDEX|Nifty 50", symbol: "NIFTY", kind: "index" };
const sensex = { instrument_key: "BSE_INDEX|SENSEX", symbol: "SENSEX", kind: "index" };
const instruments = [nifty, sensex];
const catalog = (key, timeframe) => ({ instrument: instruments.find(item => item.instrument_key === key), timeframe,
  overlays: [], strategies: [{ id: "fib", available: true }, { id: "flow", available: true }, { id: "unavailable", available: false }] });
const response = (key, timeframe, options) => ({ ...catalog(key, timeframe), as_of_ms: Date.now(), closed_through: 60,
  overlays: {}, warnings: [], strategies: options.strategyIds.map(id => ({ id, signals: [] })) });
const results = (key, ids, { before }) => ({ instrument_key: key, as_of_ms: Date.now(), records: [],
  active: [], summary: [], next_cursor: before ? null : "older" });
function deferred() { let resolve; const promise = new Promise(done => { resolve = done; }); return { resolve, promise }; }
let root, host, state;
function Harness({ settings, instrument, tf }) { state = useChartAnalysis(instrument, tf, settings); return null; }
const render = (patch = {}, instrument = nifty, tf = "1m") => act(async () => root.render(
  <Harness settings={{ ...defaultAnalysisSettings(), ...patch }} instrument={instrument} tf={tf} />));
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true; jest.useFakeTimers(); jest.resetAllMocks();
  Object.defineProperty(document, "hidden", { configurable: true, value: false });
  api.catalog.mockImplementation(async (...args) => catalog(...args)); api.observe.mockImplementation(async (...args) => response(...args));
  api.results.mockImplementation(async (...args) => results(...args));
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); jest.useRealTimers(); });
test("all-off defaults load only the catalogue; a timeout automatically recovers on the same chart", async () => {
  api.catalog.mockRejectedValueOnce(Error("timeout")); await render(); expect(state.catalogError).toMatch(/Retrying/);
  await act(async () => jest.advanceTimersByTime(2000));
  expect(state.catalogError).toBe(""); expect(state.catalog.strategies).toHaveLength(3);
  await act(async () => jest.advanceTimersByTime(30000));
  expect(api.catalog).toHaveBeenCalledTimes(2); expect(api.observe).not.toHaveBeenCalled(); expect(api.results).not.toHaveBeenCalled();
});
test("5m selection batches both eligible strategies, skips unsupported ids, and pages the durable ledger", async () => {
  await render({ strategyIds: ["flow", "unavailable", "fib"] }, sensex, "5m");
  expect(api.observe).toHaveBeenCalledTimes(1);
  expect(api.observe.mock.calls[0].slice(0,3)).toEqual([sensex.instrument_key, "5m", { strategyIds: ["fib","flow"], forecast:false }]);
  expect(state.data.strategies.map(row => row.id)).toEqual(["fib","flow"]);
  await act(async () => state.ledger.nextPage()); expect(api.results.mock.lastCall[2].before).toBe("older");
  expect(state.ledger.hasPrevious).toBe(true); expect(state.ledger.hasNext).toBe(false);
  await act(async () => state.ledger.previousPage()); expect(api.results.mock.lastCall[2].before).toBeNull();
});
test("instrument switches abort pending results and ignore late replies; malformed rows never reach the chart", async () => {
  const pending = deferred(); api.results.mockReturnValueOnce(pending.promise);
  await render({ strategyIds: ["fib"] }); const signal = api.results.mock.calls[0][2].signal;
  api.results.mockResolvedValueOnce({ ...results(sensex.instrument_key, [], {}), active:[{ instrument_key:nifty.instrument_key, strategy_id:"fib" }] });
  await render({ strategyIds:["fib"] }, sensex);
  expect(signal.aborted).toBe(true); expect(state.ledger.data).toBeNull(); expect(state.ledger.error).toMatch(/identity mismatch/);
  await act(async () => pending.resolve(results(nifty.instrument_key, [], {})));
  expect(state.ledger.data).toBeNull();
});
test("hidden tabs pause polling; a reconnect or visibility restoration retries without overlapping requests", async () => {
  const pending = deferred(); api.observe.mockReturnValueOnce(pending.promise);
  await render({ forecast:true }); await act(async () => jest.advanceTimersByTime(30000)); expect(api.observe).toHaveBeenCalledTimes(1);
  await act(async () => pending.resolve(response(nifty.instrument_key,"1m",{strategyIds:[]})));
  Object.defineProperty(document,"hidden",{configurable:true,value:true}); await act(async () => jest.advanceTimersByTime(5500));
  expect(api.observe).toHaveBeenCalledTimes(1); Object.defineProperty(document,"hidden",{configurable:true,value:false});
  await act(async () => document.dispatchEvent(new Event("visibilitychange"))); expect(api.observe).toHaveBeenCalledTimes(2);
});
test("future research results are rejected and stale refreshes retain their prior observation", async () => {
  api.observe.mockResolvedValueOnce({ ...response(nifty.instrument_key,"1m",{strategyIds:[]}), as_of_ms:Date.now()+60000 });
  await render({forecast:true}); expect(state.data).toBeNull(); expect(state.error).toBeTruthy();
  await act(async () => jest.advanceTimersByTime(2000)); const previous=state.data; expect(previous).toBeTruthy();
  api.observe.mockRejectedValueOnce(Error("offline")); await act(async () => jest.advanceTimersByTime(5000));
  expect(state.data).toBe(previous); expect(state.stale).toBe(true);
});
