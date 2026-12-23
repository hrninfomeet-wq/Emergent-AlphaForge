import { useState } from "react";
import { liveChartUrl, liveJournalUrl, matchesAstra, useAstraLive, useAstraPreferences } from "../../lib/astraLive";
import { observationSource } from "../../lib/astraVariants";
import { journalTime } from "../../lib/s5JournalTime";
import { reasonText } from "../../lib/s5Observation";
import { s5Window } from "./S5Observations";
import { priceText, readable } from "./chartPresentation";

const price = n => Number.isFinite(n) && n > 0;
const stamp = ms => journalTime(ms, true);
const stage = e => e.kind !== "signal" ? readable(e.kind) + " " + e.side
  : (e.arbitration === "SIDE_CONFLICT" ? "Conflict " : "BUY ") + e.side;
export const optionMatches = (event, contract) => event.instrument_key === contract.instrument_key &&
  event.expiry === contract.expiry && event.side === contract.option_type && event.strike === contract.strike;

// useAstraLive validates scope, event shape, unique IDs, dates and venue on receipt.
// Project only the decision's own observation. An adjacent candle, a new quote or a
// matching strike in a different expiry cannot establish the original chart point.
export function liveView(data, subject, scope, bars, now, prefs) {
  const blank = message => ({ signals: [], message });
  if (!subject || !scope) return blank("Waiting for a chart time.");
  if (!data || data.symbol !== scope.symbol || data.symbol !== subject.symbol || data.session !== scope.session)
    return blank("Waiting for this session.");
  if (data.status !== "ENABLED") return blank("Live observations disabled.");
  if (subject.option && data.expiry && subject.expiry !== data.expiry)
    return blank("Outside the recorded current expiry.");
  const cutoff = Math.min(now, scope.as_of_ms ?? now);
  const step = subject.timeframe === "5m" ? 300000 : 60000;
  const signals = [], times = new Set(bars.map(b => b.time));
  let missing = false;
  for (const event of data.events) {
    if (event.decision_ms > cutoff || !matchesAstra(event, prefs) ||
        (subject.option && !optionMatches(event, subject))) continue;
    const time = Math.floor(event.decision_ms / step) * step / 1000;
    const value = subject.option ? event.premium : event.spot;
    if (!times.has(time) || !price(value)) { missing = true; continue; }
    signals.push({ event, time, price: value });
  }
  signals.sort((a, b) => a.event.decision_ms - b.event.decision_ms);
  return { signals, through: Math.min(data.as_of_ms, cutoff), message: missing
    ? "Some receipts lack a matching candle or price." : signals.length ? "" : "No matching observations." };
}

export function useLiveOverlay(subject, bars, now, replay, historyCandle) {
  const [enabled, setEnabled] = useState(false);
  const [selected, select] = useState(null);
  const [hovered, hover] = useState(null);
  const [prefs] = useAstraPreferences();
  const scope = enabled && s5Window(subject, now, replay, historyCandle);
  const expired = scope && subject.option && subject.expiry < scope.session;
  const { data, loading, error, refresh } = useAstraLive(scope || {}, !!scope && !expired);
  const view = expired ? { signals: [], message: "Option expired before this session." }
    : liveView(data, subject, scope, bars, now, prefs);
  const focus = hovered ?? selected;
  const choices = Array.isArray(focus) && view.signals.filter(row => focus.includes(row.event.id));
  const detail = view.signals.find(row => row.event.id === focus)?.event;
  const toggle = value => { setEnabled(value); select(null); hover(null); };
  return { ...view, enabled, toggle, select, hover, detail, choices, selected, loading, error, refresh,
    option: subject?.option, session: scope?.session, historical: !!scope?.as_of_ms };
}

export function LiveReceipt({ event, option }) {
  const e = event;
  const evidence = Object.entries(e.details || {}).filter(([, value]) => Number.isFinite(value) ||
    typeof value === "boolean" || typeof value === "string");
  return <div className="flex w-full flex-wrap items-center gap-x-3 gap-y-1 border-t border-slate-500/30 pt-2 text-xs">
    <strong>{e.strategy} · {stage(e)} · {observationSource(e)}</strong>
    <span>{e.symbol} · {e.strike} {e.side} · {e.expiry} · {stamp(e.decision_ms)} IST</span>
    {price(e.spot) && <span>Spot {priceText(e.spot)} pts</span>}
    {price(e.premium) && <span>Premium ₹{priceText(e.premium)}</span>}
    {price(e.stop) && <span>Stop ₹{priceText(e.stop)}</span>}
    {price(e.target) && <span>Target ₹{priceText(e.target)}</span>}
    {e.regime && <span>Regime {readable(e.regime)}</span>}
    <span>{reasonText(e.reason)}</span>
    {e.arbitration && <span>Decision · {reasonText(e.arbitration)}</span>}
    <a href={liveJournalUrl(e)} className="rounded border px-2 py-1">Open signal journal</a>
    <a href={liveChartUrl(e, option ? "spot" : "option")} className="rounded border px-2 py-1">
      {option ? "Open index chart" : "Open option chart"}
    </a>
    <details className="max-w-full break-all"><summary className="cursor-pointer">Evidence</summary>
      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1">
        <code>{e.id}</code><span>{e.contract_key}</span>
        {evidence.map(([name, value]) => <span key={name}>{readable(name)} {name.endsWith("_ms")
          ? stamp(value) + " IST" : String(value)}</span>)}
      </div>
    </details>
  </div>;
}

export function AstraLiveStatus({ layer }) {
  const { signals, loading, error, detail, choices, select, selected, through, historical } = layer;
  return <section aria-label="ASTRA Live observations"
    className="flex flex-wrap items-center gap-x-3 gap-y-2 border-y border-slate-500/30 px-3 py-2 text-xs">
    <strong>ASTRA Live · {historical ? "Historical cursor" : "Observation only"}</strong>
    <span role="status">{layer.session} {through && "· As of " + stamp(through) + " IST"}{" "}
      {error ? "Refresh unavailable. Check the receipt time." : loading && !through ? "Checking observations…" : layer.message}
    </span>
    {error && <button type="button" className="rounded border px-2 py-1" onClick={() => layer.refresh()}>Retry</button>}
    {!!signals.length && <select aria-label="Inspect ASTRA Live signal"
      className="max-w-full rounded border bg-background px-2 py-1"
      value={signals.some(row => row.event.id === selected) ? selected : ""} onChange={e => select(e.target.value || null)}>
      <option value="">Inspect {signals.length} {signals.length === 1 ? "receipt" : "receipts"}</option>
      {signals.map(({ event: e }) => <option key={e.id} value={e.id}>
        {stamp(e.decision_ms)} · {e.strategy} · {e.strike} · {stage(e)} · {observationSource(e)}
      </option>)}
    </select>}
    <a className="underline underline-offset-2" href="/journal?lane=astra">Filters and alerts</a>
    {choices?.length > 1 && <span>Shared point {choices.map(({ event: e }) =>
      <button key={e.id} type="button" className="ml-1 rounded border px-2 py-1" onClick={() => select(e.id)}>
        {e.strategy} · {e.strike} · {stage(e)} · {observationSource(e)}
      </button>)}</span>}
    {detail && <LiveReceipt event={detail} option={layer.option} />}
  </section>;
}
