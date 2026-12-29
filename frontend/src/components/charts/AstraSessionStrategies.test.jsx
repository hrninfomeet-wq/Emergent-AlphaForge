import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { apiClient } from "../../lib/api";
import AstraSessionStrategies from "./AstraSessionStrategies";

jest.mock("../../lib/api", () => ({ apiClient: { get: jest.fn(), post: jest.fn() } }));

const path = "/option-engine/lab/strategy-session";
const all = ["S1", "S2", "S3", "S4", "S5", "S6"];
const session = "2026-12-22";
const at = time => Date.parse(session + "T" + time + "+05:30");
const response = (overrides = {}) => ({ data: {
  session, revision: 7, active: all, selected: all, effective_ms: null, preopen: false, ...overrides,
} });
let root, host;
const render = (compact = false) => act(async () => root.render(<AstraSessionStrategies compact={compact} />));
const buttons = () => [...host.querySelectorAll("button")];
const find = name => buttons().find(button => button.textContent.trim().startsWith(name));
const click = button => act(async () => { (typeof button === "string" ? find(button) : button).click(); });
const apply = () => host.querySelector(".astra-session-apply");
const status = () => host.querySelector('[role="status"]').textContent;
const pressed = () => [...host.querySelectorAll('[aria-pressed="true"] span')].map(el => el.textContent);
const submitted = (revision, enabled) => expect(apiClient.post).toHaveBeenLastCalledWith(
  path, { session, revision, enabled }, expect.objectContaining({ timeout: expect.any(Number) })
);

beforeEach(() => {
  localStorage.clear();
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  jest.useFakeTimers();
  jest.setSystemTime(at("11:36:26"));
  jest.resetAllMocks();
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  apiClient.get.mockResolvedValue(response());
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  jest.useRealTimers();
});

test("S7 chart preference is immediate, independent of the six live strategies and local to this browser", async () => {
  await render();
  expect(host.textContent).toContain("S7 · Adaptive Reversal · SENSEX shadow markers only");
  const box = host.querySelector('input[type="checkbox"]');
  expect(box.checked).toBe(true);
  await click("None");
  expect(box.checked).toBe(true);
  await click(box);
  expect(box.checked).toBe(false);
  expect(JSON.parse(localStorage.getItem("alphaforge.astra.live.v1")).adaptiveMarkers).toBe(false);
  expect(pressed()).toEqual([]);
  expect(apiClient.post).not.toHaveBeenCalled();
  await click("All");
  expect(box.checked).toBe(false);
  expect(pressed()).toEqual(all);
  expect(apply().disabled).toBe(true);
});

test("draft starts from the pending selection, stays local and only applies once to the dated revision", async () => {
  const effective_ms = at("11:37:00");
  apiClient.get.mockResolvedValue(response({ selected: ["S1", "S5"], effective_ms }));
  let resolveSave;
  apiClient.post.mockImplementation(() => new Promise(resolve => { resolveSave = resolve; }));
  await render();
  expect(apiClient.get).toHaveBeenCalledWith(path, expect.anything());
  expect(pressed()).toEqual(["S1", "S5"]);
  expect(status()).toContain("11:37:00 IST");
  expect(apply().disabled).toBe(true);
  await click("S2");
  expect(pressed()).toEqual(["S1", "S2", "S5"]);
  expect(status()).toContain("next minute");
  expect(apiClient.post).not.toHaveBeenCalled();
  await click(apply());
  submitted(7, ["S1", "S2", "S5"]);
  expect(buttons().every(button => button.disabled)).toBe(true);
  await click(apply());
  expect(apiClient.post).toHaveBeenCalledTimes(1);
  await act(async () => resolveSave(response({ revision: 8, selected: ["S1", "S2", "S5"], effective_ms })));
  expect(status()).toContain("11:37:00 IST");
  expect(apply().disabled).toBe(true);
  expect(pressed()).toEqual(["S1", "S2", "S5"]);
});

