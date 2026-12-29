import { act, useState } from "react";
import { createRoot } from "react-dom/client";
import { Params } from "react-router-dom";
import AstraLiveJournal from "./AstraLiveJournal";
import { useAstraLive, useAstraPreferences } from "@/lib/astraLive";

jest.mock("react-router-dom", () => {
  const React = require("react");
  const Params = React.createContext(null);
  return { Params, useSearchParams: () => React.useContext(Params) };
}, { virtual: true });

jest.mock("@/lib/astraLive", () => ({
  useAstraLive: jest.fn(),
  useAstraPreferences: jest.fn(),
  matchesAstra: (e, prefs) => prefs.strategies.includes(e.strategy) && prefs.symbols.includes(e.symbol)
    && prefs.kinds.includes(e.kind) && ["all", e.mode].includes(prefs.mode) && ["all", e.side].includes(prefs.direction),
  liveJournalUrl: e => "/journal?" + new URLSearchParams({ lane: "astra", symbol: e.symbol, session: e.session, live: e.id }),
  liveChartUrl: (e, view) => "/charts?" + new URLSearchParams({ astra: e.id, symbol: e.symbol, session: e.session, view, as_of_ms: e.decision_ms }),
}), { virtual: true });

const names = { S1: "Expansion", S2: "Falling OI", S3: "Gamma", S4: "Theta", S5: "Premium", S6: "Divergence" };
const symbols = ["NIFTY", "SENSEX"];
const defaults = { mode: "all", symbols, strategies: Object.keys(names), direction: "all",
  kinds: ["signal", "setup", "armed", "invalidated"], alerts: false, sound: false, alertStrategies: Object.keys(names) };
const session = "2025-12-23";
const stamp = Date.parse(session + "T10:05:20.129+05:30");
const localId = "astra-local-ws-v1:NIFTY:" + session + ":605:S1:CE";
const strictId = "astra-shared-v1:NIFTY:" + session + ":605:S1:CE";
const signal = { id: localId, signal_id: localId, symbol: "NIFTY", session, decision_ms: stamp, kind: "signal",
  instrument_key: "NSE_FO|123", contract_key: "NSE_FO|123|" + session, side: "CE", strike: 25200,
  expiry: session, mode: "local_ws_v1", strategy: "S1", reason: "EXPANSION_SETUP", spot: 25210, premium: 110,
  stop: 95, target: null, details: { first_ms: stamp - 60000 }, arbitration: "SINGLE" };
const second = { ...signal, id: strictId, signal_id: strictId, mode: "strict", decision_ms: stamp - 1 };
const setup = { ...signal, id: "setup-2", signal_id: null, side: "PE", kind: "setup", strategy: "S2",
  strike: 25250, decision_ms: stamp + 10000, premium: null, stop: null };
const scope = "lane=astra&symbol=NIFTY&session=" + session + "&live=";
let host, root, query, prefs, responses;
const refresh = jest.fn();
function Page({ initial }) {
  const route = useState(() => new URLSearchParams(initial));
  query = route[0];
  const [current, change] = useState(defaults);
  prefs = current;
  useAstraPreferences.mockReturnValue([current, patch => change(original => ({ ...original, ...patch }))]);
  return <Params.Provider value={route}><AstraLiveJournal names={names} /></Params.Provider>;
}
const mount = (params = "lane=astra") => act(async () => root.render(<Page initial={params} />));
const button = (name, node = host) => [...node.querySelectorAll("button")].find(b => b.textContent.trim() === name);
const click = target => act(async () => { (typeof target === "string" ? button(target) : target).click(); });
const labelled = label => host.querySelector('[aria-label="' + label + '"]');
const rows = () => [...labelled("Live observations").querySelectorAll("tbody tr")].map(r => r.textContent);
const change = (field, value) => act(async () => {
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value").set.call(field, value);
  field.dispatchEvent(new Event("change", { bubbles: true }));
});
const scopeLink = e => scope + encodeURIComponent(e.id);
const prepTime = Date.parse(session + "T08:55:20.129+05:30");
const prepared = { status: "PINNED", checked_ms: prepTime, master: "READY", upstox: "SESSION_PRESENT",
  cycle: "PINNED", basket: "PINNED", cycle_keys: 10, prior_sessions: 3, member_count: 5 };
