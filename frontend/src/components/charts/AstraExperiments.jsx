import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { testSignals, useExperimentFeed } from "../../lib/astraExperiments";
import { useAstraPreferences } from "../../lib/astraLive";
import { journalTime } from "../../lib/s5JournalTime";
import { priceText } from "./chartPresentation";
import "./astraExperiments.css";

const stamp = ms => journalTime(ms, true).split(".")[0];

// Collapse simultaneous calls by candle and side. The inspector retains each
// rule and exact contract. These IDs never enter ASTRA live or replay state.
function badges(signals) {
  const groups = new Map();
  for (const { time, event, expired } of signals) {
    const key = time + "/" + event.side;
    if (!groups.has(key)) groups.set(key, { time, side: event.side, ids: [], expired: true });
    const group = groups.get(key);
    if (!expired) group.expired = false;
    group.ids.push(event.id);
  }
  return Array.from(groups.values(), ({ time, side, ids, expired }) => ({
    time, id: "astra-test:" + ids[0], ids, badge: "test",
    text: "TEST BUY " + side + (ids.length > 1 ? " +" + (ids.length - 1) : "") + (expired ? " · past" : ""),
    color: expired ? "#97a9bf" : side === "CE" ? "#5eead4" : "#fdba74",
  }));
}

export function useTestCalls(subject, bars, now) {
  const feed = useExperimentFeed(subject, now);
  const [{ hiddenTestRules }, update] = useAstraPreferences();
  const [selected, select] = useState(null);
  const signals = testSignals(feed, subject, bars, now, hiddenTestRules);
  const detail = signals.find(row => row.event.id === selected);
  useEffect(() => {
    if (selected && !detail) select(null);
  }, [selected, detail]);
  if (!feed?.rules?.length) return null;
  const toggle = id => update(prefs => ({ hiddenTestRules: prefs.hiddenTestRules.includes(id)
    ? prefs.hiddenTestRules.filter(rule => rule !== id) : [...prefs.hiddenTestRules, id] }));
  return { rules: feed.rules, error: feed.error, signals, markers: badges(signals),
    detail, select, hidden: hiddenTestRules, toggle };
}

export function TestCallControls({ layer }) {
  return <div className="astra-tests">
    <div className="astra-test-rules">
      {layer.rules.map(rule => <label key={rule.id} className="chart-pattern-switch">
        <input type="checkbox" role="switch" checked={!layer.hidden.includes(rule.id)}
          aria-label={"Show test calls for " + rule.label} onChange={() => layer.toggle(rule.id)} />
        <span aria-hidden="true" className="chart-switch-track" />{rule.label}
        {rule.interval_minutes && <small>{rule.interval_minutes}m</small>}
      </label>)}
      {!!layer.signals.length && <select aria-label="Inspect a test call" value={layer.detail?.event.id || ""}
        onChange={e => layer.select(e.target.value || null)}>
        <option value="">Inspect test calls ({layer.signals.length})</option>
        {layer.signals.map(({ event: e, expired }) => <option key={e.id} value={e.id}>
          {stamp(e.close)} · {e.label} · {e.strike} {e.side}{expired ? " · past" : ""}
        </option>)}
      </select>}
    </div>
    <span role="status">{layer.error ? "Test calls unavailable." : "Experimental markers only. No orders, alerts or ASTRA votes."}</span>
  </div>;
}

export function TestCallDetails({ layer }) {
  const box = useRef(null);
  const { detail: { event: e, time, expired }, select } = layer;
  const choices = layer.signals.filter(row => row.time === time && row.event.side === e.side);
  useEffect(() => {
    const close = ev => {
      if (ev.type === "keydown") {
        if (ev.key !== "Escape" || ev.defaultPrevented) return;
        ev.preventDefault();
      } else if (box.current?.contains(ev.target)) return;
      select(null);
    };
    document.addEventListener("pointerdown", close, true);
    document.addEventListener("keydown", close, true);
    return () => {
      document.removeEventListener("pointerdown", close, true);
      document.removeEventListener("keydown", close, true);
    };
  }, [select]);
  return <aside className="astra-test-card" ref={box} aria-label="Experimental call details">
    <header>
      <strong>TEST BUY {e.side}</strong>
      <span>{expired ? "Past" : "Observation only"} · {e.interval_minutes}m</span>
      <button type="button" aria-label="Close test call" onClick={() => select(null)}><X size={15} /></button>
    </header>
    <b>{e.symbol} {e.strike} {e.side} · {e.expiry}</b>
    {choices.length > 1 ? <select value={e.id} aria-label="Test calls on this candle" onChange={ev => select(ev.target.value)}>
      {choices.map(({ event: item }) => <option key={item.id} value={item.id}>
        {stamp(item.close)} · {item.label} · {item.strike} {item.side}
      </option>)}
    </select> : <span>{e.label}</span>}
    <dl>{[["Entry ref", e.entry], ["Stop", e.stop], ["Target", e.target]].map(([label, price]) =>
      <div key={label}><dt>{label}</dt><dd>{price == null ? "—" : "₹" + priceText(price)}</dd></div>)}</dl>
    <p>{e.reason}</p>
    {e.recovered_warmup === true && <small>Recovered warm-up</small>}
    <small>Close {stamp(e.close)} · Seen {stamp(e.decision_ms)} IST</small>
    <small>Spot {priceText(e.spot)} · Premium ₹{priceText(e.premium)}</small>
  </aside>;
}
