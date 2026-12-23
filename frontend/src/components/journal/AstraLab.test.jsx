import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { Params } from "react-router-dom";
import SignalJournal from "@/pages/SignalJournal";
import { api, apiClient } from "@/lib/api";

jest.mock("react-router-dom", () => {
  const React = require("react");
  const Params = React.createContext(null);
  return { Params, useSearchParams: () => React.useContext(Params) };
}, { virtual: true });
jest.mock("@/lib/api", () => ({
  apiClient: { get: jest.fn(), post: jest.fn() },
  api: { listDeployments: jest.fn(), listSignalsEnriched: jest.fn(), purgeSignals: jest.fn(), getLiveBlotter: jest.fn() },
}));
jest.mock("sonner", () => ({ toast: { error: jest.fn() } }));

const key = "astra:replay:v1";
const profileKey = "astra:profiles:v1";
const session = "2026-12-15";
const first = Date.parse(session + "T09:30:10.125+05:30");
const last = first + 60000;
const tape = { schema: "astra-tape-v1", synthetic: true, session, events: [
  { decision_ms: first }, { decision_ms: first }, { decision_ms: last },
] };
const settings = { enabled: ["S5"], capital: 500000, risk_pct: 1, daily_loss_pct: 3, max_positions: 2,
  cooldown_min: 15, slippage_ticks: 1, delay_ms: 250, brokerage: 20, max_spread_pct: 3,
  dead_zone: true, no_entry: [["09:15", "09:25"], ["15:00", "15:30"]] };
const id = `astra-replay-v1:NIFTY:${session}:${first}:S5:CE:signal`;
const signal = { id, signal_id: id, symbol: "NIFTY", strategy: "S5", expiry: session, strike: 25200,
  side: "CE", instrument_key: "NSE_FO|123", contract_key: "NSE_FO|123|" + session, decision_ms: first,
  kind: "signal", reason: "REFERENCE_CROSSED", spot: 25210, premium: 100, stop: 82 };
const rejected = { id: "rejection/2 & more", symbol: "SENSEX", kind: "rejected", reason: "MISSING_INPUTS", decision_ms: last };
const result = {
  version: "astra-replay-v1", session, synthetic: true, verified: true, through_ms: last,
  summary: { signals: 1, rejected: 1, filled: 0, closed: 0, gross: 0, charges: 0, net: 0, open: 0, halted: false },
  receipts: [signal, rejected],
  health: [{ symbol: "NIFTY", expiry: session, expected: 3, valid: 2, gaps: 1, stale: 0, last_ms: first }],
};
const saved = { tape, settings, result };
let host, root, query;
const onChange = jest.fn();

function Page({ initial }) {
  const state = useState(() => new URLSearchParams(initial));
  query = state[0];
  return <Params.Provider value={state}><SignalJournal /></Params.Provider>;
}
const render = (event = "") => act(async () => root.render(<Page initial={"lane=astra" + (event ? "&event=" + encodeURIComponent(event) : "")} />));
const button = name => [...host.querySelectorAll("button")].find(b => b.textContent.trim() === name);
const click = name => act(async () => { button(name).click(); });
const labelled = name => host.querySelector('[aria-label="' + name + '"]');
const change = (field, value) => act(async () => {
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value").set.call(field, value);
  field.dispatchEvent(new Event("change", { bubbles: true }));
});
function openFile(json, size = json.length) {
  const input = labelled("Local JSON tape");
  const file = new File([json], "local.json", { type: "application/json" });
  Object.defineProperty(file, "size", { value: size });
  Object.defineProperty(input, "files", { configurable: true, value: [file] });
  return act(async () => {
    const read = FileReader.prototype.readAsText;
    let pending;
    const spy = jest.spyOn(FileReader.prototype, "readAsText").mockImplementation(function (source) {
      pending = new Promise(resolve => this.addEventListener("loadend", resolve));
      read.call(this, source);
    });
    input.dispatchEvent(new Event("change", { bubbles: true }));
    await pending;
    spy.mockRestore();
  });
}

beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  jest.resetAllMocks();
  localStorage.removeItem(key);
  localStorage.setItem("signalRetentionDays", "1");
  localStorage.removeItem("signalRetentionLastRun");
  window.addEventListener("astra-replay-changed", onChange);
  apiClient.get.mockResolvedValue({ data: tape });
  apiClient.post.mockResolvedValue({ data: result });
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  window.removeEventListener("astra-replay-changed", onChange);
  jest.restoreAllMocks();
  for (const k of [key, profileKey, "signalRetentionDays", "signalRetentionLastRun"]) localStorage.removeItem(k);
});

