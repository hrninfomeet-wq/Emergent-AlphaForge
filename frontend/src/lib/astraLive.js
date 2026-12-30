import { useCallback, useEffect, useState } from "react";
import { apiClient } from "./api";
import { latencyFrame } from "./astraLatency";
import { chartStreamBase } from "./chartStreamBase";
import { STRATEGIES } from "./astraReplay";
import { validObservationBasis } from "./astraVariants";
import { journalDay } from "./s5JournalTime";
import { validSessionDate, validVenueKey } from "./s5Observation";

const PREF_KEY = "alphaforge.astra.live.v1";
const CHANGED = "alphaforge:astra-live-change";
const symbols = ["NIFTY", "SENSEX"];
const modes = ["strict", "local_ws_v1"];
const kinds = ["signal", "setup", "armed", "invalidated"];
const options = { symbols, kinds, strategies: STRATEGIES, alertStrategies: STRATEGIES };
const selected = (raw, allowed) => Array.isArray(raw)
  ? allowed.filter(value => raw.includes(value)) : [...allowed];

export function preferences(input) {
  const raw = input || {};
  const result = { alerts: raw.alerts === true, sound: raw.sound === true,
    shadowMarkers: raw.shadowMarkers !== false,
    adaptiveMarkers: raw.adaptiveMarkers !== false,
    earlyMarkers: raw.earlyMarkers !== false,
    hiddenTestRules: Array.isArray(raw.hiddenTestRules) ? raw.hiddenTestRules.filter(id => typeof id === "string") : [],
    mode: modes.includes(raw.mode) ? raw.mode : "all",
    direction: ["CE", "PE"].includes(raw.direction) ? raw.direction : "all" };
  for (const [key, allowed] of Object.entries(options)) result[key] = selected(raw[key], allowed);
  return result;
}

let memory;
let memoryOnly = false;
function read() {
  if (memoryOnly) return preferences(memory);
  try { return preferences(JSON.parse(window.localStorage.getItem(PREF_KEY))); }
  catch { return preferences(memory); }
}
export function useAstraPreferences() {
  const [prefs, setPrefs] = useState(read);
  useEffect(() => {
    const refresh = event => {
      if (event.type === CHANGED || !event.key || event.key === PREF_KEY) {
        if (event.type === "storage") memoryOnly = false;
        setPrefs(event.detail || read());
      }
    };
    window.addEventListener(CHANGED, refresh);
    window.addEventListener("storage", refresh);
    return () => {
      window.removeEventListener(CHANGED, refresh);
      window.removeEventListener("storage", refresh);
    };
  }, []);
  const update = useCallback(partial => {
    const current = read();
    memory = preferences({ ...current, ...(typeof partial === "function" ? partial(current) : partial) });
    try { window.localStorage.setItem(PREF_KEY, JSON.stringify(memory)); memoryOnly = false; }
    catch { memoryOnly = true; }
    window.dispatchEvent(new CustomEvent(CHANGED, { detail: memory }));
  }, []);
  return [prefs, update];
}

export function matchesAstra(event, prefs, alert = false) {
  return prefs.symbols.includes(event.symbol) && (prefs.mode === "all" || prefs.mode === event.mode)
    && (prefs.direction === "all" || prefs.direction === event.side)
    && (alert ? prefs.alerts && event.kind === "signal" && prefs.alertStrategies.includes(event.strategy)
      : prefs.strategies.includes(event.strategy) && prefs.kinds.includes(event.kind));
}

export const liveJournalUrl = e => "/journal?" + new URLSearchParams({
  lane: "astra", live: e.id, symbol: e.symbol, session: e.session,
});
export const liveChartUrl = (e, view) => "/charts?" + new URLSearchParams({
  astra: e.id, symbol: e.symbol, session: e.session, view, as_of_ms: String(e.decision_ms),
});

