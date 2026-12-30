import { observationSource } from "../../lib/astraVariants";
import { bidBlock, conflict, decisionBlock, decisionKey, fresh, hasGap } from "../../lib/astraDecision";
import { journalDay, journalSymbol, journalTime, validMs } from "../../lib/s5JournalTime";
import { optionMatches } from "./AstraLiveOverlay";
import { liveModel, planFor } from "./astraInspection";
import { priceText } from "./chartPresentation";
import "./pairedSignalBar.css";

const MINUTE = 60000;
const premiumTargets = { S1: 1, S2: 1, S3: 1, S4: 2, S5: 0, S6: 0 };
const minute = ms => Math.floor(ms / MINUTE);
const stamp = ms => journalTime(ms, true) + " IST";
const money = value => "₹" + priceText(value);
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
  if (layer.signals.some(({ event: other }) => other.chartOnly && other.kind === "invalidated" &&
      sameLane(e, other) && other.contract_key === e.contract_key &&
      other.decision_ms >= e.decision_ms && other.decision_ms <= now)) return false;
  const decision = layer.decisions?.find(d => sameLane(d, e));
  if (!decision || decision.decision_ms > now) return false;
  return elapsed < 5 ? decision.reason === "ARMED" && decision.decision_ms === e.decision_ms
    : decision.reason === "WAIT_SNAPBACK" && minute(decision.decision_ms) === start + 5;
}

function observation(layer, event, option, now) {
  const veto = decisionBlock(event, layer, now);
  if (veto) return { message: veto };
  if (!matches(event, option)) return { message: option ? "Different contract pinned" : "Select an option", chain: true };
  const plan = planFor(event);
  if (!plan?.tick_paise || !plan.stop || !plan.trail.trim() ||
      plan.targets.length !== premiumTargets[event.strategy] ||
      (event.strategy === "S6" && !(Number.isFinite(plan.spot_target) && plan.spot_target > 0)))
    return { message: "Levels unavailable" };
  const update = layer.updates?.get(event.id);
  const bidIssue = bidBlock(update, now, layer.tickTracking);
  if (bidIssue) return { message: bidIssue };
  return { model: liveModel(event, true, update), touched: update.events.filter(m => m.kind === "target").length };
}

function summary(layer, option, now) {
  if (!layer?.enabled) return { message: "ASTRA Live off" };
  const rows = layer.signals.filter(({ event: e }) => e.decision_ms <= now && e.session === layer.session);
  const observations = rows.filter(row => row.event.kind === "signal");
  const master = layer.master?.observation_only && layer.master;
  const latest = observations.find(row => row.event.id === master?.signal_id)?.event ?? observations.at(-1)?.event;
  // A disputed newest observation must not promote an older plan. A newer,
  // unrelated observation and any valid Watch remain independently usable.
  const disputed = layer.rejectedAt >= (latest?.decision_ms ?? 0);
  const event = disputed ? null : latest;
  if (layer.error) return { event, message: "Refresh unavailable" };
  if (!validMs(layer.through)) return { message: layer.loading ? "Checking observations…" : layer.message || "Waiting for data" };
  if (!fresh(layer.through, now, 15000) || journalDay(now) !== layer.session) return { event, message: "Observations delayed" };
  if (!Array.isArray(layer.allEvents)) return { event, message: "Receipt history unavailable" };
  // Keep one provisional chip beside any verified plan. Early price evidence
  // takes priority over previews, but never enters the plan or alert path.
  const watch = rows.findLast(({ event: e }) => e.chartOnly && e.kind === "early" && e.valid_until_ms > now)?.event
    || rows.findLast(({ event: e }) => (e.chartOnly && e.kind === "watch") ||
      (activeArm(e, layer, now) && !hasGap(e, layer.gaps, now)))?.event;
  if (disputed) return { watch, message: layer.message };
  if (master?.signal_id && event?.id !== master.signal_id)
    return { watch, message: "Master observation outside view" };
  if (master && !master.signal_id && event && minute(event.decision_ms) === minute(layer.through)) {
    return { event, watch, message: master.reason === "SIDE_CONFLICT" ? "Side conflict" : "Waiting for verified inputs" };
  }
  if (!event) return { watch, message: watch ? "" : layer.message || "No signal observed" };
  const result = observation(layer, event, option, now);
  // Match the alert's Strict preference only when both visible receipts
  // independently qualify. Never rescue a rejected latest observation.
  if (!master?.signal_id && result.model && event.mode === "local_ws_v1" && !event.variant) {
    const key = decisionKey(event);
    const strict = rows.find(({ event: e }) => e.kind === "signal" && e.mode === "strict" && decisionKey(e) === key)?.event;
    if (strict) {
      const preferred = observation(layer, strict, option, now);
      if (preferred.model) return { event: strict, watch, ...preferred };
    }
  }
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
  const early = event.kind === "early";
  return <>
    <b>{early ? "1m EARLY" : watch ? "Watch" : "Observed"} · {event.strike} {event.side} · {event.expiry}</b>
    <small>{event.strategy} · {early ? (event.tickCaution ? "Tick caution" : "Experimental")
      : event.chartOnly ? "Tick watch" : observationSource(event)} · {stamp(event.decision_ms)}</small>
  </>;
}

export default function PairedSignalBar({ layer, option, now, historyOnly, replaying, onOpenChain, onShowSignals }) {
  const historical = historyOnly || replaying || layer?.historical;
  const { event, watch, message, chain, model, touched } = historical
    ? { message: replaying ? "Replay · Historical only" : "Historical view · Live levels paused" }
    : summary(layer, option, layer?.clock ?? now);
  const focus = event || watch;
  const context = layer?.master?.regime;
  const path = context && Object.hasOwn(context, "path");
  const regime = !historical && layer?.enabled && !layer.error && fresh(layer.through, now, 15000) &&
    { TREND_UP: "Uptrend", TREND_DOWN: "Downtrend", RANGE: "Range" }[path ? context.path?.state : context?.state];
  return <section className="paired-astra" aria-label="Paired ASTRA observations">
    <div className="paired-astra-brand">
      <b title={regime && path ? "15-minute directional persistence. Descriptive only. No trade vote." : undefined}>
        ASTRA{regime && " · " + regime}
      </b>
      <small>{!historical && layer?.sessionStrategies?.length < 6
        ? (layer.sessionStrategies.length ? layer.sessionStrategies.length + "/6 active · " : "Paused · ") : ""}Observation only</small>
    </div>
    {event && <div className={model ? "paired-astra-receipt" : ""}><Receipt event={event} /></div>}
    {model && <Levels model={model} touched={touched} />}
    {message && <div className="paired-astra-state">
      <b role="status">{message}</b>
      {!historical && layer?.enabled && validMs(layer.through) && <small>As of {stamp(layer.through)}</small>}
    </div>}
    {chain && onOpenChain && <button type="button" onClick={() => onOpenChain()}>Option chain</button>}
    {watch && <button type="button" className="paired-astra-watch" data-stage={watch.kind} onClick={() => layer.select(watch.id)}>
      <Receipt event={watch} watch />
    </button>}
    <div className="paired-astra-actions">
      {focus && <button type="button" onClick={() => layer.select(focus.id)}>Why</button>}
      <a href="/journal?lane=astra">Filters and alerts</a>
      <button type="button" onClick={() => onShowSignals()}>Signals</button>
    </div>
  </section>;
}