test("routing is opt-in and never displays comparisons beyond the replay clock", async () => {
  await render();
  await click("Load synthetic sample");
  const check = [...host.querySelectorAll("label")].find(l => l.textContent.includes("Explain replay routing")).querySelector("input");
  expect(check.checked).toBe(false);
  await act(async () => check.click());
  const routing = [{ symbol: "NIFTY", expiry: session, decision_ms: first, flags: ["TREND_EXPANSION"],
    priority: ["S3", "S2", "S6", "S1", "S5", "S4"], decisions: [
      { strategy: "S5", side: "CE", reason: "WOULD_SELECT", contract_key: signal.contract_key },
    ] }];
  apiClient.post.mockResolvedValueOnce({ data: { ...result, routing } });
  await click("Run replay");
  expect(apiClient.post.mock.calls[0][1].shadow).toBe(true);
  const panel = [...host.querySelectorAll("details")].find(d => d.textContent.includes("Replay routing"));
  await act(async () => { panel.open = true; panel.dispatchEvent(new Event("toggle")); });
  expect(panel.textContent).toContain("would select");
  expect(panel.textContent).toContain("trend expansion");
  apiClient.post.mockResolvedValueOnce({ data: { ...result, routing: [{ ...routing[0], decision_ms: last+1 }] } });
  await click("Run replay");
  expect(host.textContent).toContain("Replay did not verify");
});

test("opening the lane is inert, only explicit sample and replay actions use the lab, and save and clear notify charts", async () => {
  await render();
  expect(button("ASTRA Replay").getAttribute("aria-pressed")).toBe("true");
  expect(host.textContent).toContain("Simulation only");
  expect(button("Run replay").disabled).toBe(true);
  expect(apiClient.get).not.toHaveBeenCalled();
  expect(apiClient.post).not.toHaveBeenCalled();
  await click("Load synthetic sample");
  expect(apiClient.get).toHaveBeenCalledWith("/option-engine/lab/sample", expect.objectContaining({ signal: expect.anything() }));
  expect(host.textContent).toContain("Synthetic sample");
  expect(localStorage.getItem(key)).toBeNull();
  expect(apiClient.post).not.toHaveBeenCalled();
  await click("Run replay");
  expect(apiClient.post).toHaveBeenCalledWith("/option-engine/lab/replay", { tape, settings }, expect.objectContaining({ signal: expect.anything() }));
  expect(JSON.parse(localStorage.getItem(key))).toEqual(saved);
  expect(onChange).toHaveBeenCalledTimes(1);
  expect(host.textContent).toContain("2 / 3 valid");
  expect(host.textContent).toContain("1 gaps");
  expect(host.querySelector('a[href="/charts"]')).not.toBeNull();
  await click("Clear replay");
  expect(localStorage.getItem(key)).toBeNull();
  expect(onChange).toHaveBeenCalledTimes(2);
  expect(labelled("Replay journal")).toBeNull();
  expect(apiClient.get).toHaveBeenCalledTimes(1);
  expect(apiClient.post).toHaveBeenCalledTimes(1);
  for (const fn of Object.values(api)) expect(fn).not.toHaveBeenCalled();
  expect(localStorage.getItem("signalRetentionLastRun")).toBeNull();
});

test("the cursor groups simultaneous decisions, changed settings stay local until replay and later receipts are removed", async () => {
  localStorage.setItem(key, JSON.stringify(saved));
  await render();
  const cursor = [...host.querySelectorAll("select")].find(field => field.options[0].textContent === "Full tape");
  expect([...cursor.options].map(row => row.value)).toEqual(["", String(first), String(last)]);
  await change(cursor, String(first));
  await change(host.querySelector('input[type="number"]'), "400000");
  await act(async () => { host.querySelector('input[type="checkbox"]').click(); });
  expect(labelled("Replay journal")).toBeNull();
  expect(apiClient.post).not.toHaveBeenCalled();
  expect(JSON.parse(localStorage.getItem(key))).toEqual(saved);
  apiClient.post.mockResolvedValueOnce({ data: { ...result, through_ms: first, receipts: [signal],
    summary: { ...result.summary, rejected: 0 } } });
  await click("Run replay");
  expect(apiClient.post.mock.calls[0][1]).toEqual({ tape, settings: { ...settings, capital: 400000, enabled: ["S5", "S1"] }, as_of_ms: first });
  expect(host.textContent).not.toContain("MISSING INPUTS");
  expect(JSON.parse(localStorage.getItem(key)).result.through_ms).toBe(first);
});

