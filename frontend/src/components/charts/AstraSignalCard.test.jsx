import { act } from "react";
import { createRoot } from "react-dom/client";
import AstraSignalCard from "./AstraSignalCard";

const event = {
  id: "signal-1", strategy: "S1", kind: "signal", mode: "strict", symbol: "SENSEX",
  strike: 84000, side: "CE", expiry: "2026-12-24", decision_ms: Date.parse("2026-12-23T04:00:10.125Z"),
  spot: 84053, premium: 103, reason: "STRADDLE_EXPANSION", details: { above_vwap: true },
};
const model = {
  event, replay: false, synthetic: false, option: false, entry: 103, basis: "Closed option candle",
  stop: 93, targets: [{ price: 115, portion_bps: 5000 }], trail: null, trailRule: "Protect after a partial.",
  spotTarget: null, indicative: true, status: "Observed", lastUpdate: null, note: "No fill implied.",
  links: [{ href: "/journal?live=signal-1", label: "Signal journal" }, { href: "/charts?view=option", label: "Option chart" }],
};

let host, root;
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  root = createRoot(host);
});
afterEach(() => act(() => root.unmount()));

function render(changes = {}, onClose = null) {
  act(() => root.render(<AstraSignalCard model={{ ...model, ...changes }} onClose={onClose} />));
  return host.querySelector('[aria-label="ASTRA signal details"]');
}

const levels = card => Object.fromEntries([...card.querySelectorAll("dt")].map(term =>
  [term.textContent, term.nextElementSibling.textContent]));

test("identifies a strict observation and only offers the supplied links and close control", () => {
  const close = jest.fn();
  const card = render({}, close);
  for (const text of ["Observation only", "Strict", "BUY CE", "S1 · Straddle VWAP", "SENSEX 84000 CE",
    "Expiry 2026-12-24", "09:30:10.125 IST", "Spot 84,053.00 pts", "Premium ₹103.00", "Indicative levels",
    "Protect after a partial.", "Observed", "No fill implied.", "STRADDLE EXPANSION"]) {
    expect(card.textContent).toContain(text);
  }
  expect(levels(card)).toEqual({ "Entry reference · Closed option candle": "₹103.00", Stop: "₹93.00",
    "Target · 50% of size": "₹115.00", Trail: "—" });
  expect([...card.querySelectorAll("a")].map(a => ({ href: a.getAttribute("href"), label: a.textContent })))
    .toEqual(model.links);
  expect(card.querySelectorAll("button")).toHaveLength(1);
  act(() => card.querySelector('[aria-label="Close ASTRA signal details"]').click());
  expect(close).toHaveBeenCalledTimes(1);
});

test.each([true, false])("separates replay entry, targets and latest trail from signal premium (synthetic %s)", synthetic => {
  const card = render({ event: { ...event, strategy: "S4", side: "PE", mode: undefined },
    replay: true, synthetic, option: true, entry: 103.5, basis: "Fill", indicative: false, links: [],
    targets: [{ price: 310.5, portion_bps: 3300 }, { price: 621, portion_bps: 3300 }],
    trail: 122, status: "Trail raised", lastUpdate: event.decision_ms + 10000, note: "" });
  for (const text of [synthetic ? "Synthetic replay" : "Offline replay", "Simulation only", "BUY PE",
    "S4 · Theta seller trap", "Premium ₹103.00", "Trail raised", "09:30:20.125 IST"]) {
    expect(card.textContent).toContain(text);
  }
  expect(levels(card)).toEqual({ "Simulated entry · Fill": "₹103.50", Stop: "₹93.00",
    "Target 1 · 33% of size": "₹310.50", "Target 2 · 33% of size": "₹621.00", Trail: "₹122.00" });
  expect(card.textContent).not.toMatch(/Strict|Observation only|Indicative levels/);
  expect(card.querySelector("button,a")).toBeNull();
});