const diagnostic = { mode: "strict", strategy: "S2", checks: 10, signals: 0, data_gaps: 4, no_setup: 1,
  restricted: 5, other: 0, top_reason: "ANCHOR_INCOMPLETE", top_count: 3, last_ms: stamp };
const response = symbol => ({
  refresh, error: "", loading: false,
  data: {
    symbol, session, expiry: session, as_of_ms: stamp + 60000, status: "ENABLED",
    events: symbol === "NIFTY" ? [signal, second, setup] : [],
    decisions: [{ mode: "strict", strategy: "S2", reason: "UNPROVEN_MASTER", decision_ms: stamp }],
    readiness: { master: "LATE", cycle: false, basket: false, local: true, expiry_day: true, subscribed: 20, oi_pairs: 5, notes: ["MISSING_LOCAL_DELTA"] },
    coverage: { as_of_ms: stamp - 1, continuous: true, oi_seen: 15, delta_seen: 12, delta_changed: 0, oi_changed: 2,
      listed: 36, listed_ce: 17, listed_pe: 19, oi_ce: 8, oi_pe: 7, delta_ce: 3, delta_pe: 9 },
  },
});

beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  jest.resetAllMocks();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  responses = Object.fromEntries(symbols.map(s => [s, response(s)]));
  useAstraLive.mockImplementation(({ symbol }, enabled) => enabled ? responses[symbol] : { data: null });
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  jest.restoreAllMocks();
});

test.each(["verified", "future", "changed", "unavailable"])("shadow %s stays separate from the original chart and journal", async mode => {
  responses.NIFTY.data.shadow = { version: "astra-shadow-v1", lanes: [{
    status: mode === "unavailable" ? "UNAVAILABLE" : "VERIFIED", mode: "local_ws_v1",
    compared_minutes: 3, raw_minutes: 4,
    latest: { recorded_ms: stamp+1, decision_ms: stamp, expiry: session, flags: ["TREND_EXPANSION"],
      eligibility: { S1: { CE: "REGIME_ELIGIBLE", PE: "DIRECTION_VETO" } } },
    decisions: [{ strategy: "S1", side: mode === "changed" ? "PE" : "CE", signal_id: localId,
      recorded_ms: stamp+(mode === "future" ? 100000 : 1), source_ms: stamp, flags: ["TREND_EXPANSION"],
      reason: "WOULD_SELECT", contract_key: signal.contract_key }], unmatched: [],
  }] };
  await mount();
  await click("Open live journal");
  await change(host.querySelector('[type="date"]'), session);
  expect(labelled("SENSEX shadow decisions")).toBeNull();
  const panel = labelled("NIFTY shadow decisions");
  await act(async () => { panel.open = true; panel.dispatchEvent(new Event("toggle")); });
  if (mode === "verified") {
    expect(panel.textContent).toContain("Compared 3/4 recorded minutes");
    expect(panel.textContent).toContain("would select");
    expect(panel.textContent).toContain("direction veto");
    expect(new URL(panel.querySelector("a").href).searchParams.get("live")).toBe(localId);
  } else {
    expect(panel.textContent).not.toContain("would select");
    expect(panel.querySelector("a")).toBeNull();
  }
  expect(rows()).toHaveLength(3);
});

test("journal is inert on replay entry and discloses both sides, local clock provenance and reasons on open", async () => {
  Object.assign(responses.NIFTY.data.coverage, { timing_policy: "local_grace_v1", oi_grace: 1, delta_grace: 3 });
  await mount("lane=astra&event=offline");
  expect(useAstraLive).not.toHaveBeenCalled();
  await click("Open live journal");
  await change(host.querySelector('[type="date"]'), session);
  expect(rows()).toHaveLength(3);
  const table = labelled("NIFTY field coverage");
  for (const part of ["8/17", "7/19", "3/17", "9/19"]) expect(table.textContent).toContain(part);
  expect(host.textContent).toContain("5 OI pairs");
  expect(host.textContent).toContain("Local timing allowance");
  expect(host.textContent).toContain("OI 1 · Delta 3");
  expect(host.textContent).toContain("Pre-open contract list unavailable");
  expect(host.textContent).toContain("Exchange update times remain unknown");
  await click("Refresh");
  expect(refresh).toHaveBeenCalledTimes(2);
  await click("Close live journal");
  expect(labelled("Live observations")).toBeNull();
  expect(query.get("event")).toBe("offline");
});

