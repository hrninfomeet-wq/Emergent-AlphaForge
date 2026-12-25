import { apiClient } from "./api";
import { chartStreamBase } from "./chartStreamBase";

export function journalSymbol(instrument, timeframe) {
  if (!["1m", "5m"].includes(timeframe) || instrument?.kind !== "index") return null;
  return { "NSE_INDEX|Nifty 50": "NIFTY", "BSE_INDEX|SENSEX": "SENSEX" }[instrument.instrument_key] || null;
}

const setupNames = {
  mtf_resumption_1m: "MTF resumption · 1m trigger", mtf_resumption_5m: "MTF resumption · 5m trigger",
  breadth_resumption: "Breadth resumption", price_only_resumption: "Price-only resumption (control)",
  sweep_retest: "Sweep and retest", opening_range_hold: "Opening range hold", sensex_mean_reversion: "SENSEX mean reversion",
};
export const setupLabel = id => setupNames[id] ?? String(id || "Unknown setup").replace(/[_-]/g, " ");
export function journalDay(stamp) {
  return validMs(stamp) ? new Date(stamp + 330 * 60000).toISOString().slice(0, 10) : null;
}
export function journalView(symbol, items, preferredSetup, selectedId, scope) {
  const choices = [...new Set([...Object.keys(setupNames).filter(id => id !== "sensex_mean_reversion" || symbol === "SENSEX"),
    ...items.map(plan => plan.setup).filter(id => typeof id === "string" && id)])];
  const setup = choices.includes(preferredSetup) ? preferredSetup : "";
  const scoped = scope ? items.filter(plan => {
    const day = plan.session || journalDay(plan.decision_ms);
    return day && scope.day && (scope.history ? day < scope.day : day === scope.day);
  }) : items;
  const plans = setup ? scoped.filter(plan => plan.setup === setup) : scoped;
  return { choices, setup, plans, scope, selected: plans.find(plan => plan.id === selectedId) || plans[0] };
}

export const journalApi = {
  page: (symbol, before, signal) => apiClient.get("/charts/option-signals", {
    params: { symbol, limit: 50, ...(before == null ? {} : { before }) }, signal, timeout: 15000,
  }).then(response => response.data),
  stream: symbol => new EventSource(`${chartStreamBase}/charts/option-signals/stream?${new URLSearchParams({ symbol })}`),
};

export const journalStatuses = {
  research: "Research", blocked: "Blocked", pending: "Pending entry", filled: "Filled",
  expired: "Expired · no fill", closed: "Closed", unresolved: "Unresolved",
};
export const validMs = value => Number.isSafeInteger(value) && value > 0 && value < 8640000000000000;
const fullTime = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", day: "2-digit", month: "short",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
const compactTime = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit",
  minute: "2-digit", second: "2-digit", hourCycle: "h23" });
export const journalTime = (ms, compact = false) => validMs(ms) ? (compact ? compactTime : fullTime).format(ms) +
  (ms % 1000 ? `.${String(ms % 1000).padStart(3, "0")}` : "") : "—";
export const validPlan = (plan, symbol) => plan?.symbol === symbol && typeof plan.id === "string" && !!plan.id &&
  validMs(plan.decision_ms) && Object.hasOwn(journalStatuses, plan.status);
export const chance = value => typeof value === "number" && value >= 0 && value <= 1
  ? `${(100 * value).toFixed(1)}%` : "Unavailable";

// A transaction with a unique signal ID is atomic across tabs as well as panes.
// If storage is unavailable the journal remains readable and alerts stay quiet.
export async function claimAlert(id) {
  try {
    return await new Promise(resolve => {
      const open = indexedDB.open("alphaforge-option-signal-alerts", 1);
      open.onupgradeneeded = () => open.result.createObjectStore("displayed");
      open.onerror = open.onblocked = () => resolve(false);
      open.onsuccess = () => {
        const db = open.result;
        const tx = db.transaction("displayed", "readwrite");
        tx.oncomplete = () => { db.close(); resolve(true); };
        tx.onabort = () => { db.close(); resolve(false); };
        tx.objectStore("displayed").add(Date.now(), id);
      };
    });
  } catch { return false; }
}

