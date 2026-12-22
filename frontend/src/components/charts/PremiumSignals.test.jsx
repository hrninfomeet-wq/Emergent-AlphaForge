import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { chartAnalysisApi as api } from "../../lib/chartAnalysisApi";
import usePremiumSignals, { premiumContract, validPremiumFrame } from "./usePremiumSignals";
import { premiumCallouts, PremiumSignalCallouts, ResearchCalloutPrimitive } from "./ResearchSignalCallouts";

jest.mock("../../lib/chartAnalysisApi", () => ({ chartAnalysisApi: { premiumSignals: jest.fn() } }));
const instrument = { instrument_key: "NSE_FO|123", kind: "option", expiry: "2026-12-08",
  strike: 25000, option_type: "PE", underlying_key: "NSE_INDEX|Nifty 50" };
const contract = premiumContract(instrument, "1m");
const start = Date.parse("2026-12-03T09:15:00+05:30");
const minute = 60000, clock = start + 10 * minute;
const trade = { id: "a", decision_ms: start + minute, entry_ms: start + 2 * minute, status: "closed",
  entry: 100, stop: 90, target1: 110, target1_hit: true, target2: 120,
  exit_ms: start + 4 * minute, exit: 119.95, exit_reason: "target_2" };
const frame = { instrument, timeframe: "1m", as_of_ms: clock, status: "ready", signals: [trade] };
const bar = offset => ({ time: (start + offset * minute) / 1000, low: 85, high: 125 });
const tick = ms => act(async () => jest.advanceTimersByTime(ms));
let root, host, state;
function Harness({ subject, enabled, replaying, now }) {
  state = usePremiumSignals(subject, enabled, replaying, now);
  return null;
}
const render = (props = {}) => act(async () => root.render(
  <Harness subject={contract} enabled replaying={false} now={Date.now()} {...props} />));

beforeEach(() => {
  jest.useFakeTimers(); jest.setSystemTime(clock); jest.resetAllMocks();
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(document, "hidden", { configurable: true, value: false });
  host = document.createElement("div"); root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); jest.useRealTimers(); });

test("only eligible index and option contracts can subscribe, with full option identity", () => {
  expect(contract).toEqual({ instrument_key: "NSE_FO|123", expiry: "2026-12-08", strike: 25000, option_type: "PE", timeframe: "1m" });
  expect(premiumContract({ ...instrument, underlying_key: "BSE_INDEX|SENSEX", option_type: "CE" }, "5m")).toMatchObject({ timeframe: "5m", option_type: "CE" });
  expect(premiumContract({ ...instrument, underlying_key: undefined }, "1m")).toEqual(contract);
  expect(premiumContract({ kind: "index", instrument_key: "NSE_INDEX|Nifty 50" }, "1m")).toEqual({ instrument_key: "NSE_INDEX|Nifty 50", timeframe: "1m" });
  expect(premiumContract({ kind: "index", instrument_key: "BSE_INDEX|SENSEX" }, "5m")).toEqual({ instrument_key: "BSE_INDEX|SENSEX", timeframe: "5m" });
  for (const patch of [{ kind: "index" }, { kind: "future" }, { expiry: "" }, { strike: null }, { option_type: "" },
    { underlying_key: "NSE_INDEX|Nifty Bank" }, { underlying_key: undefined, underlying: "BANKNIFTY" }]) {
    expect(premiumContract({ ...instrument, ...patch }, "1m")).toBeNull();
  }
  expect(premiumContract(instrument, "15m")).toBeNull();
});

test("a reused token, duplicate signal, future fill or invalid premium ladder invalidates the frame", () => {
  expect(validPremiumFrame(frame, contract)).toBe(true);
  for (const patch of [{ expiry: "2026-12-15" }, { strike: 25100 }, { option_type: "CE" }, { instrument_key: "NSE_FO|234" }]) {
    expect(validPremiumFrame({ ...frame, instrument: { ...instrument, ...patch } }, contract)).toBe(false);
  }
  for (const patch of [{ stop: 100 }, { target1: 130 }, { target2: Infinity }, { exit: null }, { exit_ms: clock + 1 },
    { entry_ms: trade.decision_ms - 1 }, { status: "open" }, { status: "unresolved" }]) {
    expect(validPremiumFrame({ ...frame, signals: [{ ...trade, ...patch }] }, contract)).toBe(false);
  }
  expect(validPremiumFrame({ ...frame, signals: [trade, trade] }, contract)).toBe(false);
  expect(validPremiumFrame(frame, { ...contract, as_of_ms: clock - minute })).toBe(false);
  expect(validPremiumFrame({ ...frame, as_of_ms: clock + minute }, contract)).toBe(false);
});