test("local variants are searchable and do not make the strict cycle or basket available", async () => {
  const data = responses.SENSEX.data;
  const fixed = { ...signal, symbol: "SENSEX", strategy: "S6", variant: "fixed_cash_v1",
    instrument_key: "BSE_FO|17", contract_key: "BSE_FO|17|" + session, id: "cash", signal_id: "cash" };
  const prior = { ...fixed, strategy: "S2", variant: "preopen_cycle_v1", id: "prior", signal_id: "prior" };
  Object.assign(data.readiness, { fixed_cash: true, preopen_cycle: true });
  data.events = [fixed, prior];
  data.decisions = [fixed, prior];
  await mount("lane=astra&symbol=SENSEX&session=" + session + "&live=cash");
  const status = labelled("SENSEX coverage and gates").parentElement.textContent;
  expect(status).toContain("Strict cycle missing · Strict basket missing");
  expect(status).toContain("S6 · Fixed NSE cash available");
  expect(status).toContain("S2 · Prior days + WS available");
  expect(status).toContain("S6 · Study · Fixed NSE cash");
  expect(labelled("Selected live observation").textContent).toContain("Study · Fixed NSE cash");
  await change(labelled("Search observations"), "prior days");
  expect(rows()).toEqual([expect.stringContaining("Study · Prior days + WS")]);
});

test("daily prep distinguishes pinned inputs from live checks and strict readiness on both indices", async () => {
  const nifty = responses.NIFTY.data;
  const sensex = responses.SENSEX.data;
  Object.assign(nifty.readiness, { daily: prepared, preopen_cycle: true, fixed_cash: true, daily_cash: true });
  const receipt = { ...signal, strategy: "S6", variant: "daily_cash_v1", id: "today", signal_id: "today" };
  nifty.events = [receipt];
  nifty.decisions = [receipt];
  Object.assign(sensex, { as_of_ms: prepTime + 60000, coverage: null, decisions: [], events: [] });
  Object.assign(sensex.readiness, { daily: { ...prepared, status: "PARTIAL", cycle: "MISSING_PRIOR_EXPIRY",
    cycle_keys: 0, prior_sessions: 0, next_retry_ms: prepTime + 120000 }, preopen_cycle: false, fixed_cash: true, daily_cash: true });
  await mount(scopeLink(receipt));
  expect(labelled("Selected live observation").textContent).toContain("Study · Daily NSE cash");
  const summary = labelled("NIFTY coverage and gates");
  expect(summary.textContent).toContain("Daily prep · Prepared");
  expect(summary.textContent).toContain("Checked 08:55:20.129 IST");
  const body = labelled("NIFTY daily preparation");
  for (const value of ["Contracts · Ready", "Upstox · Signed in at last check", "Contracts 10", "Prior sessions 3", "Members 5",
    "require fresh live data"]) expect(body.textContent).toContain(value);
  expect(body.querySelector("button, a")).toBeNull();
  expect(summary.parentElement.textContent).toContain("Strict cycle missing · Strict basket missing");
  expect(summary.parentElement.textContent).toContain("S6 · Daily NSE cash available");
  const second = labelled("SENSEX coverage and gates");
  expect(second.textContent).toContain("Daily prep · Partially prepared");
  expect(second.parentElement.textContent).toContain("S6 · Daily NSE cash available");
  expect(second.parentElement.textContent).not.toContain("Fixed NSE cash");
  expect(second.parentElement.textContent).toContain("S2 · Prior days + WS missing");
  expect(second.parentElement.textContent).toContain("Check the previous expiry");
  expect(second.parentElement.textContent).toContain("Prior sessions 0");
  expect(second.parentElement.textContent).toContain("Next retry 08:57:20.129 IST");
});

test.each([["WAITING", "Waiting"], ["PREPARING", "Preparing"], ["BLOCKED", "Blocked"], ["MISSED", "Preparation window missed"]])(
  "%s shows the preparation state without implying that live evidence exists", async (status, label) => {
    responses.NIFTY.data.readiness.daily = { status, checked_ms: status === "WAITING" ? null : stamp,
      upstox: "AUTH_REQUIRED", master: "NOT_STARTED", cycle: "NOT_STARTED", basket: "NOT_STARTED",
      cycle_keys: 0, member_count: 0, prior_sessions: 0, next_retry_ms: stamp + 30000 };
    await mount(scopeLink(signal));
    expect(labelled("NIFTY coverage and gates").textContent).toContain("Daily prep · " + label);
    const prep = labelled("NIFTY daily preparation");
    expect(prep.textContent).toContain("Upstox · Sign-in required");
    expect(prep.textContent).toContain("S6 basket · Not started");
    expect(prep.textContent).not.toContain("Next retry");
    expect(labelled("SENSEX daily preparation")).toBeNull();
  });

