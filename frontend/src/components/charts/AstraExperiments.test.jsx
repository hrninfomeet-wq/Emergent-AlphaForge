import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { apiClient } from "../../lib/api";
import { experimentSnapshot, testSignals } from "../../lib/astraExperiments";
import { useTestCalls, TestCallControls, TestCallDetails } from "./AstraExperiments";

jest.mock("../../lib/api", () => ({ apiClient: { get: jest.fn(), post: jest.fn() } }));

const session = "2026-12-24";
const close = Date.parse(session + "T10:30:00+05:30");
const now = close + 18000;
const params = { symbol: "SENSEX", session };
const index = { symbol: params.symbol, timeframe: "1m" };
const option = { ...index, option: true, instrument_key: "BSE_FO|123", expiry: session, strike: 82400, option_type: "PE" };
const event = { ...params, id: "gap", rule_id: "bounce", interval_minutes: 1, evidence_cutoff_ms: close + 10000,
  decision_ms: close + 11500, valid_until_ms: close + 71500, instrument_key: option.instrument_key,
  side: "PE", expiry: session, strike: 82400, spot: 82399.4, premium: 133.3, entry: 133.3, stop: 101, target: 155,
  recovered_warmup: true, reason: "Opening gap failed and put premium rose." };
const old = { ...event, id: "range1", rule_id: "range", interval_minutes: 5, target: null, reason: "Range broken." };
const data = { ...params, status: "ENABLED", as_of_ms: now, events: [event, old],
  rules: [{ id: "bounce", label: "Gap bounce", interval_minutes: 1 }, { id: "range", label: "Opening range", interval_minutes: 5 }] };
const bars = [-300, -60, 0].map(offset => ({ time: close / 1000 + offset }));
const snapshot = (patch = {}) => experimentSnapshot({ ...data, ...patch }, params, now);

test.each([index, option])("matches the original closed candle on 1m and 5m for %j", subject => {
  const project = (timeframe, frame = snapshot()) => testSignals(frame, { ...subject, timeframe }, bars, now, []);
  expect(project("1m").map(r => r.time)).toEqual([bars[1].time, bars[1].time]);
  expect(project("5m").map(r => r.time)).toEqual([bars[0].time, bars[0].time]);
  const delayed = snapshot({ events: [{ ...event, evidence_cutoff_ms: close - 50000 }] });
  expect(project("1m", delayed)).toEqual([]);
  expect(project("5m", delayed)[0].time).toBe(bars[0].time);
  expect(testSignals(snapshot(), subject, bars.slice(-1), now, [])).toEqual([]);
  expect(testSignals(snapshot(), subject, bars, close + 11000, [])).toEqual([]);
  expect(testSignals(snapshot(), subject, bars, event.valid_until_ms, ["range"])[0].expired).toBe(true);
});

test("the server registry owns visibility and exact contract matches include venue, strike, side, date and token", () => {
  const frame = snapshot({ rules: data.rules.slice(0, 1) });
  expect(frame.events.map(r => r.id)).toEqual(["gap"]);
  for (const patch of [{ expiry: "2026-12-31" }, { instrument_key: "BSE_FO|456" },
    { option_type: "CE" }, { strike: 82500 }, { symbol: "NIFTY" }]) {
    expect(testSignals(frame, { ...option, ...patch }, bars, now, [])).toEqual([]);
  }
  expect(snapshot({ as_of_ms: now + 100 })).toBeNull();
  expect(snapshot({ session: "2026-12-23" })).toBeNull();
  expect(snapshot({ events: [event, event] })).toBeNull();
  for (const patch of [{ decision_ms: now + 10 }, { valid_until_ms: now - 20000 }, { evidence_cutoff_ms: now },
    { interval_minutes: 3 }, { spot: 0 }, { entry: null }, { instrument_key: "NSE_FO|123" },
    { expiry: "2026-12-22" }, { contract_key: "BSE_FO|123|2026-12-31" }, { side: "UP" }, { target: 80 }, { stop: 155 }]) {
    expect(snapshot({ events: [{ ...event, ...patch }] })).toBeNull();
  }
});

