import { observationSource } from "../../lib/astraVariants";
import { journalDay, journalSymbol, journalTime, validMs } from "../../lib/s5JournalTime";
import { optionMatches } from "./AstraLiveOverlay";
import { liveModel, planFor } from "./astraInspection";
import { priceText } from "./chartPresentation";
import "./pairedSignalBar.css";

const MINUTE = 60000;
const premiumTargets = { S1: 1, S2: 1, S3: 1, S4: 2, S5: 0, S6: 0 };
const minute = ms => Math.floor(ms / MINUTE);
const fresh = (ms, now, age) => validMs(ms) && ms <= now && now - ms <= age;
const stamp = ms => journalTime(ms, true) + " IST";
const money = value => "₹" + priceText(value);
const conflict = e => e.reason === "SIDE_CONFLICT" || e.arbitration === "SIDE_CONFLICT";
const sameLane = (a, b) => a.mode === b.mode && a.strategy === b.strategy && a.variant === b.variant;
const matches = (e, option) => option?.kind === "option" && optionMatches(e, option) &&
  journalSymbol({ kind: "index", instrument_key: option.underlying_key }, "1m") === e.symbol;

// The S6 observer checks an arm on the next two five-minute cuts. A pin or a
// warmup is never an arm. Hidden receipts can veto a Watch, never introduce one.
function activeArm(e, layer, now) {
  if (e.kind !== "armed" || e.strategy !== "S6" || e.reason !== "ARMED" || conflict(e)) return false;
  const start = minute(e.decision_ms), elapsed = minute(now) - start;
  const local = (start + 330) % 1440;
  if (local % 5 || local < 585 || local >= 855 || elapsed < 0 || elapsed >= 10) return false;
  const next = local + (elapsed < 5 ? 5 : 10);
  // The live observer has no midday override and stops accepting S6 at 14:15.
  if (next >= 855 || (next >= 720 && next < 810)) return false;
  if (layer.allEvents.some(other => sameLane(e, other) && other.id !== e.id &&
      other.decision_ms >= e.decision_ms && other.decision_ms <= now)) return false;
  const decision = layer.decisions?.find(d => sameLane(d, e));
  if (!decision || decision.decision_ms > now) return false;
  return elapsed < 5 ? decision.reason === "ARMED" && decision.decision_ms === e.decision_ms
    : decision.reason === "WAIT_SNAPBACK" && minute(decision.decision_ms) === start + 5;
}

function observation(layer, event, option, now) {
  // Signal IDs are individually verified by useAstraLive. Check unfiltered
  // receipts as well, since the chart may hide an opposing leg or lack a bar.
  const opposing = layer.allEvents.some(e => e.kind === "signal" && e.side !== event.side &&
    e.decision_ms <= now && (minute(e.decision_ms) >= minute(event.decision_ms) ||
      layer.updates?.get(e.id)?.status === "OBSERVING"));
  if (conflict(event) || opposing) return { message: "Side conflict" };
  if (layer.allEvents.some(e => e.kind === "signal" && e.decision_ms > event.decision_ms && e.decision_ms <= now))
    return { message: "Newer observation outside view" };
  if (!matches(event, option)) return { message: option ? "Different contract pinned" : "Select an option", chain: true };
  const plan = planFor(event);
  if (!plan?.tick_paise || !plan.stop || !plan.trail.trim() || event.details?.recovered_history ||
      plan.targets.length !== premiumTargets[event.strategy] ||
      (event.strategy === "S6" && !(Number.isFinite(plan.spot_target) && plan.spot_target > 0)))
    return { message: "Levels unavailable" };
  const update = layer.updates?.get(event.id);
  if (update?.status === "STOP_TOUCHED") return { message: "Stop touched" };
  if (update?.status === "CLOSED") return { message: "Tracking closed" };
  if (update?.status !== "OBSERVING" || !Number.isSafeInteger(update.samples) || update.samples < 1)
    return { message: "No verified bid" };
  if (update.delayed || update.stale || !fresh(update.through_ms, now, MINUTE) ||
      (update.ticks && (!update.active || !fresh(update.quote_ms, now, 5000)))) return { message: "Bid delayed" };
  return { model: liveModel(event, true, update), touched: update.events.filter(m => m.kind === "target").length };
}

