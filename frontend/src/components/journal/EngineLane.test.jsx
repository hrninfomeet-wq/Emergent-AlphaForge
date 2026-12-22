import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { Params } from "react-router-dom";
import SignalJournal from "@/pages/SignalJournal";
import { s5JournalLink, s5Series } from "@/lib/s5Observation";
import { api, apiClient } from "@/lib/api";

// Keep the page and both lane branches real. Supply only the URL state used by
// the page so the test does not need browser history or the rest of the app.
jest.mock("react-router-dom", () => {
  const React = require("react");
  const Params = React.createContext(null);
  return { Params, useSearchParams: () => React.useContext(Params) };
}, { virtual: true });
jest.mock("@/lib/api", () => ({
  apiClient: { get: jest.fn() },
  api: { listDeployments: jest.fn(), listSignalsEnriched: jest.fn(), purgeSignals: jest.fn(), getLiveBlotter: jest.fn() },
}));
jest.mock("sonner", () => ({ toast: { error: jest.fn() } }));

const v2 = "s5-current-close-v2";
const session = "2026-12-15";
const decision = Date.parse(session + "T09:30:12.125+05:30");
const query = "lane=engine&symbol=NIFTY&session=" + session;
const signal = {
  id: `${v2}:NIFTY:${session}:570:CE:signal`, kind: "signal", reason: "Trigger crossed", symbol: "NIFTY", session, strategy: "S5",
  decision_ms: decision, bar_ms: decision - 72125, side: "CE", expiry: session, dte: 0,
  strike: 25200, instrument_key: "NSE_FO|123", spot: 25219, premium: 107, base: 100, trigger: 105,
  evidence: { source: "sample", changes: [0, 7] },
};
const skip = { ...signal, id: `${v2}:NIFTY:${session}:571:PE:skip`, kind: "skip", side: "PE", reason: "Missing premium", premium: null,
  decision_ms: decision + 60000, bar_ms: decision - 12125, dte: 0, evidence: {} };
const snapshot = { enabled: true, symbol: "NIFTY", session, mode: "observation", version: v2, expiry: session, dte: 0,
  through_ms: skip.decision_ms, events: [signal, skip] };
const day = { ...snapshot, version: v2, expiry: session, dte: 0, events: [signal] };

test("pair mode requires the opening shortlist plus exactly two bars per later minute", () => {
  const totals = { size: 20, slots: 11, complete: 11, received: 40, expected: 40, post_open: "pinned" };
  const series = summary => s5Series({ ...day, capture_summary: summary }, "NIFTY", session, day.through_ms);
  expect(series(totals)).toEqual({ expiry: session, dte: 0 });
  expect(series({ ...totals, expected: 220 })).toBeNull();
  expect(series({ ...totals, post_open: "unknown" })).toBeNull();
});

function Page({ initial }) {
  const state = useState(() => new URLSearchParams(initial));
  return <Params.Provider value={state}><SignalJournal /></Params.Provider>;
}

let host, root;
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  jest.resetAllMocks();
  apiClient.get.mockResolvedValue({ data: snapshot });
  api.listDeployments.mockResolvedValue({ items: [] });
  api.listSignalsEnriched.mockResolvedValue({ items: [], total: 0 });
  api.purgeSignals.mockResolvedValue({ deleted: 0 });
  // A mounted legacy lane would purge immediately with this setting.
  localStorage.setItem("signalRetentionDays", "1");
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  localStorage.removeItem("signalRetentionDays");
  localStorage.removeItem("signalRetentionLastRun");
});

const render = (initial = query) => act(async () => root.render(<Page initial={initial} />));
const click = text => act(async () => [...host.querySelectorAll("button")].find(b => b.textContent.trim() === text).click());
const select = (label, value) => act(async () => {
  const field = [...host.querySelectorAll("label")].find(el => el.textContent.startsWith(label)).querySelector("select");
  field.value = value;
  field.dispatchEvent(new Event("change", { bubbles: true }));
});

