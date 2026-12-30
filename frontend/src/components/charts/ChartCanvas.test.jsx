import React, { act } from "react";
import { createRoot } from "react-dom/client";
import ChartCanvas, { crosshairTarget } from "./ChartCanvas";
import { createSeriesMarkers } from "lightweight-charts";
import { INDEX_SHORTCUTS, readDrawingEnvelope, saveDrawingEnvelope } from "./chartPresentation";

const mockCharts = [], mockManagers = [];
jest.mock("lightweight-charts", () => ({
  ColorType: { Solid: "solid" }, CrosshairMode: { Normal: 0 }, LineStyle: { Dashed: 2, Dotted: 1 },
  CandlestickSeries: "candle", HistogramSeries: "histogram", LineSeries: "line",
  createSeriesMarkers: jest.fn(),
  createChart: () => {
    const pane = { setStretchFactor: jest.fn() };
    const scale = { subscribeVisibleLogicalRangeChange: jest.fn(), unsubscribeVisibleLogicalRangeChange: jest.fn(), setVisibleLogicalRange: jest.fn(), getVisibleRange: jest.fn(() => null), setVisibleRange: jest.fn(), fitContent: jest.fn(),
      getVisibleLogicalRange: jest.fn(() => null), timeToIndex: jest.fn(), height: () => 25, options: () => ({ rightOffset: 5 }), scrollPosition: jest.fn(), scrollToPosition: jest.fn() };
    const chart = { series: [], remove: jest.fn(), resize: jest.fn(), setCrosshairPosition: jest.fn(), clearCrosshairPosition: jest.fn(), subscribeClick: jest.fn(), unsubscribeClick: jest.fn(), subscribeCrosshairMove: jest.fn(), unsubscribeCrosshairMove: jest.fn(), timeScale: () => scale, priceScale: () => ({ width: () => 72 }), panes: () => [pane], removeSeries: jest.fn(),
      addSeries: jest.fn((kind, options, index = 0) => {
        const series = { kind, options, index, attachPrimitive: jest.fn(), applyOptions: jest.fn(), setData: jest.fn(), createPriceLine: jest.fn((line) => line), removePriceLine: jest.fn(), getPane: () => ({ paneIndex: () => series.index }), moveToPane: jest.fn((next) => { series.index = next; }) };
        series.dataByIndex = logical => {
          const time = chart.series[0].setData.mock.lastCall[0][logical]?.time;
          return series.setData.mock.lastCall[0].find(point => point.time === time) ?? null;
        };
        chart.series.push(series);
        return series;
      }) };
    mockCharts.push(chart); return chart;
  },
}));
jest.mock("lightweight-charts-drawing", () => ({ DrawingManager: class {
  constructor() { this.listeners = {}; this.items = []; this.importJSON = jest.fn(rows => { this.items = rows; }); this.redraw = jest.fn(); this.destroy = jest.fn(); this.remove = jest.fn(); this.setTool = jest.fn((tool) => this.listeners.tool?.(tool)); this.setDrawingsVisible = jest.fn(); this.select = jest.fn(ids => this.listeners.selection?.(ids)); this.get = id => this.items.find(row => row.id === id); this.update = jest.fn(drawing => { this.items = this.items.map(row => row.id === drawing.id ? drawing : row); this.listeners.change?.(this.items); }); mockManagers.push(this); }
  on(name, callback) { this.listeners[name] = callback; return () => { delete this.listeners[name]; }; }
} }));
let container, root;
const bars = Array.from({ length: 40 }, (_, index) => ({ time: 100 + index * 60, open: 100 + index, high: 102 + index, low: 99 + index, close: 101 + index, volume: 10 }));
const initial = { instrument: INDEX_SHORTCUTS[0], timeframe: "1m", bars, configs: [], volumeAvailable: false, positions: [], positionsAt: 100000, now: 100000, loading: false, loadingOlder: false, hasMore: false, loadOlder: jest.fn(), error: "" };
beforeEach(() => { globalThis.IS_REACT_ACT_ENVIRONMENT = true; createSeriesMarkers.mockReturnValue({ detach: jest.fn() }); mockCharts.length = 0; mockManagers.length = 0; localStorage.clear(); container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container); });
afterEach(async () => { await act(async () => root.unmount()); container.remove(); });
const render = async (overrides = {}) => act(async () => { root.render(<ChartCanvas {...initial} {...overrides} />); });

test.each(["1m", "5m"])("jump to the latest %s candle preserves zoom and uses the current data", async timeframe => {
  await render({ timeframe });
  const chart = mockCharts[0], scale = chart.timeScale();
  const button = () => container.querySelector('button[aria-label="Jump to latest bar"]');
  expect(button()).toBeNull();

  // Deliberately offset candle indexes: other series may have extra time points.
  const updated = [...bars, { ...bars.at(-1), time: bars.at(-1).time + 300 }];
  scale.timeToIndex.mockImplementation(time => 10 + updated.findIndex(bar => bar.time === time));
  const rangeChanged = scale.subscribeVisibleLogicalRangeChange.mock.calls[0][0];
  const moveTo = async range => {
    scale.getVisibleLogicalRange.mockReturnValue(range);
    await act(async () => rangeChanged(range));
  };
  await moveTo({ from: 40, to: 49 });
  expect(button()).toBeNull();
  await render({ timeframe, bars: updated });
  expect(button()).not.toBeNull();
  expect(button().style.right).toBe("80px");
  expect(button().style.bottom).toBe("33px");

  await moveTo({ from: 6, to: 26 });
  scale.scrollPosition.mockReturnValue(-28); // a study extends the timeline past the price series
  scale.setVisibleLogicalRange.mockClear();
  await act(async () => button().click());
  expect(scale.scrollToPosition).toHaveBeenCalledWith(1, false);
  expect(scale.fitContent).not.toHaveBeenCalled();
  expect(scale.setVisibleLogicalRange).not.toHaveBeenCalled();
  await moveTo({ from: 35, to: 55 });
  expect(button()).toBeNull();
  await moveTo({ from: 64, to: 84 });
  expect(button()).not.toBeNull();
  await render({ timeframe, instrument: INDEX_SHORTCUTS[1], bars: [] });
  expect(button()).toBeNull();
  expect(scale.unsubscribeVisibleLogicalRangeChange).toHaveBeenCalledWith(rangeChanged);
});