test("a chart link expands one saved ID, filters clear the URL selection and never trigger retention or replay", async () => {
  localStorage.setItem(key, JSON.stringify(saved));
  await render(id);
  expect(labelled("Replay receipt").textContent).toContain("Event " + id);
  await change(labelled("Filter kind"), "rejected");
  expect(query.has("event")).toBe(false);
  expect(host.textContent).not.toContain("REFERENCE CROSSED");
  await act(async () => { labelled("Inspect rejected " + rejected.id).click(); });
  expect(query.get("event")).toEqual(rejected.id);
  expect(labelled("Replay receipt").textContent).toContain(rejected.id);
  expect(apiClient.get).not.toHaveBeenCalled();
  expect(apiClient.post).not.toHaveBeenCalled();
  expect(api.purgeSignals).not.toHaveBeenCalled();
});
test("journal import restores the cutoff and settings but cannot supply its own receipts", async () => {
  await render();
  const overrides = { ...settings, enabled: ["S3"], capital: 100000 };
  await openFile(JSON.stringify({ schema: "astra-journal-v1", tape, settings: overrides, as_of_ms: first,
    result: { ...result, summary: { ...result.summary, net: 999999 } } }));
  expect(labelled("ASTRA receipts")).toBeNull();
  expect(localStorage.getItem(key)).toBeNull();
  expect(apiClient.post).not.toHaveBeenCalled();
  apiClient.post.mockResolvedValueOnce({ data: { ...result, through_ms: first, receipts: [signal] } });
  await click("Run replay");
  expect(apiClient.post.mock.calls[0][1]).toEqual({ tape, settings: overrides, as_of_ms: first });
  expect(button("Export journal")).toBeTruthy();
  expect(host.textContent).not.toContain("999999");
});

test("an explicitly loaded profile reaches the replay policy only after Run replay", async () => {
  const inputs = { ...settings, enabled: ["S2", "S5"], priority: ["S5", "S2", "S6", "S1", "S3", "S4"] };
  localStorage.setItem(profileKey, JSON.stringify([{ name: "Expiry", version: 1, settings: inputs }]));
  await render();
  await change(labelled("Saved replay version"), "0");
  await click("Load settings");
  expect(apiClient.get).not.toHaveBeenCalled();
  expect(button("Run replay").disabled).toBe(true);
  await click("Load synthetic sample");
  expect(apiClient.post).not.toHaveBeenCalled();
  await click("Run replay");
  expect(apiClient.post).toHaveBeenCalledTimes(1);
  expect(apiClient.post.mock.calls[0].slice(0, 2)).toEqual(["/option-engine/lab/replay", { tape, settings: inputs }]);
  expect(JSON.parse(localStorage.getItem(key)).settings).toEqual(inputs);
  expect(api.purgeSignals).not.toHaveBeenCalled();
});

test("invalid archived priority cannot replace an existing replay or its legacy settings", async () => {
  localStorage.setItem(key, JSON.stringify(saved));
  await render();
  await openFile(JSON.stringify({ schema: "astra-journal-v1", tape, as_of_ms: first,
    settings: { ...settings, priority: ["S5", "S5", "S1", "S2", "S3", "S4"] } }));
  expect(host.textContent).toContain("Invalid journal settings");
  expect(apiClient.post).not.toHaveBeenCalled();
  expect(JSON.parse(localStorage.getItem(key))).toEqual(saved);
  await click("Run replay");
  expect(apiClient.post.mock.calls[0][1]).toEqual({ tape, settings });
});

test("a missing linked ID never displays another replay's receipts", async () => {
  localStorage.setItem(key, JSON.stringify(saved));
  await render(id + "x");
  expect(host.textContent).toContain("Linked event unavailable");
  expect(labelled("Replay journal")).toBeNull();
  expect(apiClient.get).not.toHaveBeenCalled();
  expect(apiClient.post).not.toHaveBeenCalled();
});

test("local files stay in this browser until replay, reject oversize or invalid dates, and never inject markup", async () => {
  await render();
  await openFile("{}", 2 * 1024 * 1024 + 1);
  expect(host.textContent).toContain("up to 2 MiB");
  await openFile(JSON.stringify({ ...tape, session: "2026-12-16" }));
  expect(host.textContent).toContain("Invalid tape");
  const payload = "<img src=x onerror=alert(1)>";
  const local = { ...tape, synthetic: false, title: payload };
  await openFile(JSON.stringify(local));
  expect(apiClient.get).not.toHaveBeenCalled();
  expect(apiClient.post).not.toHaveBeenCalled();
  expect(host.textContent).not.toContain("Synthetic sample");
  apiClient.post.mockResolvedValueOnce({ data: { ...result, synthetic: false, receipts: [{ ...signal, reason: payload }, rejected] } });
  await click("Run replay");
  expect(apiClient.post.mock.calls[0][1].tape).toEqual(local);
  expect(host.querySelector("img")).toBeNull();
  expect(host.textContent).toContain(payload);
});

