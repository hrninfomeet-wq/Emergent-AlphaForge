import { liveChartUrl, liveJournalUrl } from "../../lib/astraLive";
import { validMs } from "../../lib/s5JournalTime";
import { readable } from "./chartPresentation";

const price = n => Number.isFinite(n) && n > 0;
const conflict = e => e.arbitration === "SIDE_CONFLICT" || e.reason === "SIDE_CONFLICT";
export const chartStage = e => e.earlyClose ? (e.kind === "early" ? "1m EARLY" : "1m INVALIDATED")
  : e.kind === "shadow" && e.strategy === "S7" ? "SHADOW BUY"
  : e.kind === "shadow" && e.variant === "controlled_pullback_1m" ? "1m SHADOW" : e.kind.toUpperCase();
export const label = e => conflict(e) ? "Conflict" : e.kind === "signal" ? "BUY " + e.side
  : e.chartOnly ? chartStage(e) : readable(e.kind);

// Optional annotations can fail independently of the original, verified receipt.
export function planFor(e) {
  const p = e?.plan;
  if (!p || e.kind !== "signal" || conflict(e) || !price(p.entry) || p.entry !== e.premium ||
      (p.stop != null && !(price(p.stop) && p.stop < p.entry)) || (e.stop != null && e.stop !== p.stop) ||
      !["Best ask", "Closed option candle"].includes(p.entry_basis) || typeof p.trail !== "string" ||
      (p.tick_paise != null && !(Number.isSafeInteger(p.tick_paise) && p.tick_paise > 0)) ||
      !Array.isArray(p.targets) || p.targets.length > 2 ||
      p.targets.length > (e.strategy === "S4" ? 2 : ["S5", "S6"].includes(e.strategy) ? 0 : 1) ||
      !p.targets.every((t, i) => price(t?.price) && t.price > (i ? p.targets[i-1].price : p.entry) &&
        Number.isInteger(t.portion_bps) && t.portion_bps > 0 && t.portion_bps <= 10000)) return null;
  return p;
}

const onTick = (value, tick) => price(value) &&
  Math.abs(value * 100 - Math.round(value * 100 / tick) * tick) < 1e-6;

function validTickSummary(e, row) {
  const { active, samples, status, last_bid: last, high_bid: high, low_bid: low, quote_ms, received_ms, mfe, mae } = row;
  const tick = e.plan.tick_paise;
  const expectedActive = status !== "CLOSED" && status !== "STOP_TOUCHED";
  if (active !== expectedActive || !Number.isSafeInteger(samples) || samples < 0 ||
      !onTick(e.plan.entry, tick) || !onTick(e.plan.stop, tick) ||
      (row.gap_reason != null && typeof row.gap_reason !== "string")) return false;
  if (!samples) return !row.events.length && !["OBSERVING", "STOP_TOUCHED"].includes(status) &&
    [last, low, high, quote_ms, received_ms].every(n => n == null) && [mfe, mae].every(n => n == null || n === 0);
  if (!onTick(low, tick) || !onTick(high, tick) || low > high || status === "AWAITING_BID" ||
      ![mfe, mae].every(n => Number.isFinite(n) && n >= 0) ||
      Math.abs(mfe - Math.max(0, high - e.plan.entry)) > 1e-6 ||
      Math.abs(mae - Math.max(0, e.plan.entry - low)) > 1e-6) return false;
  if (last == null) return ["BID_GAP", "CLOSED"].includes(status) && quote_ms == null && received_ms == null;
  return onTick(last, tick) && low <= last && last <= high && validMs(quote_ms) && validMs(received_ms) &&
    e.decision_ms < quote_ms && quote_ms <= received_ms && received_ms <= row.through_ms;
}

function validTickMark(mark, previous, row, tick) {
  if (previous && (mark.quote_ms < previous.quote_ms || mark.received_ms < previous.received_ms)) return false;
  if (row.received_ms != null && (mark.quote_ms > row.quote_ms || mark.received_ms > row.received_ms)) return false;
  return row.low_bid <= mark.bid && mark.bid <= row.high_bid && onTick(mark.bid, tick) && onTick(mark.price, tick);
}

export function watchFor(e, saved, cutoff, ticks = false) {
  if (!saved || !e || !planFor(e)?.tick_paise || !validMs(cutoff)) return null;
  const row = saved[e.id];
  const invalid = { status: "UNAVAILABLE", events: [], ticks };
  if (!row) return ticks ? invalid : null;
  if (row.signal_id !== e.id || row.contract_key !== e.contract_key ||
      !validMs(row.through_ms) || row.through_ms < e.decision_ms || row.through_ms > cutoff ||
      !(["BID_GAP", "AWAITING_BID", "STOP_TOUCHED", "OBSERVING"].includes(row.status) ||
        (ticks && row.status === "CLOSED")) ||
      !Array.isArray(row.events) || !Number.isSafeInteger(row.gaps) || row.gaps < 0 ||
      (ticks && !validTickSummary(e, row))) return invalid;
  const ids = new Set();
  const prefix = e.id + (ticks ? ":tick:" : ":watch:");
  let previous, stop = e.plan.stop, stage = 0, stopped = false;
  for (const m of row.events) {
    if (stopped || typeof m?.id !== "string" || !m.id.startsWith(prefix) || ids.has(m.id) ||
        !price(m.price) || !price(m.bid) || !validMs(m.decision_ms) || !validMs(m.quote_ms) ||
        !validMs(m.received_ms) || m.quote_ms <= e.decision_ms || m.quote_ms > m.received_ms ||
        m.received_ms > m.decision_ms || m.decision_ms < (previous?.decision_ms ?? e.decision_ms) ||
        m.decision_ms > row.through_ms || (ticks && !validTickMark(m, previous, row, e.plan.tick_paise))) return invalid;
    if (m.kind === "stop" && m.price === stop && m.bid <= stop) stopped = true;
    else if (m.kind === "trail" && m.price > stop && m.price <= m.bid) stop = m.price;
    else if (m.kind === "target" && m.price === e.plan.targets[stage]?.price && m.stage === stage + 1 && m.bid >= m.price) stage++;
    else return invalid;
    ids.add(m.id);
    previous = m;
  }
  if (stopped !== (row.status === "STOP_TOUCHED")) return invalid;
  return { ...row, ticks };
}

