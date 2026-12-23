import { act } from "react";
import { createRoot } from "react-dom/client";
import { groupLabel, groupLifecycles, replayOutcomes, scoreOutcomes } from "@/lib/astraPerformance";
import AstraPerformance from "./AstraPerformance";

const session = "2026-12-24", t = Date.parse(session + "T10:00:10+05:30");
const nifty = { symbol: "NIFTY", strategy: "S1", side: "CE", strike: 25000,
  expiry: "2026-12-29", dte: 2, instrument_key: "NSE_FO|11" };
const sensex = { symbol: "SENSEX", strategy: "S5", side: "PE", strike: 82000,
  expiry: session, dte: 0, instrument_key: "BSE_FO|12" };

function row(term, kind, offset, info) {
  const signal_id = "astra-replay-v1:" + [term.symbol, session, t, term.strategy, term.side, "signal"].join(":");
  return { ...term, kind, signal_id, decision_ms: t + offset, contract_key: term.instrument_key + "|" + term.expiry,
    id: kind === "signal" ? signal_id : signal_id + "/" + kind + offset, ...info };
}
function tape() {
  return { through_ms: t + 4000, session, synthetic: true, verified: true, version: "astra-replay-v1", receipts: [
    row(nifty, "signal", 0, { qty: 10, risk: 100, flags: ["TREND_EXPANSION"], confirmations: ["S6", "S6"], vix_bps: 1500 }),
    row(sensex, "signal", 0, { qty: 10, risk: 40, flags: [], confirmations: [], vix_bps: 2000 }),
    row(nifty, "fill", 1000, { premium: 100, qty: 10 }),
    row(sensex, "fill", 1000, { premium: 100, qty: 10 }),
    row(nifty, "partial", 2000, { premium: 110, qty: 4, remaining_qty: 6, gross: 40, charges: 1, net: 39, mfe: 10, mae: -1 }),
    row(sensex, "exit", 3000, { premium: 97, qty: 10, gross: -30, charges: 2, net: -32, mfe: 3, mae: -5 }),
    row(nifty, "exit", 4000, { premium: 102, qty: 6, remaining_qty: 0, gross: 12, charges: 2, net: 10, mfe: 12, mae: -1 }),
  ] };
}
const score = result => scoreOutcomes(replayOutcomes(result).attempts);

test("net results use each disposal once and order cash flows by receipt time", () => {
  const input = tape(), before = JSON.stringify(input);
  const stats = score(input);
  expect(stats).toMatchObject({ signals: 2, closed: 2, wins: 1, losses: 1, flat: 0, best: 1, worst: 1,
    winRate: 50, net: 17, gross: 22, fees: 5, profitFactor: 49 / 32, drawdown: 32, heldMs: 2500,
    avgWin: 4.9, avgLoss: -3.2, mfe: 7.5, mae: -3 });
  expect(stats.expectancy).toBeCloseTo((49 / 100 - 32 / 40) / 2);
  expect(JSON.stringify(input)).toBe(before);
});

test("rewinding hides later exits and keeps a partial gain separate from closed performance", () => {
  const input = tape();
  expect(score({ ...input, through_ms: t })).toMatchObject({ pending: 2, closed: 0, net: null, drawdown: null });
  const before = { ...input, through_ms: t + 2999 };
  expect(score(before)).toMatchObject({ open: 2, openPartials: 1, openPartialNet: 39, closed: 0, winRate: null, expectancy: null });
  expect(groupLifecycles(before).map(g => g.rows.length)).toEqual([3, 2]);
  expect(score({ ...input, through_ms: t + 3000 })).toMatchObject({ open: 1, closed: 1, drawdown: 32, net: -32, avgWin: null });
});

test("unfilled and rejected attempts are distinct from missing or inconsistent data", () => {
  const input = tape();
  input.receipts.splice(2, 5, row(nifty, "unfilled", 2400, { reason: "FEED_GAP" }),
    { kind: "rejected", id: "reject", decision_ms: t + 2500 },
    { kind: "status", reason: "FEED_GAP", id: "gap", decision_ms: t + 2400 },
    row(sensex, "fill", 3000, { signal_id: "absent" }));
  expect(replayOutcomes(input)).toMatchObject({ orphans: 1, rejected: 1, gaps: 1 });
  expect(score(input)).toMatchObject({ gaps: 1, unfilled: 1, pending: 1, winRate: null, profitFactor: null });
});