test("a replay pick requires a candle and rewinding removes later candles from the plotted series", async () => {
  const pick = jest.fn();
  await render({ onReplayPick: pick });
  const chart = mockCharts[0];
  const listener = chart.subscribeClick.mock.calls[0][0];
  listener({ time: bars[12].time, seriesData: new Map() });
  expect(pick).not.toHaveBeenCalled();
  listener({ time: bars[12].time, seriesData: new Map([[chart.series[0], bars[12]]]) });
  expect(pick).toHaveBeenCalledWith(bars[12].time);

  await render({ replaying: true, showDrawingTools: false, bars: bars.slice(0, 13) });
  const replay = mockCharts[1];
  replay.clearCrosshairPosition = jest.fn();
  await render({ replaying: true, showDrawingTools: false, bars: bars.slice(0, 12) });
  expect(replay.series[0].setData.mock.lastCall[0]).toEqual(bars.slice(0, 12));
  expect(replay.clearCrosshairPosition).toHaveBeenCalled();
  expect(container.querySelector(".chart-ohlc").textContent).toContain("112.00");
});

test("date navigation centers and inspects the selected historical candle", async () => {
  await render();
  const chart = mockCharts[0];
  chart.timeScale().getVisibleLogicalRange.mockReturnValue({ from: 18, to: 38 });
  chart.timeScale().timeToIndex.mockImplementation(time => bars.findIndex(bar => bar.time === time));
  const candle = bars[14];
  const returnLatest = jest.fn();
  await render({ historyCandle: candle, onDateJump: jest.fn(), onReturnLatest: returnLatest });
  expect(chart.timeScale().setVisibleLogicalRange).toHaveBeenLastCalledWith({ from: 4, to: 24 });
  expect(createSeriesMarkers).toHaveBeenLastCalledWith(chart.series[0],
    [expect.objectContaining({ time: candle.time, text: "Selected candle" })], { autoScale: false });
  expect(chart.setCrosshairPosition).not.toHaveBeenCalled();
  const crosshair = chart.subscribeCrosshairMove.mock.calls[0][0];
  const event = { time: bars[5].time, logical: 5, seriesData: new Map([[chart.series[0], bars[5]]]) };
  await act(async () => crosshair(event));
  expect(container.querySelector(".chart-ohlc").textContent).toContain("115.00");
  await act(async () => crosshair({ ...event, sourceEvent: {} }));
  expect(container.querySelector(".chart-ohlc").textContent).toContain("106.00");
  expect(container.querySelector(".chart-indicator-legend [aria-label='Go to date & time']")).not.toBeNull();
  const latest = [...container.querySelectorAll(".chart-indicator-legend button")].find(button => button.textContent === "Return to latest");
  await act(async () => latest.click());
  expect(returnLatest).toHaveBeenCalledTimes(1);
});

test("S5 marker clicks inspect only S5 receipts and detach without changing orders or drawings", async () => {
  const onSelectS5 = jest.fn(), onOrderChange = jest.fn();
  const signal = { event: { id: "abc:1", side: "CE" }, time: bars[9].time, price: 109.5 };
  const detach = jest.fn();
  createSeriesMarkers.mockClear().mockReturnValueOnce({ detach });
  await render({ s5Signals: [signal], onSelectS5, onOrderChange });
  const chart = mockCharts[0];
  expect(createSeriesMarkers).toHaveBeenCalledWith(chart.series[0], [expect.objectContaining({
    id: "s5:abc:1", price: 109.5, time: bars[9].time, position: "atPriceMiddle", text: "S5 CE · observed",
  })], { autoScale: false });
  const inspect = chart.subscribeClick.mock.lastCall[0];
  inspect({ hoveredObjectId: "journal:abc:1" });
  expect(onSelectS5).not.toHaveBeenCalled();
  inspect({ hoveredObjectId: "s5:abc:1" });
  expect(onSelectS5).toHaveBeenCalledWith("abc:1");
  expect(onOrderChange).not.toHaveBeenCalled();
  expect(mockManagers[0].update).not.toHaveBeenCalled();
  await render({ s5Signals: [{ ...signal }], onSelectS5, onOrderChange });
  expect(createSeriesMarkers).toHaveBeenCalledTimes(1);
  await render({ onReplayPick: jest.fn(), s5Signals: [signal], onSelectS5, onOrderChange });
  expect(chart.unsubscribeClick).toHaveBeenCalledWith(inspect);
  expect(detach).toHaveBeenCalledTimes(1);
});