export function liveModel(event, option, update, error = false) {
  if (!event) return null;
  if (event.chartOnly) {
    if (event.kind === "shadow" && event.strategy === "S7") {
      return { event, option, entry: event.premium, basis: event.details.premium_basis, stop: event.stop,
        targets: [{ price: event.target }, { price: event.target2 }], shadowLevels: true,
        status: "Research only · No trade alert", note: "Reference levels at observation time. No fills assumed.",
        lastUpdate: event.observed_ms, links: [] };
    }
    const status = {
      watch: "Awaiting strategy confirmation",
      early: "Experimental · 1m price check passed",
      invalidated: event.earlyClose ? "1m setup closed" : "Watch closed",
      shadow: "Research only · No trade alert",
    }[event.kind];
    const note = event.kind === "early" ? "The full strategy checks the 5m close separately."
      : event.kind === "shadow" && event.variant === "controlled_pullback_1m"
        ? "The 5m resumption block was still forming at this 1m close." : "";
    return { event, option, status, note, lastUpdate: event.observed_ms, links: [], targets: [] };
  }
  const p = planFor(event);
  const items = update?.events || [];
  const latest = items.at(-1);
  const touched = items.filter(m => m.kind === "target").length;
  const bids = update?.ticks ? update : null;
  const notes = [];
  let status = "At signal time";
  if (update?.status === "UNAVAILABLE") status = "Tracking unavailable";
  else if (update?.status === "CLOSED") status = "Tracking closed";
  else if (update?.status === "STOP_TOUCHED") status = "Stop touched";
  else if (update?.status === "BID_GAP") status = "Bid unavailable";
  else if (bids?.stale) status = "Stale bid";
  else if (update?.status === "AWAITING_BID") status = "Awaiting bid";
  else if (update?.status === "OBSERVING") status = latest?.kind === "trail" ? "Trail raised" : "Observing";
  if (touched) notes.push(p.targets.length === 1 ? "Target touched." : `${touched} of ${p.targets.length} targets touched.`);
  if (bids) {
    if (bids.gaps) notes.push(`${bids.gaps} bid gap${bids.gaps === 1 ? "" : "s"}.`);
    if (bids.gap_reason) notes.push(readable(bids.gap_reason) + ".");
    if (bids.delayed) notes.push("Bid stream interrupted. Showing saved data.");
    notes.push("No fills assumed.");
  } else {
    if (update?.gaps) notes.push(`${update.gaps} missing bid sample${update.gaps === 1 ? "" : "s"}.`);
    if (update?.samples) notes.push("Sampled bids only. No fills assumed.");
  }
  if (error) notes.push("Refresh unavailable. Last saved data.");
  return {
    event, option, entry: p?.entry ?? event.premium, basis: p?.entry_basis || event.details?.premium_basis,
    stop: p?.stop ?? event.stop, targets: p?.targets || (price(event.target) ? [{ price: event.target }] : []),
    trail: items.filter(m => m.kind === "trail").at(-1)?.price, trailRule: p?.trail,
    spotTarget: event.strategy === "S6" ? p?.spot_target : null, indicative: !!p && !p.tick_paise,
    status: event.kind !== "signal" || conflict(event) ? label(event) : status,
    note: notes.join(" "), lastUpdate: update?.through_ms, bids,
    links: [
      { href: liveChartUrl(event, option ? "spot" : "option"), label: option ? "Open index chart" : "Open option chart" },
      { href: liveJournalUrl(event), label: "Open signal journal" },
    ],
  };
}

export function replayModel(layer, option) {
  const { detail: event, context, synthetic } = layer;
  if (!event) return null;
  const fill = context.find(r => r.kind === "fill");
  const latest = context.at(-1);
  const targets = context.filter(r => ["fill","partial"].includes(r.kind) && price(r.target))
    .map(r => ({ price: r.target }));
  const stage = { fill: "Entry filled", partial: "Partial exit", exit: "Exited", unfilled: "Unfilled", status: "Trail raised" };
  const notes = [];
  if (latest?.remaining_qty > 0) notes.push(latest.remaining_qty + " units remaining.");
  if (latest?.reason) notes.push(readable(latest.reason));
  return { event, replay: true, synthetic, option, entry: fill?.premium ?? null,
    basis: fill ? "Fill" : "", stop: fill?.stop || event.stop, targets,
    trail: context.filter(r => r.reason === "TRAIL_RAISED" || r.kind === "partial").at(-1)?.stop,
    status: stage[latest?.kind] || "Entry pending", lastUpdate: latest?.decision_ms, note: notes.join(" · "),
    links: [...context, event].map(r => ({
      href: "/journal?" + new URLSearchParams({ lane: "astra", event: r.id }),
      label: r === event ? "Open replay receipt" : r.kind === "status" ? "Trail" : readable(r.kind),
    })),
  };
}
