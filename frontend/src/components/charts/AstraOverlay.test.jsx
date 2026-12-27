import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { apiClient } from "../../lib/api";
import { DEFAULTS, KEY, restore } from "../../lib/astraReplay";
import { instrumentIdentity } from "../../lib/chartModel";
import { INDEX_SHORTCUTS } from "./chartPresentation";
import { s5Subject } from "./S5Observations";
import { astraView, AstraStatus, useAstraOverlay } from "./AstraOverlay";
import ChartTile from "./ChartTile";
import { chartAnalysisApi } from "../../lib/chartAnalysisApi";

jest.mock("../../lib/api", () => ({ apiClient: { get: jest.fn(), post: jest.fn() } }));
jest.mock("./AstraExperiments", () => ({ useTestCalls: () => null }));
jest.mock("./useChartData", () => instrument => ({ instrument, bars: mockBars, positions: [], warnings: [] }));
jest.mock("./useChartAnalysis", () => ({ __esModule: true, ...jest.requireActual("./useChartAnalysis"),
  default: () => ({ strategyIds: [] }) }));
jest.mock("./ChartCanvas", () => ({ astraSignals, onSelectAstra, onReplayPick, replayControls }) => <div>
  {replayControls}
  {onReplayPick && <button data-pick onClick={() => onReplayPick(mockBars[1].time)}>Pick candle</button>}
  {astraSignals?.map(({ event, price }) => <button key={event.id} data-receipt={event.id}
    onClick={() => onSelectAstra(event.id)}>{price}</button>)}
</div>);

const session = "2026-12-22";
const later = "2027-01-05";
const start = Date.parse(session + "T09:25:00+05:30");
const decision = start + 10000;
const now = decision + 12000;
const mockBars = [{ time: start / 1000 - 60 }, { time: start / 1000 }];
const index = INDEX_SHORTCUTS[0];
const option = { kind: "option", instrument_key: "NSE_FO|101", underlying_key: index.instrument_key,
  strike: 25100, expiry: session, option_type: "CE" };
const subject = (instrument, tf) => s5Subject(instrument, instrumentIdentity(instrument), tf);
const term = { instrument_key: option.instrument_key, contract_key: "NSE_FO|101|" + session, side: "CE",
  expiry: session, strike: option.strike };
const id = `astra-replay-v1:NIFTY:${session}:${decision}:S5:CE:signal`;
const signal = { ...term, id, signal_id: id, symbol: "NIFTY", strategy: "S5", decision_ms: decision,
  kind: "signal", reason: "REFERENCE_CROSSED", premium: 83.25, spot: 25120, stop: 54.15 };
const fill = { ...signal, id: "fill/1 & ask", kind: "fill", decision_ms: decision + 500, premium: 83.35 };
const trail = { ...fill, id: "trail:1", kind: "status", decision_ms: decision + 2000,
  reason: "TRAIL_RAISED", stop: 85, premium: null };
const exit = { ...fill, id: "exit:1", kind: "exit", decision_ms: decision + 5000 };
const unrelated = { ...fill, id: "wrong-contract", strike: term.strike + 50, decision_ms: decision + 600 };
const receipts = [signal, fill, unrelated, trail, exit];
const master = { complete: true, terms: [term], expiries: [later, session] };
const tape = { session, schema: "astra-tape-v1", synthetic: true, masters: { NIFTY: master },
  events: receipts.map(({ decision_ms }) => ({ decision_ms })) };
const result = { session, version: "astra-replay-v1", synthetic: true, verified: true,
  through_ms: exit.decision_ms, receipts,
  health: [{ symbol: "NIFTY", expiry: session, expected: 5, valid: 5, gaps: 0, stale: 0 }],
  summary: { signals: 1, rejected: 0, filled: 1, closed: 1, open: 0, gross: 10, charges: 5, net: 5, halted: false } };
const saved = { tape, settings: DEFAULTS, result };
const live = { mode: "live" };
const replay = clock_ms => ({ mode: "replaying", cursor: start / 1000,
  frame: { cursor: start / 1000, clock_ms, bars: mockBars } });
const view = (instrument, tf = "1m", clock = live, data = saved, bars = mockBars) =>
  astraView(data, subject(instrument, tf), bars, now, clock);

afterEach(() => { localStorage.removeItem(KEY); jest.restoreAllMocks(); });

