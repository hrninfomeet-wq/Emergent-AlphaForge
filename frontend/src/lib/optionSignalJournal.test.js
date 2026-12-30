import { createJournal, journalDay, journalEmpty, journalSymbol, journalView, liveOpportunity } from "./optionSignalJournal";

test("current session never auto-selects an older plan; history remains accessible", () => {
  const old = { id: "old", session: "2026-11-23", setup: "price_only_resumption" };
  const today = { id: "new", session: "2026-11-26", setup: "sweep_retest" };
  const day = journalDay(Date.parse("2026-11-25T18:30:00Z"));
  expect(day).toBe("2026-11-26");
  expect(journalView("SENSEX", [old], "", old.id, { day, history: false }).selected).toBeUndefined();
  expect(journalView("SENSEX", [today, old], "", old.id, { day, history: false }).selected).toBe(today);
  expect(journalView("SENSEX", [today, old], "", today.id, { day, history: true }).plans).toEqual([old]);
});
jest.mock("./api", () => ({ apiClient: {} }));
jest.mock("./chartStreamBase", () => ({ chartStreamBase: "/api" }));

const stamp = Date.UTC(2026, 10, 20, 5, 30, 3);
const plan = (patch = {}) => ({ id: "one", symbol: "NIFTY", setup: "continuation", kind: "candidate",
  side: "CE", status: "pending", decision_ms: stamp, expires_ms: stamp + 60000, probability: { eligible: true }, ...patch });
const snapshot = (patch = {}) => ({ symbol: "NIFTY", as_of_ms: stamp, items: [], ...patch });
function transport() {
  const handlers = {};
  return { addEventListener: (name, listener) => { handlers[name] = listener; },
    close: jest.fn(), emit: (name, data) => handlers[name]({ data: JSON.stringify(data) }) };
}
function harness({ page = jest.fn(async () => snapshot()), claim, alert = jest.fn() } = {}) {
  const source = transport(), api = { page, stream: jest.fn(() => source) };
  const journal = createJournal("NIFTY", { api, claim, alert });
  return { journal, api, source, alert, leave: journal.subscribe(() => {}) };
}
beforeEach(() => { jest.spyOn(Date, "now").mockReturnValue(stamp); });
afterEach(() => jest.restoreAllMocks());

test("only the two spot indices on the two supported timeframes share the journal", () => {
  const nifty = { kind: "index", instrument_key: "NSE_INDEX|Nifty 50" }, sensex = { kind: "index", instrument_key: "BSE_INDEX|SENSEX" };
  for (const frame of ["1m", "5m"]) {
    expect(journalSymbol(nifty, frame)).toBe("NIFTY"); expect(journalSymbol(sensex, frame)).toBe("SENSEX");
    expect(journalSymbol({ ...nifty, kind: "option" }, frame)).toBeNull();
    expect(journalSymbol({ ...nifty, instrument_key: "NSE_INDEX|Nifty Bank" }, frame)).toBeNull();
  }
  expect(journalSymbol(sensex, "3m")).toBeNull();
});

test("a passive contract viewer shares the journal without claiming or issuing alerts", async () => {
  const source = transport(), alert = jest.fn(), claim = jest.fn(async () => true);
  const api = { page: async () => snapshot(), stream: jest.fn(() => source) };
  const journal = createJournal("NIFTY", { api, claim, alert });
  const leave = journal.observe(() => {});
  try {
    source.onopen();
    await source.emit("opportunity", plan());
    expect(claim).not.toHaveBeenCalled();
    const unsubscribe = journal.subscribe(() => {});
    await source.emit("opportunity", plan());
    unsubscribe();
    await source.emit("opportunity", plan({ id: "other" }));
    expect(api.stream).toHaveBeenCalledTimes(1);
    expect(claim).toHaveBeenCalledTimes(1);
    expect(alert).toHaveBeenCalledTimes(1);
    expect(source.close).not.toHaveBeenCalled();
  } finally { leave(); }
  expect(source.close).toHaveBeenCalledTimes(1);
});

test("pane lifecycle shares the stream, pages once and retains the latest lifecycle on refresh", async () => {
  const page = jest.fn().mockResolvedValueOnce(snapshot({ items: [plan()], has_more: true, next_before: stamp }))
    .mockResolvedValueOnce(snapshot({ items: [plan({ id: "earlier", decision_ms: stamp - 1 })] }));
  const { source, api, journal, leave } = harness({ page });
  const leaveOther = journal.subscribe(() => {});
  await new Promise(done => setTimeout(done, 0));
  expect(api.stream).toHaveBeenCalledTimes(1);
  expect(journal.getSnapshot().error).toBe("");
  expect(journal.getSnapshot().nextBefore).toBe(stamp);
  await Promise.all([journal.loadMore(), journal.loadMore()]);
  expect(page.mock.calls.map(args => args[1])).toEqual([null, stamp]);
  source.emit("journal", snapshot({ as_of_ms: stamp + 10, items: [plan({ status: "filled" })] }));
  source.emit("journal", snapshot({ items: [plan()] }));
  expect(journal.getSnapshot().items.map(row => [row.id, row.status])).toEqual([["one", "filled"], ["earlier", "pending"]]);
  expect(journal.getSnapshot().nextBefore).toBeNull();
  leave(); expect(source.close).not.toHaveBeenCalled();
  leaveOther(); expect(source.close).toHaveBeenCalledTimes(1); expect(journal.getSnapshot()).toBe(journalEmpty);
});

