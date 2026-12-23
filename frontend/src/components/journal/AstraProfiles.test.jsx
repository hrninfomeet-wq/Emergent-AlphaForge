import React, { act, useState } from "react";
import { createRoot } from "react-dom/client";
import AstraProfiles from "./AstraProfiles";
import { DEFAULTS, DEFAULT_PRIORITY, KEY, validSettings } from "@/lib/astraReplay";

const STORE = "astra:profiles:v1";
const custom = { ...DEFAULTS, enabled: ["S1", "S3", "S6"], risk_pct: 0.5, no_entry: [["11:20", "11:40"]] };
const saved = [{ name: "Expiry", version: 1, settings: custom }];
let host, root, draft;

function Panel({ initial }) {
  const [settings, setSettings] = useState(initial);
  draft = settings;
  return <AstraProfiles settings={settings} setSettings={setSettings} />;
}

const render = (initial = DEFAULTS) => act(async () => root.render(<Panel initial={initial} />));
const labelled = label => host.querySelector(`[aria-label="${label}"]`);
const button = name => [...host.querySelectorAll("button")].find(node => node.textContent === name);
const click = label => act(async () => (button(label) || labelled(label)).click());
const edit = (label, value) => act(async () => {
  const field = labelled(label);
  Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value").set.call(field, value);
  field.dispatchEvent(new Event(field.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
});

beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  jest.restoreAllMocks();
  localStorage.removeItem(STORE);
  localStorage.removeItem(KEY);
  window.history.replaceState({}, "", "/");
});

test("legacy archives keep their exact settings and only full priority permutations are allowed", () => {
  expect(validSettings(DEFAULTS)).toBe(true);
  expect(DEFAULTS).not.toHaveProperty("priority");
  expect(DEFAULT_PRIORITY).toEqual(["S3", "S2", "S6", "S1", "S5", "S4"]);
  expect(validSettings({ ...custom, priority: DEFAULT_PRIORITY.slice().reverse() })).toBe(true);
  for (const priority of [null, undefined, "S5", [], ["S1"], [...DEFAULT_PRIORITY, "S3"],
    ["S3", "S2", "S6", "S1", "S5", "S5"], ["S3", "S2", "S6", "S1", "S5", "S7"]]) {
    expect(validSettings({ ...custom, priority })).toBe(false);
  }
  expect(validSettings({ ...custom, execution: true })).toBe(false);
});

test("wizard link opens the panel with no tape and waits for an explicit load", async () => {
  localStorage.setItem(STORE, JSON.stringify(saved));
  window.history.replaceState({}, "", "/journal?lane=astra#astra-profiles");
  await render();
  expect(host.querySelector("#astra-profiles").open).toBe(true);
  expect(button("Load settings").disabled).toBe(true);
  await edit("Saved replay version", "0");
  expect(draft).toEqual(DEFAULTS);
  await click("Load settings");
  expect(draft).toEqual(custom);
  expect(localStorage.getItem(KEY)).toBeNull();
});

test("priority moves, version history and reset affect replay inputs only", async () => {
  localStorage.setItem(KEY, "existing replay");
  await render(custom);
  expect(host.querySelector("details").open).toBe(false);
  expect(localStorage.getItem(STORE)).toBeNull();
  expect(labelled("Move S3 higher").disabled).toBe(true);
  expect(labelled("Move S4 lower").disabled).toBe(true);
  expect(button("Save version").disabled).toBe(true);
  await edit("Replay profile name", "  Expiry ");
  await click("Save version");
  await click("Move S1 higher");
  const reordered = { ...custom, priority: ["S3", "S2", "S1", "S6", "S5", "S4"] };
  expect(draft).toEqual(reordered);
  await click("Save version");
  expect(JSON.parse(localStorage.getItem(STORE))).toEqual([...saved, { name: "Expiry", version: 2, settings: reordered }]);
  await click("Default order");
  expect(draft).toEqual(custom);
  await click("Load settings");
  expect(draft).toEqual(reordered);
  await edit("Saved replay version", "0");
  await click("Load settings");
  expect(draft).toEqual(custom);
  const confirm = jest.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
  await click("Delete profile");
  expect(JSON.parse(localStorage.getItem(STORE))).toHaveLength(2);
  await click("Delete profile");
  expect(confirm).toHaveBeenCalledTimes(2);
  expect(JSON.parse(localStorage.getItem(STORE))).toHaveLength(0);
  expect(draft).toEqual(custom);
  expect(localStorage.getItem(KEY)).toBe("existing replay");
});

test.each([
  ["truncated", "{"],
  ["wrong revision", JSON.stringify([{ ...saved[0], version: 9 }])],
  ["unknown strategy", JSON.stringify([{ ...saved[0], settings: { ...custom, enabled: ["S7"] } }])],
  ["forged priority", JSON.stringify([{ ...saved[0], settings: { ...custom, priority: ["S1"] } }])],
])("%s profiles cannot replace inputs or be silently overwritten", async (_, raw) => {
  localStorage.setItem(STORE, raw);
  await render();
  expect(host.textContent).toContain("unavailable or invalid");
  expect(button("Load settings")).toBeUndefined();
  expect(button("Save version")).toBeUndefined();
  expect(draft).toEqual(DEFAULTS);
  expect(localStorage.getItem(STORE)).toBe(raw);
});

test("a stale tab cannot silently apply another version or overwrite the other tab", async () => {
  localStorage.setItem(STORE, JSON.stringify(saved));
  await render();
  await edit("Saved replay version", "0");
  const changed = JSON.stringify([{ ...saved[0], name: "Updated" }]);
  localStorage.setItem(STORE, changed);
  await click("Load settings");
  expect(draft).toEqual(DEFAULTS);
  expect(button("Load settings").disabled).toBe(true);
  expect(host.textContent).toContain("another tab");
  expect(localStorage.getItem(STORE)).toBe(changed);
  localStorage.removeItem(STORE);
  await click("Save version");
  expect(localStorage.getItem(STORE)).toBeNull();
});

test("storage failures keep valid replay settings usable", async () => {
  await render(custom);
  await edit("Replay profile name", "Rehearsal");
  jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("quota"); });
  await click("Save version");
  expect(host.textContent).toContain("Could not save changes");
  expect(localStorage.getItem(STORE)).toBeNull();
  await click("Move S3 lower");
  expect(validSettings(draft)).toBe(true);
  expect(draft.priority[0]).toBe("S2");
});
