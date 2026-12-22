import React, { act } from "react";
import { createRoot } from "react-dom/client";
import OptionSignalJournal, { CompactResearchState } from "./OptionSignalJournal";
import OptionSignalOverlays, { journalVisuals } from "./OptionSignalOverlays";
import { createSeriesMarkers } from "lightweight-charts";
import { journalEmpty, journalTime, journalView } from "../../lib/optionSignalJournal";
jest.mock("lightweight-charts", () => ({ createSeriesMarkers: jest.fn(), LineStyle: { Dashed: 2, Dotted: 1 } }));
jest.mock("../../lib/api", () => ({ apiClient: {} }));
jest.mock("../../lib/chartStreamBase", () => ({ chartStreamBase: "/api" }));
jest.mock("sonner", () => ({ toast: jest.fn() }));

const t = Date.UTC(2026, 10, 20, 5, 30), min = 60000;
const plan = { id: "plan", symbol: "SENSEX", kind: "candidate", side: "PE", setup: "pullback", status: "closed",
  bar_ms: t, decision_ms: t + min + 375, entry_spot: 80000, invalid_spot: 80030, target_spot: 79930,
  entry_limit: 107.5, stop: 100, target: 118.75, expires_ms: t + 2 * min, contract: {
    expiry: "2026-11-26", strike: 80000, side: "PE", lot_size: 20, instrument_key: "BSE_FO|42" },
  entry_quote: { bid: 106, ask: 107, bid_qty: 20, ask_qty: 40, quote_ms: t + min + 234 },
  filled_ms: t + min + 817, fill_price: 107, exit_ms: t + 5 * min, exit_price: 100,
  net_rupees: -155, exit_reason: "Premium stop", review: { outcome: "loss", reason: "Premium stop", gross_rupees: -140 },
  probability: { eligible: false, profit_if_filled: 0.99, reason: "Collecting settled outcomes." } };

let root, host;
beforeEach(() => { globalThis.IS_REACT_ACT_ENVIRONMENT = true; host = document.createElement("div"); root = createRoot(host); });
afterEach(async () => { await act(async () => root.unmount()); });
const draw = (journal, selected, onSelect = jest.fn(), setup = "", onSetup = jest.fn()) => act(async () => root.render(
  <OptionSignalJournal symbol="SENSEX" journal={{ ...journalEmpty, ...journal }} selected={selected} onSelect={onSelect}
    view={journalView("SENSEX", journal.items || [], setup, selected?.id)} onSetup={onSetup} now={t + 3000} />));