const price = n => Number.isFinite(n) && n > 0;
export function validLive(data, { symbol, session, as_of_ms }) {
  if (!data || data.symbol !== symbol || data.session !== session || !symbols.includes(symbol)
      || !validSessionDate(session)) return false;
  if (data.status === "DISABLED") return true;
  if (data.status !== "ENABLED" || journalDay(data.as_of_ms) !== session ||
      (as_of_ms != null && data.as_of_ms > as_of_ms) ||
      (data.expiry != null && (!validSessionDate(data.expiry) || data.expiry < session)) ||
      !Array.isArray(data.events) || !Array.isArray(data.decisions)) return false;
  const scoped = e => STRATEGIES.includes(e?.strategy)
    && (e.symbol === undefined || e.symbol === symbol)
    && validObservationBasis(e.mode, symbol, e.strategy, e.variant)
    && typeof e.reason === "string" && e.reason.length > 0
    && journalDay(e.decision_ms) === session && e.decision_ms <= data.as_of_ms;
  const ids = new Set();
  return data.decisions.every(scoped) && data.events.every(e => {
    if (!scoped(e) || e.session !== session || e.symbol !== symbol || !kinds.includes(e.kind)
        || typeof e.id !== "string" || !e.id || ids.has(e.id)
        || (e.kind === "signal" ? e.signal_id !== e.id : e.signal_id != null)
        || !["CE", "PE"].includes(e.side) || !price(e.strike) || !validVenueKey(symbol,e.instrument_key)
        || !data.expiry || e.expiry !== data.expiry || e.contract_key !== e.instrument_key + "|" + e.expiry
        || [e.spot,e.premium,e.stop,e.target].some(n => n != null && !price(n))) return false;
    ids.add(e.id);
    return true;
  });
}

// One shared, read-only request per index/session/cursor for all tiles, journal and alerts.
const feeds = new Map();
const empty = { data: null, loading: false, error: "" };
const tickMap = rows => rows && typeof rows === "object" && !Array.isArray(rows);

// Quotes can only change chart evidence. A commit notice requests a verified
// journal refresh, never a signal manufactured from a price or SSE payload.
function bidChannel(params, current, feed) {
  let source, pending, timer, frame, delayed = false;
  const viewers = new Set();
  const notify = () => viewers.forEach(viewer => viewer({ ...feed.state, tickFrame: frame, tickDelayed: delayed }));
  const close = () => {
    source?.close();
    clearTimeout(timer);
    source = pending = timer = null;
  };
  const offline = () => {
    if (!source) return;
    close();
    delayed = true;
    notify();
  };
  const sync = () => {
    const { data } = feed.state;
    if (!viewers.size || !current() || data?.status !== "ENABLED" || !tickMap(data.tick_updates) ||
        !(data.watch_stream || data.events.some(e => e.kind === "signal" && data.tick_updates[e.id]?.active !== false))) {
      close();
      frame = null;
      delayed = false;
      return;
    }
    if (frame?.as_of_ms <= data.as_of_ms) frame = null;
    if (source || feed.state.error) return;
    if (typeof EventSource !== "function" || !navigator.onLine) {
      delayed = true;
      return;
    }
    try {
      source = new EventSource(`${chartStreamBase}/option-engine/lab/tick-stream?${new URLSearchParams(params)}`);
    } catch {
      delayed = true;
      return;
    }
    const channel = source;
    channel.onopen = () => {
      if (source !== channel || !delayed) return;
      delayed = false;
      notify();
    };
    channel.onerror = () => {
      if (source !== channel) return;
      // EventSource retries temporary disconnects itself. A closed channel
      // can be recreated on the next ordinary HTTP read, without a retry loop.
      if (channel.readyState === 2) close();
      delayed = true;
      notify();
    };
    channel.onmessage = message => {
      if (source !== channel || !current()) return;
      let value;
      try { value = JSON.parse(message.data); } catch { return; }
      if (value?.symbol !== params.symbol || value.session !== params.session ||
          journalDay(value.as_of_ms) !== params.session || value.as_of_ms > Date.now() ||
          value.as_of_ms <= Math.max(feed.state.data.as_of_ms, frame?.as_of_ms || 0, pending?.as_of_ms || 0) ||
          !tickMap(value.tick_updates)) return;
      if (Number.isSafeInteger(value.receipt_ms) && value.receipt_ms > feed.state.data.as_of_ms
          && value.receipt_ms <= value.as_of_ms) feed.committed(value.receipt_ms);
      if (!frame && !pending && !delayed && !Object.keys(value.tick_updates).length
          && !Array.isArray(value.watch_events)) return;
      // Full snapshots contain all intervening touches. Repaint once per
      // burst and let a newer HTTP snapshot win if it finished in the meantime.
      const arrival = Date.now();
      pending = value;
      delayed = false;
      if (!timer) timer = setTimeout(() => {
        timer = null;
        if (!current()) { close(); return; }
        if (pending.as_of_ms > feed.state.data.as_of_ms) frame = pending;
        pending = null;
        notify();
      }, Array.isArray(value.watch_events) && value.watch_events.length ? 30 : 150);
      latencyFrame(value, arrival);
    };
  };
  return { viewers, notify, sync, close, offline };
}