test("ASTRA and observer markers cannot select each other's receipts or change an order", async () => {
  const onSelectS5 = jest.fn(), onSelectAstra = jest.fn(), onOrderChange = jest.fn();
  const point = { time: bars[9].time, price: 109.5, event: { id: "same", strategy: "S3", side: "PE" } };
  const detach = jest.fn();
  createSeriesMarkers.mockClear().mockReturnValue({ detach });
  await render({ s5Signals: [point], astraSignals: [point], astraSynthetic: true, onSelectS5, onSelectAstra, onOrderChange });
  const chart = mockCharts[0];
  expect(createSeriesMarkers).toHaveBeenCalledWith(chart.series[0], [expect.objectContaining({
    id: "astra:same", price: point.price, time: point.time, text: "ASTRA S3 PE · synthetic",
  })], { autoScale: false });
  for (const [callback] of chart.subscribeClick.mock.calls.slice(-2)) callback({ hoveredObjectId: "astra:same" });
  expect(onSelectAstra).toHaveBeenCalledWith("same");
  expect(onSelectS5).not.toHaveBeenCalled();
  expect(onOrderChange).not.toHaveBeenCalled();
  await render({ s5Signals: [], astraSignals: [], onSelectS5, onSelectAstra, onOrderChange });
  await render({ onReplayPick: jest.fn(), s5Signals: [point], astraSignals: [point], onSelectS5, onSelectAstra, onOrderChange });
  expect(createSeriesMarkers).toHaveBeenCalledTimes(2);
  expect(detach).toHaveBeenCalledTimes(2);
  createSeriesMarkers.mockReset();
});

test.each([["S6", "fixed_cash_v1", "Fixed NSE cash"], ["S6", "daily_cash_v1", "Daily NSE cash"],
  ["S2", "preopen_cycle_v1", "Prior days + WS"]])(
  "%s local chart markers label the evidence source", async (strategy, variant, label) => {
    const event = { id: "local", mode: "local_ws_v1", kind: "signal", strategy, variant, side: "CE" };
    await render({ liveSignals: [{ event, time: bars[9].time, price: 109.5 }] });
    expect(createSeriesMarkers.mock.lastCall[1][0]).toMatchObject({
      id: "astra-live:local", text: strategy + " BUY CE · " + label,
    });
  });

test("ASTRA Live groups shared points, preserves hover and click IDs, and never draws premium guides on spot", async () => {
  const onSelectLive = jest.fn(), onHoverLive = jest.fn(), onOrderChange = jest.fn();
  const event = { id: "first", kind: "signal", strategy: "S1", side: "CE", premium: 51, stop: 41, target: 71 };
  const point = { time: bars[9].time, price: 109.5 };
  const liveSignals = [{ ...point, event }, { ...point, event: { ...event, id: "second", side: "PE" } }];
  await render({ liveSignals, liveDetail: event, onSelectLive, onHoverLive, onOrderChange });
  const chart = mockCharts[0];
  expect(createSeriesMarkers.mock.lastCall[1]).toEqual([expect.objectContaining({
    ...point, id: "astra-live:first", shape: "square", text: "Conflict +1",
  })]);
  const click = chart.subscribeClick.mock.lastCall[0], hover = chart.subscribeCrosshairMove.mock.lastCall[0];
  click({ hoveredObjectId: "astra:first" });
  expect(onSelectLive).not.toHaveBeenCalled();
  hover({ hoveredObjectId: "astra-live:first" });
  click({ hoveredObjectId: "astra-live:first" });
  expect(onHoverLive).toHaveBeenCalledWith(["first", "second"]);
  expect(onSelectLive).toHaveBeenCalledWith(["first", "second"]);
  expect(chart.series[0].createPriceLine).not.toHaveBeenCalled();
  expect(onOrderChange).not.toHaveBeenCalled();
  await render({ liveSignals: [{ ...point, event: { ...event, arbitration: "SIDE_CONFLICT" } }] });
  expect(createSeriesMarkers.mock.lastCall[1][0].text).toBe("Conflict");
  await render({ liveSignals: [{ ...point, event: { ...event, reason: "SIDE_CONFLICT" } }] });
  expect(createSeriesMarkers.mock.lastCall[1][0].text).toBe("Conflict");
  await render({ liveSignals, onReplayPick: jest.fn() });
  expect(chart.unsubscribeCrosshairMove).toHaveBeenCalledWith(hover);
  expect(chart.unsubscribeClick).toHaveBeenCalledWith(click);
});

test.each([true, false])("outside-candle annotations stay distinct and clickable beside confirmed receipts (paired %s)", async paired => {
  const row = (kind, id, side = "CE") => ({ time: bars[0].time, price: 103,
    event: { chartOnly: kind !== "signal", kind, side, id, strategy: kind === "shadow" ? "S3" : "S5" } });
  const onSelectLive = jest.fn();
  const liveSignals = [row("watch", "a"), row("watch", "b"), row("invalidated", "v", "PE"),
    row("shadow", "s"), row("early", "early"), row("signal", "buy"), row("shadow", "fast")];
  liveSignals.at(-1).event = { ...liveSignals.at(-1).event, variant: "controlled_pullback_1m", mode: "shadow" };
  for (const [id, side, strike] of [["r1", "CE", 84000], ["r2", "PE", 84100], ["r3", "CE", 84000]]) {
    const item = row("shadow", id, side);
    item.event = { ...item.event, mode: "shadow", strategy: "S7", variant: "adaptive_reversal", strike,
      contract_key: "BSE_FO|" + strike + "|2026-12-17" };
    liveSignals.push(item);
  }
  await render({ paired, liveSignals, onSelectLive });
  const markers = createSeriesMarkers.mock.lastCall[1];
  expect(markers).toMatchObject([{ shape: "arrowUp", text: paired ? "" : "S5 BUY CE" }]);
  const chart = mockCharts[0], series = chart.series[0];
  series.detachPrimitive = jest.fn();
  series.priceToCoordinate = value => 240 - value;
  chart.timeScale().timeToIndex.mockReturnValue(0);
  chart.timeScale().timeToCoordinate = () => 294;
  const badges = series.attachPrimitive.mock.calls[0][0];
  const labels = [];
  const context = { measureText: text => ({ width: text.length * 7 }),
    fillText: (text, x, y) => labels.push({ text, x, y, color: context.fillStyle }) };
  for (const fn of ["save", "restore", "beginPath", "moveTo", "lineTo", "stroke", "arc", "rect", "roundRect", "fill"])
    context[fn] = jest.fn();
  badges.paneViews()[0].renderer().draw({ useMediaCoordinateSpace: draw =>
    draw({ context, mediaSize: { width: 300, height: 270 } }) });
  expect(labels).toMatchObject([{ text: "WATCH CE", color: "#fbbf24" },
    { text: "INVALIDATED PE", color: "#fb7185" }, { text: "S3 SHADOW CE", color: "#c4a3ff" },
    { text: "1m EARLY CE", color: "#67e8f9" }, { text: "S3 1m SHADOW CE", color: "#c4a3ff" },
    { text: "S7 SHADOW BUY 84000 CE +1", color: "#c4a3ff" }, { text: "S7 SHADOW BUY 84100 PE", color: "#c4a3ff" }]);
  const wick = series.priceToCoordinate(bars[0].low);
  expect(labels[0].y - 9).toBeGreaterThan(wick + 22);
  expect(badges.hitTest(294, wick + 6)).toBeNull();
  expect(badges.hitTest(294, wick + 19)).toBeNull();
  for (const { x, y, text } of labels) {
    expect(x + context.measureText(text).width).toBeLessThan(300);
    const hit = badges.hitTest(x + 5, y);
    expect(hit.zOrder).toBe("top");
    chart.subscribeClick.mock.lastCall[0]({ hoveredObjectId: hit.externalId });
  }
  chart.subscribeClick.mock.lastCall[0]({ hoveredObjectId: markers[0].id });
  expect(onSelectLive.mock.calls).toEqual([[["a", "b"]], ["v"], ["s"], ["early"], ["fast"], [["r1", "r3"]], ["r2"], ["buy"]]);
  await render();
  expect(series.detachPrimitive).toHaveBeenCalledWith(badges);
});

