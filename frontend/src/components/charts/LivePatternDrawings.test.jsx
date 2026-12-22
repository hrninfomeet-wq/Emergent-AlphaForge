import React, { act } from "react";
import { createRoot } from "react-dom/client";
import LivePatternDrawings from "./LivePatternDrawings";
import { chartPalette } from "./chartTheme";

const bars = [{ time: 60, close: 25302 }, { time: 120, close: 25310 }, { time: 180, close: 25320 }];
const structure = {
  as_of: 180,
  lines: [
    { kind: "support", from_time: 60, from_price: 25310, to_time: 120, to_price: 25312.5, price: 25312.5, confirmed_time: 120 },
    { kind: "resistance", from_time: null, from_price: null, to_time: 180, to_price: 25350, price: 25350, confirmed_time: 120 },
  ],
  event: { kind: "low_reclaim", time: 120, price: 25321 },
};
const prediction = {
  status: "logged", source_time: 180, target_time: 240, target_end: 300, timeframe: "1m",
  predicted_close: 25330, zone_low: 25315, zone_high: 25345,
};

function harness() {
  let primitive;
  const timeScale = {
    timeToCoordinate: jest.fn(t => ({ 60: 100, 120: 120, 180: 140, 240: 160 })[t] ?? null),
    timeToIndex: jest.fn(() => 2),
    logicalToCoordinate: jest.fn(() => 160),
  };
  const chart = { timeScale: () => timeScale };
  const requestUpdate = jest.fn();
  const series = {
    priceToCoordinate: price => 25400 - price,
    attachPrimitive: jest.fn(layer => { primitive = layer; layer.attached({ chart, series, requestUpdate }); }),
    detachPrimitive: jest.fn(layer => layer.detached()),
    setData: jest.fn(),
  };
  const root = createRoot(document.createElement("div"));
  const context = Object.fromEntries([
    "save", "restore", "beginPath", "rect", "clip", "moveTo", "lineTo", "stroke", "setLineDash",
    "fillRect", "strokeRect", "strokeText", "fillText", "closePath", "fill",
  ].map(name => [name, jest.fn()]));
  context.measureText = text => ({ width: text.length * 6 });
  const strokes = [];
  context.stroke.mockImplementation(() => strokes.push({
    color: context.strokeStyle, from: context.moveTo.mock.lastCall, to: context.lineTo.mock.lastCall,
  }));
  const arrows = [];
  context.fill.mockImplementation(() => arrows.push({
    color: context.fillStyle, tip: context.moveTo.mock.lastCall, wing: context.lineTo.mock.lastCall,
  }));
  return {
    series, timeScale, context, strokes, arrows,
    render: props => act(() => root.render(<LivePatternDrawings
      chart={chart} series={series} bars={bars} structure={structure} prediction={prediction}
      now={250000} timeframe="1m" {...props} />)),
    unmount: () => act(() => root.unmount()),
    draw: (width = 500) => primitive?.paneViews()[0].renderer().draw({
      useMediaCoordinateSpace: draw => draw({ context, mediaSize: { width, height: 200 } }),
    }),
    labels: () => context.fillText.mock.calls.map(([text]) => text),
  };
}

beforeAll(() => { globalThis.IS_REACT_ACT_ENVIRONMENT = true; });

test("draws levels and transparent labels with arrows to the event and forecast", () => {
  const view = harness();
  view.render({ theme: "white" });
  view.draw();
  expect(view.timeScale.logicalToCoordinate).toHaveBeenCalledWith(3);
  expect(view.context.fillRect).toHaveBeenCalledWith(150, 55, 20, 30);
  expect(view.context.fillRect).toHaveBeenCalledTimes(1);
  expect(view.context.setLineDash).toHaveBeenCalledWith([4, 3]);
  expect(view.context.moveTo).toHaveBeenCalledWith(140, 80);
  expect(view.context.lineTo).toHaveBeenCalledWith(160, 70);
  expect(view.context.moveTo).toHaveBeenCalledWith(100, 90);
  expect(view.context.lineTo).toHaveBeenCalledWith(120, 87.5);
  const { up, down } = chartPalette("white");
  expect(view.strokes).toEqual(expect.arrayContaining([
    { color: up, from: [120, 87.5], to: [168, 87.5] },
    { color: down, from: [120, 50], to: [168, 50] },
  ]));
  expect(view.arrows).toEqual([
    { color: up, tip: [162, 87.5], wing: [167, 92.5] },
    { color: down, tip: [162, 50], wing: [167, 45] },
  ]);
  // Both the shaft and the arrowhead end at the event's own candle and price.
  expect(view.context.lineTo.mock.calls.filter(([x, y]) => x === 120 && y === 79)).toHaveLength(2);
  expect(view.context.lineTo.mock.calls.filter(([x, y]) => x === 160 && y === 70)).toHaveLength(3);
  expect(view.context.rect).toHaveBeenCalledWith(0, 0, 500, 200);
  expect(view.labels()).toEqual([
    "Forecast 25,330.00 · 25,315.00–25,345.00", "Low reclaim · 25,321.00",
  ]);
  expect(view.context.strokeRect).not.toHaveBeenCalled();
  expect(view.context.strokeText.mock.calls).toEqual(view.context.fillText.mock.calls);
  expect(view.series.setData).not.toHaveBeenCalled();
  view.unmount();
});