function listen(key, receive, ticks) {
  let feed = feeds.get(key);
  if (!feed) {
    const params = JSON.parse(key);
    const current = () => params.as_of_ms == null && params.session === journalDay(Date.now());
    const controller = new AbortController();
    let timer, busy = false, failures = 0, receipt = 0;
    feed = { state: empty, listeners: new Set() };
    const bids = bidChannel(params, current, feed);
    feed.bids = bids;
    const publish = state => {
      feed.state = state;
      bids.sync();
      bids.notify();
      feed.listeners.forEach(listener => listener(state));
    };
    const refresh = async () => {
      if (busy || controller.signal.aborted) return;
      clearTimeout(timer);
      busy = true;
      if (!feed.state.data) publish({ ...empty, loading: true });
      try {
        const { data } = await apiClient.get("/option-engine/lab/signals", {
          params, signal: controller.signal, timeout: 8000,
        });
        if (controller.signal.aborted) return;
        if (!validLive(data, params) || (data.status === "ENABLED" && data.as_of_ms < feed.state.data?.as_of_ms))
          throw new Error("Invalid scope");
        failures = 0;
        const arrival = Date.now();
        publish({ data, loading: false, error: "" });
        if (current() && bids.viewers.size) latencyFrame(data, arrival);
      } catch {
        if (controller.signal.aborted) return;
        failures++;
        publish({ ...feed.state, loading: false, error: "Live observations unavailable. Last verified data may be stale." });
      } finally {
        busy = false;
        if (!controller.signal.aborted && current()) {
          const delay = failures ? Math.min(30000, 2000 * 2 ** failures) :
            feed.state.data?.status === "DISABLED" ? 60000 : document.hidden ? 20000 : 5000;
          timer = setTimeout(refresh, !failures && receipt > feed.state.data?.as_of_ms ? 100 : delay);
        }
      }
    };
    const resume = () => { if (!document.hidden && (current() || failures)) refresh(); };
    feed.refresh = refresh;
    feed.committed = stamp => {
      if (stamp <= receipt) return;
      receipt = stamp;
      refresh();
    };
    feed.stop = () => {
      controller.abort();
      clearTimeout(timer);
      bids.close();
      window.removeEventListener("offline", bids.offline);
      window.removeEventListener("online", resume);
      document.removeEventListener("visibilitychange", resume);
    };
    feeds.set(key, feed);
    window.addEventListener("offline", bids.offline);
    window.addEventListener("online", resume);
    document.addEventListener("visibilitychange", resume);
    refresh();
  }
  const listeners = ticks ? feed.bids.viewers : feed.listeners;
  listeners.add(receive);
  if (ticks) {
    feed.bids.sync();
    feed.bids.notify();
  } else receive(feed.state);
  return () => {
    listeners.delete(receive);
    if (!feed.listeners.size && !feed.bids.viewers.size) { feed.stop(); feeds.delete(key); }
    else if (ticks) feed.bids.sync();
  };
}

export function useAstraLive({ symbol, session, as_of_ms } = {}, enabled = false, ticks = false) {
  const key = enabled && symbols.includes(symbol) && validSessionDate(session)
    && (as_of_ms == null || journalDay(as_of_ms) === session)
    ? JSON.stringify({ symbol, session, as_of_ms: as_of_ms ?? undefined }) : null;
  const [value, setValue] = useState(null);
  useEffect(() => key ? listen(key, state => setValue({ ...state, key }), ticks) : undefined, [key, ticks]);
  const refresh = useCallback(() => feeds.get(key)?.refresh(), [key]);
  return { ...(value?.key === key ? value : { ...empty, loading: Boolean(key) }), refresh };
}