test("switch off and pending replay are quiet, rewinding aborts an older frame, replay never polls", async () => {
  await render({ enabled: false }); await render({ replaying: true, now: 0 });
  expect(api.premiumSignals).not.toHaveBeenCalled();
  let resolve;
  api.premiumSignals.mockReturnValueOnce(new Promise(done => { resolve = done; }));
  await render({ replaying: true });
  const [params, { signal }] = api.premiumSignals.mock.calls[0];
  expect(params).toEqual({ ...contract, as_of_ms: clock });
  const earlier = trade.entry_ms + minute;
  const open = { ...trade, status: "open", target1_hit: false, exit_ms: null, exit: null, exit_reason: null };
  api.premiumSignals.mockResolvedValueOnce({ ...frame, as_of_ms: earlier, signals: [open] });
  await render({ replaying: true, now: earlier });
  expect(signal.aborted).toBe(true);
  await act(async () => resolve(frame)); await tick(60000);
  expect(state.signals).toEqual([open]); expect(api.premiumSignals).toHaveBeenCalledTimes(2);
  await render({ enabled: false }); expect(state.signals).toBeUndefined();
});

test("live display clears on stale data, failure and switching contracts, with server reasons visible", async () => {
  api.premiumSignals.mockResolvedValueOnce(frame).mockRejectedValueOnce(Error("offline"))
    .mockResolvedValueOnce({ ...frame, as_of_ms: clock + 12000, status: "waiting", signals: [], reason: "Waiting for volume" });
  await render(); expect(api.premiumSignals.mock.calls[0][0]).toEqual(contract);
  expect(state.signals).toEqual([trade]);
  await render({ now: clock + 30000 }); expect(state.signals).toBeUndefined(); expect(state.message).toMatch(/stale/);
  await tick(10000); expect(state.signals).toBeUndefined(); expect(state.message).toMatch(/unavailable/);
  await tick(2000); expect(state.message).toMatch(/Waiting for volume/);
  api.premiumSignals.mockResolvedValueOnce(frame);
  await render({ subject: { ...contract, option_type: "CE" } });
  expect(state.signals).toBeUndefined();
});

test("a pending limit anchors to the decision candle, is unfilled and disappears before the decision", async () => {
  const pending = { ...trade, status: "pending", entry_ms: start, target1_hit: false, exit_ms: null, exit: null, exit_reason: null };
  const snapshot = { ...frame, signals: [pending], as_of_ms: pending.decision_ms };
  api.premiumSignals.mockResolvedValueOnce(snapshot);
  await render({ replaying: true, now: pending.decision_ms });
  expect(state.message).toBe("Limit pending");
  expect(premiumCallouts(state.signals, "CE", [bar(0)], "1m", true)).toMatchObject([{
    anchor: bar(0).time, title: "Replay · BUY LIMIT CE · 09:16 · pending", levels: "Premium limit ₹100.00   SL ₹90.00",
  }]);
  expect(validPremiumFrame({ ...snapshot, as_of_ms: start }, contract)).toBe(false);
  for (const patch of [{ exit: 100 }, { target1_hit: true }, { entry_ms: start + 1 }]) {
    expect(validPremiumFrame({ ...snapshot, signals: [{ ...pending, ...patch }] }, contract)).toBe(false);
  }
});

test("one-minute events share a 5m display candle with independent entry and exit arrows, never bridge missing bars", () => {
  const labels = premiumCallouts([trade], "PE", [bar(0), bar(5)], "5m", true);
  expect(labels).toMatchObject([{ anchor: bar(0).time, up: true, wick: 85, title: expect.stringContaining("Replay · BUY PE · 09:17") },
    { anchor: bar(0).time, up: false, wick: 125, title: expect.stringContaining("EXIT PE · 09:19") }]);
  expect(labels[0].levels).toMatch(/entry ₹100.00.*SL ₹90.00/);
  expect(labels[0].targets).toMatch(/T1 ₹110.00 ✓.*T2 ₹120.00/);
  expect(labels[1].levels).toBe("Premium exit ₹119.95 · target 2");
  expect(premiumCallouts([trade], "CE", [bar(0), bar(4)], "1m", false)).toMatchObject([{ anchor: bar(4).time, up: false }]);
  expect(premiumCallouts([{ ...trade, status: "unresolved", exit: null, exit_ms: null }], "CE", [bar(2)], "1m", false))
    .toMatchObject([{ up: true, title: expect.stringMatching(/Paper · BUY CE.*unresolved/) }]);
});