test("TEST BUY shares label placement only, with separate click handling and no replay or index guides", async () => {
  const onSelectLive = jest.fn(), select = jest.fn();
  const liveSignals = [{ time: bars[0].time, price: 101, event: { id: "same", kind: "signal", strategy: "S5", side: "CE" } }];
  const event = { id: "same", side: "CE", instrument_key: "NSE_FO|123", expiry: "2026-12-29", strike: 25000,
    entry: 103, stop: 97, target: 110 };
  const testCalls = { markers: [{ time: bars[0].time, id: "astra-test:same", ids: ["same"], text: "TEST BUY CE",
    color: "#5eead4", badge: "test" }], select, detail: { event } };
  await render({ liveSignals, onSelectLive, testCalls });
  const chart = mockCharts[0], series = chart.series[0];
  series.detachPrimitive = jest.fn();
  expect(createSeriesMarkers.mock.lastCall[1].map(m => m.id)).toEqual(["astra-live:same"]);
  const click = chart.subscribeClick.mock.lastCall[0];
  click({ hoveredObjectId: "astra-test:same" });
  expect(select).toHaveBeenCalledWith("same");
  expect(onSelectLive).not.toHaveBeenCalled();
  click({ hoveredObjectId: "astra-live:same" });
  expect(onSelectLive).toHaveBeenCalledWith("same");
  expect(select).toHaveBeenCalledTimes(1);
  expect(series.createPriceLine).not.toHaveBeenCalled();
  await render({ testCalls, replaying: true });
  expect(series.detachPrimitive).toHaveBeenCalled();
  expect(chart.unsubscribeClick).toHaveBeenCalledWith(click);
});

test("only a selected, unexpired exact test contract gets temporary TEST price lines", async () => {
  const instrument = { kind: "option", symbol: "NIFTY", underlying_key: "NSE_INDEX|Nifty 50", instrument_key: "NSE_FO|123",
    expiry: "2026-12-29", strike: 25000, option_type: "PE" };
  const event = { ...instrument, side: "PE", entry: 101, stop: 90, target: 120 };
  const draw = (patch = {}, expired = false) => render({ instrument, testCalls: { detail: { event: { ...event, ...patch }, expired } } });
  await draw({ expiry: "2026-12-31" });
  const series = mockCharts[0].series[0];
  expect(series.createPriceLine).not.toHaveBeenCalled();
  await draw();
  expect(series.createPriceLine.mock.calls.map(([p]) => [p.title, p.price])).toEqual([
    ["TEST · Entry ref", 101], ["TEST · Stop", 90], ["TEST · Target", 120]]);
  await draw({}, true);
  expect(series.removePriceLine).toHaveBeenCalledTimes(3);
});

test("paired live keeps opening pins neutral, armed watches hollow and conflicts undirected", async () => {
  const row = (index, kind, side, id) => ({ time: bars[index].time, price: 100 + index, event: { kind, side, id } });
  const liveSignals = [
    row(0, "setup", "CE", "call"), row(0, "setup", "PE", "put"),
    row(1, "armed", "CE", "watch-call"), row(2, "armed", "PE", "watch-put"),
    row(3, "invalidated", "CE", "void"),
    row(4, "signal", "CE", "conflict"), row(4, "signal", "PE", "other"),
    row(5, "signal", "CE", "confirmed"),
  ];
  const onSelectLive = jest.fn(), onHoverLive = jest.fn();
  await render({ paired: true, liveSignals, onSelectLive, onHoverLive });
  const markers = createSeriesMarkers.mock.lastCall[1];
  expect(markers).toMatchObject([
    { shape: "circle", text: "", id: "astra-live:call" },
    { size: 0, text: "△", id: "astra-live:watch-call" },
    { size: 0, text: "▽", id: "astra-live:watch-put" },
    { size: 0, text: "×" },
    { shape: "square", text: "" },
    { shape: "arrowUp", position: "belowBar", color: "#55bdff", size: 1.4, text: "" },
  ]);
  const chart = mockCharts[0];
  chart.subscribeClick.mock.lastCall[0]({ hoveredObjectId: markers[0].id });
  chart.subscribeCrosshairMove.mock.lastCall[0]({ hoveredObjectId: markers[2].id });
  expect(onSelectLive).toHaveBeenCalledWith(["call", "put"]);
  expect(onHoverLive).toHaveBeenCalledWith("watch-put");
});