test.each(["1m", "5m"])("%s uses the decision candle, index points and exact dated option premium", tf => {
  for (const [instrument, price] of [[index, signal.spot], [option, signal.premium]]) {
    expect(view(instrument, tf).signals).toEqual([{ time: start / 1000, price, event: signal }]);
    expect(view(instrument, tf, live, saved, [mockBars[0]]).signals).toEqual([]);
  }
});

test.each([
  { underlying: index, instrument: option, tf: "1m", step: 60000 },
  { underlying: INDEX_SHORTCUTS[2], instrument: { ...option, instrument_key: "BSE_FO|301",
    underlying_key: INDEX_SHORTCUTS[2].instrument_key, strike: 82000, option_type: "PE" }, tf: "5m", step: 300000 },
])("$underlying.symbol $tf maps each receipt to its own loaded option candle", ({ underlying, instrument, tf, step }) => {
  const { symbol } = underlying;
  const { instrument_key, strike, option_type: side } = instrument;
  const listing = { ...term, instrument_key, strike, side, contract_key: instrument_key + "|" + session };
  const signal_id = `astra-replay-v1:${symbol}:${session}:${decision}:S4:${side}:signal`;
  const entry = { ...signal, ...listing, symbol, strategy: "S4", signal_id, id: signal_id };
  const boundary = start + step;
  const bought = { ...entry, id: "buy", kind: "fill", decision_ms: decision + 250, premium: 84,
    quote_ms: decision + 250, received_ms: decision + 250 };
  const part1 = { ...entry, id: "p1", kind: "partial", decision_ms: boundary, premium: 125 };
  const part2 = { ...part1, id: "p2", decision_ms: boundary + 500, premium: 150 };
  const raised = { ...entry, id: "raise", kind: "status", reason: "TRAIL_RAISED", decision_ms: boundary + 600,
    stop: 130, premium: 999 };
  const closed = { ...entry, id: "close", kind: "exit", decision_ms: boundary + step, premium: 129 };
  const rows = [entry, bought, part1, part2, raised, closed];
  const simulation = {
    tape: { ...tape, masters: { [symbol]: { ...master, terms: [listing] } },
      events: rows.map(({ decision_ms }) => ({ decision_ms })) },
    result: { ...result, receipts: rows, through_ms: closed.decision_ms, health: [{ ...result.health[0], symbol }] },
  };
  const bars = [start, boundary, boundary + step].map(time => ({ time: time / 1000 }));
  const project = (target = instrument, loaded = bars, clock = live, history) =>
    astraView(simulation, subject(target, tf), loaded, closed.decision_ms, clock, history);
  const points = [
    { event: bought, time: bars[0].time, price: 84 },
    { event: part1, time: bars[1].time, price: 125 },
    { event: part2, time: bars[1].time, price: 150 },
    { event: raised, time: bars[1].time, price: 130 },
    { event: closed, time: bars[2].time, price: 129 },
  ];
  expect(project().lifecycle).toEqual(points);
  expect(project(underlying).signals[0].price).toBe(entry.spot);
  expect(project(underlying).lifecycle).toEqual([]);
  expect(project({ ...instrument, expiry: later }).lifecycle).toEqual([]);
  expect(project(instrument, bars.slice(1)).lifecycle).toEqual([]);
  expect(project(instrument, [bars[0], bars[2]]).lifecycle).toEqual([points[0], points[4]]);
  expect(project(instrument, bars, replay(boundary - 1)).lifecycle).toEqual(points.slice(0, 1));
  expect(project(instrument, bars, replay(boundary)).lifecycle).toEqual(points.slice(0, 2));
  expect(project(instrument, bars, live, bars[1]).lifecycle).toEqual(points.slice(0, 4));
});