test("flow index signals require matching contract and use spot wick coordinates with premium details", () => {
  const index = { kind: "index", instrument_key: "NSE_INDEX|Nifty 50" };
  const params = { instrument_key: index.instrument_key, timeframe: "1m", study: "flow" };
  const row = { ...trade, contract: { ...instrument, lot_size: 75 }, reason: "Trend and volume" };
  const snapshot = { ...frame, instrument: index, version: "af-flow-1", signals: [row] };
  expect(validPremiumFrame(snapshot, params)).toBe(true);
  expect(validPremiumFrame({ ...snapshot, signals: [{ ...row, contract: { ...row.contract, underlying_key: "BSE_INDEX|SENSEX" } }] }, params)).toBe(false);
  expect(validPremiumFrame({ ...snapshot, signals: [{ ...row, reason: "" }] }, params)).toBe(false);
  const labels = premiumCallouts([row], index, [bar(2), bar(4)], "1m", false);
  expect(labels[0]).toMatchObject({ entry: 85, title: expect.stringContaining("BUY NIFTY 25000 PE · Exp 2026-12-08"), reason: "Trend and volume" });
  expect(labels[1]).toMatchObject({ entry: 125, levels: "Premium exit ₹119.95 · target 2" });
  const missed = { ...row, status: "missed", entry_ms: row.decision_ms - minute, target1_hit: false, exit_ms: null, exit: null };
  expect(validPremiumFrame({ ...snapshot, signals: [missed] }, params)).toBe(true);
  expect(premiumCallouts([missed], index, [bar(0)], "1m", false)[0]).toMatchObject({ missed: true, title: expect.stringContaining("EXPIRED LIMIT NIFTY") });
});

test("the chart paints outlined trade text and arrows without boxes at the saved transparency setting", async () => {
  const series = { attachPrimitive: jest.fn(), detachPrimitive: jest.fn(), priceToCoordinate: p => 200 - p };
  const drawOverlay = showBoxes => act(async () => root.render(<PremiumSignalCallouts series={series} signals={[trade]}
    side="PE" bars={[bar(2), bar(4)]} timeframe="1m" theme="white" showBoxes={showBoxes} transparency={20} />));
  await drawOverlay(true);
  const primitive = series.attachPrimitive.mock.calls[0][0];
  primitive.attached({ chart: { timeScale: () => ({ timeToCoordinate: () => 150 }) }, series, requestUpdate() {} });
  const ctx = Object.fromEntries(["save","restore","fillRect","strokeRect","beginPath","moveTo","lineTo","stroke","strokeText","fillText","closePath","fill"].map(k => [k, jest.fn()]));
  ctx.measureText = s => ({ width: s.length * 5 });
  const draw = () => primitive.draw({ useMediaCoordinateSpace: fn => fn({ context: ctx, mediaSize: { width: 320, height: 250 } }) });
  draw();
  expect(ctx.fillText).toHaveBeenCalledTimes(5);
  expect(ctx.strokeText.mock.calls).toEqual(ctx.fillText.mock.calls);
  expect(ctx.fillRect).not.toHaveBeenCalled();
  expect(ctx.strokeRect).not.toHaveBeenCalled();
  expect(ctx.fill).toHaveBeenCalledTimes(2);
  expect(host.textContent).toContain("T2 ₹120.00");
  await drawOverlay(false); ctx.fillText.mockClear(); ctx.fill.mockClear(); draw();
  expect(ctx.fillText).not.toHaveBeenCalled(); expect(ctx.fill).toHaveBeenCalledTimes(2);
});

test("missed limits draw a neutral marker and wrap the reason in a narrow pane", async () => {
  const missed = { ...trade, status: "missed", entry_ms: start, target1_hit: false, exit_ms: null, exit: null,
    reason: "Opening range sweep with premium volume confirmation" };
  const series = { attachPrimitive: jest.fn(), detachPrimitive: jest.fn(), priceToCoordinate: p => 200 - p };
  await act(async () => root.render(<PremiumSignalCallouts series={series} signals={[missed]} side="PE"
    bars={[bar(0)]} timeframe="1m" theme="white" showBoxes transparency={20} />));
  const primitive = series.attachPrimitive.mock.calls[0][0];
  primitive.attached({ chart: { timeScale: () => ({ timeToCoordinate: () => 60 }) }, series, requestUpdate() {} });
  const ctx = Object.fromEntries(["save","restore","fillRect","strokeRect","beginPath","moveTo","lineTo","stroke","fillText","closePath","fill"].map(k => [k, jest.fn()]));
  ctx.measureText = s => ({ width: s.length * 7 });
  primitive.draw({ useMediaCoordinateSpace: fn => fn({ context: ctx, mediaSize: { width: 150, height: 300 } }) });
  expect(ctx.fill).not.toHaveBeenCalled();
  const lines = ctx.fillText.mock.calls.map(call => call[0]);
  expect(lines).toEqual(expect.arrayContaining(["Limit ₹100.00", "SL ₹90.00", "T1 ₹110.00", "T2 ₹120.00"]));
  expect(lines.join(" ")).toContain("NO FILL");
  expect(lines.slice(lines.findIndex(line => line.startsWith("Opening"))).join(" ")).toBe(missed.reason);
  expect(lines.every(line => ctx.measureText(line).width <= 150 - 26)).toBe(true);
});

