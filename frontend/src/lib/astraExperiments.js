import { useEffect, useState } from "react";
import { apiClient } from "./api";
import { journalDay, validMs } from "./s5JournalTime";
import { validSessionDate, validVenueKey } from "./s5Observation";

const feeds = new Map();
const period = 60000;
const text = s => typeof s === "string" && !!s.trim();
const positive = price => Number.isFinite(price) && price > 0;

// A separate registry, independent of live strategy selection, votes and alerts.
export function experimentSnapshot(data, { symbol, session }, now) {
  if (!data || data.symbol !== symbol || data.session !== session ||
      !["NIFTY", "SENSEX"].includes(symbol) || !validSessionDate(session)) return null;
  if (data.status === "DISABLED") return { rules: [], events: [] };
  if (data.status !== "ENABLED" || data.observation_only === false || journalDay(data.as_of_ms) !== session ||
      data.as_of_ms > now || !Array.isArray(data.events) || !Array.isArray(data.rules)) return null;
  const rules = new Map();
  for (const rule of data.rules) {
    if (!text(rule?.id) || !text(rule.label) || rules.has(rule.id) ||
        (rule.interval_minutes != null && ![1, 5].includes(rule.interval_minutes))) return null;
    rules.set(rule.id, rule);
  }
  const events = [], seen = new Set();
  for (const e of data.events) {
    if (!rules.has(e?.rule_id)) continue;
    const rule = rules.get(e.rule_id);
    const interval = e.interval_minutes ?? rule.interval_minutes ?? 5;
    const cutoff = e.evidence_cutoff_ms ?? e.decision_ms;
    const close = Math.floor((cutoff - 10000) / period) * period;
    if (!text(e.id) || seen.has(e.id) || e.symbol !== symbol || e.session !== session || e.observation_only === false ||
        (rule.interval_minutes != null && rule.interval_minutes !== interval) ||
        !["CE", "PE"].includes(e.side) || !validVenueKey(symbol, e.instrument_key) ||
        !validSessionDate(e.expiry) || e.expiry < session ||
        (e.contract_key != null && e.contract_key !== e.instrument_key + "|" + e.expiry) ||
        ![e.strike, e.spot, e.premium, e.entry, e.stop].every(positive) || e.stop >= e.entry ||
        (e.target != null && (!positive(e.target) || e.target <= e.entry)) || !text(e.reason) ||
        ![1, 5].includes(interval) || journalDay(cutoff) !== session || close % (interval * period) !== 0 ||
        journalDay(e.decision_ms) !== session || cutoff > e.decision_ms ||
        e.decision_ms > data.as_of_ms || !validMs(e.valid_until_ms) || e.valid_until_ms <= e.decision_ms) return null;
    seen.add(e.id);
    events.push({ ...e, interval_minutes: interval, label: rule.label, close });
  }
  return { rules: data.rules, events: events.sort((a, b) => b.decision_ms - a.decision_ms), asOf: data.as_of_ms };
}

// Both charts, and additional Classic tiles, share one read per index and day.
function subscribe(key, receive) {
  let feed = feeds.get(key);
  if (!feed) {
    const params = JSON.parse(key);
    const controller = new AbortController();
    let busy = false, timer;
    feed = { state: { key }, listeners: new Set() };
    const refresh = async () => {
      if (busy || controller.signal.aborted || document.hidden || journalDay(Date.now()) !== params.session) return;
      clearTimeout(timer);
      busy = true;
      try {
        const { data } = await apiClient.get("/option-engine/lab/experiments", {
          params, signal: controller.signal, timeout: 8000,
        });
        if (controller.signal.aborted) return;
        const snapshot = experimentSnapshot(data, params, Date.now());
        if (!snapshot || snapshot.asOf < feed.state.asOf) throw Error("Invalid experiment response");
        feed.state = { ...snapshot, key };
      } catch {
        if (controller.signal.aborted) return;
        feed.state = { key, rules: feed.state.rules, events: [], error: true };
      } finally {
        busy = false;
      }
      feed.listeners.forEach(listener => listener(feed.state));
      // Align reads with the shortest registered rule and allow publication
      // through close + 20s. The inactive registry needs only an occasional check.
      const interval = feed.state.rules?.some(rule => rule.interval_minutes === 1) ? period : 5 * period;
      const phase = (Date.now() - 11000) % interval;
      const next = phase < 10000 ? 4000 : interval - phase;
      timer = setTimeout(refresh, feed.state.error ? 15000 : !feed.state.rules?.length ? 60000 : next);
    };
    feed.close = () => {
      controller.abort();
      clearTimeout(timer);
      window.removeEventListener("online", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
    feeds.set(key, feed);
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("online", refresh);
    refresh();
  }
  feed.listeners.add(receive);
  receive(feed.state);
  return () => {
    feed.listeners.delete(receive);
    if (!feed.listeners.size) { feed.close(); feeds.delete(key); }
  };
}

export function useExperimentFeed(subject, now) {
  const symbol = subject?.symbol, session = journalDay(now);
  const key = ["NIFTY", "SENSEX"].includes(symbol) && ["1m", "5m"].includes(subject.timeframe) &&
    session && (!subject.option || subject.expiry >= session) ? JSON.stringify({ symbol, session }) : null;
  const [state, setState] = useState(null);
  useEffect(() => key ? subscribe(key, setState) : undefined, [key]);
  return key && state?.key === key ? state : null;
}

export function testSignals(feed, subject, bars, now, hidden) {
  if (!feed?.events?.length || !subject) return [];
  const times = new Set(bars.map(bar => bar.time));
  const signals = [];
  for (const event of feed.events) {
    if (hidden.includes(event.rule_id) || event.decision_ms > now ||
        event.symbol !== subject.symbol || event.session !== journalDay(now)) continue;
    if (subject.option && (event.instrument_key !== subject.instrument_key || event.expiry !== subject.expiry ||
        event.strike !== subject.strike || event.side !== subject.option_type)) continue;
    // A later publication belongs to its original signal candle. On a 5m
    // chart a 1m trigger can fall inside the still-forming aggregate.
    const step = subject.timeframe === "5m" ? 300 : 60;
    const time = Math.floor((event.close - 1) / (step * 1000)) * step;
    if (times.has(time)) signals.push({ event, time, expired: now >= event.valid_until_ms });
  }
  return signals;
}
