import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { createSeriesMarkers } from "lightweight-charts";
import { chartApi } from "../../lib/chartApi";
import { INDEX_SHORTCUTS } from "./chartPresentation";
import CtsVwapOverlay, { ctsPoints } from "./CtsVwapOverlay";

jest.mock("lightweight-charts", () => ({ createSeriesMarkers: jest.fn(), LineSeries: "line" }));
jest.mock("../../lib/chartApi", () => ({ chartApi: { settlementHistory: jest.fn() } }));

const expiry = "2026-12-29";
const cutoff = Date.parse(expiry + "T15:30:00+05:30");
const indicative = { symbol: "NIFTY", segment: "NSE_FO", expiry, status: "indicative", cts_vwap: 25180.2,
  cutoff_ms: cutoff, available_at_ms: cutoff - 30000 };
const final = { ...indicative, status: "final", cts_vwap: 25177.65, available_at_ms: cutoff + 1501 };
const bars = [{ time: cutoff / 1000 - 60 }];
let root, host, chart, series, markers;
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  series = { setData: jest.fn() };
  chart = { addSeries: jest.fn(() => series), removeSeries: jest.fn() };
  markers = { setMarkers: jest.fn(), detach: jest.fn() };
  createSeriesMarkers.mockReturnValue(markers);
  chartApi.settlementHistory.mockReset().mockResolvedValue({ points: [final, indicative] });
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });
const render = (props = {}) => act(async () => root.render(<CtsVwapOverlay chart={chart} bars={bars}
  instrument={INDEX_SHORTCUTS[0]} timeframe="1m" now={cutoff + 3000} {...props} />));

test("receipts use their own timestamps after the final candle without joining unrelated points", async () => {
  await render();
  expect(chartApi.settlementHistory).toHaveBeenCalledWith("NIFTY", expect.objectContaining({ signal: expect.anything() }));
  expect(chart.addSeries).toHaveBeenCalledWith("line", expect.objectContaining({ lineVisible: false, priceLineVisible: false }));
  expect(series.setData.mock.lastCall[0]).toEqual([
    { time: cutoff / 1000 - 30, value: 25180.2 }, { time: cutoff / 1000 + 2, value: 25177.65 },
  ]);
  expect(markers.setMarkers.mock.lastCall[0].map(m => m.shape)).toEqual(["circle", "square"]);
  expect(markers.setMarkers.mock.lastCall[0][1].text).toBe("CTS final");
  expect(host.textContent).toContain("Final settlement");
  expect(host.textContent).toContain("25,177.65");
  await render({ instrument: { ...INDEX_SHORTCUTS[0], kind: "option" } });
  expect(host.textContent).toBe("");
  expect(markers.detach).toHaveBeenCalled();
  expect(chart.removeSeries).toHaveBeenCalledWith(series);
  expect(chartApi.settlementHistory).toHaveBeenCalledTimes(1);
});

test("rewinding a replay and jumping to the truncated last candle withhold later receipts", async () => {
  await render({ replaying: true, now: cutoff });
  expect(chartApi.settlementHistory.mock.lastCall[1].asOfMs).toBe(cutoff);
  expect(host.textContent).toContain("Indicative");
  expect(series.setData.mock.lastCall[0]).toHaveLength(1);
  await render({ replaying: true, now: cutoff - 30001 });
  expect(host.textContent).toContain("No value");
  expect(chart.removeSeries).toHaveBeenCalledWith(series);
  await render({ timeframe: "1h", historyCandle: { time: cutoff / 1000 - 900 } });
  expect(host.textContent).not.toContain("25,177.65");
});

test("rejects premature finals, wrong segments, malformed quotes and wrong expiry", () => {
  const bad = [{ ...final, available_at_ms: cutoff - 1 }, { ...final, segment: "BSE_FO" },
    { ...final, cts_vwap: 0 }, { ...final, expiry: "2027-01-05" }, { ...final, available_at_ms: null }];
  expect(ctsPoints(bad, "NIFTY", expiry, expiry, cutoff + 2000, false)).toEqual([]);
});

test("higher timeframes retain receipt time and an official record outranks later feed messages", () => {
  const earlier = { ...indicative, available_at_ms: cutoff - 120000 };
  const delayed = { ...indicative, available_at_ms: cutoff + 10000 };
  const events = ctsPoints([delayed, final, earlier, indicative], "NIFTY", expiry, expiry, cutoff + 15000, false, 300);
  expect(events.map(row => row.available_at_ms)).toEqual([indicative.available_at_ms, final.available_at_ms]);
});

test("daily and option charts skip requests and old responses cannot cross symbols", async () => {
  await render({ timeframe: "1d" });
  expect(chartApi.settlementHistory).not.toHaveBeenCalled();
  await render();
  await render({ instrument: INDEX_SHORTCUTS[2] });
  expect(chartApi.settlementHistory.mock.lastCall[0]).toBe("SENSEX");
  expect(host.textContent).not.toContain("25,177.65");
  chartApi.settlementHistory.mockRejectedValueOnce(new Error("offline"));
  await render();
  expect(host.textContent).toContain("History unavailable");
});