function paintPremium(subject, rows, bars, timeframe = "1m", height = 340) {
  const ctx = Object.fromEntries(["save","restore","fillRect","strokeRect","beginPath","moveTo","lineTo","stroke","strokeText","fillText",
    "closePath","fill","setLineDash"].map(k => [k, jest.fn()]));
  ctx.measureText = text => ({ width: text.length * 6 });
  const primitive = new ResearchCalloutPrimitive();
  const priceToCoordinate = jest.fn(p => 230 - (p > 20000 ? p - 25000 : p));
  const timeToCoordinate = t => 180 + (t - start / 1000) / 6;
  const coordinateToTime = x => (x - 180) * 6 + start / 1000;
  primitive.attached({ chart: { timeScale: () => ({ timeToCoordinate, coordinateToTime }) }, series: { priceToCoordinate } });
  primitive.set(premiumCallouts(rows, subject, bars, timeframe, true), "white", true, 20, bars);
  primitive.draw({ useMediaCoordinateSpace: fn => fn({ context: ctx, mediaSize: { width: 580, height } }) });
  return { ctx, priceToCoordinate, text: ctx.fillText.mock.calls.map(call => call[0]).join(" ") };
}

test("premium guides run from the fill to the exit only on the exact option, never on the index", () => {
  const rows = [{ ...trade, contract: instrument, history: true, limit: 101 }];
  const bars = [0,1,2,3,4,5].map(bar);
  const { ctx, text } = paintPremium(instrument, rows, bars);
  expect(text).toContain("History · BUY · 09:17 · closed");
  expect(text).toContain("History · EXIT · 09:19");
  expect(ctx.moveTo.mock.calls.slice(0, 4)).toEqual([[200,130],[200,140],[200,120],[200,110]]);
  expect(ctx.lineTo.mock.calls.slice(0, 4)).toEqual([[220,130],[220,140],[220,120],[220,110]]);
  expect(paintPremium(instrument, rows, [bar(2), bar(4)]).ctx.setLineDash).not.toHaveBeenCalled();
  const spot = paintPremium({ kind: "index" }, rows, bars.map(b => ({ ...b, high: 25125, low: 25085 })));
  expect(spot.ctx.setLineDash).not.toHaveBeenCalled();
  expect(spot.priceToCoordinate.mock.calls.every(([p]) => p > 25000)).toBe(true);
  expect(spot.text).toContain("Entry ₹100.00 SL ₹90.00");
  expect(spot.text).toContain("NIFTY 25000 PE · Exp 2026-12-08");
});

test("a compact Order Flow label retains all prices and connects both fill candles", () => {
  const rows = [{ ...trade, pressure: true, contract: instrument, limit: 101 }];
  const { ctx, text } = paintPremium(instrument, rows, [bar(2), bar(3), bar(4)], "1m", 165);
  expect(text).toContain("Paper BUY · NIFTY 25000 PE");
  for (const field of ["Entry ₹100.00", "SL ₹90.00", "T1 ₹110.00 ✓", "T2 ₹120.00", "EXIT 09:19 ₹119.95"]) {
    expect(text).toContain(field);
  }
  expect(ctx.fill).toHaveBeenCalledTimes(2);
  expect(ctx.fillRect.mock.calls.map(([, , w, h]) => [w, h])).toEqual([[8, 3], [8, 3]]);
  expect(ctx.strokeRect.mock.calls).toEqual(ctx.fillRect.mock.calls);
  expect(ctx.strokeText.mock.calls).toEqual(ctx.fillText.mock.calls);
  const leaders = ctx.moveTo.mock.calls.slice(4, -2);
  expect(leaders.map(([x]) => x)).toEqual([200, 220]);
  expect(ctx.moveTo.mock.calls.slice(-2).map(([x]) => x)).toEqual([220, 200]);
});