test.each([
  { verified: false }, { synthetic: false }, { session: "2026-12-16" },
  { through_ms: first }, { receipts: [signal, signal] }, { receipts: [{ ...signal, decision_ms: last + 1 }] },
])("invalid simulation response cannot replace a valid saved run %#", async patch => {
  localStorage.setItem(key, JSON.stringify(saved));
  await render();
  apiClient.post.mockResolvedValueOnce({ data: { ...result, ...patch } });
  await click("Run replay");
  expect(host.textContent).toContain("did not verify");
  expect(JSON.parse(localStorage.getItem(key))).toEqual(saved);
  expect(onChange).not.toHaveBeenCalled();
});
test("malformed browser state is ignored without side effects and can be cleared", async () => {
  localStorage.setItem(key, JSON.stringify({ ...saved, settings: { ...settings, risk_pct: -1 } }));
  await render();
  expect(host.textContent).toContain("Saved replay unavailable");
  expect(labelled("Replay journal")).toBeNull();
  await click("Clear replay");
  expect(localStorage.getItem(key)).toBeNull();
  expect(apiClient.get).not.toHaveBeenCalled();
  expect(apiClient.post).not.toHaveBeenCalled();
});

const coverage = {
  symbol: "NIFTY", session, expiry: session, through_ms: last, status: "GAP",
  slots: 12, complete: 9, expected: 24, valid: 21, recovered: 1,
  opening: [
    { contract_key: signal.contract_key, strike: 25200, side: "CE", bar_ms: first - 670125,
      deadline_ms: first - 600125, received_ms: first - 601000, attempts: [{}], reason: "VALID" },
    { contract_key: "NSE_FO|124|" + session, strike: 25200, side: "PE", bar_ms: first - 670125,
      deadline_ms: first - 600125, received_ms: null, attempts: [{}, {}], reason: "OHLC_TIMEOUT" },
  ],
  gaps: [
    { first_bar_ms: first - 670125, last_bar_ms: first - 610125, restored_ms: first - 480125, missing: 2 },
    { first_bar_ms: first - 10125, last_bar_ms: first - 10125, restored_ms: null, missing: 1 },
  ],
};

test("opening the coverage section is inert and explicitly checking shows opening reasons and recovered and open gaps", async () => {
  localStorage.setItem(key, JSON.stringify(saved));
  await render(id);
  await act(async () => { [...host.querySelectorAll("summary")].find(el => el.textContent.includes("current-expiry")).click(); });
  await change(labelled("Coverage session"), session);
  expect(apiClient.get).not.toHaveBeenCalled();
  apiClient.get.mockResolvedValueOnce({ data: coverage });
  await click("Check coverage");
  expect(apiClient.get).toHaveBeenCalledWith("/option-engine/lab/coverage", expect.objectContaining({ params: { symbol: "NIFTY", session } }));
  const opening = labelled("Opening contract coverage");
  expect(opening.textContent).toContain("25200 PE");
  expect(opening.textContent).toContain("Candle request timed out");
  expect(host.textContent).toContain("21 of 24 option bars usable");
  expect(host.textContent).toContain("09:19:00 – 09:20:00");
  expect(host.textContent).toContain("Restored 09:22:10");
  expect(host.textContent).toContain("Still interrupted");
  expect(labelled("Replay receipt").textContent).toContain(id);
  await change(labelled("Coverage index"), "SENSEX");
  expect(labelled("Opening contract coverage")).toBeNull();
  expect(apiClient.get).toHaveBeenCalledTimes(1);
  apiClient.get.mockResolvedValueOnce({ data: { status: "DISABLED" } });
  await click("Check coverage");
  expect(host.textContent).toContain("coverage is disabled");
  expect(apiClient.post).not.toHaveBeenCalled();
  expect(localStorage.getItem(key)).toEqual(JSON.stringify(saved));
  expect(onChange).not.toHaveBeenCalled();
});

