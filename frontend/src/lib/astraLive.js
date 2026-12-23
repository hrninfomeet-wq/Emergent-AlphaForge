import { useCallback, useEffect, useState } from "react";
import { apiClient } from "./api";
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
function listen(key, receive) {
  let feed = feeds.get(key);
  if (!feed) {
    const params = JSON.parse(key);
    const current = () => params.as_of_ms == null && params.session === journalDay(Date.now());
    const controller = new AbortController();
    let timer, busy = false, failures = 0;
    const listeners = new Set();
    const publish = state => {
      feed.state = state;
      listeners.forEach(listener => listener(state));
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
        if (!validLive(data, params)) throw new Error("Invalid scope");
        failures = 0;
        publish({ data, loading: false, error: "" });
      } catch {
        if (controller.signal.aborted) return;
        failures++;
        publish({ ...feed.state, loading: false, error: "Live observations unavailable. Last verified data may be stale." });
      } finally {
        busy = false;
        if (!controller.signal.aborted && current()) {
          const delay = failures ? Math.min(30000, 2000 * 2 ** failures) :
            feed.state.data?.status === "DISABLED" ? 60000 : document.hidden ? 20000 : 5000;
          timer = setTimeout(refresh, delay);
        }
      }
    };
    const resume = () => { if (!document.hidden && (current() || failures)) refresh(); };
    feed = { listeners, state: empty, refresh, stop() {
      controller.abort();
      clearTimeout(timer);
      window.removeEventListener("online", resume);
      document.removeEventListener("visibilitychange", resume);
    } };
    feeds.set(key, feed);
    window.addEventListener("online", resume);
    document.addEventListener("visibilitychange", resume);
    refresh();
  }
  feed.listeners.add(receive);
  receive(feed.state);
  return () => {
    feed.listeners.delete(receive);
    if (!feed.listeners.size) { feed.stop(); feeds.delete(key); }
  };
}

export function useAstraLive({ symbol, session, as_of_ms } = {}, enabled = false) {
  const key = enabled && symbols.includes(symbol) && validSessionDate(session)
    && (as_of_ms == null || journalDay(as_of_ms) === session)
    ? JSON.stringify({ symbol, session, as_of_ms: as_of_ms ?? undefined }) : null;
  const [value, setValue] = useState(null);
  useEffect(() => key ? listen(key, state => setValue({ ...state, key })) : undefined, [key]);
  const refresh = useCallback(() => feeds.get(key)?.refresh(), [key]);
  return { ...(value?.key === key ? value : { ...empty, loading: Boolean(key) }), refresh };
}