test("same-bucket setup, buy and exit retain their candle with clear markers and separate labels", () => {
  const rows = [{ ...trade, contract: instrument, limit: 101 }];
  const { ctx } = paintPremium(instrument, rows, [bar(0)], "5m");
  const markers = ctx.moveTo.mock.calls.slice(-3);
  expect(markers.every(([x]) => x === 180)).toBe(true);
  const ys = markers.map(([,y]) => y).sort((a,b) => a - b);
  expect(ys[1] - ys[0]).toBeGreaterThan(12);
  expect(ys[2] - ys[1]).toBeGreaterThan(12);
  const titles = ctx.fillText.mock.calls.filter(([text]) => text.startsWith("Replay · "));
  expect(titles.map(([text]) => text)).toEqual(["Replay · EXIT · 09:19", "Replay · BUY · 09:17 · closed"]);
  expect(ctx.fillRect.mock.calls.every(([, , w, h]) => w === 8 && h === 3)).toBe(true);
  for (const [value, x, center, width] of ctx.fillText.mock.calls) {
    const right = x + Math.min(width, ctx.measureText(value).width);
    expect(markers.every(([mx, my]) => mx + 6 < x || mx - 6 > right || Math.abs(my - center) > 13)).toBe(true);
  }
  const short = paintPremium(instrument, rows, [bar(0)], "5m", 125);
  expect(short.text).toContain("Replay · EXIT");
});

test("a nearby clear lane keeps exit text off a rally without moving its arrow", () => {
  const bars = Array.from({ length: 30 }, (_, i) => ({ ...bar(i), high: i > 4 ? 170 : 125 }));
  const { ctx } = paintPremium(instrument, [{ ...trade, contract: instrument }], bars);
  expect(ctx.fillText.mock.calls.filter(([text]) => text.startsWith("Replay · "))).toHaveLength(2);
  for (const [value, x, y, width] of ctx.fillText.mock.calls) {
    if (x + Math.min(width, ctx.measureText(value).width) >= 230) {
      expect(y + 7 < 60 || y - 7 > 145).toBe(true);
    }
  }
  expect(ctx.moveTo.mock.calls.slice(-2).map(([x]) => x).sort()).toEqual([200, 220]);
});

test("a gap before a verified fill cannot paint a trade or infer levels from later bars", () => {
  const unknown = { ...trade, status: "unknown", filled: false, limit: 102, contract: instrument };
  const { text, ctx } = paintPremium(instrument, [unknown], [bar(0), bar(2), bar(4)]);
  expect(text).toContain("UNVERIFIED · 09:16");
  expect(text).toContain("Fill unknown · Limit ₹102.00");
  expect(text).not.toMatch(/BUY|Entry|EXIT|SL|T1/);
  expect(ctx.fill).not.toHaveBeenCalled();
  expect(ctx.setLineDash).not.toHaveBeenCalled();
  expect(premiumCallouts([unknown], instrument, [bar(2), bar(4)], "1m", true)).toEqual([]);
});

test("strict flow rejects mismatched response flags and clears a previous request", async () => {
  const subject = { ...contract, study: "flow" };
  const row = { ...trade, contract: { ...instrument, lot_size: 75 }, reason: "Trend" };
  const flowFrame = { ...frame, version: "af-flow-1", signals: [row] };
  expect(validPremiumFrame(flowFrame, subject)).toBe(true);
  expect(validPremiumFrame({ ...flowFrame, strict_chop: false }, subject)).toBe(true);
  expect(validPremiumFrame({ ...flowFrame, strict_chop: true }, subject)).toBe(false);
  expect(validPremiumFrame(flowFrame, { ...subject, strict_chop: true })).toBe(false);
  expect(validPremiumFrame({ ...flowFrame, strict_chop: true }, { ...subject, strict_chop: true })).toBe(true);
  let resolve;
  api.premiumSignals.mockReturnValueOnce(new Promise(done => { resolve = done; }));
  await render({ subject, replaying: true });
  const signal = api.premiumSignals.mock.calls[0][1].signal;
  api.premiumSignals.mockResolvedValueOnce({ ...flowFrame, strict_chop: true, status: "waiting",
    signals: [], reason: "Strict sideways filter blocked the setup." });
  await render({ subject: { ...subject, strict_chop: true }, replaying: true });
  expect(signal.aborted).toBe(true);
  await act(async () => resolve(flowFrame));
  expect(state.signals).toEqual([]);
  expect(state.message).toContain("Strict sideways filter blocked the setup.");
  expect(api.premiumSignals.mock.calls[1][0].strict_chop).toBe(true);
});