export function liveOpportunity(plan, symbol, connectedAt, now) {
  return validPlan(plan, symbol) && plan.kind === "candidate" && !plan.research_only && plan.status === "pending" && ["CE", "PE"].includes(plan.side) &&
    plan.probability?.eligible === true && !plan.blocker &&
    plan.decision_ms >= connectedAt && plan.decision_ms <= now && validMs(plan.expires_ms) && plan.expires_ms > now;
}

export const journalEmpty = { snapshot: null, livePattern: null, transitMs: null, chartLatency: null, items: [], loading: false, error: "", transport: "connecting",
  loadingMore: false, moreError: "", nextBefore: null };
const newestFirst = (a, b) => b.decision_ms - a.decision_ms || a.id.localeCompare(b.id);
function mergePlans(current, incoming) {
  const byId = new Map(current.map(item => [item.id, item]));
  for (const item of incoming) byId.set(item.id, item);
  return [...byId.values()].sort(newestFirst);
}

// Both timeframes and all panes for an index consume one journal connection.
export function createJournal(symbol, { api = journalApi, alert = () => {}, claim = claimAlert } = {}) {
  let state = journalEmpty, generation = 0, stream, controller, timer;
  let refreshing = false, repeat = false, paged = false, connectedAt = Infinity, patternRevision = 0;
  const listeners = new Set();
  const alertListeners = new Set();
  const commitDelays = [];
  const istDay = ms => Math.floor((ms + 330 * 60000) / 86400000);
  let sampleDay = null, lastClose = 0, visibleSince = Infinity;
  const onVisibility = () => { visibleSince = document.hidden ? Infinity : Date.now(); };
  const publish = patch => {
    state = { ...state, ...patch };
    listeners.forEach(listener => listener());
  };
  const verify = page => {
    if (page?.symbol !== symbol || !validMs(page.as_of_ms) || !Array.isArray(page.items) ||
        !page.items.every(item => validPlan(item, symbol))) throw new Error("Invalid option signal journal");
    return page;
  };
  const cursor = page => page.has_more && validMs(page.next_before) ? page.next_before : null;
  // This estimates server send to browser receipt. Separate machine clocks can disagree.
  const transit = message => {
    const received = Date.now();
    return validMs(message.sent_ms) && message.sent_ms <= received ? received - message.sent_ms : null;
  };
  function latest(page, initialRevision = patternRevision, streamTiming = {}) {
    verify(page);
    if (state.snapshot && page.as_of_ms < state.snapshot.as_of_ms) return;
    const day = istDay(page.as_of_ms);
    if (sampleDay !== day) {
      sampleDay = day;
      lastClose = 0;
      commitDelays.length = 0;
    }
    publish({ snapshot: page, items: mergePlans(state.items, page.items), loading: false, error: "", ...streamTiming,
      ...(!commitDelays.length && { chartLatency: null }),
      ...(initialRevision === patternRevision ? { livePattern: page.live_pattern || null } : {}),
      nextBefore: paged ? state.nextBefore : cursor(page) });
  }
  // Called after React commits the selected journal snapshot to a chart pane.
  // All panes for this symbol share this watermark and rolling sample.
  function chartCommitted(page) {
    if (!page || page !== state.snapshot || document.hidden || state.transport !== "open") return;
    const close = page.observed_through_ms, decision = page.updated_ms, now = Date.now();
    if (!validMs(close) || !validMs(decision) || close <= lastClose || close < Math.max(connectedAt, visibleSince) ||
        close > decision || decision > page.as_of_ms || page.as_of_ms > now ||
        istDay(close) !== sampleDay || istDay(now) !== sampleDay || page.status === "outside_session") return;
    lastClose = close;
    if (commitDelays.length === 256) commitDelays.shift();
    commitDelays.push(now - close);
    const sorted = [...commitDelays].sort((a, b) => a - b);
    publish({ chartLatency: { samples: sorted.length, p95Ms: sorted[Math.ceil(.95 * sorted.length) - 1] } });
  }
  async function refresh() {
    if (refreshing) { repeat = true; return; }
    refreshing = true;
    const active = generation;
    try {
      do {
        repeat = false;
        const initialRevision = patternRevision;
        const page = await api.page(symbol, null, controller.signal);
        if (active !== generation) return;
        latest(page, initialRevision);
      } while (repeat);
    } catch {
      if (active === generation) publish({ loading: false, error: "Journal refresh unavailable." });
    } finally { if (active === generation) refreshing = false; }
  }
  async function loadMore() {
    const before = state.nextBefore;
    if (!before || state.loadingMore || !listeners.size) return;
    const active = generation;
    publish({ loadingMore: true, moreError: "" });
    try {
      const page = verify(await api.page(symbol, before, controller.signal));
      if (active !== generation) return;
      if (page.items.some(item => item.decision_ms >= before) || (page.has_more && !(cursor(page) && cursor(page) < before))) {
        throw new Error("Invalid journal page boundary");
      }
      paged = true;
      // A recent SSE snapshot carries fresher lifecycle changes than an overlapping older page.
      publish({ items: mergePlans(page.items, state.items), nextBefore: cursor(page), loadingMore: false });
    } catch {
      if (active === generation) publish({ loadingMore: false, moreError: "Earlier plans could not be loaded." });
    }
  }
  function start() {
    const active = ++generation;
    controller = new AbortController(); connectedAt = Infinity; paged = false; refreshing = false; repeat = false;
    onVisibility();
    document.addEventListener("visibilitychange", onVisibility);
    publish({ ...journalEmpty, loading: true });
    refresh();
    try {
      stream = api.stream(symbol);
      stream.onopen = () => {
        if (active !== generation) return;
        const reconnecting = state.transport === "reconnecting";
        connectedAt = Date.now(); publish({ transport: "open" });
        if (reconnecting) refresh();
      };
      stream.onerror = () => {
        if (active === generation) { connectedAt = Infinity; ++patternRevision; publish({ transport: "reconnecting", livePattern: null, transitMs: null }); }
      };
      stream.addEventListener("journal", event => {
        if (active !== generation) return;
        try {
          const page = JSON.parse(event.data);
          if (page.symbol !== symbol) return;
          const timing = { transitMs: transit(page) };
          if (page.refresh === true) { publish(timing); refresh(); } else latest(page, patternRevision, timing);
        } catch { publish({ error: "Journal update unavailable." }); }
      });
      stream.addEventListener("pattern", event => {
        if (active !== generation) return;
        try {
          const message = JSON.parse(event.data);
          if (message.symbol !== symbol) return;
          ++patternRevision;
          publish({ livePattern: message.live_pattern || null, transitMs: transit(message) });
        } catch { ++patternRevision; publish({ livePattern: null }); }
      });
      stream.addEventListener("opportunity", async event => {
        if (active !== generation) return;
        try {
          const plan = JSON.parse(event.data);
          if (validPlan(plan, symbol) && validMs(plan.sent_ms)) publish({ transitMs: transit(plan) });
          if (alertListeners.size && liveOpportunity(plan, symbol, connectedAt, Date.now()) && await claim(plan.id) &&
              alertListeners.size && active === generation && liveOpportunity(plan, symbol, connectedAt, Date.now())) alert(plan);
        } catch { /* Only a validated, unexpired live event may alert. */ }
      });
    } catch { publish({ transport: "reconnecting" }); }
    timer = setInterval(() => { if (!document.hidden && (state.transport !== "open" || state.error)) refresh(); }, 15000);
  }
  function subscribe(listener, passive = false) {
    listeners.add(listener);
    if (!passive) alertListeners.add(listener);
    if (listeners.size === 1) start();
    return () => {
      listeners.delete(listener);
      alertListeners.delete(listener);
      if (!listeners.size) {
        ++generation; stream?.close(); stream = null; controller.abort(); clearInterval(timer); state = journalEmpty;
        document.removeEventListener("visibilitychange", onVisibility);
        commitDelays.length = 0; lastClose = 0; sampleDay = null;
      }
    };
  }
  return { getSnapshot: () => state, loadMore, chartCommitted, subscribe,
    // A contract-only viewer shares data but never activates index alerts.
    observe: listener => subscribe(listener, true) };
}
