import React, { act, StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { chartAnalysisApi } from "../../lib/chartAnalysisApi";
import BarReplayControls from "./BarReplayControls";
import useBarReplay from "./useBarReplay";

jest.mock("../../lib/chartAnalysisApi", () => ({ chartAnalysisApi: { replay: jest.fn() } }));

const nifty = { instrument_key: "NSE_INDEX|Nifty 50", kind: "index", symbol: "NIFTY" };
const sensex = { instrument_key: "BSE_INDEX|SENSEX", kind: "index", symbol: "SENSEX" };
const timeline = [1700010060, 1700010120, 1700010180, 1700010240];
const bars = timeline.map(time => ({ time }));
const mockReplay = chartAnalysisApi.replay;
const response = (key, timeframe, { cursor }) => ({
  instrument: key === nifty.instrument_key ? nifty : sensex, timeframe, cursor, clock_ms: (cursor + 60) * 1000,
  timeline, bars: bars.filter(bar => bar.time <= cursor), analysis: {}, ledger: {},
});
function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { resolve, promise };
}

let root, host, replay;
function Harness({ instrument, timeframe, settings, loadedBars }) {
  replay = useBarReplay(instrument, timeframe, loadedBars, settings);
  return <BarReplayControls replay={replay} />;
}
const render = (props = {}) => act(async () => root.render(<StrictMode>
  <Harness instrument={nifty} timeframe="1m" loadedBars={bars} {...props} />
</StrictMode>));
const run = fn => act(async () => { fn(); });
const click = label => run(() => [...host.querySelectorAll("button")].find(button =>
  (button.getAttribute("aria-label") || button.textContent) === label).click());
const start = async cursor => {
  await click("Bar replay");
  await run(() => replay.pick(cursor));
};

beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  jest.useFakeTimers();
  mockReplay.mockReset().mockImplementation(async (...args) => response(...args));
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  jest.useRealTimers();
});

test("history fallback and manual steps expose the close in IST and preserve replay bounds", async () => {
  await render();
  await run(() => jest.advanceTimersByTime(5000));
  expect(mockReplay).not.toHaveBeenCalled();
  await click("Bar replay");
  const fallback = [...host.querySelectorAll("button")].find(button => button.textContent === "Start 3 bars back");
  expect(document.activeElement).toBe(fallback);
  await click("Start 3 bars back");
  expect(mockReplay.mock.calls[0].slice(0, 3)).toEqual([nifty.instrument_key, "1m",
    { cursor: timeline[0], end: timeline.at(-1), strategyIds: [], forecast: false }]);
  expect(replay.canBack).toBe(false);
  expect(host.textContent).toContain("Replay close 15 Nov, 06:32 IST");
  await click("Next bar");
  expect(replay.frame.bars.at(-1).time).toBe(timeline[1]);
  await click("Previous bar");
  expect(replay.frame.cursor).toBe(timeline[0]);
  await click("Pick another candle");
  expect(replay.mode).toBe("picking");
  await click("Exit replay");
  expect(replay.frame).toBeNull();
});

test("a pending candle updates the status below the same replay controls", async () => {
  await render();
  await start(timeline[0]);
  const actions = host.querySelector('[aria-label="Next bar"]').parentElement;
  const status = host.querySelector('[role="status"]');
  expect(actions.nextElementSibling).toBe(status);
  expect(actions.querySelectorAll("button, select")).toHaveLength(6);
  expect(status.textContent).toBe("Replay close 15 Nov, 06:32 IST");

  const pending = deferred();
  mockReplay.mockReturnValueOnce(pending.promise);
  await click("Next bar");
  expect(status.textContent).toBe("Replay close 15 Nov, 06:32 IST · Loading candle…");
  expect(host.querySelector('[aria-label="Next bar"]').parentElement).toBe(actions);
  await run(() => pending.resolve(response(...mockReplay.mock.calls[1])));
  expect(status.textContent).toBe("Replay close 15 Nov, 06:33 IST");
  expect(actions.nextElementSibling).toBe(status);
});

