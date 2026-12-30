import React, { act } from "react";
import { createRoot } from "react-dom/client";
import PairedWorkspace from "./PairedWorkspace";
import { PAIR_KEY } from "../../lib/pairedLayout";
import { PAIR_INDICES } from "../../lib/pairedContract";

jest.mock("./ChartTile", () => ({ tile }) => <div>{tile.instrument.symbol}</div>);
jest.mock("./useChartTrading", () => () => ({ rows: [] }));
jest.mock("./AstraSessionStrategies", () => () => null);
jest.mock("./ChartOptionChain", () => props => { mockChain = props; return null; });

let root, host, mockChain;
const [nifty, sensex] = PAIR_INDICES;
const option = { kind: "option", symbol: "SENSEX 82400 PE", option_type: "PE", strike: 82400,
  expiry: "2099-01-01", exchange: "BSE", segment: "BSE_FO", underlying_key: sensex.instrument_key,
  instrument_key: "BSE_FO|123" };
const open = () => act(async () => host.querySelector(".pair-chain").click());
const choose = instrument => act(async () => { mockChain.onSelect(instrument); mockChain.onClose(); });

beforeEach(async () => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  localStorage.clear();
  host = document.createElement("div");
  root = createRoot(host);
  await act(async () => root.render(<PairedWorkspace />));
  await open();
  expect(mockChain.instrument).toEqual(nifty);
  await act(async () => mockChain.onIndexChange(sensex));
});
afterEach(() => act(async () => root.unmount()));

test("browsing and closing leave the original pair unchanged until a contract is selected", async () => {
  await act(async () => mockChain.onClose());
  await open();
  expect(mockChain.instrument).toEqual(nifty);
  await act(async () => mockChain.onIndexChange(sensex));
  await choose(option);
  const saved = JSON.parse(localStorage.getItem(PAIR_KEY));
  expect(saved.symbol).toBe("SENSEX");
  expect(saved.pairs.SENSEX[1].instrument).toEqual(option);
  expect(saved.pairs.NIFTY[1].instrument).toBeNull();
});

test.each([{ underlying_key: nifty.instrument_key }, { expiry: "2000-01-01" }])(
  "a mismatched or expired contract cannot change the active pair %j", async invalid => {
    await choose({ ...option, ...invalid });
    expect(host.querySelector('[role="alert"]').textContent).toContain("expired or does not match");
    await open();
    expect(mockChain.instrument).toEqual(nifty);
  });
