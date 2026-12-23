import { act } from "react";
import { createRoot } from "react-dom/client";
import { apiClient } from "./api";
import { liveChartUrl, liveJournalUrl, matchesAstra, preferences, useAstraLive, validLive } from "./astraLive";
import { newSignals } from "../components/AstraAlerts";

jest.mock("./api", () => ({ apiClient: { get: jest.fn() } }));
jest.mock("sonner", () => ({ toast: jest.fn() }));
jest.mock("react-router-dom", () => ({ useNavigate: jest.fn() }), { virtual: true });

const query = { symbol: "SENSEX", session: "2026-12-23" };
const stamp = Date.parse(query.session + "T10:27:10.053+05:30");
const id = "s5-current-close-v2:SENSEX:2026-12-23:627:PE:signal";
const signal = { ...query, strategy: "S5", mode: "strict", kind: "signal", id, signal_id: id,
  decision_ms: stamp, reason: "CLOSE_AT_OR_ABOVE_150_PERCENT", strike: 82400, spot: 82382.54,
  premium: 296, side: "PE", expiry: "2026-12-24", contract_key: "BSE_FO|825285|2026-12-24",
  instrument_key: "BSE_FO|825285" };
const data = { ...query, status: "ENABLED", events: [signal], as_of_ms: stamp, expiry: signal.expiry, decisions: [] };

test("one exact dated ID, no forward cursor and no duplicate, mismatched or cross-mode rows", () => {
  expect(validLive(data, query)).toBe(true);
  expect(validLive(data, { ...query, as_of_ms: stamp - 1 })).toBe(false);
  expect(validLive({ ...data, events: [signal, signal] }, query)).toBe(false);
  for (const change of [{ instrument_key: "NSE_FO|825285" }, { decision_ms: stamp + 1 },
    { side: "XX" }, { signal_id: null }, { expiry: "2026-12-31" }, { mode: "local_ws_v1" }, { premium: 0 }]) {
    expect(validLive({ ...data, events: [{ ...signal, ...change }] }, query)).toBe(false);
  }
  const link = url => new URL(url, "https://offline.invalid").searchParams;
  expect(link(liveJournalUrl(signal)).get("live")).toBe(id);
  for (const view of ["option", "spot"]) {
    const chart = link(liveChartUrl(signal, view));
    expect(chart.get("astra")).toBe(id);
    expect(chart.get("as_of_ms")).toBe(String(stamp));
  }
});

test("alerts are opt-in, scoped, fresh, once per signal and independent of display filters", () => {
  const on = preferences({ alerts: true, strategies: [], alertStrategies: ["S5", "unknown"] });
  expect(matchesAstra(signal, on)).toBe(false);
  expect(on.alertStrategies).toEqual(["S5"]);
  for (const partial of [{ alerts: false }, { symbols: ["NIFTY"] }, { direction: "CE" },
    { mode: "local_ws_v1" }, { alertStrategies: ["S1"] }]) {
    const seen = new Set();
    expect(newSignals([signal], { ...on, ...partial }, seen, stamp)).toHaveLength(0);
    expect(newSignals([signal], on, seen, stamp)).toHaveLength(0);
  }
  expect(preferences().alerts).toBe(false);
  expect(newSignals([{ ...signal, kind: "setup" }], on, new Set(), stamp)).toHaveLength(0);
  for (const now of [stamp - 1, stamp + 60001]) expect(newSignals([signal], on, new Set(), now)).toHaveLength(0);
  const seen = new Set();
  expect(newSignals([signal, signal], on, seen, stamp + 60000)).toEqual([signal]);
  expect(newSignals([signal], on, seen, stamp + 60000)).toHaveLength(0);
});

test("two subscribers share one live request, show failures, cancel and pin history without polling", async () => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.useFakeTimers();
  jest.setSystemTime(stamp);
  const root = createRoot(document.createElement("div"));
  let latest;
  function Probe({ enabled, cursor }) {
    latest = useAstraLive({ ...query, as_of_ms: cursor }, enabled);
    return null;
  }
  try {
    apiClient.get.mockResolvedValue({ data });
    await act(async () => root.render(<Probe />));
    expect(apiClient.get).not.toHaveBeenCalled();
    await act(async () => root.render(<><Probe enabled /><Probe enabled /></>));
    expect(apiClient.get).toHaveBeenCalledTimes(1);
    const [url, request] = apiClient.get.mock.calls[0];
    expect(url).toBe("/option-engine/lab/signals");
    expect(request.params).toEqual(query);
    expect(latest.data).toBe(data);
    apiClient.get.mockRejectedValueOnce(new Error("offline"));
    await act(async () => jest.advanceTimersByTime(5000));
    expect(latest.error).toMatch(/stale/);
    expect(latest.data).toBe(data);
    await act(async () => jest.advanceTimersByTime(4000));
    expect(latest.error).toBe("");
    await act(async () => root.render(<Probe enabled cursor={stamp} />));
    expect(request.signal.aborted).toBe(true);
    expect(apiClient.get).toHaveBeenCalledTimes(4);
    await act(async () => jest.advanceTimersByTime(90000));
    expect(apiClient.get).toHaveBeenCalledTimes(4);
  } finally {
    act(() => root.unmount());
    jest.useRealTimers();
    delete global.IS_REACT_ACT_ENVIRONMENT;
  }
});