test("an Engine chart link opens the exact event with no deployment reads or retention writes", async () => {
  await render(query + "&event=" + encodeURIComponent(signal.id));
  expect(apiClient.get).toHaveBeenCalledTimes(1);
  expect(apiClient.get).toHaveBeenCalledWith("/option-engine/snapshot", expect.objectContaining({ params: { symbol: "NIFTY", session } }));
  const evidence = host.querySelector('[aria-label="Decision evidence"]');
  expect(evidence.textContent).toContain("09:30:12.125 IST");
  expect(evidence.textContent).toContain("NSE_FO|123");
  expect(evidence.textContent).toContain("DTE0");
  expect(evidence.textContent).toContain('"source": "sample"');
  expect(host.querySelector("a")).toBeNull();
  expect(host.textContent).not.toMatch(/delete|purge|\bbuy\b/i);
  for (const call of Object.values(api)) expect(call).not.toHaveBeenCalled();
  expect(localStorage.getItem("signalRetentionLastRun")).toBeNull();
});

test.each([false, true])("the chart URL selects only the original receipt, substituted=%s", async replaced => {
  const selected = replaced ? { ...signal, instrument_key: "NSE_FO|456" } : signal;
  apiClient.get.mockResolvedValueOnce({ data: { ...day, through_ms: decision, events: [selected] } });
  const link = s5JournalLink(signal);
  await render(link.split("?")[1]);
  expect(apiClient.get).toHaveBeenCalledWith("/option-engine/snapshot", expect.objectContaining({
    params: { symbol: "NIFTY", session, as_of_ms: decision },
  }));
  expect(!!host.querySelector('[aria-label="Decision evidence"]')).toBe(!replaced);
  for (const call of Object.values(api)) expect(call).not.toHaveBeenCalled();
});

test.each([false, true])("arbitration matches the exact decision and contract, substituted=%s", async replaced => {
  const version = "astra-observation-v1";
  const audit = [{ id: version + ":" + v2 + ":NIFTY:" + session + ":570:arbitration",
    kind: "arbitration", version, decision_ms: decision, expiry: session, session, symbol: "NIFTY",
    reason: "SIDE_CONFLICT", candidates: [{ id: signal.id, strategy: "S5", side: "CE",
      contract_key: (replaced ? "NSE_FO|999" : signal.instrument_key) + "|" + session }] }];
  apiClient.get.mockResolvedValueOnce({ data: { ...day, audit } });
  await render(query + "&event=" + encodeURIComponent(signal.id));
  expect(host.textContent.includes("CE and PE conflict")).toBe(!replaced);
});

test("a crossing links back to its exact opening leg and preserves a half-paise threshold", async () => {
  const opened = { ...signal, kind: "opening", id: `${v2}:NIFTY:${session}:560:CE:opening`, decision_ms: decision-600000, bar_ms: decision-672125,
    reason: "REFERENCE_FROZEN", base: 62.55, trigger: 93.825 };
  const crossing = { ...signal, evidence: { opening_id: opened.id }, reason: "CLOSE_AT_OR_ABOVE_150_PERCENT" };
  apiClient.get.mockResolvedValueOnce({ data: { ...snapshot, events: [opened, crossing] } });
  await render(query + "&event=" + encodeURIComponent(signal.id) + "&kind=signal");
  expect(host.textContent).toContain("Premium closed at or above 1.5× the reference");
  await click("View opening reference");
  expect(host.querySelector('[aria-label="Decision evidence"]').textContent).toContain("93.825");
  expect(host.textContent).toContain("09:19 reference close recorded");
  expect(apiClient.get).toHaveBeenCalledTimes(1);
});

test("a conflicting dated contract fails closed before displaying the receipt", async () => {
  apiClient.get.mockResolvedValueOnce({ data: { ...snapshot, events: [{ ...signal, expiry: "2026-12-22" }] } });
  await render(query);
  expect(host.querySelector('[role="alert"]').textContent).toContain("session");
  expect(host.textContent).not.toContain("Trigger crossed");
});