test("autoplay waits for a verified frame and a manual step pauses it", async () => {
  await render();
  await start(timeline[0]);
  const pending = deferred();
  mockReplay.mockReturnValueOnce(pending.promise);
  await click("Play");
  await run(() => jest.advanceTimersByTime(1000));
  expect(replay.cursor).toBe(timeline[1]);
  expect(replay.frame.cursor).toBe(timeline[0]);
  expect(replay.loading).toBe(true);
  await run(() => { replay.step(1); jest.advanceTimersByTime(5000); });
  expect(mockReplay).toHaveBeenCalledTimes(2);
  await run(() => pending.resolve(response(...mockReplay.mock.calls[1])));
  await run(() => jest.advanceTimersByTime(1000));
  expect(replay.frame.cursor).toBe(timeline[2]);
  await click("Next bar");
  expect(replay.playing).toBe(false);
  expect(replay.canForward).toBe(false);
  expect(replay.frame.cursor).toBe(timeline[3]);
});

test("starts directly from a historical lookup outside the loaded chart", async () => {
  const archived = bars.map(bar => ({ time: bar.time - 7 * 86400 }));
  const target = archived[1].time;
  await render();
  mockReplay.mockResolvedValueOnce({
    ...response(nifty.instrument_key, "1m", { cursor: target }),
    timeline: archived.map(bar => bar.time), bars: archived.slice(0, 2),
  });
  await run(() => expect(replay.startAt(target, archived)).toBe(true));
  expect(replay.mode).toBe("replaying");
  expect(replay.frame.bars.at(-1).time).toBe(target);
  expect(mockReplay.mock.calls[0][2]).toMatchObject({ cursor: target, end: archived.at(-1).time });
  expect(replay.canForward).toBe(true);
});

test("wrong candle clock pauses playback and Retry requests the same cursor", async () => {
  await render();
  await start(timeline[0]);
  mockReplay.mockImplementationOnce(async (...args) => ({ ...response(...args), clock_ms: timeline[1] * 1000 }));
  await click("Play");
  await run(() => jest.advanceTimersByTime(1000));
  expect(replay.playing).toBe(false);
  expect(replay.error).toMatch(/invalid candle frame/);
  expect(replay.frame.cursor).toBe(timeline[0]);
  await click("Retry");
  expect(mockReplay.mock.calls[2][2]).toEqual(mockReplay.mock.calls[1][2]);
  expect(replay.frame.cursor).toBe(timeline[1]);
});

test("selection updates replace pending work and timeframe changes cancel the replay", async () => {
  await render();
  await start(timeline[1]);
  const pending = deferred();
  mockReplay.mockReturnValueOnce(pending.promise);
  await click("Next bar");
  const old = mockReplay.mock.calls[1];
  await render({ settings: { strategyIds: ["smc"], forecast: true } });
  expect(old[3].signal.aborted).toBe(true);
  expect(mockReplay.mock.calls[2][2]).toEqual({ ...old[2], strategyIds: ["smc"], forecast: true });
  const latest = replay.frame;
  await run(() => pending.resolve(response(...old)));
  expect(replay.frame).toBe(latest);
  const next = deferred();
  mockReplay.mockReturnValueOnce(next.promise);
  await click("Next bar");
  const oldTimeframe = mockReplay.mock.calls[3];
  await render({ timeframe: "5m" });
  expect(oldTimeframe[3].signal.aborted).toBe(true);
  expect(replay.mode).toBe("live");
  await run(() => next.resolve(response(...oldTimeframe)));
  expect(replay.frame).toBeNull();
  await render({ instrument: sensex });
  expect(replay.mode).toBe("live");
  expect(mockReplay).toHaveBeenCalledTimes(4);
});

test("a long chart freezes its replay horizon and another symbol invalidates an in-flight frame", async () => {
  const loadedBars = Array.from({ length: 500 }, (_, index) => ({ time: timeline[0] + index * 60 }));
  const pending = deferred();
  mockReplay.mockReturnValueOnce(pending.promise);
  await render({ loadedBars });
  await start(loadedBars[2].time);
  const old = mockReplay.mock.calls[0];
  expect(old[2].end).toBe(loadedBars[452].time);
  await render({ instrument: sensex, loadedBars });
  expect(replay.mode).toBe("live");
  expect(old[3].signal.aborted).toBe(true);
  await run(() => pending.resolve(response(...old)));
  expect(replay.frame).toBeNull();
  expect(mockReplay).toHaveBeenCalledTimes(1);
});

test("a candle finalized during the replay stays outside its original navigation timeline", async () => {
  await render();
  mockReplay.mockImplementationOnce(async (...args) => ({ ...response(...args), timeline: timeline.slice(0, -1) }));
  await start(timeline[1]);
  await click("Play");
  await run(() => jest.advanceTimersByTime(1000));
  expect(replay.frame.cursor).toBe(timeline[2]);
  expect(replay.canForward).toBe(false);
  expect(replay.playing).toBe(false);
});