test("an invalid receipt cannot create, move or reopen a simulated position", () => {
  const points = rows => view(option, "1m", live, { ...saved, result: { ...result, receipts: rows } })
    .lifecycle.map(point => point.event.id);
  for (const wrong of [
    { signal_id: "other" }, { strategy: "S6" }, { symbol: "SENSEX" }, { expiry: later }, { side: "PE" },
    { contract_key: "other" }, { instrument_key: "NSE_FO|102" }, { strike: 25200 }, { dte: 1 }, { id: "" },
    { decision_ms: decision }, { premium: 0 }, { premium: null }, { premium: -1 },
    { quote_ms: decision, received_ms: fill.decision_ms },
    { quote_ms: decision + 1, received_ms: fill.decision_ms + 1 },
    { quote_ms: decision + 2, received_ms: decision + 1 },
  ]) {
    expect(points([signal, { ...fill, ...wrong }, trail, exit])).toEqual([]);
  }
  expect(points([fill, signal, trail, exit])).toEqual([]);
  const sameBook = { ...exit, decision_ms: fill.decision_ms + 500, quote_ms: fill.decision_ms,
    received_ms: fill.decision_ms + 1 };
  const stale = { ...exit, quote_ms: exit.decision_ms - 2001, received_ms: exit.decision_ms };
  for (const invalid of [sameBook, stale]) expect(points([signal, fill, invalid])).toEqual([fill.id]);
  expect(points([signal, { ...fill, kind: "unfilled", id: "cancelled" }, fill, exit])).toEqual([]);
  const badTrail = { ...trail, id: "zero", stop: 0, premium: 999 };
  const pending = { ...trail, id: "pending", reason: "TARGET_PENDING" };
  const reversed = { ...exit, id: "backdated", decision_ms: trail.decision_ms - 1 };
  const future = { ...exit, id: "future", decision_ms: result.through_ms + 1 };
  const afterClose = { ...trail, id: "closed", decision_ms: exit.decision_ms };
  expect(points([signal, fill, badTrail, pending, trail, reversed, future, exit, afterClose]))
    .toEqual([fill.id, trail.id, exit.id]);
});

test("a contract mismatch or a later listing cannot inherit a marker", () => {
  for (const change of [{ strike: 25200 }, { option_type: "PE" }, { instrument_key: "NSE_FO|102" }, { expiry: later }]) {
    expect(view({ ...option, ...change }).signals).toEqual([]);
  }
  for (const change of [{ complete: false }, { terms: [term, term] }, { expiries: [later] }]) {
    const changed = { ...saved, tape: { ...tape, masters: { NIFTY: { ...master, ...change } } } };
    expect(view(index, "1m", live, changed).signals).toBeUndefined();
  }
  expect(view(INDEX_SHORTCUTS[2]).signals).toBeUndefined();
  for (const change of [{ signal_id: "other" }, { side: "PE" }, { strike: 25200 }, { premium: 0 }]) {
    const changed = { ...saved, result: { ...result, receipts: [{ ...signal, ...change }] } };
    expect(view(index, "1m", live, changed).signals).toEqual([]);
  }
});

test("rejects duplicate or forged saved IDs and waits for a matching replay cursor", () => {
  for (const rows of [[signal, signal], [{ ...signal, id: "wrong", signal_id: "wrong" }]]) {
    localStorage.setItem(KEY, JSON.stringify({ ...saved, result: { ...result, receipts: rows } }));
    expect(restore().saved).toBeUndefined();
  }
  expect(view(index, "1m", replay(decision - 1)).signals).toEqual([]);
  expect(view(index, "1m", replay(decision)).signals[0].event.id).toBe(id);
  expect(view(index, "1m", { ...replay(decision), loading: true }).signals).toBeUndefined();
  expect(view(index, "1m", { ...replay(decision), cursor: 0 }).signals).toBeUndefined();
});

test.each(["1m", "5m"])("%s date jumps stop at the selected close even with future bars loaded", tf => {
  const step = tf === "5m" ? 300 : 60;
  const history = time => astraView(saved, subject(index, tf), mockBars, start + 300000, live, { time });
  const before = history(start / 1000 - step);
  expect(before.cutoff).toBe(start - 1);
  expect(before.signals).toEqual([]);
  expect(history(start / 1000).signals[0].event.id).toBe(id);
  expect(history(start / 1000 + 300).signals).toBeUndefined();
  expect(astraView(saved, subject(index, tf), mockBars, now, { mode: "picking" }).signals).toBeUndefined();
});

