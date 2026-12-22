import { memo } from "react";
import { chance, journalTime, setupLabel, validMs } from "../../lib/optionSignalJournal";
import { amountText, priceText, readable } from "./chartPresentation";

const finite = Number.isFinite;
const price = value => finite(value) && value > 0 ? priceText(value) : "—";
const net = value => finite(value) ? amountText(value) : "—";
const drawdown = value => finite(value) && value >= 0 ? `₹${priceText(value)}` : "—";
const bias = frame => (frame?.status === "ready" && { up: "Up", down: "Down", flat: "Flat" }[frame.bias]) || "Unknown";
const alignment = { aligned: "Aligned", mixed: "Mixed", opposed: "Opposed", unknown: "Unknown" };
const levelNames = { cpr_p: "Daily pivot", cpr_tc: "CPR top", cpr_bc: "CPR bottom", prior_high: "Prior high",
  prior_low: "Prior low", prior_close: "Prior close", swing_high: "1h swing high", swing_low: "1h swing low",
  R1: "R1", S1: "S1", R2: "R2", S2: "S2" };
const label = key => levelNames[key] || readable(key);
const count = value => Number.isInteger(value) && value >= 0 ? value : "—";
const rr = value => finite(value) && value >= 0 ? `${value.toFixed(2)}R` : "—";