test("paired PE arrows follow the displayed price and retain tick receipts and dated premium guards", async () => {
  const instrument = { kind: "option", symbol: "SENSEX", instrument_key: "BSE_FO|456", expiry: "2026-12-17",
    option_type: "PE", strike: 84000 };
  const event = { ...instrument, side: "PE", kind: "signal", id: "put", signal_id: "put", premium: 121, stop: 101, target: 175 };
  const time = bars[3].time, onSelectLive = jest.fn();
  await render({ paired: true, liveSignals: [{ event, time, price: 84001 }], liveDetail: event });
  expect(createSeriesMarkers.mock.lastCall[1]).toMatchObject([
    { shape: "arrowDown", position: "aboveBar", color: "#ffe45d", size: 1.4, text: "", price: 84001 },
  ]);
  expect(mockCharts[0].series[0].createPriceLine).not.toHaveBeenCalled();
  const props = { paired: true, instrument, onSelectLive, liveSignals: [{ event, time, price: 121 }],
    liveLifecycle: [
      { time, price: 121, event: { kind: "trail", signal_id: "put", id: "trail" } },
      { time: bars[4].time, price: 175, event: { kind: "target", stage: 1, signal_id: "put", id: "touch" } },
    ] };
  await render({ ...props, liveDetail: { ...event, expiry: "2026-12-24" } });
  const chart = mockCharts.at(-1), series = chart.series[0];
  expect(series.createPriceLine).not.toHaveBeenCalled();
  await render({ ...props, liveDetail: event });
  expect(series.createPriceLine.mock.calls.map(([line]) => line.price)).toEqual([121, 101, 175]);
  const markers = createSeriesMarkers.mock.lastCall[1];
  expect(markers).toMatchObject([
    { shape: "arrowUp", position: "belowBar", color: "#ffe45d", size: 1.4, text: "", id: "astra-live:put", price: 121 },
    { text: "T1 touch", id: "astra-step:touch", price: 175 },
  ]);
  for (const marker of markers) chart.subscribeClick.mock.lastCall[0]({ hoveredObjectId: marker.id });
  expect(onSelectLive.mock.calls).toEqual([["put"], ["put"]]);
});

test.each([false, true])("light chart buys use contrasting call and put inks (paired %s)", async paired => {
  const liveSignals = ["CE", "PE"].map((side, i) => ({ time: bars[i].time, price: 99 + i,
    event: { strategy: "S1", kind: "signal", id: side, side } }));
  await render({ chartBackground: "white", paired, liveSignals });
  expect(createSeriesMarkers.mock.lastCall[1]).toMatchObject([
    { position: "belowBar", shape: "arrowUp", size: 1.4, color: "#0757bd", text: paired ? "" : "S1 BUY CE" },
    { position: "aboveBar", shape: "arrowDown", size: 1.4, color: "#7723af", text: paired ? "" : "S1 BUY PE" },
  ]);
});

test("a replay signal and entry sharing a price and candle have one label and both receipt IDs", async () => {
  const point = { time: bars[9].time, price: 109.5 };
  const event = { id: "s", kind: "signal", strategy: "S5", side: "PE", signal_id: "s" };
  const onHoverAstra = jest.fn();
  await render({ astraSignals: [{ ...point, event }], onHoverAstra,
    astraLifecycle: [{ ...point, event: { ...event, id: "f", kind: "fill" } }] });
  const markers = createSeriesMarkers.mock.lastCall[1];
  expect(markers.map(m => m.text)).toEqual(["ASTRA S5 PE + Entry · offline"]);
  mockCharts[0].subscribeCrosshairMove.mock.lastCall[0]({ hoveredObjectId: markers[0].id });
  expect(onHoverAstra).toHaveBeenCalledWith(["s", "f"]);
});

test("ASTRA guides require an exact dated option and are removed on deselection", async () => {
  const instrument = { kind: "option", symbol: "SENSEX", instrument_key: "BSE_FO|456", expiry: "2026-12-17",
    option_type: "PE", strike: 84000 };
  const event = { ...instrument, side: "PE", kind: "signal", premium: 121, stop: 101, target: 175 };
  await render({ instrument, liveDetail: { ...event, expiry: "2026-12-24" } });
  const series = mockCharts[0].series[0];
  expect(series.createPriceLine).not.toHaveBeenCalled();
  await render({ instrument, liveDetail: event });
  expect(series.createPriceLine.mock.calls.map(([line]) => line.price)).toEqual([121, 101, 175]);
  await render({ instrument });
  expect(series.removePriceLine).toHaveBeenCalledTimes(3);
});

test("S7 inspection only draws temporary shadow guides for the exact premium contract", async () => {
  const instrument = { kind: "option", symbol: "SENSEX", instrument_key: "BSE_FO|456", expiry: "2026-12-17",
    option_type: "PE", strike: 84000 };
  const event = { ...instrument, side: "PE", kind: "shadow", chartOnly: true, strategy: "S7", mode: "shadow",
    details: { premium_basis: "Best ask" }, premium: 100, stop: 89, target: 120, target2: 130 };
  await render({ instrument: INDEX_SHORTCUTS[2], liveDetail: event });
  expect(mockCharts[0].series[0].createPriceLine).not.toHaveBeenCalled();
  await render({ instrument, liveDetail: { ...event, side: "CE" } });
  const series = mockCharts.at(-1).series[0];
  expect(series.createPriceLine).not.toHaveBeenCalled();
  await render({ instrument, liveDetail: event });
  expect(series.createPriceLine.mock.calls.map(([line]) => [line.price, line.title])).toEqual([
    [100, "S7 SHADOW · Entry ref"], [89, "S7 SHADOW · Stop"], [120, "S7 SHADOW · Target 1"], [130, "S7 SHADOW · Target 2"]]);
  await render({ instrument });
  expect(series.removePriceLine).toHaveBeenCalledTimes(4);
});