function summary(layer, option, now) {
  if (!layer?.enabled) return { message: "ASTRA Live off" };
  const rows = layer.signals.filter(({ event: e }) => e.decision_ms <= now && e.session === layer.session);
  const latest = rows.filter(row => row.event.kind === "signal").at(-1)?.event;
  // A disputed newest observation must not promote an older plan. A newer,
  // unrelated observation and any valid Watch remain independently usable.
  const disputed = layer.rejectedAt >= (latest?.decision_ms ?? 0);
  const event = disputed ? null : latest;
  if (layer.error) return { event, message: "Refresh unavailable" };
  if (!validMs(layer.through)) return { message: layer.loading ? "Checking observations…" : layer.message || "Waiting for data" };
  if (!fresh(layer.through, now, 15000) || journalDay(now) !== layer.session) return { event, message: "Observations delayed" };
  if (!Array.isArray(layer.allEvents)) return { event, message: "Receipt history unavailable" };
  const hasGap = e => Array.isArray(layer.gaps) && layer.gaps.some(g =>
    g?.strategy === e.strategy && g.mode === e.mode && g.decision_ms >= e.decision_ms && g.decision_ms <= now);
  const watch = rows.filter(({ event: e }) => activeArm(e, layer, now) && !hasGap(e)).at(-1)?.event;
  if (disputed) return { watch, message: layer.message };
  if (!event) return { watch, message: watch ? "" : layer.message || "No signal observed" };
  const result = hasGap(event) ? { message: "Observation gap" } : observation(layer, event, option, now);
  return { event, watch, ...result };
}

function Levels({ model, touched }) {
  const remaining = model.targets.slice(touched);
  return <div className="paired-astra-levels">
    <span title={model.basis}>Reference<b>{money(model.entry)}</b></span>
    <span className="paired-astra-stop">{model.trail ? "Trail" : "Stop"}<b>{money(model.trail ?? model.stop)}</b></span>
    {remaining.length ? remaining.map(({ price }, index) =>
      <span key={price}>Target{model.targets.length > 1 ? " " + (touched + index + 1) : ""}<b>{money(price)}</b></span>)
      : model.spotTarget ? <span>Spot target<b>{priceText(model.spotTarget)} pts</b></span>
      : <span title={model.trailRule}>Exit rule<b>Trailing stop</b></span>}
    <span className="paired-astra-time">{model.bids ? "Tick bid" : "Sampled bid"}
      <b>{journalTime(model.bids?.quote_ms ?? model.lastUpdate, true)}</b>
    </span>
  </div>;
}

function Receipt({ event, watch = false }) {
  return <>
    <b>{watch ? "Watch" : "Observed"} · {event.strike} {event.side} · {event.expiry}</b>
    <small>{event.strategy} · {observationSource(event)} · {stamp(event.decision_ms)}</small>
  </>;
}

export default function PairedSignalBar({ layer, option, now, historyOnly, replaying, onOpenChain, onShowSignals }) {
  const historical = historyOnly || replaying || layer?.historical;
  const { event, watch, message, chain, model, touched } = historical
    ? { message: replaying ? "Replay · Historical only" : "Historical view · Live levels paused" }
    : summary(layer, option, layer?.clock ?? now);
  const focus = event || watch;
  return <section className="paired-astra" aria-label="Paired ASTRA observations">
    <div className="paired-astra-brand"><b>ASTRA</b><small>Observation only</small></div>
    {event && <div className={model ? "paired-astra-receipt" : ""}><Receipt event={event} /></div>}
    {model && <Levels model={model} touched={touched} />}
    {message && <div className="paired-astra-state">
      <b role="status">{message}</b>
      {!historical && layer?.enabled && validMs(layer.through) && <small>As of {stamp(layer.through)}</small>}
    </div>}
    {chain && onOpenChain && <button type="button" onClick={() => onOpenChain()}>Option chain</button>}
    {watch && <button type="button" className="paired-astra-watch" onClick={() => layer.select(watch.id)}>
      <Receipt event={watch} watch />
    </button>}
    <div className="paired-astra-actions">
      {focus && <button type="button" onClick={() => layer.select(focus.id)}>Why</button>}
      <a href="/journal?lane=astra">Filters and alerts</a>
      <button type="button" onClick={() => onShowSignals()}>Signals</button>
    </div>
  </section>;
}
