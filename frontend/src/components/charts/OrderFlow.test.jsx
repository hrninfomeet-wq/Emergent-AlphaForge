import { pressureView } from "./OrderFlow";
import { premiumCallouts } from "./ResearchSignalCallouts";
jest.mock("./ChartCanvas", () => () => null);

const day = "2026-12-16";
const now = Date.parse(day + "T10:00:30+05:30");
const index = { kind: "index", instrument_key: "BSE_INDEX|SENSEX" };
const option = { kind: "option", instrument_key: "BSE_FO|123", underlying_key: index.instrument_key,
  option_type: "CE", strike: 83800, expiry: "2026-12-17", lot_size: 20 };
const trade = { id: "p", arm: "pressure", day, symbol: "SENSEX", state: "closed", contract: option,
  decision_ms: now - 50000, entry_after_ms: now - 48000, bought_ms: now - 47000,
  buy: 401, stop: 393, target1: 409, target2: 415.4, ended_ms: now - 10000,
  sell: 392, fees: 20, net: -200, reason: "stop" };
const payload = (trades = [trade]) => ({
  version: "book-pressure-1", day, as_of_ms: now, started_ms: now - 100000,
  worker: { healthy: true, active: true },
  symbols: { SENSEX: { trades, summary: {}, latest: { decision_ms: now - 2000, reason: "sideways" } } },
});

test.each([{ as_of_ms: now - 15001 }, { day: "2026-12-15" }, { version: "af-flow-1" }])(
  "rejects invalid pressure frame %j", patch => {
    expect(pressureView({ ...payload(), ...patch }, index, now)).toBeNull();
  });

test("keeps the frame through the final millisecond of the freshness window", () => {
  expect(pressureView(payload(), index, now + 15000)?.symbol).toBe("SENSEX");
});

test.each([{ instrument_key: "BSE_FO|124" }, { underlying_key: "NSE_INDEX|Nifty 50" },
  { expiry: "2026-12-24" }, { option_type: "PE" }, { strike: 83900 }])(
  "excludes an option with mismatched contract terms %j", patch => {
    const frame = payload([{ ...trade, contract: { ...option, ...patch } }]);
    expect(pressureView(frame, option, now).signals).toHaveLength(0);
  });

test("index accepts other strikes on the same underlying but excludes unrelated trades", () => {
  const frame = payload([
    { ...trade, contract: { ...option, instrument_key: "BSE_FO|124", strike: 83900 } },
    { ...trade, id: "foreign", contract: { ...option, underlying_key: "NSE_INDEX|Nifty 50" } },
    { ...trade, id: "other", arm: "flow" },
  ]);
  expect(pressureView(frame, index, now).signals.map(row => row.contract.strike)).toEqual([83900]);
});

test("pending and missed attempts remain visible in the table without a BUY marker", () => {
  const attempts = ["pending", "missed"].map(state => ({
    ...trade, id: state, state, bought_ms: null, buy: null, sell: null, ended_ms: null, net: null,
  }));
  const view = pressureView(payload(attempts), option, now);
  expect(view.rows).toHaveLength(2);
  expect(view.signals).toEqual([]);
});

test.each(["open", "unresolved"])("%s needs a real paper fill to draw an entry", state => {
  const filled = { ...trade, state: state === "unresolved" ? "unknown" : state, sell: null, ended_ms: null, net: null };
  const frame = payload([filled, { ...filled, id: "missing", bought_ms: null, buy: null }]);
  expect(pressureView(frame, option, now).signals).toMatchObject([
    { status: state, entry_ms: trade.bought_ms, entry: trade.buy },
  ]);
});

test.each([index, option])("anchors only BUY and EXIT at the fill candles on $kind", instrument => {
  const start = Date.parse(day + "T09:58:00+05:30") / 1000;
  const bars = [0, 60, 120].map(offset => ({ time: start + offset, low: 390, high: 405 }));
  const { signals } = pressureView(payload(), instrument, now);
  expect(premiumCallouts(signals, instrument, bars, "1m", false)).toMatchObject([
    { event: "entry", eventMs: trade.bought_ms, anchor: start + 60, title: expect.stringContaining("BUY") },
    { event: "exit", eventMs: trade.ended_ms, anchor: start + 120, title: expect.stringContaining("EXIT") },
  ]);
  expect(premiumCallouts(signals, instrument, [bars[0], bars[2]], "1m", false).map(label => label.event))
    .toEqual(["exit"]);
});
