import { act } from "react";
import { createRoot } from "react-dom/client";
import AstraLifecycle from "./AstraLifecycle";

const session = "2026-12-24";
const t = Date.parse(session + "T14:01:10.125+05:30");
const linked = (symbol, side, strategy, token, strike) => {
  const signal_id = `astra-replay-v1:${symbol}:${session}:${t}:${strategy}:${side}:signal`;
  return (kind, offset, more = {}) => ({
    symbol, side, strategy, instrument_key: token, contract_key: token + "|" + session, strike,
    expiry: session, dte: 0, kind, decision_ms: t + offset, signal_id,
    id: kind === "signal" ? signal_id : signal_id + "-" + offset, ...more,
  });
};
const first = linked("NIFTY", "CE", "S1", "NSE_FO|12", 25000);
const other = linked("SENSEX", "PE", "S4", "BSE_FO|13", 82000);
const rows = [
  first("signal", 0, { premium: 100, qty: 20 }),
  other("signal", 0, { premium: 40, qty: 10 }),
  first("fill", 250, { premium: 101, qty: 20, stop: 83, target: 122.6 }),
  first("status", 500, { reason: "TARGET_PENDING", qty: 10, bid: 125, quote_ms: t + 498, received_ms: t + 500 }),
  first("partial", 750, { premium: 123, qty: 10, remaining_qty: 10, gross: 220, charges: 10, net: 210 }),
  first("status", 800, { reason: "TRAIL_RAISED", stop: 110 }),
  first("status", 900, { reason: "STOP_PENDING", qty: 10, bid: 999, quote_ms: t + 901, received_ms: t + 902 }),
  first("exit", 1200, { reason: "STOP", qty: 10, remaining_qty: 0, premium: 108, gross: 70, charges: 5, net: 65 }),
  other("unfilled", 3200, { reason: "QUOTE_TIMEOUT" }),
];

let host, root;
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  delete globalThis.IS_REACT_ACT_ENVIRONMENT;
});
function render(offset, receipts = rows) {
  act(() => root.render(<AstraLifecycle result={{ verified: true, through_ms: t + offset, session, receipts }} />));
  const panel = host.querySelector("details");
  if (panel && !panel.open) {
    expect(host.querySelector("ol")).toBeNull();
    act(() => {
      panel.open = true;
      panel.dispatchEvent(new Event("toggle"));
    });
  }
}

test("distinguishes pending, partial, trail, trigger and actual exit receipts at the replay cursor", () => {
  render(0);
  expect(host.textContent).toContain("Hypothetical replay");
  expect(host.textContent).toContain("14:01:10.125");
  expect(host.textContent).toContain("Entry pending");
  expect(host.textContent).not.toContain("Entry filled");
  render(250);
  expect(host.textContent).toContain("20 units open");
  expect(host.textContent).toContain("Next bid target ₹122.60");
  render(500);
  expect(host.textContent).toContain("Partial exit requested");
  expect(host.textContent).toContain("Bid ₹125.00");
  expect(host.textContent).toContain("Requested 10 units");
  expect(host.textContent).toContain("20 units open");
  render(800);
  expect(host.textContent).toContain("Partially exited");
  expect(host.textContent).toContain("10 units open");
  expect(host.textContent).toContain("Stop raised");
  expect(host.textContent).toContain("Net ₹210.00");
  render(900);
  expect(host.textContent).toContain("Exit pending");
  expect(host.textContent).toContain("Stop triggered");
  expect(host.textContent).not.toContain("₹999");
  expect(host.textContent).not.toContain("Final exit");
  render(1200);
  expect(host.textContent).toContain("Closed");
  expect(host.textContent).toContain("Final exit");
  expect(host.textContent).toContain(rows[0].signal_id);
  expect(host.textContent).not.toContain(rows[1].signal_id);
  render(250);
  expect(host.textContent).not.toContain("Closed");
});

test("same-clock signals have independent histories and unfilled attempts cannot acquire exits", () => {
  render(4000);
  const select = host.querySelector("select");
  expect(select.options.length).toBe(2);
  act(() => {
    select.value = rows[1].signal_id;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(host.textContent).toContain(rows[1].id);
  expect(host.textContent).toContain("Unfilled");
  expect(host.textContent).toContain("QUOTE TIMEOUT");
  expect(host.textContent).not.toContain("Final exit");
  render(4000, rows.filter(r => r.symbol === "NIFTY"));
  expect(host.textContent).toContain(rows[0].id);
  expect(host.textContent).toContain("Final exit");
});

test("wrong dated contract and inconsistent sales cannot present a completed result", () => {
  for (const patch of [{ expiry: "2026-12-31" }, { qty: 11 }]) {
    render(4000, rows.map(r => r.kind === "exit" ? { ...r, ...patch } : r));
    expect(host.textContent).toContain("Inconsistent receipts");
    expect(host.textContent).not.toContain("Closed");
  }
  render(0, []);
  expect(host.textContent).toBe("");
});