test.each([index, option])("replay inspector keeps both partials and only proven trail evidence on $instrument_key", async instrument => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  const partial = { ...fill, kind: "partial", id: "part1", decision_ms: decision + 1000,
    qty: 30, remaining_qty: 70, premium: 250, target: 500 };
  const rows = [signal, { ...fill, target: 250 }, partial,
    { ...partial, id: "wrong-series", expiry: later, target: 990 },
    { ...partial, id: "wrong-id", signal_id: "unrelated", target: 991 },
    { ...partial, id: "wrong-index", symbol: "SENSEX", target: 992 },
    { ...trail, premium: 993, bid: 994, quote_ms: decision - 1, received_ms: decision + 1 },
    { ...partial, id: "part2", decision_ms: decision + 3000, remaining_qty: 40, premium: 500, target: null },
    { ...trail, id: "fresh", decision_ms: decision + 4000, stop: 375, bid: 510,
      quote_ms: decision + 3900, received_ms: decision + 3950 }, exit];
  localStorage.setItem(KEY, JSON.stringify({
    ...saved, result: { ...result, receipts: rows },
    tape: { ...tape, events: rows.map(({ decision_ms }) => ({ decision_ms })) },
  }));
  function Panel({ cutoff }) {
    const layer = useAstraOverlay(subject(instrument, "1m"), mockBars, now, replay(cutoff));
    return <><button onClick={() => layer.toggle(true)}>Enable</button><AstraStatus layer={layer} /></>;
  }
  const show = offset => act(async () => root.render(<Panel cutoff={decision + offset} />));
  try {
    await show(500);
    await act(async () => host.querySelector("button").click());
    await act(async () => {
      const chooser = host.querySelector("select");
      chooser.value = id;
      chooser.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(host.textContent).toContain("Next bid target ₹250.00");
    expect(host.textContent).not.toContain("units remaining");
    await show(2000);
    expect(host.textContent).toContain("30 units · 70 units remaining");
    expect(host.textContent).toContain("Next bid target ₹500.00");
    expect(host.textContent).toContain("Stop ₹85.00");
    expect(host.textContent).not.toMatch(/₹99[0-4]|40 units remaining/);
    await show(4000);
    expect(host.textContent).toContain("Stop ₹375.00 · Bid ₹510.00");
    expect(host.textContent).toContain("30 units · 40 units remaining");
    const links = [...host.querySelectorAll("a")].map(a => new URL(a.href).searchParams.get("event"));
    expect(links).toEqual([fill.id, "part1", "part2", "fresh", id]);
    await show(499);
    expect(host.textContent).not.toMatch(/Next bid target|units remaining|Trail/);
  } finally {
    await act(async () => root.unmount());
  }
});

test("hover keeps the pinned replay inspector stable and resolves shared points and exact trail links", async () => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  const other = id.replace(":S5:", ":S4:");
  const second = { ...signal, id: other, signal_id: other, strategy: "S4" };
  const raised = { ...trail, id: "new-trail", decision_ms: decision + 3000, stop: 90 };
  const rows = [signal, second, fill, trail, raised, exit];
  localStorage.setItem(KEY, JSON.stringify({ ...saved, result: { ...result, receipts: rows },
    tape: { ...tape, events: rows.map(({ decision_ms }) => ({ decision_ms })) } }));
  let layer;
  function Panel({ cutoff }) {
    layer = useAstraOverlay(subject(option, "1m"), mockBars, now, replay(cutoff));
    return <AstraStatus layer={layer} />;
  }
  const show = cutoff => act(async () => root.render(<Panel cutoff={cutoff} />));
  try {
    await show(exit.decision_ms);
    await act(async () => layer.toggle(true));
    const initial = host.innerHTML;
    await act(async () => layer.hover([id, other]));
    expect(layer.choices.map(point => point.event.id)).toEqual([id, other]);
    expect(host.innerHTML).toBe(initial);
    await act(async () => layer.hover(fill.id));
    expect(layer.receipt).toEqual(fill);
    expect(layer.detail).toEqual(signal);
    expect(layer.context).toEqual([fill, raised, exit]);
    expect(host.innerHTML).toBe(initial);
    await act(async () => layer.select(trail.id));
    const pinned = host.innerHTML;
    expect([...host.querySelectorAll("a")].map(a => new URL(a.href).searchParams.get("event")))
      .toEqual([fill.id, trail.id, raised.id, exit.id, id]);
    await act(async () => layer.hover(other));
    expect(layer.detail.id).toBe(other);
    expect(host.innerHTML).toBe(pinned);
    await act(async () => layer.hover(null));
    expect(layer.receipt).toEqual(trail);
    expect(layer.context).toEqual([fill, trail, raised, exit]);
    await show(trail.decision_ms - 1);
    expect(layer.detail).toBeUndefined();
    expect(layer.lifecycle.map(point => point.event.id)).toEqual([fill.id]);
    await act(async () => layer.hover("astra-live:" + id));
    expect(layer.detail).toBeUndefined();
    await act(async () => layer.select([id, other]));
    await act(async () => host.querySelector("button").click());
    expect(layer.pinned.detail.id).toBe(id);
    await act(async () => window.dispatchEvent(new Event("astra-replay-changed")));
    expect([layer.selected, layer.hovered]).toEqual([null, null]);
  } finally {
    await act(async () => root.unmount());
  }
});