test("missing temporary checks do not imply a missed opening", async () => {
  responses.NIFTY.data.readiness.daily = { status: "UNAVAILABLE" };
  await mount(scopeLink(signal));
  const summary = labelled("NIFTY coverage and gates").parentElement.textContent;
  expect(summary).toContain("No saved check");
  expect(summary).not.toContain("Preparation window missed");
  expect(summary).not.toContain("Checked ");
});

test("a partial daily record cannot relabel the existing fixed SENSEX basket", async () => {
  Object.assign(responses.SENSEX.data.readiness, { daily: { ...prepared, status: "PARTIAL",
    basket: "NOT_STARTED", member_count: 0 }, daily_cash: false, fixed_cash: true });
  await mount(scopeLink(signal));
  const text = labelled("SENSEX coverage and gates").parentElement.textContent;
  expect(text).toContain("S6 · Fixed NSE cash available");
  expect(text).toContain("S6 · Daily NSE cash missing");
});

test("out-of-session and future prep records cannot fill the selected day's status", async () => {
  responses.NIFTY.data.readiness.daily = { ...prepared, checked_ms: stamp - 86400000 };
  responses.SENSEX.data.readiness.daily = { ...prepared, checked_ms: stamp + 60001 };
  await mount(scopeLink(signal));
  expect(host.textContent).not.toContain("Daily prep");
  expect(labelled("Selected live observation").textContent).toContain(localId);
});

test("session diagnostics separate strict, local and study checks from latest decisions and emitted IDs", async () => {
  const data = responses.NIFTY.data;
  data.diagnostics = {
    rows: [diagnostic,
      { ...diagnostic, strategy: "S5", checks: 1, signals: 2, data_gaps: 0, no_setup: 0, restricted: 0,
        top_reason: null, top_count: 0, last_ms: data.as_of_ms },
      { ...diagnostic, mode: "local_ws_v1", top_reason: "MISSING_PRIOR_LOCAL_OI" },
      { ...diagnostic, mode: "local_ws_v1", variant: "preopen_cycle_v1", top_reason: "OI_MISSING" },
      { ...diagnostic, mode: "local_ws_v1", strategy: "S6", variant: "daily_cash_v1", top_reason: "MISSING_MEMBER_PREFIX" }],
    gaps: { strict: 0, local_ws_v1: 7 }, last_sample: data.coverage,
  };
  await mount(scopeLink(signal));
  const details = labelled("NIFTY session diagnostics");
  expect(details.open).toBe(false);
  expect(labelled("SENSEX session diagnostics")).toBeNull();
  await click(labelled("NIFTY coverage and gates"));
  await click(details.querySelector("summary"));
  expect(details.open).toBe(true);
  expect(details.textContent).toContain("Missing minutes between observations · Strict 0 · Local WS 7");
  const entries = [...details.querySelectorAll("li")].map(item => item.textContent);
  expect(entries).toHaveLength(5);
  for (const part of ["S2 · Strict", "Checks 10 · Signals 0", "Dated cycle history incomplete (3)",
    "Data gaps 4 · No setup 1 · Restricted 5 · Other 0", "10:05:20.129"]) expect(entries[0]).toContain(part);
  expect(entries[1]).toContain("S5 · Strict");
  expect(entries[1]).toContain("Checks 1 · Signals 2");
  expect(entries[1]).toContain("10:06:20.129");
  expect(entries[1]).not.toContain("Top reason");
  expect(entries[2]).toContain("S2 · Local WS");
  expect(entries[2]).toContain("Earlier OI sample unavailable");
  expect(entries[3]).toContain("S2 · Study · Prior days + WS");
  expect(entries[4]).toContain("S6 · Study · Daily NSE cash");
  expect(details.textContent).not.toContain("Last saved field sample");
  expect(labelled("NIFTY coverage and gates").parentElement.textContent).toContain("Pre-open contract list unavailable");
  expect(rows()).toHaveLength(3);
  expect(prefs).toEqual(defaults);
});

