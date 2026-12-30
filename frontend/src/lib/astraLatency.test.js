import { latencyFrame, markerTiming, mountLatency, nativeTiming } from "./astraLatency";
import { API } from "./api";

const session = "2026-12-28";
const start = Date.parse(session + "T09:31:00+05:30");
const symbol = "NIFTY";
const host = { getBoundingClientRect: () => ({ width: 420, height: 500, top: 0, left: 0, right: 420, bottom: 500 }) };
const undo = [];
const original = { observer: global.IntersectionObserver, fetch: global.fetch, crypto: global.crypto };
let observer, posted;

beforeEach(() => {
  jest.useFakeTimers();
  jest.setSystemTime(start);
  posted = [];
  global.IntersectionObserver = class {
    constructor(fn) { observer = fn; }
    observe() {}
    disconnect() {}
  };
  Object.defineProperty(global, "crypto", { configurable: true, value: { randomUUID: () => "page-abc" } });
  global.fetch = jest.fn((url, opts) => { posted.push(...JSON.parse(opts.body)); return Promise.reject(new Error("offline")); });
});

afterEach(() => {
  for (const stop of undo.splice(0)) stop();
  jest.runOnlyPendingTimers();
  jest.useRealTimers();
  global.IntersectionObserver = original.observer;
  global.fetch = original.fetch;
  Object.defineProperty(global, "crypto", { configurable: true, value: original.crypto });
});

function pane(contract = "") {
  const ref = { current: null };
  const cfg = { symbol, session, pane: contract ? "option" : "index", contract, timeframe:"1m", source:"chart" };
  undo.push(mountLatency(ref,host,cfg));
  return ref;
}

function e(id) {
  return { symbol, session, id, decision_ms: start + 5, contract_key: "NSE_FO|7|2026-12-29" };
}

test("independent first receipt and frame per exact pane, no network during dispatch or redraw", async () => {
  const index = pane(), option = pane(e("1").contract_key), other = pane("NSE_FO|7|2027-01-05");
  const receipts = new Map([["badges",["abc","def"]]]);
  jest.advanceTimersByTime(30);
  latencyFrame({symbol,session,watch_events:[e("abc"),e("def")]}, Date.now());
  jest.advanceTimersByTime(40);
  latencyFrame({symbol,session,watch_events:[e("abc"),e("def")]}, Date.now());
  for (const ref of [index, option, other, index]) markerTiming(ref, receipts, "badges", "badge");
  expect(global.fetch).not.toHaveBeenCalled();
  jest.advanceTimersByTime(800);
  await Promise.resolve();
  expect(global.fetch.mock.calls[0][0]).toBe(API + "/option-engine/lab/latency");
  expect(posted).toHaveLength(8);
  expect(posted.every(r => r.arrival === start+30 && r.source === "chart")).toBe(true);
  expect(posted.filter(r => r.stage === "badge" && r.at === start+70)).toHaveLength(4);
});

test("offscreen, old or unrelated events yield no active warm sample", () => {
  const ref = pane();
  observer([{isIntersecting:false}]);
  jest.advanceTimersByTime(15);
  latencyFrame({symbol,session,events:[e("hidden")]},Date.now());
  observer([{isIntersecting:true,intersectionRect:{width:400,height:70}}]);
  latencyFrame({symbol,session,events:[{...e("old"),decision_ms:start-300001},{...e("bad"),symbol:"SENSEX"}]},Date.now());
  markerTiming(ref, new Map([["one",["old","hidden","bad"]]]),"one","badge");
  jest.advanceTimersByTime(900);
  expect(global.fetch).not.toHaveBeenCalled();
});

test("native marker timing requires an exact visible bar and price", () => {
  const report = jest.fn();
  const chart = {timeScale:()=>({timeToIndex:x=>x, timeToCoordinate:x=>x})};
  const series = {dataByIndex:i=>({time:i===13?12:i,high:10,low:45}), priceToCoordinate:x=>x};
  const probe = nativeTiming(chart,series,[{time:13,price:5},{time:15,price:-1},{time:99,price:1},
    {time:18,price:9,id:"matched"}, {time:19,price:45,id:"wick",position:"aboveBar"},
    {time:20,price:10,id:"outside",position:"belowBar"}],report);
  probe.paneViews()[0].renderer().draw({useMediaCoordinateSpace:f=>f({mediaSize:{width:50,height:40}})});
  expect(report.mock.calls).toEqual([["matched","native_frame"],["wick","native_frame"]]);
});
