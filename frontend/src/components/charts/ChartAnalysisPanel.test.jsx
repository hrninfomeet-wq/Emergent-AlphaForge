import React, { act } from "react";
import { createRoot } from "react-dom/client";
import ChartAnalysisPanel from "./ChartAnalysisPanel";
import { defaultAnalysisSettings } from "../../lib/chartAnalysisSettings";
let root, host;
beforeEach(() => { globalThis.IS_REACT_ACT_ENVIRONMENT = true; host = document.createElement("div"); document.body.append(host); root = createRoot(host); });
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });
test("a waiting strategy stays selected and an independent strategy can be added", async () => {
  const settings = { ...defaultAnalysisSettings(), strategyIds: ["flow"] }, onChange=jest.fn();
  const catalog = {strategies:[{id:"flow",name:"ATM Flow",available:true}, {id:"fib",name:"Fibonacci",available:true},
    {id:"other",name:"Premium",available:false,reason:"Requires premium engine"}]};
  await act(async () => root.render(<ChartAnalysisPanel settings={settings} onChange={onChange}
    analysis={{catalog, data:{strategies:[{id:"flow",reason:"Waiting for ATM option candles."}]}}} />));
  const inputs=host.querySelectorAll(".strategy-picker input"); expect(inputs[0].checked).toBe(true); expect(inputs[2].disabled).toBe(true);
  expect(host.textContent).toContain("ATM Flow · Waiting for ATM option candles.");
  expect(host.querySelector('input[type="range"]')).toBeNull();
  await act(async () => inputs[1].click()); expect(onChange.mock.calls[0][0].strategyIds).toEqual(["flow","fib"]);
});
test("the opt-in strategy shows its option replay evidence before selection", async () => {
  const note = "One-lot option replay lost after costs, 1 Nov–2 Dec 2026.";
  const catalog = { strategies: [{ id: "nifty_trend_retest", name: "NIFTY trend continuation retest (research)", available: true, research_note: note }] };
  await act(async () => root.render(<ChartAnalysisPanel settings={defaultAnalysisSettings()} onChange={() => {}} analysis={{ catalog }} />));
  const label = host.querySelector(".strategy-picker label");
  expect(label.textContent).toContain(note);
  expect(label.querySelector("input").checked).toBe(false);
});

test("independent concepts keep unavailable controls disabled and never change forecast implicitly", async () => {
  const settings = defaultAnalysisSettings(), onChange = jest.fn();
  await act(async () => root.render(<ChartAnalysisPanel settings={settings} onChange={onChange} analysis={{ catalog: { overlays: [{ id: "fvg", available: true }, { id: "volume_imbalance", available: false, reason: "Order flow unavailable" }], strategies: [] } }} />));
  await act(async () => host.querySelector('[aria-label="Fair value gaps"]').click());
  const next = onChange.mock.calls[0][0]; expect(next.overlays.fvg).toBe(true); expect(next.overlays.order_blocks).toBe(false); expect(next.forecast).toBe(false);
  expect(host.querySelector('[aria-label="Volume imbalance"]').disabled).toBe(true); expect(host.textContent).toContain("Order flow unavailable");
});
test("forecast distinguishes next-close probability from accuracy, scores and absent metrics", async () => {
  await act(async () => root.render(<ChartAnalysisPanel settings={{ ...defaultAnalysisSettings(), forecast: true }} onChange={() => {}} analysis={{ stale: true, data: { prediction: { status: "logged", model: "analogue", sample_size: 24, zone_low: 99, zone_high: 102, probabilities: { up: 0.6, flat: 0.1, down: 0.3 }, reasons: ["Historical analogue"] }, scores: { evaluated: 0, pending: 1, model_mae: null } } }} />));
  expect(host.textContent).toContain("model probability, not accuracy"); expect(host.textContent).toContain("Next-close zone"); expect(host.textContent).toContain("Samples 24"); expect(host.textContent).toContain("60.0%"); expect(host.textContent).toContain("MAE model / no-change — / —"); expect(host.textContent).toContain("STALE"); expect(host.querySelector('button')).toBeNull();
});

test('elapsed forecast target is shown as historical alongside independent strategies', async () => {
  const data = { prediction: { status: 'logged', target_end: 60, probabilities: { up: .3, flat: .5, down: .2 }, reasons: [] } };
  await act(async () => root.render(<ChartAnalysisPanel now={61000} settings={{ ...defaultAnalysisSettings(), forecast: true, strategyIds: ['smc_liquidity_sweep_fvg'] }} onChange={() => {}} analysis={{ data }} />));
  expect(host.textContent).toContain('Forecast horizon closed'); expect(host.textContent).toContain('Historical next-close zone');
  expect(host.textContent).toContain('Leading outcome: flat'); expect(host.textContent).toContain('1 selected');
});

test("optimized preset shows its evidence independently before selection", async () => {
  const onChange = jest.fn();
  const preset = { name: "Preset details", schedule: "Weekday schedule", backtest: "Backtest evidence", follow_up: "Later evidence", caveat: "Research caveat",
    expiry: [{ dte: 1, strategy: "Opening-Range Regime Router", trades: 40, dates: 5, net: 9717.32,
      later_trades: 2, later_dates: 1, later_net: -249.04 }] };
  const catalog = { strategies: [{ id: "plain", name: "Plain", available: true }, { id: "optimized", name: "Optimized strategy", available: true, research_note: "Research note", preset }] };
  await act(async () => root.render(<ChartAnalysisPanel settings={defaultAnalysisSettings()} onChange={onChange} analysis={{ catalog }} />));
  const entry = host.querySelector(".strategy-preset");
  const checkbox = entry.querySelector("input");
  expect(host.querySelector(".strategy-picker fieldset input")).toBe(checkbox);
  expect(checkbox.checked).toBe(false);
  expect(checkbox.getAttribute("aria-label")).toBe("Optimized strategy");
  expect(entry.textContent).toContain("Weekday schedule");
  expect(entry.textContent).toContain("Research note");
  const details = entry.querySelector("details");
  expect(details.open).toBe(false);
  await act(async () => details.querySelector("summary").click());
  expect(details.open).toBe(true);
  const comparison = entry.querySelector(".preset-expiry");
  expect(comparison.open).toBe(false);
  await act(async () => comparison.querySelector("summary").click());
  expect(comparison.open).toBe(true);
  expect(comparison.textContent).toContain("DTE 1 · Opening-Range Regime Router");
  expect(comparison.textContent).toContain("40 trades across 5 sessions");
  expect(comparison.textContent).toContain("2 trades across 1 session");
  expect(comparison.textContent).toContain("+₹9,717.32");
  expect(comparison.textContent).toContain("−₹249.04");
  expect(onChange).not.toHaveBeenCalled();
  for (const value of [preset.name, preset.backtest, preset.follow_up, preset.caveat]) expect(details.textContent).toContain(value);
  await act(async () => checkbox.click());
  expect(onChange.mock.calls[0][0].strategyIds).toEqual(["optimized"]);
});