test("a saved sample stays historical and never supplies current coverage or readiness", async () => {
  const data = responses.NIFTY.data;
  data.diagnostics = { last_sample: data.coverage, rows: [], gaps: { strict: 0, local_ws_v1: 0 } };
  data.coverage = null;
  data.readiness.master = "PREOPEN";
  await mount(scopeLink(signal));
  const summary = labelled("NIFTY coverage and gates");
  for (const part of ["No field sample", "OI —", "Delta —", "Repeated observations unconfirmed"])
    expect(summary.textContent).toContain(part);
  expect(labelled("NIFTY field coverage")).toBeNull();
  const details = labelled("NIFTY session diagnostics");
  expect(details.textContent).toContain("Last saved field sample · 10:05:20.128 IST · OI 15/36 · Delta 12/36");
  expect(details.textContent).not.toContain("Checks");
});

test("diagnostics reject future or wrong-day samples, invalid source labels and bad counts independently", async () => {
  for (const [symbol, when] of [["NIFTY", stamp - 86400000], ["SENSEX", stamp + 60001]]) {
    const data = responses[symbol].data;
    data.diagnostics = {
      last_sample: { ...data.coverage, as_of_ms: when },
      rows: [null, { ...diagnostic, last_ms: when }, { ...diagnostic, mode: "unknown" },
        { ...diagnostic, variant: "preopen_cycle_v1" }, { ...diagnostic, signals: -1 },
        { ...diagnostic, strategy: "S7" }, { ...diagnostic, strategy: "S1", last_ms: data.as_of_ms }],
      gaps: { strict: 3, local_ws_v1: -4 },
    };
    data.coverage = null;
  }
  await mount(scopeLink(signal));
  for (const symbol of symbols) {
    const details = labelled(symbol + " session diagnostics");
    expect(details.querySelectorAll("li")).toHaveLength(1);
    expect(details.textContent).toContain("S1 · Strict");
    expect(details.textContent).not.toContain("Last saved field sample");
    expect(details.textContent).not.toContain("-4");
  }
  expect(labelled("Selected live observation").textContent).toContain(localId);
});

test("identical contracts across modes retain their own ID, exact decision time, and symbol when opening charts", async () => {
  await mount(scopeLink(signal));
  expect(useAstraLive).toHaveBeenCalledWith({ symbol: "NIFTY", session }, true);
  const selected = labelled("Selected live observation");
  expect(selected.textContent).toContain(localId);
  expect(selected.textContent).not.toContain(strictId);
  expect(selected.textContent).toContain("10:05:20.129");
  expect(selected.textContent).toContain("₹95.00");
  expect(selected.textContent).toContain("A dash means a value was not recorded");
  expect(selected.textContent).toContain("first_ms");
  for (const view of ["spot", "option"]) {
    const url = new URL(selected.querySelector('a[href*="view=' + view + '"]').href);
    expect(url.pathname).toBe("/charts");
    expect(url.searchParams.get("astra")).toBe(localId);
    expect(url.searchParams.get("as_of_ms")).toBe(String(stamp));
  }
  await click(labelled("Inspect observation " + strictId));
  expect(query.get("live")).toBe(strictId);
  expect(labelled("Selected live observation").textContent).toContain(strictId);
  await click(labelled("Close observation"));
  expect(query.has("live")).toBe(false);
  expect(labelled("Selected live observation")).toBeNull();
  await click(labelled("Inspect observation " + setup.id));
  expect(labelled("Selected live observation").textContent).not.toContain("Option chart");
});