test.each([
  { side: "PE" }, { dte: 0 }, { expiry: "2026-12-31" }, { remaining_qty: 1 }, { qty: 5 },
  { gross: 99, net: 97 }, { charges: -1 }, { net: null }, { premium: NaN },
  { quote_ms: t + 3999, received_ms: t + 4001 }, { quote_ms: t + 3999, received_ms: t + 3800 },
  { quote_ms: t + 5000 }, { decision_ms: t + 500 },
])("quarantines broken evidence %j without losing the other index", patch => {
  const input = tape();
  Object.assign(input.receipts.at(-1), patch);
  expect(score(input)).toMatchObject({ closed: 1, losses: 1, net: -32, inconsistent: 1 });
});

test("duplicate receipts, unpriced exits and missing risk cannot inflate performance", () => {
  const input = tape();
  input.receipts.push(input.receipts.at(-1));
  expect(score(input)).toMatchObject({ inconsistent: 1, closed: 1, net: -32 });
  input.receipts.pop();
  input.receipts[1].risk = 0;
  delete input.receipts.at(-1).mae;
  expect(score(input)).toMatchObject({ closed: 2, expectancy: null, mae: null, net: 17 });
  input.receipts[5].net = undefined;
  expect(score(input)).toMatchObject({ closed: 1, profitFactor: null, inconsistent: 1, winRate: 100 });
});

test("a gap in one symbol affects only that active position and retains a later priced loss", () => {
  const input = tape();
  input.receipts.splice(5, 0, { kind: "status", symbol: "SENSEX", id: "gap", reason: "FEED_GAP", decision_ms: t + 2500 });
  expect(replayOutcomes(input).attempts.map(v => v.gap)).toEqual([false, true]);
  expect(score(input)).toMatchObject({ closed: 2, losses: 1, gaps: 1, net: 17 });
  expect(score({ ...input, through_ms: t + 2499 }).gaps).toBe(0);
});

test("simultaneous exits settle together and a flat trade breaks a streak", () => {
  const input = tape();
  input.receipts[5].decision_ms = t + 4000;
  expect(score(input).drawdown).toBe(22);
  const trade = replayOutcomes(input).attempts[0];
  const series = [1, 1, 0, 2, -2, -3, -5, 0, -1].map((net, at) => ({ ...trade, net, at, sales: [{ at, net }] }));
  expect(scoreOutcomes(series)).toMatchObject({ wins: 3, losses: 4, flat: 2, best: 2, worst: 3, drawdown: 0.11 });
});

test("cohorts retain dated DTE, original IST signal hour and distinct confirming strategies", () => {
  const [first, second] = replayOutcomes(tape()).attempts;
  expect(["time", "dte", "overlap", "regime", "vix"].map(key => groupLabel(first, key)))
    .toEqual(["10:00", "2 DTE", "S1 + S6", "TREND EXPANSION", "≤ 15"]);
  expect(["dte", "vix", "overlap"].map(key => groupLabel(second, key))).toEqual(["0 DTE", "> 15 to 20", "Single strategy"]);
});

test("the dashboard filters both indices and resets when the replay cursor changes", async () => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div"), root = createRoot(host);
  const change = (key, value) => act(async () => {
    const select = host.querySelector('[aria-label="Performance ' + key + '"]');
    select.value = value;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  try {
    await act(async () => root.render(<AstraPerformance result={tape()} />));
    expect(host.querySelector("table")).toBeNull();
    const panel = host.querySelector("details");
    await act(async () => {
      panel.open = true;
      panel.dispatchEvent(new Event("toggle"));
    });
    expect(host.textContent).toContain("Synthetic sample");
    expect(host.textContent).toContain("Hypothetical");
    expect(host.textContent).toContain("2 closed of 2 selected");
    await change("Index", "SENSEX");
    expect(host.textContent).toContain("₹-32.00");
    expect(host.textContent).toContain("1 closed of 1 selected");
    await change("Index", "NIFTY");
    await change("breakdown", "overlap");
    expect(host.querySelector("tbody").textContent).toContain("S1 + S6");
    expect(host.textContent).toContain("₹49.00");
    await act(async () => root.render(<AstraPerformance result={{ ...tape(), through_ms: t }} />));
    expect(host.textContent).toContain("2 pending");
    expect(host.textContent).toContain("No fully priced exits");
    expect(host.textContent).not.toContain("₹49.00");
    await act(async () => root.render(<AstraPerformance result={{ ...tape(), verified: false }} />));
    expect(host.textContent).toBe("");
  } finally {
    await act(async () => root.unmount());
    delete globalThis.IS_REACT_ACT_ENVIRONMENT;
  }
});