test("a changed coverage scope cancels the previous request and rejects a wrong-index reply", async () => {
  await render();
  await change(labelled("Coverage session"), session);
  let finish;
  apiClient.get.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  await click("Check coverage");
  const pending = apiClient.get.mock.calls[0][1].signal;
  await change(labelled("Coverage index"), "SENSEX");
  expect(pending.aborted).toBe(true);
  await act(async () => { finish({ data: coverage }); });
  expect(labelled("Opening contract coverage")).toBeNull();
  apiClient.get.mockResolvedValueOnce({ data: coverage });
  await click("Check coverage");
  expect(host.textContent).toContain("does not match");
  expect(labelled("Opening contract coverage")).toBeNull();
  expect(apiClient.post).not.toHaveBeenCalled();
});

const recorded = {
  symbol: "NIFTY", session, expiry: session, through_ms: last, status: "OBSERVED",
  strategies: Object.fromEntries(["WATCHING", "OI_STALE", "WINDOW_BLOCKED", "MISSING_GREEKS",
    "REFERENCE_FROZEN", "NO_DIVERGENCE"].map((reason, i) => ["S" + (i + 1), { decision_ms: last, reason }])),
  signals: [{ strategy: "S1", signal_id: "observed-1", decision_ms: first, contract_key: signal.contract_key,
    side: "CE", reason: "STRADDLE_EXPANSION" }],
};

const local = {
  mode: "local_ws_v1", symbol: "NIFTY", session, expiry: session, through_ms: last, status: "OBSERVED",
  strategies: {
    S1: { decision_ms: last, reason: "STRADDLE_EXPANSION" },
    S2: { decision_ms: first, reason: "OI_FALLING" },
    S4: { decision_ms: last, reason: "DELTA_STALE" },
  },
  signals: [{ ...recorded.signals[0], signal_id: "local-1", decision_ms: last }],
  evidence: { as_of_ms: last, listed: 8, oi_seen: 6, delta_seen: 4, oi_changed: 3, delta_changed: 0,
    last_oi_seen_ms: last - 1, last_oi_change_ms: first, last_delta_seen_ms: first + 1,
    last_delta_change_ms: null, continuous: true },
};

test("one read compares strict and local decisions with independent times and IDs and no replay side effects", async () => {
  localStorage.setItem(key, JSON.stringify(saved));
  await render(id);
  await change(labelled("Coverage session"), session);
  apiClient.get.mockResolvedValueOnce({ data: { ...recorded, local } });
  await click("Load observations");
  expect(apiClient.get).toHaveBeenCalledTimes(1);
  const table = labelled("Strategy decisions");
  const heads = [...table.querySelectorAll("thead th")].map(el => el.textContent);
  expect(heads).toEqual(["Strategy", "Strict decision (IST)", "Local WebSocket decision (IST)"]);
  const rows = [...table.querySelectorAll("tbody tr")];
  expect(rows[1].cells[1].textContent).toContain("OI STALE");
  expect(rows[1].cells[2].textContent).toContain("09:30:10.125");
  const decisions = ["STRADDLE EXPANSION", "OI FALLING", "Strict only", "DELTA STALE", "Strict only", "Strict only"];
  decisions.forEach((v, i) => expect(rows[i].cells[2].textContent).toContain(v));
  const evidence = labelled("Local WebSocket evidence").textContent;
  for (const message of ["Exchange update times remain unknown", "Repeated observations on at least one field", "Seen 6/8", "Changed 3/8",
    "Last seen 09:31:10.124", "Last change 09:30:10.125", "Seen 4/8", "Last seen 09:30:10.126", "Last change —"]) {
    expect(evidence).toContain(message);
  }
  expect(labelled("Recorded signals").textContent).toContain("observed-1");
  expect(labelled("Recorded signals").textContent).not.toContain("local-1");
  expect(labelled("Local WebSocket signals").textContent).toContain("local-1");
  expect(labelled("Local WebSocket signals").textContent).not.toContain("observed-1");
  expect(labelled("Replay receipt").textContent).toContain(id);
  await change(labelled("Coverage index"), "SENSEX");
  expect(labelled("Local WebSocket evidence")).toBeNull();
  expect(labelled("Local WebSocket signals")).toBeNull();
  expect(apiClient.post).not.toHaveBeenCalled();
  expect(JSON.parse(localStorage.getItem(key))).toEqual(saved);
  expect(onChange).not.toHaveBeenCalled();
});