test("filters and alerts are independent, changes never retarget the linked event", async () => {
  await mount(scopeLink(signal));
  await click("1m early markers");
  expect(prefs.earlyMarkers).toBe(false);
  expect(prefs.shadowMarkers).not.toBe(false);
  await click("S3 shadow markers");
  expect(prefs.shadowMarkers).toBe(false);
  expect(prefs.adaptiveMarkers).not.toBe(false);
  await click("S7 shadow markers");
  expect(prefs.adaptiveMarkers).toBe(false);
  expect(prefs.alertStrategies).not.toContain("S7");
  expect(rows()[0]).toContain("Setup");
  await change(labelled("Sort observations"), "oldest");
  expect(rows()[0]).toContain("Strict");
  await change(labelled("Search observations"), "25250");
  expect(rows()).toHaveLength(1);
  expect(labelled("Selected live observation").textContent).toContain("outside the current filters");
  await change(labelled("Search observations"), "");
  await click(button("S1", labelled("Visible strategies")));
  expect(rows()).toHaveLength(1);
  expect(prefs.alertStrategies).toContain("S1");
  const boxes = host.querySelectorAll('input[type="checkbox"]');
  expect(boxes[1].disabled).toBe(true);
  await click(boxes[0]);
  await click(boxes[1]);
  await click(button("S2", labelled("Alert strategies")));
  expect(prefs.alerts && prefs.sound).toBe(true);
  expect(prefs.alertStrategies).not.toContain("S2");
  expect(prefs.strategies).toContain("S2");
  await click(button("NIFTY", labelled("Indices")));
  expect(labelled("Live observations")).toBeNull();
  expect(labelled("Selected live observation").textContent).toContain(localId);
  await click("Show all");
  expect(prefs.earlyMarkers).toBe(true);
  expect(prefs.shadowMarkers).toBe(true);
  expect(prefs.adaptiveMarkers).toBe(true);
  expect(rows()).toHaveLength(3);
  expect(prefs.alertStrategies).not.toContain("S2");
});

test.each([scope + "bad&live=twice", scope + "bad&session=" + session,
  "lane=astra&live=missing", "lane=astra&symbol=NIFTY&session=2025-02-29&live=invalid"])(
  "malformed live links cannot cause a read or silently choose another observation %s", async params => {
    await mount(params);
    expect(host.textContent).toContain("Invalid live observation link");
    expect(useAstraLive).not.toHaveBeenCalled();
  });

test("a late, mislabeled, or stale response cannot fill the selected observation", async () => {
  const row = responses.NIFTY.data;
  row.events = [{ ...signal, symbol: "SENSEX" }, { ...signal, decision_ms: row.as_of_ms + 1 }];
  responses.SENSEX.data.events = [{ ...signal, symbol: "SENSEX" }];
  await mount(scopeLink(signal));
  expect(host.textContent).toContain("Linked observation unavailable");
  expect(labelled("Selected live observation")).toBeNull();
});

test("missing values are shown as missing, and a failed sibling does not hide valid rows", async () => {
  responses.NIFTY.data.coverage = null;
  responses.NIFTY.data.readiness = null;
  responses.SENSEX.error = "request failed";
  await mount(scopeLink(signal));
  expect(host.textContent).toContain("No field sample");
  expect(host.textContent).toContain("Read failed");
  expect(rows()).toHaveLength(3);
});

test("a failed refresh retains the last verified records with an explicit timestamp", async () => {
  responses.NIFTY.error = "network interrupted";
  responses.NIFTY.data.readiness.notes = "malformed";
  responses.NIFTY.data.coverage.as_of_ms = stamp + 60001;
  await mount(scopeLink(signal));
  expect(host.textContent).toContain("last verified result through 10:06:20.129 IST");
  expect(labelled("Selected live observation").textContent).toContain(localId);
  expect(labelled("NIFTY field coverage")).toBeNull();
  expect(rows()).toHaveLength(3);
});

test("export includes every matching page and preserves receipt IDs", async () => {
  const old = [URL.createObjectURL, URL.revokeObjectURL];
  const blobs = [];
  URL.createObjectURL = blob => { blobs.push(blob); return "blob:test"; };
  URL.revokeObjectURL = jest.fn();
  const download = jest.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  try {
    responses.NIFTY.data.events = [setup, ...Array.from({ length: 28 }, (_, i) =>
      ({ ...signal, id: String(i), signal_id: String(i) }))];
    await mount(scope + "17");
    await click(button("Setup", labelled("Status")));
    expect(rows()).toHaveLength(20);
    await click("Next");
    expect(rows()).toHaveLength(8);
    await click("Export filtered JSON");
    expect(download).toHaveBeenCalledTimes(1);
    const exported = await new Promise(resolve => {
      const reader = new FileReader();
      reader.onload = () => resolve(JSON.parse(reader.result));
      reader.readAsText(blobs[0]);
    });
    expect(exported.observation_only).toBe(true);
    expect(exported.events).toHaveLength(28);
    expect(exported.events.every(e => e.id === e.signal_id)).toBe(true);
  } finally {
    [URL.createObjectURL, URL.revokeObjectURL] = old;
  }
});