test("a 409 locks the stale draft until Reload, then the next save uses the new revision", async () => {
  apiClient.post.mockRejectedValueOnce({ response: { status: 409 } });
  await render();
  await click("S5");
  await click(apply());
  expect(host.querySelector('[role="alert"]').textContent).toMatch(/session changed/i);
  expect(buttons().filter(button => button !== find("Reload")).every(button => button.disabled)).toBe(true);
  await click(apply());
  expect(apiClient.post).toHaveBeenCalledTimes(1);
  apiClient.get.mockResolvedValueOnce(response({ revision: 9, active: ["S3"], selected: ["S3"] }));
  await click("Reload");
  expect(apiClient.get).toHaveBeenCalledTimes(2);
  expect(pressed()).toEqual(["S3"]);
  expect(apply().disabled).toBe(true);
  expect(host.querySelector('[role="alert"]')).toBeNull();
  await click("S1");
  apiClient.post.mockResolvedValueOnce(response({ revision: 10, selected: ["S1", "S3"] }));
  await click(apply());
  submitted(9, ["S1", "S3"]);
});

test("None and All are reversible drafts, including an explicit pause and re-enable", async () => {
  await render();
  await click("None");
  expect(pressed()).toEqual([]);
  expect(apply().textContent).toBe("Pause all signals");
  await click("All");
  expect(pressed()).toEqual(all);
  expect(apply().disabled).toBe(true);
  expect(apiClient.post).not.toHaveBeenCalled();
  await click("None");
  apiClient.post.mockResolvedValueOnce(response({ revision: 8, selected: [], effective_ms: at("11:37:00") }));
  await click(apply());
  submitted(7, []);
  expect(status()).toContain("11:37:00 IST");
  await click("All");
  apiClient.post.mockResolvedValueOnce(response({ revision: 9, selected: all, effective_ms: at("11:37:00") }));
  await click(apply());
  submitted(8, all);
  expect(pressed()).toEqual(all);
  expect(apiClient.post).toHaveBeenCalledTimes(2);
});

test("a pre-open selection targets the session open even before the first revision", async () => {
  jest.setSystemTime(at("08:45:00"));
  apiClient.get.mockResolvedValueOnce(response({ revision: 0, preopen: true }));
  const enabled = ["S2", "S6"];
  apiClient.post.mockResolvedValueOnce(response({ revision: 1, preopen: true, selected: enabled, active: enabled }));
  await render();
  await click("None");
  await click("S6");
  await click("S2");
  expect(status()).toContain("session open");
  expect(host.textContent).toContain("2/6");
  expect(apiClient.post).not.toHaveBeenCalled();
  await click(apply());
  submitted(0, enabled);
  expect(pressed()).toEqual(enabled);
  expect(apply().disabled).toBe(true);
  expect(status()).not.toContain("next minute");
  expect(status()).toContain("Saved for session open");
});

test("an invalid read cannot enable edits, and an unverified save cannot silently confirm", async () => {
  apiClient.get.mockResolvedValueOnce(response({ selected: ["S7"] }));
  await render();
  expect(host.querySelector('[role="alert"]').textContent).toMatch(/unavailable/i);
  expect(apply()).toBeNull();
  await click("Reload");
  await click("S4");
  apiClient.post.mockResolvedValueOnce(response({ session: "2026-12-23" }));
  await click(apply());
  expect(host.querySelector('[role="alert"]').textContent).toMatch(/save unconfirmed/i);
  expect(apply().disabled).toBe(true);
});

test("classic reads only after expansion and discards unsaved changes when closed", async () => {
  await render(true);
  const details = host.querySelector("details");
  const toggle = open => act(async () => {
    details.open = open;
    details.dispatchEvent(new Event("toggle"));
  });
  expect(apiClient.get).not.toHaveBeenCalled();
  await toggle(true);
  await click("None");
  await toggle(false);
  expect(apply()).toBeNull();
  await toggle(true);
  expect(pressed()).toEqual(all);
  expect(apiClient.get).toHaveBeenCalledTimes(2);
  expect(apiClient.post).not.toHaveBeenCalled();
});