test("T displays two targets and the trail on the option scale only and binds touches to their signal", async () => {
  const instrument = { kind:"option", symbol:"NIFTY", instrument_key:"NSE_FO|170", expiry:"2026-12-22", option_type:"CE", strike:25000 };
  const event = { ...instrument, strategy:"S4", side:"CE", id:"armed-1", signal_id:"armed-1", kind:"signal" };
  const guideModel = {event, entry:90, stop:45, targets:[{price:270},{price:540}], trail:405};
  const liveSignals = [{ event, time:bars[3].time, price:90 }];
  const liveLifecycle = [{event:{kind:"target",signal_id:event.id,id:"touch",stage:1},time:bars[6].time,price:270}];
  const onHoverLive = jest.fn();
  await render({ instrument, guideModel, liveSignals, liveLifecycle, onHoverLive });
  const chart = mockCharts[0], series = chart.series[0];
  expect(series.createPriceLine.mock.calls.map(([line]) => line.price)).toEqual([90,45,270,540,405]);
  expect(createSeriesMarkers.mock.lastCall[1][1]).toMatchObject({text:"T1 touch",price:270});
  chart.subscribeCrosshairMove.mock.lastCall[0]({ hoveredObjectId:"astra-step:touch" });
  expect(onHoverLive).toHaveBeenCalledWith(event.id);
  await render({ instrument, guideModel:{...guideModel, event:{...event,arbitration:"SIDE_CONFLICT"}} });
  expect(series.removePriceLine).toHaveBeenCalledTimes(5);
  expect(series.createPriceLine).toHaveBeenCalledTimes(5);
});

test("a tick trail at entry preserves the original local BUY marker and click ID", async () => {
  const instrument = { kind: "option", symbol: "NIFTY", instrument_key: "NSE_FO|170", expiry: "2026-12-22",
    option_type: "CE", strike: 25000 };
  const event = { ...instrument, strategy: "S2", side: "CE", id: "s2", signal_id: "s2", kind: "signal",
    mode: "local_ws_v1", variant: "preopen_cycle_v1" };
  const point = { time: bars[3].time, price: 90 };
  const liveSignals = [{ ...point, event }];
  const liveLifecycle = [{ ...point, event: { kind: "trail", signal_id: event.id, id: event.id + ":tick:2" } }];
  const onSelectLive = jest.fn();
  await render({ instrument, liveSignals, liveLifecycle, onSelectLive });
  expect(createSeriesMarkers.mock.lastCall[1]).toEqual([
    expect.objectContaining({ id: "astra-live:s2", text: "S2 BUY CE · Prior days + WS", ...point }),
  ]);
  mockCharts[0].subscribeClick.mock.lastCall[0]({ hoveredObjectId: "astra-live:s2" });
  expect(onSelectLive).toHaveBeenCalledWith(event.id);
});

test("simultaneous CE and PE clicks return both original IDs without choosing or trading a leg", async () => {
  const point = { time: bars[9].time, price: 109.5 };
  const onSelectS5 = jest.fn(), onOrderChange = jest.fn();
  const rows = ["CE", "PE"].map(side => ({ ...point, event: {
    id: "s5-current-close-v2:NIFTY:2026-12-15:570:" + side + ":signal", side } }));
  createSeriesMarkers.mockClear().mockReturnValueOnce({ detach: jest.fn() });
  await render({ s5Signals: rows, onSelectS5, onOrderChange });
  expect(createSeriesMarkers.mock.lastCall[1]).toEqual([
    expect.objectContaining({ ...point, text: "S5 CE + PE · observed" }),
  ]);
  const inspect = mockCharts[0].subscribeClick.mock.lastCall[0];
  inspect({ hoveredObjectId: createSeriesMarkers.mock.lastCall[1][0].id });
  expect(onSelectS5).toHaveBeenCalledWith(rows.map(row => row.event.id));
  expect(onOrderChange).not.toHaveBeenCalled();
  expect(mockManagers[0].update).not.toHaveBeenCalled();
});

test("semantic drawing changes save to the selected contract and restore after remount", async () => {
  const drawing = { id: "test-line", kind: "horizontal-line", points: [{ time: 100, price: 120 }], style: { color: "#abc", width: 1 } };
  saveDrawingEnvelope(localStorage, initial.instrument, [drawing]); await render();
  expect(mockManagers[0].importJSON).toHaveBeenCalledWith([expect.objectContaining({ id: "test-line", kind: "horizontal-line", points: drawing.points })]);
  await act(async () => mockManagers[0].listeners.change([{ ...drawing, points: [{ time: 100, price: 130 }] }]));
  expect(readDrawingEnvelope(localStorage, initial.instrument).drawings[0].anchors[0].price).toBe(130);
  await render({ instrument: INDEX_SHORTCUTS[1] });
  expect(mockManagers[0].destroy).toHaveBeenCalledTimes(1); expect(mockCharts[0].remove).toHaveBeenCalledTimes(1);
  expect(mockManagers[1].importJSON).toHaveBeenCalledWith([]);
});