test("a current-expiry replay keeps recorded trading DTE and exact opening identity across the weekend", async () => {
  const earlier = "2026-12-11";
  const clock = Date.parse(earlier + "T09:30:10+05:30");
  const ref = `${v2}:NIFTY:${earlier}:560:CE:opening`;
  const observed = { ...signal, id: `${v2}:NIFTY:${earlier}:570:CE:signal`, session: earlier, decision_ms: clock, bar_ms: clock - 70000, dte: 2,
    evidence: { opening_id: ref, coverage: { options: { expected: 2, valid: 2, issues: {} } } } };
  const opening = { ...observed, kind: "opening", id: ref, reason: "REFERENCE_FROZEN",
    decision_ms: clock - 600000, bar_ms: clock - 670000, evidence: {} };
  apiClient.get.mockResolvedValueOnce({ data: { ...day, session: earlier, dte: 2, through_ms: clock,
    capture_summary: { size: 20, slots: 11, complete: 10, received: 219, expected: 220 },
    events: [opening, observed], verified: true } });
  await render("lane=engine&symbol=NIFTY&session=" + earlier + "&event=" + encodeURIComponent(observed.id) + "&replay=1&as_of_ms=" + clock);
  expect(apiClient.get).toHaveBeenCalledWith("/option-engine/replay", expect.objectContaining({
    params: { symbol: "NIFTY", session: earlier, as_of_ms: clock },
  }));
  expect(host.textContent).toContain("S5 current expiry");
  expect(host.textContent).toContain("Expiry 2026-12-15 · DTE 2");
  expect(host.textContent).toContain("219 of 220 bars · 10 of 11 minutes complete");
  expect(host.textContent).toContain("2 of 2 option bars usable");
  await click("View opening reference");
  expect(host.querySelector('[aria-label="Decision evidence"]').textContent).toContain("NSE_FO|123");
  for (const call of Object.values(api)) expect(call).not.toHaveBeenCalled();
});

test("a skipped discovery without a pinned date shows capture failures separately from usable bars", async () => {
  const missing = { ...skip, id: `${v2}:NIFTY:${session}:571:ALL:skip`, dte: null, side: null, strike: null, instrument_key: null, expiry: null, evidence: {
    coverage: { options: { expected: 4, valid: 3, issues: { opt: "OPTION_NOT_AVAILABLE" } } },
    capture: { requested: 5, received: 3, failed: 2, issues: { one: "TIMEOUT", two: "NO_DATA" } },
  } };
  apiClient.get.mockResolvedValueOnce({ data: { ...day, expiry: null, dte: null, events: [missing] } });
  await render(query + "&event=" + encodeURIComponent(missing.id));
  expect(host.textContent).toContain("3 of 4 option bars usable");
  expect(host.textContent).toContain("3 of 5 received · 2 failed");
  expect(host.textContent).toContain("two · NO DATA");
  expect(host.textContent).not.toContain("DTE 0");
  expect(api.purgeSignals).not.toHaveBeenCalled();
});

test.each([
  { expiry: undefined }, { dte: null }, { expiry: "2026-12-14" }, { expiry: "2026-12-22", dte: 0 },
  { events: [{ ...signal, dte: 1 }] }, { events: [{ ...signal, instrument_key: "BSE_FO|123" }] },
  { events: [{ ...signal, kind: "opening", expiry: "2026-12-22" }] },
  { events: [{ ...signal, evidence: { contract_key: "NSE_FO|123|2026-12-22" } }] },
  { events: [{ ...signal, evidence: { opening_id: "missing" } }] },
  { events: [signal, { ...signal, side: "PE" }] },
  { events: [{ ...signal, evidence: { capture: { requested: 2, received: 2, failed: 1, issues: {} } } }] },
  { events: [{ ...signal, evidence: { coverage: { options: { expected: 1, valid: 2, issues: {} } } } }] },
])("v2 rejects malformed metadata, identity and availability %#", async patch => {
  apiClient.get.mockResolvedValueOnce({ data: { ...day, ...patch } });
  await render(query + "&event=" + encodeURIComponent(signal.id));
  expect(host.querySelector('[role="alert"]').textContent).toContain("session");
  expect(host.querySelector('[aria-label="Decision evidence"]')).toBeNull();
});