test.each([["NIFTY", "NSE_FO"], ["SENSEX", "BSE_FO"]])("%s accepts a dated daily cash study alongside strict S6", async (symbol, venue) => {
  await render();
  await change(labelled("Coverage session"), session);
  await change(labelled("Coverage index"), symbol);
  const daily = { ...local.signals[0], strategy: "S6", contract_key: venue + "|321|" + session,
    signal_id: "daily", variant: "daily_cash_v1", reason: "DIVERGENCE" };
  const study = { ...local, symbol, signals: [daily], strategies: { ...local.strategies, S6: daily } };
  apiClient.get.mockResolvedValueOnce({ data: { ...recorded, symbol, signals: [], local: study } });
  await click("Load observations");
  const cells = labelled("Strategy decisions").querySelectorAll("tbody tr:last-child td");
  expect(cells[0].textContent).toContain("NO DIVERGENCE");
  expect(cells[1].textContent).toContain("Daily NSE cash");
  expect(labelled("Local WebSocket signals").textContent).toContain(daily.contract_key);
  expect(apiClient.post).not.toHaveBeenCalled();
});

test("SENSEX can acquire an S6 decision after the open without inventing strict decisions", async () => {
  await render();
  await change(labelled("Coverage session"), session);
  await change(labelled("Coverage index"), "SENSEX");
  const early = { ...local, symbol: "SENSEX", signals: [] };
  const fixed = { ...local.signals[0], strategy: "S6", contract_key: "BSE_FO|321|" + session,
    signal_id: "fixed", variant: "fixed_cash_v1", reason: "DIVERGENCE" };
  const prior = { ...fixed, strategy: "S2", signal_id: "prior", variant: "preopen_cycle_v1", reason: "OI_FALLING" };
  const strategies = { ...early.strategies, S2: prior, S6: fixed };
  const report = { symbol: "SENSEX", session, status: "EMPTY" };
  apiClient.get.mockResolvedValueOnce({ data: { ...report, local: early } })
    .mockResolvedValueOnce({ data: { ...report, local: { ...early, strategies, signals: [fixed, prior] } } });
  await click("Load observations");
  expect(labelled("Strategy decisions").querySelectorAll("tbody tr")).toHaveLength(3);
  await click("Load observations");
  const table = labelled("Strategy decisions");
  expect(table.querySelectorAll("tbody tr")).toHaveLength(4);
  expect(table.textContent).not.toContain("Strict decision");
  for (const source of ["Fixed NSE cash", "Prior days + WS"]) {
    expect(table.textContent).toContain(source);
    expect(labelled("Local WebSocket signals").textContent).toContain(source);
  }
  for (const patch of [
    { strategies: { ...strategies, S6: { ...fixed, variant: undefined } } },
    { strategies: { ...strategies, S2: { ...prior, variant: fixed.variant } } },
    { strategies: early.strategies, signals: [fixed] },
    { strategies, signals: [{ ...fixed, variant: prior.variant }] },
  ]) {
    apiClient.get.mockResolvedValueOnce({ data: { ...report, local: { ...early, ...patch } } });
    await click("Load observations");
    expect(host.textContent).toContain("Local WebSocket observations failed validation");
    expect(labelled("Strategy decisions")).toBeNull();
  }
  expect(apiClient.post).not.toHaveBeenCalled();
});

test("SENSEX local results show a feed gap, empty and older reports clear prior data", async () => {
  await render();
  await change(labelled("Coverage session"), session);
  await change(labelled("Coverage index"), "SENSEX");
  const symbol = "SENSEX";
  const strict = { ...recorded, symbol, signals: [] };
  const contract_key = "BSE_FO|321|" + session;
  const gap = { ...local, symbol, signals: [{ ...local.signals[0], contract_key }],
    evidence: { ...local.evidence, continuous: false } };
  apiClient.get.mockResolvedValueOnce({ data: { ...strict, local: gap } })
    .mockResolvedValueOnce({ data: { ...strict, local: { mode: local.mode, symbol, session, status: "EMPTY" } } })
    .mockResolvedValueOnce({ data: strict });
  await click("Load observations");
  expect(labelled("Local WebSocket signals").textContent).toContain(contract_key);
  expect(labelled("Local WebSocket evidence").textContent).toContain("Feed continuity unconfirmed");
  await click("Load observations");
  expect(host.textContent).toContain("No local WebSocket decisions");
  expect(labelled("Local WebSocket signals")).toBeNull();
  expect(labelled("Local WebSocket evidence")).toBeNull();
  await click("Load observations");
  expect(labelled("Strategy decisions").querySelectorAll("thead th")).toHaveLength(2);
  expect(host.textContent).not.toContain("WebSocket");
  expect(apiClient.get).toHaveBeenCalledTimes(3);
  expect(apiClient.post).not.toHaveBeenCalled();
});