test("new pattern supersedes a pending GET, wrong-index patterns are ignored, withdrawal and disconnect clear immediately", async () => {
  let resolve;
  const { source, journal, leave } = harness({ page: jest.fn(() => new Promise(done => { resolve = done; })) });
  const pattern = { status: "developing", bar_ms: stamp - 3000, as_of_ms: stamp,
    patterns: [{ pattern: "bos", side: "CE", label: "Developing bullish structure break" }] };
  source.onopen();
  source.emit("pattern", { symbol: "NIFTY", live_pattern: pattern });
  resolve(snapshot({ live_pattern: null })); await Promise.resolve();
  expect(journal.getSnapshot().livePattern).toEqual(pattern);
  source.emit("pattern", { symbol: "SENSEX", live_pattern: null });
  expect(journal.getSnapshot().livePattern).toEqual(pattern);
  source.emit("pattern", { symbol: "NIFTY", live_pattern: { ...pattern, patterns: [] } });
  expect(journal.getSnapshot().livePattern.patterns).toEqual([]);
  expect(journal.getSnapshot().items).toEqual([]);
  source.onerror(); expect(journal.getSnapshot().livePattern).toBeNull();
  leave();
});

test("only witnessed, unexpired pending opportunities can claim a notification across tabs and reconnects", async () => {
  const seen = new Set(), alert = jest.fn();
  const claim = jest.fn(async id => { if (seen.has(id)) return false; seen.add(id); return true; });
  const first = harness({ alert, claim }), second = harness({ alert, claim });
  try {
    for (const tab of [first, second]) {
      tab.source.onopen();
      tab.source.emit("journal", snapshot({ items: [plan()] }));
      await tab.source.emit("opportunity", plan({ decision_ms: stamp - 1 }));
      await tab.source.emit("opportunity", plan({ probability: { eligible: false } }));
      await tab.source.emit("opportunity", plan({ status: "filled" }));
      await tab.source.emit("opportunity", plan({ symbol: "SENSEX" }));
    }
    expect(claim).not.toHaveBeenCalled();
    await Promise.all([first, second, first].map(tab => tab.source.emit("opportunity", plan())));
    expect(alert).toHaveBeenCalledTimes(1);
    first.source.onerror(); Date.now.mockReturnValue(stamp + 2000); first.source.onopen();
    await first.source.emit("opportunity", plan({ id: "replayed", decision_ms: stamp + 1000 }));
    await first.source.emit("opportunity", plan({ id: "expired", decision_ms: stamp + 2000, expires_ms: stamp + 2000 }));
    expect(alert).toHaveBeenCalledTimes(1);
    expect(liveOpportunity(plan({ blocker: "risk" }), "NIFTY", stamp, stamp)).toBe(false);
  } finally { first.leave(); second.leave(); }
});

test("browser receipt delay belongs to this index and disappears on skew or disconnect", async () => {
  const { source, journal, leave } = harness();
  try {
    await Promise.resolve();
    source.emit("pattern", { symbol: "NIFTY", sent_ms: stamp - 25 });
    expect(journal.getSnapshot().transitMs).toBe(25);
    source.emit("pattern", { symbol: "SENSEX", sent_ms: stamp - 5000 });
    expect(journal.getSnapshot().transitMs).toBe(25);
    source.emit("journal", snapshot({ sent_ms: stamp + 1 }));
    expect(journal.getSnapshot().transitMs).toBeNull();
    source.emit("journal", snapshot({ sent_ms: stamp }));
    expect(journal.getSnapshot().transitMs).toBe(0);
    source.onerror();
    expect(journal.getSnapshot().transitMs).toBeNull();
  } finally { leave(); }
});

test("visible committed decisions count once across panes, with a session-bounded nearest-rank p95", async () => {
  const { source, journal, leave } = harness();
  const other = journal.subscribe(() => {});
  try {
    await Promise.resolve();
    source.onopen();
    function apply(close, lag, patch = {}) {
      Date.now.mockReturnValue(close + lag);
      source.emit("journal", snapshot({ observed_through_ms: close, updated_ms: close + 1,
        as_of_ms: close + 1, ...patch }));
      journal.chartCommitted(journal.getSnapshot().snapshot);
    }
    apply(stamp - 60000, 70000);
    expect(journal.getSnapshot().chartLatency).toBeNull();
    for (let i = 1; i <= 20; i++) {
      const close = stamp + i * 60000;
      apply(close, i);
      journal.chartCommitted(journal.getSnapshot().snapshot);
      source.emit("pattern", { symbol: "NIFTY", sent_ms: close + 1 });
    }
    expect(journal.getSnapshot().chartLatency).toEqual({ samples: 20, p95Ms: 19 });
    source.onerror();
    apply(stamp + 21 * 60000, 50);
    source.onopen();
    apply(stamp + 21 * 60000, 75);
    expect(journal.getSnapshot().chartLatency.samples).toBe(20);
    const tomorrow = stamp + 86400000;
    apply(tomorrow, 20, { updated_ms: tomorrow + 500 });
    expect(journal.getSnapshot().chartLatency).toBeNull();
    apply(tomorrow + 60000, 20);
    expect(journal.getSnapshot().chartLatency).toEqual({ samples: 1, p95Ms: 20 });
  } finally { other(); leave(); }
});


test("research-only rows cannot raise buy alerts", () => {
  expect(liveOpportunity(plan({ kind: "experiment" }), "NIFTY", stamp, stamp)).toBe(false);
  expect(liveOpportunity(plan({ research_only: true }), "NIFTY", stamp, stamp)).toBe(false);
});