test("status and side filter locally and clearing the selection hides its evidence", async () => {
  await render(query + "&event=" + encodeURIComponent(signal.id));
  await select("Status", "skip");
  expect(host.textContent).not.toContain("Trigger crossed");
  expect(host.textContent).toContain("Missing premium");
  expect(host.querySelector('[aria-label="Decision evidence"]')).toBeNull();
  await select("Side", "CE");
  expect(host.textContent).toContain("No events match");
  await select("Side", "PE");
  await click("Missing premium");
  expect(host.textContent).toContain("No additional evidence recorded.");
  expect(apiClient.get).toHaveBeenCalledTimes(1);
});

test("replay through a decision excludes later events and keeps unverified originals distinct", async () => {
  await render(query + "&event=" + encodeURIComponent(signal.id));
  apiClient.get.mockResolvedValueOnce({ data: { ...snapshot, through_ms: decision, events: [signal], verified: true } });
  await click("Replay through decision");
  expect(apiClient.get).toHaveBeenLastCalledWith("/option-engine/replay", expect.objectContaining({
    params: { symbol: "NIFTY", session, as_of_ms: decision },
  }));
  expect(host.textContent).toContain("Replay verified");
  expect(host.textContent).not.toContain("Missing premium");
  apiClient.get.mockResolvedValueOnce({ data: { ...snapshot, verified: false } });
  await click("Replay session");
  expect(host.querySelector('[role="alert"]').textContent).toContain("Replay unverified");
  expect(host.textContent).toContain("Missing premium");
  await click("Back to snapshot");
  expect(host.textContent).not.toContain("Replay verified");
  expect(api.purgeSignals).not.toHaveBeenCalled();
});

test("wrong cursor or scope fails closed and replay request errors can be retried", async () => {
  await render(query + "&as_of_ms=" + decision);
  expect(host.querySelector('[role="alert"]').textContent).toContain("cursor");
  expect(host.textContent).not.toContain("Missing premium");
  apiClient.get.mockRejectedValueOnce({ response: { data: { detail: "History unavailable" } } });
  await click("Replay session");
  expect(host.textContent).toContain("Replay unavailable. History unavailable");
  apiClient.get.mockResolvedValueOnce({ data: { ...snapshot, symbol: "SENSEX", verified: true } });
  await click("Refresh");
  expect(host.textContent).not.toContain("Replay verified");
  expect(host.querySelector('[role="alert"]').textContent).toContain("session");
});

test("a late NIFTY reply cannot replace the new SENSEX session", async () => {
  let resolve;
  apiClient.get.mockReturnValueOnce(new Promise(done => { resolve = done; }));
  await render();
  const first = apiClient.get.mock.calls[0][1];
  apiClient.get.mockResolvedValueOnce({ data: { ...snapshot, symbol: "SENSEX", enabled: false, events: [] } });
  await select("Symbol", "SENSEX");
  expect(first.signal.aborted).toBe(true);
  await act(async () => resolve({ data: snapshot }));
  expect(host.textContent).toContain("Observation disabled");
  expect(host.textContent).not.toContain("Trigger crossed");
});

test("the default paper journal still honors retention and its deployment filter", async () => {
  await render("deployment=dep-1");
  expect(api.listSignalsEnriched).toHaveBeenCalledWith(expect.objectContaining({ deployment_id: "dep-1" }));
  expect(api.purgeSignals).toHaveBeenCalledTimes(1);
  await click("Engine");
  expect(host.querySelector('[aria-label="Engine journal"]')).not.toBeNull();
  expect(api.purgeSignals).toHaveBeenCalledTimes(1);
});