test("missing field times and empty strict mode never borrow local decisions or clocks", async () => {
  await render();
  await change(labelled("Coverage session"), session);
  apiClient.get.mockResolvedValueOnce({ data: { symbol: recorded.symbol, session, status: "EMPTY",
    local: { ...local, evidence: null } } });
  await click("Load observations");
  expect(host.textContent).toContain("No strategy decisions recorded in strict mode");
  expect(labelled("Strategy decisions").querySelectorAll("tbody tr")).toHaveLength(3);
  expect(labelled("Local WebSocket evidence").textContent).toContain("Field timing unavailable");
  expect(labelled("Local WebSocket signals").textContent).toContain("local-1");
  expect(labelled("Recorded signals")).toBeNull();
  await change(labelled("Coverage session"), "2026-12-16");
  expect(labelled("Local WebSocket signals")).toBeNull();
  expect(labelled("Strategy decisions")).toBeNull();
});

test.each([
  { mode: "strict" }, { symbol: "SENSEX" }, { session: "2026-12-16" }, { expiry: "2026-12-22", signals: [] },
  { strategies: { ...local.strategies, S2: null } }, { signals: recorded.signals },
  { strategies: { ...local.strategies, S6: { ...local.strategies.S1, variant: "fixed_cash_v1" } } },
  { signals: [{ ...local.signals[0], variant: "preopen_cycle_v1" }] },
  { signals: [{ ...local.signals[0], strategy: "S6" }] }, { signals: [{ ...local.signals[0], decision_ms: last + 1 }] },
  { evidence: { ...local.evidence, last_oi_change_ms: last } }, { evidence: { ...local.evidence, as_of_ms: last + 1 } },
  { evidence: { ...local.evidence, oi_seen: 10 } },
])("invalid local data cannot mask or alter the strict report %#", async patch => {
  await render();
  await change(labelled("Coverage session"), session);
  apiClient.get.mockResolvedValueOnce({ data: { ...recorded, local: { ...local, ...patch } } });
  await click("Load observations");
  expect(host.textContent).toContain("Local WebSocket observations failed validation");
  expect(labelled("Local WebSocket signals")).toBeNull();
  expect(labelled("Local WebSocket evidence")).toBeNull();
  expect(labelled("Recorded signals").textContent).toContain("observed-1");
  expect(labelled("Strategy decisions").textContent).toContain("MISSING GREEKS");
});

test("six observed decisions and exact signal IDs stay separate from S5 coverage and simulated receipts", async () => {
  localStorage.setItem(key, JSON.stringify(saved));
  await render(id);
  await change(labelled("Coverage session"), session);
  expect(apiClient.get).not.toHaveBeenCalled();
  apiClient.get.mockResolvedValueOnce({ data: recorded }).mockResolvedValueOnce({ data: coverage });
  await click("Load observations");
  expect(apiClient.get).toHaveBeenCalledTimes(1);
  expect(apiClient.get).toHaveBeenCalledWith("/option-engine/lab/observations",
    expect.objectContaining({ params: { symbol: "NIFTY", session }, signal: expect.anything() }));
  const decisions = labelled("Strategy decisions");
  expect(decisions.querySelectorAll("tbody tr")).toHaveLength(6);
  for (const message of ["OI STALE", "MISSING GREEKS", "09:19 reference close recorded", "09:31:10.125"]) {
    expect(decisions.textContent).toContain(message);
  }
  await click("Check coverage");
  expect(labelled("Opening contract coverage")).toBeTruthy();
  const history = labelled("Recorded signals").textContent;
  for (const text of ["09:30:10.125 IST", "S1 CE", signal.contract_key, "observed-1"]) expect(history).toContain(text);
  expect(labelled("Replay receipt").textContent).toContain(id);
  await change(labelled("Coverage index"), "SENSEX");
  expect(labelled("Recorded signals")).toBeNull();
  expect(labelled("Opening contract coverage")).toBeNull();
  const sensex = { ...recorded.signals[0], contract_key: "BSE_FO|321|" + session, side: "PE", decision_ms: last };
  apiClient.get.mockResolvedValueOnce({ data: { ...recorded, symbol: "SENSEX",
    strategies: { ...recorded.strategies, S1: sensex }, signals: [sensex] } });
  await click("Load observations");
  expect(labelled("Strategy decisions").textContent).toContain("PE · " + sensex.contract_key);
  expect(apiClient.post).not.toHaveBeenCalled();
  expect(localStorage.getItem(key)).toEqual(JSON.stringify(saved));
  expect(onChange).not.toHaveBeenCalled();
});

