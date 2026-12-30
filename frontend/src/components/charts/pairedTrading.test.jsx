import React, { act } from "react";
import { createRoot } from "react-dom/client";
import useChartTrading from "./useChartTrading";
import { chartTradingApi as api } from "../../lib/chartTradingApi";
jest.mock("../../lib/chartTradingApi", () => ({ chartTradingApi: {
  orders: jest.fn(), metadata: jest.fn(), preview: jest.fn(), arm: jest.fn(), change: jest.fn(),
} }));

const leg = {
  symbol: "SENSEX 82400 PE", kind: "option", underlying_key: "BSE_INDEX|SENSEX", instrument_key: "BSE_FO|825285",
  exchange: "BSE", segment: "BSE_FO", strike: 82400, option_type: "PE", expiry: "2026-12-24", lot_size: 20,
};
const contract = { ...leg, exchange: "BFO", underlying: "SENSEX" };
const summary = { instrument: "SENSEX", side: "BUY", mode: "paper", instrument_key: leg.instrument_key,
  expiry: leg.expiry, option_type: leg.option_type, strike_rule: { kind: "DIRECT", price: leg.strike } };
let root, state;
function Harness({ option }) { state = useChartTrading(option, { paired: true }); return null; }
const render = option => act(async () => root.render(<Harness option={option} />));
beforeEach(async () => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  jest.resetAllMocks();
  api.orders.mockResolvedValue({ rows: [] });
  api.metadata.mockResolvedValue({ supported: true, contract, live_available: true });
  api.preview.mockResolvedValue({ preview_id: "draft", summary });
  root = createRoot(document.createElement("div"));
  await render(leg);
  await act(async () => state.setForm(form => ({ ...form, limit_price: "100", stop_price: "80" })));
});
afterEach(async () => { await act(async () => root.unmount()); });

test("paired review requires explicit confirmation on the matching contract", async () => {
  await act(async () => state.prepare());
  expect(state.pending.kind).toBe("entry");
  expect(api.arm).not.toHaveBeenCalled();
  await act(async () => state.confirm());
  expect(api.arm).toHaveBeenCalledWith("draft", false);
});

test.each([{ expiry: "2026-12-31" }, { strike: 82500 }, { option_type: "CE" }, { underlying_key: "NSE_INDEX|Nifty 50" }])(
  "a reused instrument key cannot inherit a pending confirmation or older metadata %j", async fields => {
    await act(async () => state.prepare());
    const staleConfirm = state.confirm;
    await render({ ...leg, ...fields });
    expect(state.pending).toBeNull();
    expect(state.metadata.supported).toBe(false);
    await act(async () => staleConfirm());
    expect(api.arm).not.toHaveBeenCalled();
  });

async function enableInstant() {
  await act(async () => state.prepare(true));
  await act(async () => state.confirm());
  expect(state.instant).toBe(true);
}
test.each(["history", "unmount", "replacement"])("late Instant preview after %s cannot arm", async destination => {
  await enableInstant();
  let finish, work;
  api.preview.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  await act(async () => { work = state.prepare(); });
  if (destination === "unmount") await act(async () => root.render(null));
  else await render(destination === "history" ? null : { ...leg, expiry: "2026-12-31" });
  await act(async () => { finish({ preview_id: "late", summary }); await work; });
  expect(api.arm).not.toHaveBeenCalled();
});
test.each([{ option_type: "CE" }, { mode: "live" }, { strike_rule: { kind: "DIRECT", price: 82500 } },
  { expiry: "2026-12-31" }, { instrument_key: "BSE_FO|888" }])("Instant refuses the wrong preview %j", async fields => {
  await enableInstant();
  api.preview.mockResolvedValue({ preview_id: "wrong", summary: { ...summary, ...fields } });
  await act(async () => state.prepare());
  expect(state.instant).toBe(false);
  expect(state.error).toMatch(/did not match/);
  expect(api.arm).not.toHaveBeenCalled();
});