test("the switch is inert by default and links only visible same-contract receipts, with no orders", async () => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  localStorage.setItem(KEY, JSON.stringify(saved));
  const read = jest.spyOn(Storage.prototype, "getItem");
  const host = document.createElement("div");
  const root = createRoot(host);
  const trading = { requestChange: jest.fn(), prepare: jest.fn(), confirm: jest.fn(), instant: true, mode: "live" };
  jest.spyOn(Date, "now").mockReturnValue(now);
  apiClient.get.mockResolvedValue({ data: { symbol: "NIFTY", items: [] } });
  const frames = jest.spyOn(chartAnalysisApi, "replay");
  const frame = (cursor, clock_ms) => frames.mockResolvedValueOnce({
    instrument: index, timeframe: "1m", cursor, clock_ms,
    bars: mockBars.filter(bar => bar.time <= cursor), timeline: mockBars.map(bar => bar.time),
  });
  const click = selector => act(async () => { host.querySelector(selector).click(); });
  const render = () => act(async () => {
    root.render(<ChartTile tile={{ instrument: index, timeframe: "1m", configs: [] }}
      active index={0} now={now} trading={trading} tradingRows={[]} onData={jest.fn()} onActivate={jest.fn()} />);
  });
  const marker = () => host.querySelector("[data-receipt]");
  const events = () => [...host.querySelectorAll('a[href^="/journal?"]')].map(link => {
    const url = new URL(link.getAttribute("href"), "https://mock.invalid");
    expect(url.searchParams.get("lane")).toBe("astra");
    return url.searchParams.get("event");
  });
  try {
    await render();
    const toggle = host.querySelector('[aria-label="ASTRA Replay"]');
    expect(toggle.checked).toBe(false);
    expect(read).not.toHaveBeenCalledWith(KEY);
    expect(marker()).toBeNull();
    await click(".chart-replay-launch");
    frame(mockBars[1].time, decision);
    await click("[data-pick]");
    await act(async () => { toggle.click(); });
    expect(host.textContent).toContain("Synthetic");
    expect(marker().dataset.receipt).toBe(id);
    await act(async () => { marker().click(); });
    expect(events()).toEqual([id]);
    frame(mockBars[0].time, start);
    await click('[aria-label="Previous bar"]');
    expect(marker()).toBeNull();
    expect(events()).toEqual([null]);
    frame(mockBars[1].time, exit.decision_ms);
    await click('[aria-label="Next bar"]');
    expect(events()).toEqual([fill.id, trail.id, exit.id, id]);
    expect(frames).toHaveBeenCalledTimes(3);
    expect(apiClient.get).toHaveBeenCalledTimes(1);
    const exitButton = [...host.querySelectorAll("button")].find(button => button.textContent === "Exit replay");
    await act(async () => { exitButton.click(); });
    expect(marker().textContent).toBe(String(signal.spot));
    localStorage.removeItem(KEY);
    await act(async () => { window.dispatchEvent(new Event("astra-replay-changed")); });
    expect(marker()).toBeNull();
    expect(host.textContent).toContain("No saved replay");
    // Returning to live resumes the existing chart journal only.
    expect(apiClient.get.mock.calls.map(([path]) => path)).toEqual(["/charts/option-signals", "/charts/option-signals"]);
    expect(apiClient.post).not.toHaveBeenCalled();
    for (const fn of [trading.requestChange, trading.prepare, trading.confirm]) expect(fn).not.toHaveBeenCalled();
  } finally {
    await act(async () => root.unmount());
  }
});