test("moves a changed level and removes a retired level on the next structure update", () => {
  const view = harness();
  view.render({ prediction: null });
  view.draw();
  view.strokes.length = 0;
  view.arrows.length = 0;
  view.context.fillText.mockClear();
  view.context.lineTo.mockClear();
  view.render({ prediction: null, structure: {
    as_of: 180, lines: [{ ...structure.lines[0], price: 25204 }],
  } });
  view.draw();
  const { up } = chartPalette();
  expect(view.strokes.filter(s => s.color === up)).toEqual([
    { color: up, from: [100, 90], to: [120, 87.5] },
    { color: up, from: [120, 196], to: [168, 196] },
  ]);
  expect(view.arrows).toEqual([{ color: up, tip: [162, 189], wing: [167, 194] }]);
  expect(view.labels()).toEqual([]);
  expect(view.series.attachPrimitive).toHaveBeenCalledTimes(1);
  view.unmount();
});

test.each([
  ["triangle_up", 25315, "Triangle break up", "above 25,315.00"],
  ["triangle_down", 25325, "Triangle break down", "below 25,325.00"],
  ["triangle_up", 25319.999, "Triangle break up", "above guide"],
])("shows %s at the previously confirmed guide and keeps horizontal events distinct", (kind, price, text, detail) => {
  const view = harness();
  const triangle_break = { kind, time: 180, price, close: 25320 };
  view.render({ structure: { ...structure, triangle_break } });
  view.draw();
  expect(view.labels()[0]).toBe(`${text} · Close 25,320.00 ${detail}`);
  expect(view.labels()).toContain("Low reclaim · 25,321.00");
  expect(view.context.lineTo.mock.calls.filter(([x, y]) => x === 140 && y === 25400 - price)).toHaveLength(2);
  view.context.fillText.mockClear();
  view.draw(350);
  expect(view.labels()[0]).toBe(text);
  view.unmount();
});

test.each([{ time: 120 }, { time: 240 }, { close: 25315 }, { close: 25310 }])(
  "suppresses stale, future or unconfirmed triangle breaks %o", changes => {
    const view = harness();
    const triangle_break = { kind: "triangle_up", time: 180, price: 25315, close: 25320, ...changes };
    view.render({ structure: { ...structure, triangle_break } });
    view.draw();
    expect(view.labels().some(label => label.startsWith("Triangle break"))).toBe(false);
    view.unmount();
  },
);

test("uses a forming target's real coordinate and drops the bounds in a narrow pane", () => {
  const view = harness();
  view.render({ bars: [...bars, { time: 240, close: 25322 }] });
  view.draw(350);
  expect(view.timeScale.logicalToCoordinate).not.toHaveBeenCalled();
  expect(view.context.lineTo).toHaveBeenCalledWith(160, 70);
  expect(view.labels()[0]).toBe("Forecast 25,330.00");
  view.unmount();
});

test("keeps compact-pane labels clear of indicator titles while lines stay on their candles", () => {
  const view = harness();
  view.timeScale.timeToCoordinate.mockImplementation(t => ({ 60: 260, 120: 280, 180: 300, 240: 320 })[t] ?? null);
  view.render({ bars: [...bars, { time: 240, close: 25322 }] });
  view.draw(350);
  expect(view.labels()).toContain("Low reclaim");
  expect(view.labels()).toEqual(["Forecast 25,330.00", "Low reclaim"]);
  for (const [caption, x] of view.context.fillText.mock.calls) {
    expect(x + view.context.measureText(caption).width).toBeLessThanOrEqual(270);
  }
  expect(view.context.lineTo.mock.calls.filter(([x, y]) => x === 280 && y === 79)).toHaveLength(2);
  expect(view.context.lineTo).toHaveBeenCalledWith(320, 70);
  expect(view.context.lineTo).toHaveBeenCalledWith(328, 87.5);
  expect(view.arrows.map(a => a.tip)).toEqual([[287, 87.5], [287, 50]]);
  view.unmount();
});