test("collapsing drawing controls cancels placement and retains the canvas and saved drawings", async () => {
  saveDrawingEnvelope(localStorage, initial.instrument, [
    { id: "saved-line", kind: "horizontal-line", points: [{ time: 100, price: 120 }], style: { color: "#ffffff", width: 1 } },
  ]);
  await render();
  const canvas = container.querySelector('[data-testid="chart-canvas"]');
  await act(async () => container.querySelector('[aria-label="Trend line"]').click());
  expect(mockManagers[0].setTool).toHaveBeenLastCalledWith("trend-line");

  await render({ showDrawingTools: false });
  expect(container.querySelector('[aria-label="Drawing tools"]')).toBeNull();
  expect(container.querySelector('[aria-label="Drawing style"]')).toBeNull();
  expect(mockManagers[0].setTool).toHaveBeenLastCalledWith(null);
  expect(mockManagers[0].setDrawingsVisible).not.toHaveBeenCalled();
  expect(mockManagers[0].destroy).not.toHaveBeenCalled();
  expect(readDrawingEnvelope(localStorage, initial.instrument).drawings[0].id).toBe("saved-line");

  await render();
  expect(container.querySelector('[aria-label="Select / crosshair"]').getAttribute('aria-pressed')).toBe("true");
  expect(container.querySelector('[data-testid="chart-canvas"]')).toBe(canvas);
});

test("position protection slices create separate read-only price lines and replace summary stop/target", async () => {
  await render({ positions: [{ id: "position", origin: "broker", fresh: true, quantity: 30, pnl: 500, entry_price: 110, stop_price: 999, target_price: 888,
    protection_levels: [{ id: "one", kind: "stop", price: 100, quantity: 10 }, { id: "two", kind: "stop", price: 104, quantity: 20 }, { id: "target", kind: "target", price: 150 }] }] });
  const prices = mockCharts[0].series[0].createPriceLine.mock.calls.map(([line]) => line.price);
  expect(prices).toEqual([110, 100, 104, 150]);
  expect(container.querySelector('[aria-label="On-chart unrealized profit and loss"]').textContent).toContain("+₹500.00");
  expect(container.textContent).not.toMatch(/Place order|Buy|Sell/);
});

test("indicator panes render separately; daily VWAP remains unavailable", async () => {
  await render({ volumeAvailable: true, timeframe: "1d", configs: [{ id: "ema", enabled: true, params: { period: 20 } }, { id: "rsi", enabled: true, params: { period: 14 } }, { id: "vwap", enabled: true, params: {} }] });
  expect(mockCharts[0].series.filter((item) => item.kind === "line").map((item) => item.index)).toEqual([0, 1]);
  expect(container.textContent).toContain("Session VWAP is unavailable on daily or weekly candles");
  expect(container.querySelector('a[href="https://www.tradingview.com/lightweight-charts/"]')).not.toBeNull();
});

test("multiple EMA series retain their own values and update style/title without recreating the other", async () => {
  const configs = [{ id: "ema", instanceId: "fast", enabled: true, params: { period: 5 }, color: "#ff0000", lineWidth: 2 },
    { id: "ema", instanceId: "slow", enabled: true, params: { period: 20 }, color: "#00ff00", lineWidth: 3 }];
  await render({ configs });
  const [fast, slow] = mockCharts[0].series.filter(row => row.kind === "line");
  expect(fast.setData.mock.calls[0][0]).not.toEqual(slow.setData.mock.calls[0][0]);
  await render({ configs: [configs[0], { ...configs[1], params: { period: 30 }, color: "#0000ff", lineWidth: 4 }] });
  expect(mockCharts[0].addSeries).toHaveBeenCalledTimes(3);
  expect(slow.applyOptions).toHaveBeenLastCalledWith({ title: "EMA 30", color: "#0000ff", lineWidth: 4 });
  await render({ configs: [configs[1]] });
  expect(mockCharts[0].removeSeries).toHaveBeenCalledWith(fast);
  expect(mockCharts[0].removeSeries).not.toHaveBeenCalledWith(slow);
});

test("each RSI pane paints its own plotted value on updates, crosshair, warmup and leave", async () => {
  const configs = [
    { id: "rsi", instanceId: "fast", enabled: true, params: { period: 2 } },
    { id: "rsi", instanceId: "slow", enabled: true, params: { period: 5 } },
    { id: "atr", enabled: true, params: { period: 3 } },
  ];
  const candles = [100, 99, 98, 103, 105, 106, 104, 107].map((close, i) => ({
    ...bars[i], open: close, high: close + 1, low: close - 1, close,
  }));
  await render({ configs, bars: candles });
  const [price, fast, slow, atr] = mockCharts[0].series;
  expect([fast.index, slow.index, atr.index]).toEqual([1, 2, 3]);
  expect(price.attachPrimitive).not.toHaveBeenCalled();
  expect(atr.attachPrimitive).not.toHaveBeenCalled();

  const textDrawn = series => {
    expect(series.attachPrimitive).toHaveBeenCalledTimes(1);
    const primitive = series.attachPrimitive.mock.calls[0][0];
    const context = { save: jest.fn(), restore: jest.fn(), fillRect: jest.fn(), measureText: text => ({ width: text.length * 6 }), fillText: jest.fn() };
    primitive.paneViews()[0].renderer().draw({ useMediaCoordinateSpace: draw => draw({ context }) });
    return context.fillText.mock.calls[0][0];
  };
  const check = (index, noPoint = false) => {
    for (const series of [fast, slow]) {
      const value = noPoint ? null : series.dataByIndex(index)?.value;
      const formatted = Number.isFinite(value) ? value.toFixed(2) : "—";
      expect(textDrawn(series)).toBe(`${series.options.title}  ${formatted}`);
    }
  };
  const crosshair = mockCharts[0].subscribeCrosshairMove.mock.calls[0][0];
  const hover = async index => act(async () => crosshair({
    logical: index, time: candles[index]?.time, point: { x: 20, y: 10 }, seriesData: new Map(), sourceEvent: {},
  }));
  check(7);
  expect(textDrawn(fast).split("  ")[1]).not.toBe(textDrawn(slow).split("  ")[1]);
  await hover(6);
  check(6);
  await hover(2);
  expect(textDrawn(fast)).toBe("RSI 2  0.00");
  expect(textDrawn(slow)).toBe("RSI 5  —");
  await hover(9);
  check(9, true);
  await act(async () => crosshair({ seriesData: new Map() }));
  check(7);
  const priorText = textDrawn(fast);
  await render({ configs, bars: [...candles, { ...candles[0], time: bars[8].time }] });
  check(8);
  expect(textDrawn(fast)).not.toBe(priorText);
  expect(mockCharts).toHaveLength(1);
});

