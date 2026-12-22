import { act } from "react";
import { createRoot } from "react-dom/client";
import OptionSignalReplay from "./OptionSignalReplay";
import { api } from "@/lib/api";

jest.mock("@/lib/api", () => ({ api: { optionSignalReplay: jest.fn() } }));

let host, root;
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  jest.clearAllMocks();
  host = document.createElement("div"); document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });

const data = {
  symbol: "NIFTY", start: "2025-11-03", end: "2025-11-03", status: "ok",
  coverage: { sessions: 1, expected_sessions: 2, evaluated_sessions: 1, spot_bars: 360, missing_spot_bars: 360 },
  methodology: { setup_version: "mtf-resumption-v1", fill_model: "Next minute open", spread_pct: 1 },
  arms: {
    "1m": { metrics: { signals: 1, fills: 1, closed: 1, wins: 0, net_pnl_inr: -321.45 }, trades: [{
      decision_ts_ms: 1762143600000, strike: 25000, side: "CE", expiry: "2025-11-04", status: "closed", reason: "Index invalidation",
    }] },
    "5m": { metrics: { signals: 0, fills: 0, net_pnl_inr: null }, trades: [] },
  },
  observed: [{ id: "paper-1", trigger_timeframe: "1m", signal_ms: 1762143600000, side: "CE",
    contract: { strike: 25000, expiry: "2025-11-04" }, status: "closed", exit_reason: "Premium stop", net_rupees: -318.59 }],
};

async function render() {
  await act(async () => root.render(<OptionSignalReplay expanded date="2025-11-03" />));
}
async function submit() {
  await act(async () => host.querySelector("form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
}
async function setSymbol(value) {
  await act(async () => {
    const select = host.querySelector("select");
    select.value = value; select.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

test("runs on request and keeps modeled outcomes distinct from chart receipts", async () => {
  api.optionSignalReplay.mockResolvedValue(data);
  await render(); expect(api.optionSignalReplay).not.toHaveBeenCalled();
  await submit();
  expect(api.optionSignalReplay.mock.calls[0][0]).toEqual({ symbol: "NIFTY", start: "2025-11-03", end: "2025-11-03" });
  expect(host.querySelector('[aria-label="Trigger comparison"]').textContent).toContain("−321.45");
  expect(host.querySelector('[aria-label="Observed chart records"]').textContent).toContain("−318.59");
  expect(host.textContent).toContain("No signals at this trigger timeframe.");
  expect(host.textContent).toContain("1 of 2 regular sessions evaluated");
  expect(host.textContent).toContain("Coverage is incomplete");
  expect(host.textContent).toContain("Win rate on closed trades0.0%–");
});

test("a late reply from the previous instrument cannot be shown for the new instrument", async () => {
  let resolve;
  api.optionSignalReplay.mockReturnValue(new Promise(done => { resolve = done; }));
  await render(); await submit();
  const signal = api.optionSignalReplay.mock.calls[0][1];
  await setSymbol("SENSEX");
  expect(signal.aborted).toBe(true);
  await act(async () => resolve(data));
  expect(host.querySelector('[aria-label="Trigger comparison"]')).toBeNull();
  expect(host.querySelector('button[type="submit"]').disabled).toBe(false);
});

test("a failed request can be retried and missing observations remain visible", async () => {
  api.optionSignalReplay.mockRejectedValueOnce({ response: { data: { detail: "Warehouse unavailable" } } })
    .mockResolvedValueOnce({ ...data, status: "unavailable", observed: [] });
  await render(); await submit();
  expect(host.querySelector('[role="alert"]').textContent).toContain("Warehouse unavailable");
  await submit(); expect(host.querySelector('[role="alert"]')).toBeNull();
  expect(host.textContent).toContain("Insufficient warehouse data");
  expect(host.textContent).toContain("No recorded chart decisions");
});