test("an unfilled replay never substitutes the signal premium for a simulated fill", () => {
  const card = render({ replay: true, status: "Unfilled", entry: null, basis: "", stop: null,
    targets: [], trailRule: "", indicative: false });
  expect(card.textContent).toContain("Unfilled");
  expect(card.textContent).toContain("Premium ₹103.00");
  expect(levels(card)).toEqual({ "Simulated entry": "—", Stop: "—", Target: "—", Trail: "—" });
});

test.each([["setup", "setup"], ["armed", "armed"], ["invalidated", "invalidated"], ["signal", "Conflict"]])(
  "does not offer an entry on %s when the stage is %s", (kind, stage) => {
    const arbitration = kind === "signal" ? "SIDE_CONFLICT" : null;
    const card = render({ event: { ...event, kind, arbitration, mode: "local_ws_v1" } });
    expect(card.textContent).toContain(stage + " CE");
    expect(card.textContent).toContain("Local WS");
    expect(card.textContent).not.toMatch(/BUY|Entry|Stop|Target|Trail|₹115/);
    if (arbitration) expect(card.textContent).toContain("No direction selected");
  });

test("a study spot objective remains in points without invented option levels", () => {
  const card = render({ event: { ...event, strategy: "S6", mode: "local_ws_v1", variant: "daily_cash_v1",
    premium: null }, spotTarget: 84100, targets: [], stop: null, entry: null, basis: "", trailRule: "" });
  expect(card.textContent).toContain("Study · Daily NSE cash");
  expect(levels(card).Target).toBe("Structural exit");
  expect(levels(card)["Spot objective"]).toBe("84,100.00 pts");
  expect(card.textContent).not.toMatch(/₹|NaN|undefined|Strict/);
});

test("S5 names the trailing exit instead of inventing a premium target", () => {
  const card = render({ event: { ...event, strategy: "S5", side: "PE" }, targets: [], trail: 140 });
  expect(levels(card).Target).toBe("Trailing exit");
  expect(levels(card).Trail).toBe("₹140.00");
  expect(card.textContent).toContain("BUY PE");
});

test("the recovered history label applies only to a local observation carrying explicit evidence", () => {
  const recovered = { ...event, details: { recovered_history: true } };
  const local = { ...recovered, mode: "local_ws_v1" };
  expect(render({ event: local }).textContent.match(/Recovered history/gi)).toHaveLength(1);
  expect(render({ event: recovered }).textContent).not.toMatch(/Recovered history/i);
  expect(render({ event: local, replay: true }).textContent).not.toMatch(/Recovered history/i);
  expect(render({ event: { ...local, details: { recovered_history: false } } }).textContent).not.toMatch(/Recovered history/i);
});

test("keeps threshold precision and resets expanded evidence when the receipt changes", () => {
  const card = render({ event: { ...event, strategy: "S5", details: { trigger: 102.075 } } });
  act(() => card.querySelector("summary").click());
  expect(card.querySelector("details").open).toBe(true);
  expect(card.querySelector("details").textContent).toContain("Trigger ₹102.075");
  const next = render({ event: { ...event, id: "signal-2" } });
  expect(next.querySelector("details").open).toBe(false);
  expect(next.querySelector("details").textContent).toContain("above vwap · true");
});

test("paired inspection opens the original evidence inline and distinguishes Watch from Observed", () => {
  act(() => root.render(<AstraSignalCard docked model={model} />));
  expect(host.querySelector("details").open).toBe(true);
  expect(host.querySelector("code").textContent).toBe(event.id);
  expect(host.textContent).toContain("Observed CE");
  expect(host.textContent).not.toContain("BUY CE");
  act(() => root.render(<AstraSignalCard docked model={{ ...model, event: { ...event, kind: "armed", strategy: "S6" } }} />));
  expect(host.textContent).toContain("Watch CE");
  expect(host.querySelector("dl")).toBeNull();
});
