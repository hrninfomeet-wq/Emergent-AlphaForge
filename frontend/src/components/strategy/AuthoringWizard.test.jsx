import React, { act } from "react";
import { createRoot } from "react-dom/client";
import AuthoringWizard from "./AuthoringWizard";
import { api } from "@/lib/api";

jest.mock("react-router-dom", () => ({ useNavigate: () => jest.fn() }), { virtual: true });
jest.mock("sonner", () => ({ toast: { success: jest.fn(), error: jest.fn() } }));
jest.mock("@/lib/api", () => ({ api: {
  getStrategyCatalog: jest.fn(), getAuthorProviders: jest.fn(), authorFromSource: jest.fn(),
  authorCompile: jest.fn(), authorInstall: jest.fn(),
} }));

let root, host;
const find = id => document.querySelector(`[data-testid="author-${id}"]`);
const click = id => act(async () => find(id).click());
async function change(node, value) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node), "value").set.call(node, value);
    node.dispatchEvent(new Event(node.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
  });
}
async function condition(id, left, op, right) {
  const [indicator, operator, compare] = find("cond-" + id).querySelectorAll("select,input");
  await change(indicator, left);
  await change(operator, op);
  await change(compare, right);
}

beforeEach(async () => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  jest.clearAllMocks();
  api.getStrategyCatalog.mockResolvedValue({ columns: ["close", "ema9", "rsi"], ops: [">", "<", "cross_above"] });
  api.getAuthorProviders.mockResolvedValue({ providers: [{ id: "test", label: "Test", configured: true }] });
  api.authorCompile.mockResolvedValue({ ok: true, code: "preview" });
  api.authorInstall.mockResolvedValue({ strategy_id: "demo" });
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  await act(async () => root.render(<AuthoringWizard open onOpenChange={() => {}} />));
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
});

test("builds (A AND B) OR C, preserves flat puts and submits exactly the preview", async () => {
  await change(find("id"), "demo");
  await change(find("name"), "Demo");
  await change(find("exit-spot_stop_pts"), "15");
  await click("add-ce");
  await condition("ce-0", "close", ">", "ema9");
  await click("add-ce");
  await condition("ce-1", "rsi", ">", "55");
  await click("or-ce");
  expect(find("install-btn").disabled).toBe(true);
  await condition("ce-1-0", "rsi", "cross_above", "65");
  await click("add-pe");
  await condition("pe-0", "rsi", "<", "30");
  expect(find("rule-ce").textContent).toContain("(close > ema9 AND rsi > 55) OR (rsi cross above 65)");
  await click("preview-btn");
  const spec = api.authorCompile.mock.calls[0][0];
  expect(spec.entry_ce).toEqual([
    { all_of: [{ left: "close", op: ">", right: "ema9" }, { left: "rsi", op: ">", right: 55 }] },
    { all_of: [{ left: "rsi", op: "cross_above", right: 65 }] },
  ]);
  expect(spec.entry_pe).toEqual([{ left: "rsi", op: "<", right: 30 }]);
  await click("install-btn");
  expect(api.authorInstall).toHaveBeenCalledWith(spec, false);
});

test("generated put groups retain dependencies and removing a group clears stale code", async () => {
  const spec = {
    id: "demo", name: "Demo", entry_ce: [], required_data: ["vix"], supported_instruments: ["SENSEX"],
    entry_pe: [
      { all_of: [{ left: "vix", op: ">", right: 15, label: "risk" }] },
      { all_of: [{ left: "close", op: "<", right: "ema9" }] },
    ], exits: { spot_stop_pts: 10 },
  };
  api.authorFromSource.mockResolvedValue({ spec });
  await change(find("ai-source"), "Two alternative put entries");
  await click("ai-generate-btn");
  await click("preview-btn");
  expect(api.authorCompile.mock.calls[0][0]).toMatchObject(spec);
  expect(find("preview-code")).toBeTruthy();
  await act(async () => find("cond-pe-1-0").querySelector("button").click());
  expect(find("preview-code")).toBeNull();
  await click("preview-btn");
  expect(api.authorCompile.mock.calls[1][0].entry_pe).toEqual(spec.entry_pe[0].all_of);
});