test("changing session cancels a pending observation request without overwriting the new report", async () => {
  await render();
  await change(labelled("Coverage session"), session);
  let finish;
  apiClient.get.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  await click("Load observations");
  await change(labelled("Coverage session"), "2026-12-16");
  expect(apiClient.get.mock.calls[0][1].signal.aborted).toBe(true);
  apiClient.get.mockResolvedValueOnce({ data: { symbol: "NIFTY", session: "2026-12-16", status: "EMPTY" } });
  await click("Load observations");
  await act(async () => { finish({ data: { ...recorded, local } }); });
  expect(host.textContent).toContain("No strategy decisions recorded");
  expect(labelled("Recorded signals")).toBeNull();
  expect(labelled("Local WebSocket evidence")).toBeNull();
  apiClient.get.mockResolvedValueOnce({ data: { status: "DISABLED" } });
  await click("Load observations");
  expect(host.textContent).toContain("observations are disabled");
  expect(apiClient.post).not.toHaveBeenCalled();
});

test("the recorded report drops previous decisions on read failure and supports a gated session without signals", async () => {
  await render();
  await change(labelled("Coverage session"), session);
  apiClient.get.mockResolvedValueOnce({ data: recorded }).mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce({ data: { ...recorded, signals: [], expiry: null } });
  await click("Load observations");
  expect(labelled("Recorded signals")).toBeTruthy();
  await click("Load observations");
  expect(labelled("Strategy decisions")).toBeNull();
  expect(host.textContent).toContain("Could not load recorded observations");
  await click("Load observations");
  expect(labelled("Strategy decisions").textContent).toContain("OI STALE");
  expect(host.textContent).toContain("Expiry unavailable");
  expect(labelled("Recorded signals")).toBeNull();
});

test.each([
  { symbol: "SENSEX" }, { session: "2026-12-16" }, { strategies: { ...recorded.strategies, S4: null } },
  { signals: [recorded.signals[0], recorded.signals[0]] },
  { strategies: { ...recorded.strategies, S2: { ...recorded.strategies.S2, variant: "preopen_cycle_v1" } } },
  { signals: [{ ...recorded.signals[0], strategy: "S2", variant: "preopen_cycle_v1" }] },
  { signals: [{ ...recorded.signals[0], decision_ms: last + 1 }] },
  { signals: [{ ...recorded.signals[0], contract_key: "NSE_FO|123|2026-12-22" }] },
])("reject invalid observation scope, timestamp or contract identity %#", async patch => {
  await render();
  await change(labelled("Coverage session"), session);
  apiClient.get.mockResolvedValueOnce({ data: { ...recorded, ...patch } });
  await click("Load observations");
  expect(host.textContent).toContain("does not match");
  expect(labelled("Strategy decisions")).toBeNull();
  expect(labelled("Recorded signals")).toBeNull();
});

test("live links use the verified live feed, retain the exact chart ID and never start deployment reads or replay", async () => {
  const day = "2025-12-23";
  const when = Date.parse(day + "T10:05:20.005+05:30");
  const live = "astra-local-ws-v1:NIFTY:" + day + ":605:S1:CE";
  const event = { ...signal, strategy: "S1", reason: "EXPANSION_SETUP", mode: "local_ws_v1", id: live,
    signal_id: live, contract_key: "NSE_FO|123|" + day, decision_ms: when, expiry: day, session: day };
  apiClient.get.mockImplementation(async (_, { params: { symbol } }) => ({ data: {
    status: "ENABLED", symbol, session: day, expiry: day, as_of_ms: when,
    events: symbol === "NIFTY" ? [event] : [], decisions: [], coverage: null,
  } }));
  const link = new URLSearchParams({ lane: "astra", live, symbol: "NIFTY", session: day });
  await act(async () => root.render(<Page initial={link.toString()} />));
  expect(apiClient.get).toHaveBeenCalledTimes(2);
  for (const [path, { params }] of apiClient.get.mock.calls) {
    expect(path).toBe("/option-engine/lab/signals");
    expect(params.session).toBe(day);
  }
  const selected = labelled("Selected live observation");
  expect(selected.textContent).toContain(live);
  const chart = new URL(selected.querySelector('a[href*="view=option"]').href);
  expect(chart.searchParams.get("astra")).toBe(live);
  expect(chart.searchParams.get("as_of_ms")).toBe(String(when));
  await click("Close live journal");
  expect(query.has("live") || query.has("symbol") || query.has("session")).toBe(false);
  expect(apiClient.get.mock.calls.every(([, options]) => options.signal.aborted)).toBe(true);
  expect(apiClient.post).not.toHaveBeenCalled();
  expect(api.listDeployments).not.toHaveBeenCalled();
  expect(api.purgeSignals).not.toHaveBeenCalled();
  expect(localStorage.getItem(key)).toBeNull();
});
