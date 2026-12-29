import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { settlementFor } from "./ExpirySettlement";
import { marketPhase } from "./live/cockpit/CommandBar";
import MarketAnalysis from "./live/cockpit/MarketAnalysis";
import PayoffChart from "./live/PayoffChart";
import TradeBlotter from "./paper/TradeBlotter";
import { computeReversalZones } from "../lib/reversalZones";

jest.mock("recharts", () => ({ ResponsiveContainer: () => null }));
jest.mock("./live/cockpit/BrokerConnect", () => () => null);

let host, root;
beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(async () => { await act(async () => root.unmount()); host.remove(); });
const render = node => act(async () => root.render(node));
const day = "2026-12-29";
const at = Date.parse(day + "T15:30:00+05:30");
const final = { symbol: "NIFTY", segment: "NSE_FO", expiry: day, status: "final", cts_vwap: 25177.65,
  cutoff_ms: at, available_at_ms: at + 5000, source: "NSE_bhavcopy", trading_closed: true };

test("cockpit keeps the spot-based ATM and terminal payouts separate from last trades", async () => {
  const clock = jest.spyOn(Date, "now").mockReturnValue(at + 10000);
  try {
    const analysis = { instrument: "NIFTY", settlement: final, spot: 25274.85,
      options: { expiry: day, chain: [{ strike: 25100, ce_ltp: 88.3, ce_settlement_value: 77.65, pe_settlement_value: 0 }] } };
    await render(<MarketAnalysis analysis={analysis} instrument="NIFTY" />);
    expect(host.textContent).toContain("25274.85");
    expect(host.textContent).toContain("25,177.65");
    expect(host.textContent).toContain("88.30");
    expect(host.textContent).toContain("Settled ₹77.65");
    expect(host.textContent).toContain("Settled ₹0.00");
    await render(<MarketAnalysis analysis={analysis} instrument="SENSEX" />);
    expect(host.textContent).not.toContain("Settled ₹");
    expect(settlementFor({ ...final, symbol: "SENSEX" }, "SENSEX", day)).toBeNull();
    expect(settlementFor({ ...final, symbol: "BANKNIFTY" }, "BANKNIFTY", day)?.status).toBe("final");
  } finally { clock.mockRestore(); }
});

test("pending expiry removes the market exit and prevents stale P&L from rendering as zero", async () => {
  const trade = { id: "id", status: "OPEN", entry_price: 65, quantity: 10, analytics: { running_pnl: 560 } };
  const active = settlement => new Map([["id", { settlement, unrealized_pnl: null }]]);
  const props = { onToggleAll: jest.fn(), rows: [trade] };
  await render(<TradeBlotter {...props} />);
  expect(host.querySelector('[data-testid="close-paper-trade"]')).not.toBeNull();
  for (const status of ["missing", "indicative", "final"]) {
    await render(<TradeBlotter {...props} liveById={active({ ...final, status })} />);
    expect(host.querySelector('[data-testid="close-paper-trade"]')).toBeNull();
    const row = host.querySelector('[data-testid="paper-trade-row"]');
    expect(row.textContent).toContain("Settlement pending");
    expect(row.textContent).not.toMatch(/560|₹0|0.0%/);
  }
  const closed = { ...trade, status: "CLOSED", exit_reason: "expiry_settlement", exit_price_source: "index_settlement",
    exit_price: 77.65, realized_pnl: 126.5, net_realized_pnl: 104, settlement: final };
  await render(<TradeBlotter {...props} rows={[closed]} />);
  const row = host.querySelector('[data-testid="paper-trade-row"]');
  expect(row.textContent).toContain("Cash / unit");
  expect(row.textContent).toContain("+₹104");
  expect(row.textContent).toContain("Settlement");
  await act(async () => row.click());
  expect(host.textContent).toContain("Final CTS VWAP");
  expect(host.textContent).toContain("25,177.65");
});

test("the payoff curve describes settlement scenarios and retains paise on break-even", async () => {
  await render(<PayoffChart underlying="NIFTY" strike={25100} premium={77.65} expiry={day} />);
  expect(host.textContent).toContain("25,177.65");
  expect(host.textContent).toContain("CTS VWAP");
  await render(<PayoffChart underlying="NIFTY" strike={25100} premium={77.65} expiry="2026-12-01" />);
  expect(host.textContent).not.toContain("CTS VWAP");
});

test("revised cockpit hours preserve the old close and flag the split after 15:30", () => {
  const phase = (mins, iso = day) => marketPhase({ day: 2, mins, iso });
  expect(phase(940, "2026-12-01").open).toBe(false);
  expect(phase(915).label).toContain("MARKET OPEN");
  expect(phase(929).label).toContain("MARKET OPEN");
  expect(phase(930).label).toContain("Expiring index closed");
  expect(phase(939).label).toContain("CLOSING AUCTION");
  expect(phase(940).label).toContain("F&O ONLY");
  expect(phase(944).open).toBe(true);
  expect(phase(945).open).toBe(false);
});

test.each([["2026-12-04", 360], ["2026-12-07", 375]])("reversal analysis uses dated cash hours on %s", (iso, minutes) => {
  const start = Date.parse(iso + "T09:15:00+05:30") / 1000;
  const candle = time => ({ time, open: 25100, high: 25150, low: 25020, close: 25100 });
  const daily = Array.from({ length: 25 }, (_, i) => candle(start - (25 - i) * 86400));
  const bars = Array.from({ length: 376 }, (_, i) => candle(start + i * 60));
  const result = computeReversalZones({ bars, daily, instrument: { kind: "index", instrument_key: "NSE_INDEX|Nifty 50" },
    timeframe: "1m", cutoffMs: (start + 376 * 60) * 1000 });
  expect(result.asOf).toBe(start + minutes * 60);
});