function freshness(frame) {
  if (!finite(frame?.age_ms) || frame.age_ms < 0) return "";
  const minutes = Math.floor(frame.age_ms / 60000);
  if (minutes < 1) return "<1m";
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours}h ${minutes % 60}m` : `${Math.floor(hours / 24)}d ${hours % 24}h`;
}

function Frame({ name, frame, levels }) {
  const ready = frame?.status === "ready";
  const age = freshness(frame);
  const provenance = [frame?.source, frame?.reconciliation].filter(value => typeof value === "string" && value).map(readable);
  return <div className="option-journal-frame">
    <strong>{name} · {bias(frame)}</strong>
    {ready ? <>
      <span>{frame.previous_session && "Previous session · "}{frame.session}
        {validMs(frame.end_ms) && ` · Closed ${journalTime(frame.end_ms, true)} IST`}{age && ` · ${age} old at observation`}</span>
      <span>{levels.filter(([, value]) => finite(value) && value > 0).map(([key, value]) => `${label(key)} ${price(value)}`).join(" · ")}</span>
    </> : !frame?.reason && <span>Confirmed candles unavailable.</span>}
    {frame?.reason && <span>{readable(frame.reason)}</span>}
    {frame?.reconciliation === "mismatch" && Array.isArray(frame.mismatch_fields) && <>
      {frame.mismatch_fields.filter(key => ["open", "high", "low", "close"].includes(key)).map(key =>
        <span key={key}>Prior {key} · Warehouse {price(frame.warehouse_ohlc?.[key])} · Native daily {price(frame.reference_ohlc?.[key])}
          {finite(frame.reference_deltas?.[key]) && ` · Difference ${priceText(frame.reference_deltas[key])} points`}</span>)}
      {finite(frame.tolerance_points) && <small>Reconciliation tolerance {frame.tolerance_points} index points</small>}
    </>}
    {provenance.length > 0 && <small>{provenance.join(" · ")}</small>}
  </div>;
}

function Frames({ context }) {
  if (!context) return <p>Confirmed history unavailable for this observation.</p>;
  const { daily, hourly } = context;
  const levels = daily?.levels || {};
  return <>
    {validMs(context.as_of_ms) && <p className="option-journal-muted">Observed {journalTime(context.as_of_ms)} IST</p>}
    <Frame name="1D" frame={daily} levels={[["prior_high", daily?.prior_high], ["prior_low", daily?.prior_low],
      ["prior_close", daily?.prior_close], ...Object.entries(levels)]} />
    <Frame name="1h" frame={hourly} levels={[["swing_high", hourly?.swing_high], ["swing_low", hourly?.swing_low], ["ATR", hourly?.atr]]} />
  </>;
}

export const CurrentContext = memo(function CurrentContext({ context }) {
  return <details className="option-journal-fold"><summary>Confirmed context · 1D {bias(context?.daily)} · 1h {bias(context?.hourly)}</summary>
    <Frames context={context} />
  </details>;
});

export function PlanContext({ plan }) {
  const ctx = plan.higher_timeframe;
  const level = ctx?.nearest_level;
  const side = { CE: 1, PE: -1 }[plan.side];
  const risk = (plan.entry_spot - plan.invalid_spot) * side;
  const reward = (plan.target_spot - plan.entry_spot) * side;
  const targetR = [plan.entry_spot, plan.invalid_spot, plan.target_spot].every(v => finite(v) && v > 0) &&
    risk > 0 && reward > 0 ? reward / risk : null;
  const assessment = { take: "Take", skip: "Skip", unknown: "Unknown" }[plan.challenger?.decision] || "Unknown";
  const roomReason = { no_level_ahead: "No confirmed level ahead", incomplete_context: "Partial level coverage",
    invalid_risk: "Index risk unavailable" }[ctx?.room_status];
  return <details className="option-journal-fold"><summary>Context at decision · {alignment[ctx?.alignment] || "Unknown"}{side ? ` for ${plan.side}` : ""}</summary>
    <Frames context={ctx} />
    {ctx && <>
      <p>{plan.side === "CE" ? "Overhead resistance" : plan.side === "PE" ? "Support below entry" : "Nearest directional level"} · {level && finite(level.price) && level.price > 0 ? `${label(level.name)} ${price(level.price)}` : "Unavailable"}</p>
      <p>Room to level {rr(ctx.room_r)} · Index target {rr(targetR)} <small>(1R = entry to index invalidation)</small>{roomReason && ` · ${roomReason}`}</p>
      {finite(ctx.anchor_level?.price) && ctx.anchor_level.price > 0 && <p>{plan.side === "CE" ? "Support" : "Resistance"} behind entry · {label(ctx.anchor_level.name)} {price(ctx.anchor_level.price)} · {rr(ctx.anchor_r)}</p>}
    </>}
    <p>Paper filter · {assessment}{plan.challenger?.reason && ` · ${readable(plan.challenger.reason)}`}</p>
  </details>;
}

export const PaperComparison = memo(function PaperComparison({ comparison, setup, symbol }) {
  const rows = Object.entries(comparison?.by_setup || {}).filter(([id, row]) => row && (!setup || setup === id));
  return <details className="option-journal-fold"><summary>Paper comparison · {symbol}</summary>
    {comparison?.as_of && <p>Completed sessions before {comparison.as_of}. Unknown filter decisions retain the baseline outcome.</p>}
    {rows.length ? rows.map(([id, row]) => <div key={id} className="option-journal-frame"><strong>{setupLabel(id)}</strong>
      <span>Context coverage {count(row.known_context)} / {count(row.opportunities)} opportunities · {count(row.complete_sessions)} complete sessions</span>
      <span>Net per settled opportunity · Baseline {net(row.baseline_net_per_opportunity)} · Higher-timeframe filter {net(row.challenger_net_per_opportunity)}</span>
      <span>Kept {count(row.kept)} · Skipped {count(row.skipped)} · Unknown {count(row.unknown)} · Settled {count(row.settled)} · Filled {count(row.filled)}</span>
      <span>Missed winners {count(row.missed_winners)} · Avoided losses {count(row.avoided_losses)}</span>
      <span>Drawdown · Baseline {drawdown(row.baseline_drawdown_rupees)} · Filter {drawdown(row.challenger_drawdown_rupees)}</span>
      {finite(row.baseline_fill_rate) && <span>Fill rate per settled opportunity · Baseline {chance(row.baseline_fill_rate)} · Filter {chance(row.challenger_fill_rate)}</span>}
      {[[row.paired_interval, "All sessions"], [row.forward_paired_interval, "Forward sessions"]].map(([interval, sample]) =>
        Array.isArray(interval) && interval.length === 2 && interval.every(finite) &&
        <span key={sample}>{sample} · 95% interval for incremental net per settled opportunity · {interval.map(net).join(" to ")}</span>)}
      {typeof row.eligible === "boolean" && <span>{row.eligible ? "Validated filter for paper alerts" : "Collecting comparison evidence"}</span>}
    </div>) : <p>Awaiting completed sessions{setup && ` for ${setupLabel(setup)}`}.</p>}
  </details>;
});

export function SignalTiming({ latency, transitMs, chartLatency }) {
  const ms = value => finite(value) && value >= 0 ? `${Math.round(value)} ms` : "—";
  return <details className="option-journal-fold"><summary>Signal timing</summary>
    <p>95th percentile · Candle close to storage {ms(latency?.close_to_durable_p95_ms)} · Storage to decision {ms(latency?.durable_to_decision_p95_ms)}
      {Number.isInteger(latency?.samples) && ` · ${latency.samples} observations`}</p>
    {finite(latency?.close_to_decision_p95_ms) && <p>Candle close to decision · {ms(latency.close_to_decision_p95_ms)} at the 95th percentile</p>}
    <p>Candle close to chart update · {ms(chartLatency?.p95Ms)} at the 95th percentile
      <small> · {chartLatency?.samples || 0} live observations in this tab</small></p>
    <p>Latest stream message to browser · {ms(transitMs)} <small>(approximate, uses both clocks)</small></p>
  </details>;
}

export function PlanDerivatives({ value }) {
  if (!value) return null;
  const { vix, option } = value;
  const available = observation => ["ready", "partial"].includes(observation?.status);
  const source = observation => [observation?.source, validMs(observation?.observed_ms) && `${journalTime(observation.observed_ms)} IST`].filter(Boolean).join(" · ");
  return <details className="option-journal-fold"><summary>Derivatives at decision</summary>
    <div className="option-journal-frame"><strong>India VIX · {available(vix) && finite(vix.value) ? priceText(vix.value) : "Unavailable"}</strong>
      {source(vix) && <span>{source(vix)}</span>}</div>
    <div className="option-journal-frame"><strong>Contract Greeks · {available(option) ? readable(option.status) : "Unavailable"}</strong>
      {available(option) && <span>{[["iv", "IV"], ["delta", "Delta"], ["gamma", "Gamma"], ["theta", "Theta"], ["vega", "Vega"]]
        .map(([key, name]) => `${name} ${finite(option[key]) ? option[key] : "—"}`).join(" · ")}</span>}
      {option?.instrument_key && <span>{option.instrument_key}</span>}
      {source(option) && <span>{source(option)}</span>}
    </div>
  </details>;
}