test("extends two actual pivot lines and labels a current converging triangle once", () => {
  const view = harness();
  const lines = [
    structure.lines[0],
    { kind: "resistance", from_time: 60, from_price: 25355, to_time: 120, to_price: 25350, price: 25350 },
  ];
  const current = { ...structure, lines };
  view.render({ structure: current });
  view.draw();
  const regularLabels = view.labels();
  expect(regularLabels).toContain("Forecast 25,330.00 · 25,315.00–25,345.00");
  expect(regularLabels).toContain("Low reclaim · 25,321.00");
  expect(view.context.setLineDash).not.toHaveBeenCalledWith([3, 4]);

  view.context.fillText.mockClear();
  view.context.lineTo.mockClear();
  view.render({ structure: {
    ...current, pattern: { kind: "converging_triangle", time: 180, lower: 25315, upper: 25345 },
  } });
  view.draw();
  expect(view.context.setLineDash.mock.calls.filter(([dash]) => dash.join(",") === "3,4")).toHaveLength(2);
  expect(view.context.lineTo).toHaveBeenCalledWith(140, 85);
  expect(view.context.lineTo).toHaveBeenCalledWith(140, 55);
  const triangle = "Converging triangle · 25,315.00–25,345.00";
  expect(view.labels().filter(label => label === triangle)).toHaveLength(1);
  expect(view.labels().filter(label => label !== triangle)).toEqual(regularLabels);
  expect(view.context.lineTo.mock.calls.filter(([x, y]) => x === 140 && y === 70)).toHaveLength(2);
  view.unmount();
});

test("skips a label whose forecast target is offscreen", () => {
  const view = harness();
  view.timeScale.logicalToCoordinate.mockReturnValue(520);
  view.render({ structure: null });
  view.draw();
  expect(view.labels()).toEqual([]);
  view.unmount();
});

test.each([
  ["expiry", { now: 300000 }],
  ["stale structure", { structure: { ...structure, as_of: 120 } }],
  ["future target mismatch", { prediction: { ...prediction, target_time: 300 } }],
  ["already superseded", { bars: [...bars, { time: 240, close: 25330 }, { time: 300, close: 25320 }] }],
  ["wrong timeframe", { timeframe: "5m" }],
  ["unlogged status", { prediction: { ...prediction, status: "pending" } }],
  ["missing source bar", { bars: [bars[0], bars[1], { time: 240, close: 25330 }] }],
])("suppresses the forecast for %s", (_, props) => {
  const view = harness();
  view.render(props);
  view.draw();
  expect(view.context.setLineDash).not.toHaveBeenCalledWith([4, 3]);
  expect(view.labels().every(label => !label.startsWith("Forecast"))).toBe(true);
  view.unmount();
});

test("can draw forecast independently and hides both live layers when panned into history", () => {
  const view = harness();
  view.render({ structure: null });
  view.draw();
  expect(view.labels()).toEqual(["Forecast 25,330.00 · 25,315.00–25,345.00"]);
  view.render();
  view.context.fillText.mockClear();
  view.timeScale.timeToCoordinate.mockReturnValue(-55);
  view.draw();
  expect(view.labels()).toEqual([]);
  view.unmount();
});

test("expiry removes the projection and toggling off detaches the primitive", () => {
  const view = harness();
  view.render();
  view.draw();
  view.context.fillText.mockClear();
  view.render({ now: 300000 });
  view.draw();
  expect(view.labels()).toEqual(["Low reclaim · 25,321.00"]);
  expect(view.series.attachPrimitive).toHaveBeenCalledTimes(1);
  view.render({ structure: null, prediction: null });
  expect(view.series.detachPrimitive).toHaveBeenCalledWith(view.series.attachPrimitive.mock.calls[0][0]);
  view.context.fillText.mockClear();
  view.draw();
  expect(view.labels()).toEqual([]);
  view.unmount();
});

test("labels a computed replay forecast only on a replaying chart", () => {
  const view = harness();
  const estimate = { ...prediction, status: "replay" };
  view.render({ prediction: estimate });
  view.draw();
  expect(view.labels().some(label => label.includes("forecast"))).toBe(false);
  view.context.fillText.mockClear();
  view.render({ prediction: estimate, replaying: true });
  view.draw();
  expect(view.labels().find(label => label.startsWith("Replay forecast"))).toContain("25,330.00");
  view.unmount();
});