let root, host;
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  localStorage.clear();
  jest.clearAllMocks();
  jest.useFakeTimers();
  jest.setSystemTime(now);
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  apiClient.get.mockResolvedValue({ data });
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  jest.useRealTimers();
});

function Layer({ subject }) {
  const layer = useTestCalls(subject, bars, Date.now());
  return layer && <section>
    <TestCallControls layer={layer} />
    {layer.markers.map(m => <button key={m.id} className="mark" onClick={() => layer.select(m.ids[0])}>{m.text}</button>)}
    {layer.detail && <TestCallDetails layer={layer} />}
  </section>;
}
const markers = () => [...host.querySelectorAll(".mark")].map(el => el.textContent);
const draw = async active => act(async () => root.render(<><Layer subject={active && index} /><Layer subject={active && option} /></>));

test("paired panes share one GET and rule visibility, inspect each reason on a grouped badge and stop on replay", async () => {
  await draw(true);
  expect(apiClient.get).toHaveBeenCalledTimes(1);
  expect(apiClient.get).toHaveBeenCalledWith("/option-engine/lab/experiments", expect.objectContaining({ params }));
  const signal = apiClient.get.mock.calls[0][1].signal;
  expect(markers()).toEqual(["TEST BUY PE +1", "TEST BUY PE +1"]);
  await act(async () => host.querySelector(".mark").click());
  const card = host.querySelector(".astra-test-card");
  expect(card.textContent).toContain(event.reason);
  expect(card.textContent).toContain("Recovered warm-up");
  expect(card.textContent).toContain("₹133.30");
  const choice = card.querySelector("select");
  await act(async () => { choice.value = old.id; choice.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(card.textContent).toContain(old.reason);
  await act(async () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
  expect(host.querySelector(".astra-test-card")).toBeNull();
  await act(async () => host.querySelector('[aria-label="Show test calls for Gap bounce"]').click());
  expect(markers()).toEqual(["TEST BUY PE", "TEST BUY PE"]);
  await draw(false);
  expect(markers()).toEqual([]);
  expect(signal.aborted).toBe(true);
  await act(async () => jest.advanceTimersByTime(60000));
  expect(apiClient.get).toHaveBeenCalledTimes(1);
  await draw(true);
  expect(markers()).toEqual(["TEST BUY PE · past", "TEST BUY PE · past"]);
  expect(apiClient.post).not.toHaveBeenCalled();
});

test("empty registries and absent, invalidated or failed feeds cannot leave active calls", async () => {
  await draw(false);
  expect(apiClient.get).not.toHaveBeenCalled();
  await draw(true);
  apiClient.get.mockRejectedValueOnce(new Error("Unavailable"));
  await act(async () => jest.advanceTimersByTime(4000));
  expect(markers()).toEqual([]);
  expect(host.textContent).toContain("unavailable");
  apiClient.get.mockResolvedValueOnce({ data: { ...data, as_of_ms: Date.now(), rules: [], events: [] } });
  await act(async () => jest.advanceTimersByTime(15000));
  expect(host.textContent).toBe("");
});

test("5m rules wait for the next seal and cannot accept mismatched intervals or executable payloads", async () => {
  const frame = { ...data, rules: [data.rules[1]], events: [old] };
  expect(snapshot({ ...frame, events: [{ ...old, interval_minutes: 1 }] })).toBeNull();
  expect(snapshot({ ...frame, observation_only: false })).toBeNull();
  apiClient.get.mockResolvedValue({ data: frame });
  await draw(true);
  await act(async () => jest.advanceTimersByTime(4000));
  expect(apiClient.get).toHaveBeenCalledTimes(2);
  await act(async () => jest.advanceTimersByTime(288000));
  expect(apiClient.get).toHaveBeenCalledTimes(2);
  await act(async () => jest.advanceTimersByTime(1000));
  expect(apiClient.get).toHaveBeenCalledTimes(3);
});