test("drawing style edits affect the selected drawing, save it, and leave other drawings intact", async () => {
  const rows = ["a", "b"].map((id, i) => ({ id, kind: "ray", points: [{ time: 100, price: 10 + i }, { time: 200, price: 20 + i }], style: { color: "#3b82f6", width: 2, extendRight: true } }));
  saveDrawingEnvelope(localStorage, initial.instrument, rows); await render();
  await act(async () => mockManagers[0].select(["a"]));
  await act(async () => container.querySelector('[aria-label="Drawing color #fbbf24"]').click());
  const select = container.querySelector('[aria-label="Drawing line width"]');
  await act(async () => { select.value = "4"; select.dispatchEvent(new Event("change", { bubbles: true })); });
  const saved = readDrawingEnvelope(localStorage, initial.instrument).drawings;
  expect(saved[0].style).toMatchObject({ color: "#fbbf24", width: 4, extendRight: true });
  expect(saved[1].style).toMatchObject({ color: "#3b82f6", width: 2 });
  expect(saved[0].anchors).toEqual(rows[0].points);
  for (const label of ["Arrow", "Ray", "Horizontal ray", "Vertical line", "Ruler (price and time)"]) expect(container.querySelector(`[aria-label="${label}"]`)).not.toBeNull();
});

test("crosshair synchronization uses the containing target interval without extending past loaded bars", () => {
 const target = [{ time: 100, close: 10 }, { time: 400, close: 11 }];
 expect(crosshairTarget(target, 220, "5m")).toEqual(target[0]);
 expect(crosshairTarget(target, 400, "5m")).toEqual(target[1]);
 expect(crosshairTarget(target, 700, "5m")).toBeNull();
 expect(crosshairTarget(target, 99, "5m")).toBeNull();
});

test("toolbar activates native Fibonacci and both position projection tools with placement instructions", async () => {
  await render();
  for (const [label, kind, hint] of [
    ["Fibonacci retracement", "fib-retracement", "Click start, then end"],
    ["Long position projection", "long-position", "Click entry, then drag target and stop"],
    ["Short position projection", "short-position", "Click entry, then drag target and stop"],
  ]) {
    const button = container.querySelector(`[aria-label="${label}"]`);
    await act(async () => button.click());
    expect(mockManagers[0].setTool).toHaveBeenLastCalledWith(kind);
    expect(button.getAttribute("aria-pressed")).toBe("true");
    expect(container.querySelector(".chart-drawing-hint").textContent).toContain(hint);
  }
});

test("focus a paper entry on its actual candle and reject times outside the loaded series", async () => {
  const onRuntime = jest.fn();
  await render({onRuntime});
  const { focusPaperFill, timeScale } = onRuntime.mock.calls[0][0];
  const scale = mockCharts[0].timeScale();
  expect(timeScale).toBe(scale);
  scale.timeToIndex.mockReturnValue(32);
  scale.setVisibleLogicalRange.mockClear();
  expect(focusPaperFill((bars[0].time - 1) * 1000)).toBe(false);
  expect(scale.setVisibleLogicalRange).not.toHaveBeenCalled();
  await act(async () => { expect(focusPaperFill(bars[0].time * 1000 + 523)).toBe(true); });
  expect(scale.setVisibleLogicalRange).toHaveBeenCalledWith({ from: 14, to: 50 });
});

test("mouse leave clears synchronized cursors without relaying programmatic clears", async () => {
 const onCrosshair = jest.fn(), onRuntime = jest.fn();
 await render({onCrosshair, onRuntime});
 const callback = mockCharts[0].subscribeCrosshairMove.mock.calls[0][0];
 await act(async () => callback({time:bars[0].time, seriesData:new Map(), sourceEvent:{}}));
 expect(onCrosshair).toHaveBeenLastCalledWith(bars[0].time);
 await act(async () => callback({time:undefined, seriesData:new Map()}));
 expect(onCrosshair).toHaveBeenLastCalledWith(null);
 onCrosshair.mockClear();
 mockCharts[0].clearCrosshairPosition = jest.fn(() => callback({time:undefined, seriesData:new Map()}));
 await act(async () => onRuntime.mock.calls[0][0].setCrosshair(null));
 expect(onCrosshair).not.toHaveBeenCalled();
});

test("paired cursor reports the peer's own OHLC and clears on a missing bar", async () => {
  const onRuntime = jest.fn();
  await render({ paired: true, onRuntime });
  const { setCrosshair } = onRuntime.mock.calls[0][0];
  await act(async () => setCrosshair(bars[4].time));
  expect(container.querySelector(".chart-ohlc").textContent).toContain("105.00");
  expect(mockCharts[0].setCrosshairPosition).toHaveBeenCalledWith(105, bars[4].time, expect.anything());
  await act(async () => setCrosshair(bars[0].time - 60));
  expect(mockCharts[0].clearCrosshairPosition).toHaveBeenCalled();
  expect(container.querySelector(".chart-ohlc").textContent).toContain("140.00");
});
