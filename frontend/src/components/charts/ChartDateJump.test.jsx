import React, { act } from "react";
import { createRoot } from "react-dom/client";
import ChartDateJump, { parseChartDateJump } from "./ChartDateJump";

let container, root;
const candle = Date.UTC(2026, 0, 8, 3, 45) / 1000;
const trigger = () => container.querySelector('[aria-label="Go to date & time"]');
const dialog = () => container.querySelector('[role="dialog"]');
const button = text => [...dialog().querySelectorAll("button")].find(item => item.textContent === text);
const click = element => act(async () => element.click());

beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("section");
  container.className = "chart-surface";
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});

async function openPicker(props) {
  await act(async () => root.render(<ChartDateJump timeframe="5m" referenceTime={candle} {...props} />));
  trigger().focus();
  await click(trigger());
}

test("converts IST timestamps across midnight and rejects rolled dates and future input", () => {
  const now = Date.UTC(2026, 0, 8, 4);
  expect(parseChartDateJump("2026-01-08", "09:15", now)).toBe(candle);
  expect(parseChartDateJump("2026-01-08", "00:00", now)).toBe(Date.UTC(2026, 0, 7, 18, 30) / 1000);
  expect(() => parseChartDateJump("2025-02-29", "09:15", now)).toThrow("valid date");
  expect(() => parseChartDateJump("2026-01-08", "24:00", now)).toThrow("valid date and time");
  expect(() => parseChartDateJump("2026-01-08", "09:31", now)).toThrow("at or before now");
});

test("a replay error stays in the dialog and lets the user retry the same candle", async () => {
  const onJump = jest.fn().mockRejectedValueOnce(new Error("No confirmed candle"));
  const onOpen = jest.fn();
  await openPicker({ onJump, onOpen });
  expect(onOpen).toHaveBeenCalledTimes(1);
  expect(dialog().querySelector('input[name="date"]').value).toBe("2026-01-08");
  expect(dialog().querySelector('input[name="time"]').value).toBe("09:15");
  await click(button("Start replay"));
  expect(dialog().querySelector('[role="alert"]').textContent).toBe("No confirmed candle");
  await click(button("Start replay"));
  expect(onJump).toHaveBeenNthCalledWith(2, candle, "replay", { signal: expect.any(AbortSignal) });
  expect(dialog()).toBeNull();
});

test("a weekly view is date-only and Escape closes the dialog and aborts a pending request", async () => {
  let complete;
  const onJump = jest.fn(() => new Promise(resolve => { complete = resolve; }));
  await openPicker({ timeframe: "1w", onJump });
  expect(dialog().querySelector('input[type="time"]')).toBeNull();
  expect(button("Start replay")).toBeUndefined();
  await click(button("View candle"));
  const [at, action, { signal }] = onJump.mock.calls[0];
  expect(at).toBe(Date.UTC(2026, 0, 7, 18, 30) / 1000);
  expect(action).toBe("view");
  expect(dialog().querySelector('[role="status"]').textContent).toMatch(/Loading candle/);
  await act(async () => { document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); });
  expect(signal.aborted).toBe(true);
  expect(dialog()).toBeNull();
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
  expect(document.activeElement).toBe(trigger());
  await click(trigger());
  await act(async () => complete());
  expect(dialog()).not.toBeNull();
});
