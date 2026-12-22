import { act } from "react";
import { createRoot } from "react-dom/client";
import OptionBuyProjection, { liveBuyPlan, projectionData, reviewedBuyPlan } from "./OptionBuyProjection";

const now = Date.UTC(2026, 10, 26, 6, 30), day = "2026-11-26";
const sample = { id: "admitted", symbol: "NIFTY", side: "CE", kind: "candidate", status: "pending",
  decision_ms: now - 2000, expires_ms: now + 58000, square_ms: now + 3600000, setup: "breadth_resumption",
  session: day, entry_spot: 25000, target_spot: 25040, invalid_spot: 24980,
  contract: { side: "CE", instrument_key: "NSE_FO|4", strike: 25000, expiry: day } };
const state = { items: [sample], transport: "open", snapshot: { symbol: "NIFTY", current_session: day, as_of_ms: now } };
const lastBar = { time: now / 1000 };

test("only an admitted current-session directional candidate drives an automatic projection", () => {
  expect(liveBuyPlan(state, "NIFTY", now)).toBe(sample);
  expect(liveBuyPlan(state, "SENSEX", now)).toBeNull();
  expect(liveBuyPlan(state, "NIFTY", now, "opening_range_hold")).toBeNull();
  for (const patch of [{ status: "blocked" }, { kind: "research" }, { kind: "experiment" }, { research_only: true }, { session: "2026-11-25" },
    { blocker: "quote missing" }, { contract: null }, { expires_ms: now }, { target_spot: 24800 }]) {
    expect(liveBuyPlan({ ...state, items: [{ ...sample, ...patch }] }, "NIFTY", now)).toBeNull();
  }
  expect(liveBuyPlan({ ...state, transport: "reconnecting" }, "NIFTY", now)).toBeNull();
  expect(liveBuyPlan({ ...state, snapshot: { ...state.snapshot, status: "outside_session" } }, "NIFTY", now)).toBeNull();
  const filled = { ...sample, status: "filled", last_seen_ms: now - 3500 };
  expect(liveBuyPlan({ ...state, items: [filled] }, "NIFTY", now+35000)).toBe(filled);
  expect(liveBuyPlan({ ...state, items: [filled] }, "NIFTY", now+95000)).toBeNull();
});

test("put projection uses bearish spot levels and keeps historical outcomes fixed at their event", () => {
  const put = { ...sample, side: "PE", contract: { ...sample.contract, side: "PE" },
    target_spot: 24960, invalid_spot: 25020, probability: { eligible: true } };
  const current = projectionData(put, "5m", lastBar, 24990);
  expect(current.progress).toContain("+0.50R");
  expect(current.title).toBe("Validated paper buy PE · Pending entry");
  const closed = { ...put, status: "closed", exit_ms: now + 42000 };
  expect(reviewedBuyPlan(closed, null, "NIFTY")).toBeNull();
  expect(reviewedBuyPlan(closed, closed.id, "NIFTY")).toBe(closed);
  const history = projectionData(closed, "1m", { time: lastBar.time+3600 }, 24800);
  expect(history.end).toBe(lastBar.time);
  expect(history.progress).toBeNull();
  expect(history.spot).toBeNull();
  expect(history.title).toContain("Closed");
});

test("ticks update the mounted renderer, risk zones, callout and index progress without shifting levels", async () => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  const root = createRoot(document.createElement("div"));
  const chart = { timeScale: () => ({ timeToCoordinate: t => 125 + (t-lastBar.time)/3, options: () => ({ barSpacing: 10 }) }) };
  const requestUpdate = jest.fn();
  const series = { priceToCoordinate: price => 180 - (price-25000), attachPrimitive: jest.fn(p => p.attached({ chart, series, requestUpdate })),
    detachPrimitive: jest.fn(p => p.detached()) };
  const ctx = { save: jest.fn(), restore: jest.fn(), fillRect: jest.fn(), strokeRect: jest.fn(), arc: jest.fn(),
    beginPath: jest.fn(), moveTo: jest.fn(), lineTo: jest.fn(), stroke: jest.fn(), fill: jest.fn(), setLineDash: jest.fn(),
    measureText: text => ({ width: text.length*6 }), fillText: jest.fn() };
  const target = { useMediaCoordinateSpace: fn => fn({ context: ctx, mediaSize: { width: 700, height: 400 } }) };
  const render = spot => act(async () => root.render(<OptionBuyProjection series={series} plan={sample} lastBar={lastBar}
    timeframe="1m" liveSpot={spot} theme="white" />));
  try {
    await render(25005);
    const primitive = series.attachPrimitive.mock.calls[0][0];
    const draw = () => primitive.paneViews().forEach(v => v.renderer().draw(target));
    draw();
    expect(ctx.fillRect.mock.calls.slice(0,2)).toEqual([[100,140,30,40],[100,180,30,20]]);
    expect(ctx.fillText.mock.calls.map(call => call[0])).toContain("Paper buy CE · Pending entry");
    expect(primitive.data.progress).toContain("+0.25R");
    await render(25015); draw();
    expect(primitive.data.progress).toContain("+0.75R");
    expect(primitive.data).toMatchObject({ entry: 25000, stop: 24980, target: 25040 });
    expect(ctx.arc.mock.calls.at(-1)[1]).toBe(165);
    expect(series.attachPrimitive).toHaveBeenCalledTimes(1);
  } finally { await act(async () => root.unmount()); }
  expect(series.detachPrimitive).toHaveBeenCalledTimes(1);
});