test("per-tile setup selection filters rows, markers and selected index levels together while preserving earlier-history paging", async () => {
  const candidate = { ...plan, id: "candidate", setup: "breadth_resumption" };
  const control = { ...plan, id: "control", kind: "research", setup: "price_only_resumption", entry_spot: 80120 };
  const journal = { snapshot: { status: "ready" }, items: [control, candidate], nextBefore: t, loadMore: jest.fn() };
  const all = journalView("SENSEX", journal.items, "", control.id);
  expect(all.plans).toHaveLength(2);
  const onSetup = jest.fn();
  await draw(journal, all.selected, jest.fn(), "", onSetup);
  const selector = host.querySelector('select[aria-label="Option signal setup"]');
  expect(selector.value).toBe("");
  await act(async () => { selector.value = candidate.setup; selector.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(onSetup).toHaveBeenCalledWith("breadth_resumption");
  const filtered = journalView("SENSEX", journal.items, candidate.setup, control.id);
  await draw(journal, filtered.selected, jest.fn(), filtered.setup, onSetup);
  expect(host.querySelectorAll(".option-journal-list button")).toHaveLength(1);
  expect(host.querySelector(".option-journal-list").textContent).not.toContain("control");
  const visual = journalVisuals(filtered.plans, filtered.selected, "5m", [{ time: t / 1000 }], "default");
  expect([...new Set(visual.planIds.values())]).toEqual([candidate.id]);
  expect(visual.levels.map(line => line.title)).toEqual(["Index entry", "Index invalidation", "Index target"]);
  expect(visual.levels[0].price).toBe(candidate.entry_spot);
  const empty = journalView("SENSEX", journal.items, "sensex_mean_reversion", control.id);
  await draw(journal, empty.selected, jest.fn(), empty.setup);
  expect(host.textContent).toContain("No journaled plans for SENSEX · SENSEX mean reversion");
  expect(host.querySelector("article")).toBeNull();
  await act(async () => host.querySelector(".option-journal-more").click());
  expect(journal.loadMore).toHaveBeenCalledTimes(1);
  expect(journalView("NIFTY", [], "sensex_mean_reversion").setup).toBe("");
});

test("forming pattern withdraws without creating a plan and displays confirmed regime and prior outcomes separately", async () => {
  const snapshot = { status: "ready", regime: "TREND_DOWN", feedback: { samples: 8, losses: 3, as_of: "2026-11-20",
    reason: "Collecting settled outcomes.", loss_reasons: { "Premium stop": 2 } } };
  const pattern = { status: "developing", bar_ms: t, as_of_ms: t + 1000, patterns: [
    { pattern: "bos", side: "PE", label: "Developing bearish structure break", level: 80000 }] };
  await draw({ snapshot, livePattern: pattern });
  expect(host.textContent).toContain("Developing bearish structure break at 80,000.00");
  expect(host.textContent).toContain("Last confirmed 5m regime TREND DOWN");
  expect(host.textContent).toContain("8 settled · 3 losses");
  expect(host.textContent).toContain("No journaled plans");
  await draw({ snapshot, livePattern: { ...pattern, patterns: [] } });
  expect(host.textContent).not.toContain("structure break");
  expect(host.textContent).toContain("No developing pattern.");
  await draw({ snapshot: { status: "unavailable", reason: "Spot unavailable" },
    livePattern: { status: "unavailable", reason: "Waiting for a fresh index tick." } });
  expect(host.textContent).toContain("Spot unavailable"); expect(host.textContent).toContain("Waiting for a fresh index tick.");
});

test("selected plan keeps decision quote and premium levels apart from the index, hiding probabilities without evidence", async () => {
  const blocked = { ...plan, id: "two", status: "blocked", filled_ms: null, exit_ms: null, blocker: "Insufficient size" };
  const onSelect = jest.fn(), journal = { snapshot: { status: "ready" }, items: [plan, blocked], nextBefore: t, loadMore: jest.fn() };
  await draw(journal, plan, onSelect);
  const article = () => host.querySelector("article").textContent;
  expect(article()).toContain("Entry cap₹107.50"); expect(article()).toContain("Invalidation80,030.00");
  expect(article()).toContain("Decision quote · Bid ₹106.00 × 20 · Ask ₹107.00 × 40 · 11:01:00.234 IST");
  expect(article()).toContain("Loss review · Premium stop"); expect(article()).toContain("Net outcome₹-155.00");
  expect(article()).toContain("Profit probability unavailable"); expect(article()).not.toContain("99.0%");
  await act(async () => host.querySelectorAll(".option-journal-list button")[1].click());
  expect(onSelect).toHaveBeenCalledWith("two");
  await draw(journal, blocked); expect(article()).toContain("Blocked · Insufficient size"); expect(article()).not.toContain("Sell to exit");
  const expired = { ...blocked, status: "expired", blocker: null, exit_reason: "Entry limit expired." };
  await draw(journal, expired); expect(article()).toContain("No fill · Entry limit expired."); expect(article()).not.toContain("Net outcome");
  await act(async () => host.querySelector(".option-journal-more").click()); expect(journal.loadMore).toHaveBeenCalledTimes(1);
});

test("journal names the exact missing candle on old receipts and identifies a recovered candle on new ones", async () => {
  const blocked = { ...plan, status: "blocked", blocker: "previous_closed_option_bar_missing",
    filled_ms: null, entry_quote: null, stop: null,
    contract: { ...plan.contract, expiry_rollover: true, front_expiry: "2026-11-20" } };
  const detail = () => host.querySelector("article").textContent;
  await draw({ items: [blocked] }, blocked);
  expect(detail()).toContain("Expiry rollover · Front expiry 2026-11-20 · Selected expiry 2026-11-26");
  expect(detail()).toContain("Previous option candle · 20 Nov, 11:00:00 IST · Unverified at decision time. Premium stop unavailable.");
  const recovered = { ...plan, option_candle: { expected_ms: t, source: "upstox_intraday", fallback_attempted: true } };
  await draw({ items: [recovered] }, recovered);
  expect(detail()).toContain("Previous option candle · 20 Nov, 11:00:00 IST · Upstox intraday history fallback");
});

test("signal timing shows the per-tab chart commit sample separately from backend evaluation", async () => {
  await draw({ snapshot: { latency: { close_to_decision_p95_ms: 70 } },
    chartLatency: { p95Ms: 90, samples: 12 }, transitMs: 4 });
  expect(host.textContent).toContain("Candle close to chart update · 90 ms at the 95th percentile · 12 live observations in this tab");
  expect(host.textContent).toContain("Candle close to decision · 70 ms");
  expect(host.textContent).toContain("Latest stream message to browser · 4 ms");
});

test("released plan displays conditional profit, fill probability, observed intervals and evidence date", async () => {
  const released = { ...plan, probability: { eligible: true, profit_if_filled: .7, fill_rate: .9, profit_interval: [.61, .76],
    fill_interval: [.8, .95], trades: 68, sessions: 21, as_of: "2026-11-18" } };
  await draw({ snapshot: { status: "ready" }, items: [released] }, released);
  expect(host.textContent).toContain("Net profit given a fill 70.0% · Fill probability 90.0%");
  expect(host.textContent).toContain("Baseline (higher-timeframe assessment unavailable) · Version unavailable");
  expect(host.textContent).toContain("Observed profit interval 61.0%–76.0% · Fill interval 80.0%–95.0% · 68 fills across 21 sessions · Evidence as of 2026-11-18");
  const filtered = { ...released, challenger: { decision: "take", version: "htf-v1" }, probability: { ...released.probability, version: "htf-v1" } };
  await draw({ snapshot: { status: "ready" }, items: [filtered] }, filtered);
  expect(host.textContent).toContain("Probability model · Validated higher-timeframe filter · htf-v1");
});

test("the same decisions use the containing 1m/5m candle and preserve millisecond time, only index levels reach the chart", () => {
  const bars = [0, 1, 5].map(n => ({ time: t / 1000 + n * 60 }));
  const drawFrame = (tf, loaded) => journalVisuals([plan], plan, tf, loaded, "default");
  const one = drawFrame("1m", bars), five = drawFrame("5m", [bars[0], bars[2]]);
  expect(one.markers.map(m => m.time)).toEqual([bars[1].time, bars[1].time, bars[2].time]);
  expect(five.markers.map(m => m.time)).toEqual([bars[0].time, bars[0].time, bars[2].time]);
  expect(five.markers.map(m => m.originalMs)).toEqual([plan.decision_ms, plan.filled_ms, plan.exit_ms]);
  expect(five.markers[0].text).toBe("Paper buy PE · 11:01:00.375");
  expect(one.levels.map(line => line.price)).toEqual([80000, 80030, 79930]);
  expect(drawFrame("1m", [bars[2]]).levels).toEqual([]);
  expect(drawFrame("5m", []).markers).toEqual([]);
  const expired = { ...plan, status: "expired", filled_ms: null, events: [{ status: "expired", at_ms: t + min + 999 }] };
  expect(journalVisuals([expired], null, "5m", bars, "default").markers.map(m => m.text)).toEqual([
    "Paper buy PE · 11:01:00.375", "Expired · no fill · 11:01:00.999" ]);
  expect(journalTime(0)).toBe("—");
});

test("collapsed journal draws admitted buys and observed paper fills without promoting blocked or unfilled research", () => {
  const bars = [0, 1, 5].map(n => ({ time: t / 1000 + n * 60 }));
  const pending = { ...plan, status: "pending", filled_ms: null };
  const paper = { ...plan, id: "paper", kind: "research" };
  const blocked = { ...plan, id: "blocked", status: "blocked", blocker: "missing" };
  const research = { ...paper, id: "unfilled", status: "pending", filled_ms: null, kind: "experiment" };
  const markers = journalVisuals([pending, paper, blocked, research], pending, "1m", bars, "default", false);
  expect(markers.levels).toEqual([]);
  expect(markers.markers.map(m => [m.id, m.shape, m.time])).toEqual([
    ["journal:decision:plan", "arrowDown", bars[1].time],
    ["journal:fill:paper", "arrowDown", bars[1].time],
    ["journal:exit:paper", "square", bars[2].time],
  ]);
});

test("selected marker opens its journal row and all levels and listener detach when the overlay closes", async () => {
  const detach = jest.fn(), chart = { subscribeClick: jest.fn(), unsubscribeClick: jest.fn() };
  createSeriesMarkers.mockReturnValue({ detach });
  const series = { createPriceLine: jest.fn(line => line), removePriceLine: jest.fn() }, onSelect = jest.fn();
  await act(async () => root.render(<OptionSignalOverlays chart={chart} series={series} plans={[plan]} selected={plan}
    bars={[{ time: t / 1000 }]} timeframe="5m" onSelect={onSelect} />));
  chart.subscribeClick.mock.calls[0][0]({ hoveredObjectId: "journal:decision:plan" }); expect(onSelect).toHaveBeenCalledWith("plan");
  await act(async () => root.render(null));
  expect(series.removePriceLine).toHaveBeenCalledTimes(3); expect(detach).toHaveBeenCalledTimes(1);
  expect(chart.unsubscribeClick).toHaveBeenCalledWith(chart.subscribeClick.mock.calls[0][0]);
});

test.each([
  ["CE", 79970, 80060, 80045, "Overhead resistance", "R1"],
  ["PE", 80030, 79940, 79955, "Support below entry", "S1"],
])("%s plan shows frozen levels and directional distance in index risk", async (side, invalid, target, barrier, title, key) => {
  const context = { as_of_ms: t, alignment: "mixed",
    daily: { status: "ready", bias: "up", levels: { cpr_p: 80005 }, session: "2026-11-19", source: "verified_daily" },
    hourly: { status: "ready", bias: "down", swing_high: 80040, previous_session: true, session: "2026-11-19", end_ms: t - 5 * min, age_ms: 5 * min },
    nearest_level: { name: key, price: barrier }, room_r: 1.5, room_status: "incomplete_context" };
  const row = { ...plan, side, invalid_spot: invalid, target_spot: target, features: { dte: 3 }, higher_timeframe: context, challenger: { decision: "skip", reason: "Partial context." },
    derivatives: { vix: { status: "unavailable", value: 0 }, option: { status: "partial", delta: 0, observed_ms: t } } };
  const mismatch = { status: "unavailable", reason: "Source disagreement", reconciliation: "mismatch", mismatch_fields: ["high"],
    reference_ohlc: { high: 82100, low: 81900 }, warehouse_ohlc: { high: 82097.56, low: 81900 }, tolerance_points: 0.05 };
  await draw({ items: [row], snapshot: { status: "ready", higher_timeframe: { daily: mismatch } } }, row);
  expect(host.textContent).toContain("Confirmed context · 1D Unknown · 1h Unknown");
  expect(host.textContent).toContain("Source disagreement");
  expect(host.textContent).toContain("Prior high · Warehouse 82,097.56 · Native daily 82,100.00");
  expect(host.textContent).not.toContain("Prior low · Warehouse");
  expect(host.textContent).toContain("Reconciliation tolerance 0.05 index points");
  const detail = host.querySelector("article").textContent;
  expect(detail).toContain(`Context at decision · Mixed for ${side}`);
  expect(detail).toContain("Previous session · 2026-11-19");
  expect(detail).toContain("5m old at observation");
  expect(detail).toContain("Daily pivot 80,005.00");
  expect(detail).toContain(`${title} · ${key}`);
  expect(detail).toContain("Room to level 1.50R · Index target 2.00R");
  expect(detail).toContain("Partial level coverage");
  expect(detail).toContain("Paper filter · Skip");
  expect(detail).toContain("India VIX · Unavailable");
  expect(detail).toContain("Delta 0 · Gamma —");
  expect(detail).toContain("Days to expiry3");
  const drawLevels = p => journalVisuals([p], p, "5m", [{ time: t / 1000 }], "default").levels;
  expect(drawLevels(row).at(-1)).toMatchObject({ title: "1D/1h level at decision", lineStyle: 1, price: barrier });
  expect(drawLevels({ ...row, target_spot: barrier })).toHaveLength(3);
});

test("historical plans never inherit current context, and paper comparison follows the tile setup", async () => {
  const comparison = { as_of: "2026-11-19", by_setup: {
    breadth_resumption: { opportunities: 9, known_context: 6, settled: 7, filled: 4, complete_sessions: 3, kept: 2, skipped: 4, unknown: 3,
      baseline_net_per_opportunity: 2.5, challenger_net_per_opportunity: 0, paired_interval: [-3, 8], eligible: false, missed_winners: 3, avoided_losses: 1 },
    opening_range_hold: { opportunities: 8, known_context: 0 } } };
  const row = { ...plan, setup: "breadth_resumption" };
  await draw({ items: [row], transitMs: 7, snapshot: { status: "ready", comparison, higher_timeframe: { daily: { status: "ready", bias: "up", prior_high: 81002 } },
    latency: { close_to_durable_p95_ms: 500, durable_to_decision_p95_ms: 1, samples: 5 } } }, row, jest.fn(), row.setup);
  expect(host.querySelector("article").textContent).toContain("Context at decision · Unknown for PE");
  expect(host.querySelector("article").textContent).not.toContain("81,002.00");
  const summary = [...host.querySelectorAll("details")].find(node => node.firstChild.textContent === "Paper comparison · SENSEX").textContent;
  expect(summary).toContain("Context coverage 6 / 9 opportunities · 3 complete sessions");
  expect(summary).toContain("Baseline +₹2.50 · Higher-timeframe filter ₹0.00");
  expect(summary).toContain("₹-3.00 to +₹8.00");
  expect(summary).toContain("Missed winners 3 · Avoided losses 1");
  expect(summary).not.toContain("Opening range hold");
  expect(host.textContent).toContain("Candle close to storage 500 ms · Storage to decision 1 ms · 5 observations");
  expect(host.textContent).toContain("Latest stream message to browser · 7 ms");
});


test("research triggers retain their true timeframe and close time without becoming buy markers", async () => {
  const row = { ...plan, kind: "experiment", research_only: true, setup: "mtf_resumption_5m", trigger_timeframe: "5m",
    setup_version: "mtf-resumption-v1", signal_ms: t + 5 * min, arm_ms: t, decision_ms: t + 5 * min + 100,
    trigger_level: 80010, filled_ms: null, exit_ms: null, status: "pending", probability: { eligible: true } };
  const visuals = journalVisuals([row], row, "5m", [{ time: t / 1000 }, { time: t / 1000 + 300 }], "default");
  expect(visuals.markers[0]).toMatchObject({ time: t / 1000, shape: "circle", text: "" });
  const closed = { ...row, status: "closed", filled_ms: t + 5 * min + 1000, exit_ms: t + 6 * min };
  const bars = [240, 300, 360].map(offset => ({ time: t / 1000 + offset }));
  for (const [side, shape] of [["CE", "arrowUp"], ["PE", "arrowDown"]]) {
    const markers = journalVisuals([{ ...closed, side }], closed, "1m", bars, "default").markers;
    expect(markers.map(m => [m.shape, m.text])).toEqual([["circle", ""], [shape, ""], ["square", ""]]);
  }
  await draw({ snapshot: { status: "ready", resumption_research: { status: "waiting", reason: "Waiting for closed candles", setup_version: row.setup_version } }, items: [row] }, row);
  expect(host.textContent).toContain("MTF resumption · Research only · Waiting for closed candles");
  expect(host.textContent).toContain("Trigger 5m · Signal close");
  expect(host.textContent).toContain("Trigger level80,010.00");
  expect(host.querySelector('[aria-label="Research chart marker key"]').textContent).toContain("↓ Put fill · ■ Exit");
  expect(host.textContent).not.toContain("Net profit given a fill");
});

test("collapsed research state labels fresh plans and never promotes stale history", async () => {
  const now = t + 6 * min, row = { ...plan, kind: "experiment", research_only: true, session: "2026-11-20",
    signal_ms: t + 5 * min, trigger_timeframe: "5m", setup_version: "mtf-resumption-v1" };
  const journal = { ...journalEmpty, transport: "open", items: [row], snapshot: { symbol: "SENSEX", current_session: row.session,
    as_of_ms: now, resumption_research: { reason: "Waiting for next setup", observed_through_ms: now } } };
  await act(async () => root.render(<CompactResearchState journal={journal} symbol="SENSEX" now={now} />));
  expect(host.textContent).toContain("Research only · Waiting for next setup");
  expect(host.textContent).toContain("Last 5m PE · Closed");
  expect(host.textContent).toContain("Fill ₹107.00");
  expect(host.textContent).toContain("Index invalidation 80,030.00");
  await act(async () => root.render(<CompactResearchState journal={{ ...journal, items: [{ ...row, exit_reason: null, net_rupees: -900 }] }} symbol="SENSEX" now={now} />));
  expect(host.textContent).toContain("Net ₹-900.00");
  await act(async () => root.render(<CompactResearchState journal={journal} symbol="SENSEX" now={now + 91000} />));
  expect(host.textContent).toContain("Waiting for a fresh journal snapshot");
  expect(host.textContent).not.toContain("Last 5m PE");
});
