import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { optionProgress, PremiumResults, validHistory } from "./PremiumResults";
import ChartAnalysisPanel from "./ChartAnalysisPanel";
import { defaultAnalysisSettings } from "../../lib/chartAnalysisSettings";

jest.mock("./ChartCanvas", () => () => null);
const subject = { instrument_key: "NSE_FO|123", kind: "option", expiry: "2026-12-08",
  strike: 25000, option_type: "CE", underlying_key: "NSE_INDEX|Nifty 50" };
const decision = Date.parse("2026-12-03T12:05:00+05:30");
const row = { id: "1", contract: subject, decision_ms: decision, entry_ms: decision+60000, limit: 103,
  entry: 100, stop: 91, target1: 115, target2: 127, exit_ms: decision+180000, exit: 91,
  status: "closed", exit_reason: "Stop", net: -600 };
const data = { version: "af-flow-1", instrument: subject, symbol: "NIFTY", day: "2026-12-03",
  sessions: ["2026-12-03"], source: "recorded", strict_chop: false, index_key: subject.underlying_key,
  as_of_ms: decision+360000, signals: [row] };
let host, root;
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  jest.spyOn(Date, "now").mockReturnValue(decision+360000);
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); jest.restoreAllMocks(); });

test("history rejects a switched session, subject, source, filter or future result", () => {
  expect(validHistory(data, subject)).toBe(true);
  expect(validHistory({ ...data, source: "candles" }, { ...subject, source: "candles" })).toBe(true);
  expect(validHistory({ ...data, source: "candles" }, { ...subject, source: "replay" })).toBe(false);
  for (const change of [{ expiry: "2026-12-15" }, { option_type: "PE" }, { strike: 25500 },
    { source: "paper" }, { day: "2026-11-30" }, { strict_chop: true }])
    expect(validHistory(data, { ...subject, ...change })).toBe(false);
  expect(validHistory({ ...data, signals: [{ ...row, exit_ms: data.as_of_ms+1 }] }, subject)).toBe(false);
  expect(validHistory({ ...data, signals: [{ ...row, contract: { ...subject, expiry: "2026-12-15" } }] }, subject)).toBe(false);
});

test("follow-through excludes the fill fragment, exit bucket, gaps and later context", () => {
  const trade = { ...row, entry_ms: decision + 2000, exit_ms: decision + 4*60000 + 2000 };
  const bars = [550, 91, 109, 104.5, 150, 90].map((close, i) => ({ time: decision / 1000 + i*60, close, volume: 10 }));
  expect(optionProgress(trade, bars)).toEqual({ risk: 9, third: .5, best: 1, worst: -1, count: 3 });
  expect(optionProgress(trade, bars.filter((_,i) => i !== 2))).toBeNull();
  expect(optionProgress({ ...trade, status: "unresolved" }, bars)).toBeNull();
  expect(optionProgress({ ...trade, stop: 100 }, bars)).toBeNull();
});

test("missed limits and unknown fills never show an actual entry or net", async () => {
  for (const status of ["pending","missed","unknown"]) {
    await act(async () => root.render(<PremiumResults signals={[{ ...row, status }]} flow instrument={subject} />));
    const cells = [...host.querySelectorAll("td")].map(cell => cell.textContent);
    expect(cells[3]).toContain("103");
    expect([cells[4], cells[7], cells[8]]).toEqual(["—", "—", "—"]);
  }
});

test("chart study performance stays separate from index points", async () => {
  await act(async () => root.render(<PremiumResults flow strict signals={[row]} instrument={subject} />));
  expect(host.textContent).toContain("Flow v2 · Strict results");
  expect(host.textContent).toContain("25000 CE");
  expect(host.textContent).toContain("−₹600");
  expect(host.textContent).not.toContain("Index pts");
  await act(async () => root.render(<PremiumResults flow signals={[{...row, exit_ms: row.entry_ms}]} instrument={subject} />));
  expect(host.textContent).toContain("Same 1m candle");
  await act(async () => root.render(<PremiumResults signals={[]} flow message="No qualifying close" />));
  expect(host.textContent).toContain("Flow history");
  expect(host.querySelector("tr")).toBeNull();
});

test("an option chart explains saved index strategies without a disabled index ledger", async () => {
  const settings = {...defaultAnalysisSettings(), strategyIds: ["fibonacci_pullback"] };
  await act(async () => root.render(<ChartAnalysisPanel option settings={settings} onChange={jest.fn()} analysis={{}} />));
  expect(host.textContent).toContain("Index strategies are paused here");
  expect(host.querySelector(".strategy-picker")).toBeNull();
  expect(settings.strategyIds).toEqual(["fibonacci_pullback"]);
});
