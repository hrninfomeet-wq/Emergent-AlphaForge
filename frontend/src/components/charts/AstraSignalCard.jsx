import { ArrowUpRight, Clock3, Eye, History, X } from "lucide-react";
import { observationSource, strategyNames } from "../../lib/astraVariants";
import { journalTime, validMs } from "../../lib/s5JournalTime";
import { reasonText, thresholdText } from "../../lib/s5Observation";
import { priceText, readable } from "./chartPresentation";
import { chartStage } from "./astraInspection";

const positive = n => Number.isFinite(n) && n > 0;
const rupees = n => positive(n) ? "₹" + priceText(n) : "—";
const points = n => positive(n) ? priceText(n) + " pts" : "—";
const stamp = (ms, compact = false) => validMs(ms) ? journalTime(ms, compact) + " IST" : "—";

function Level({ label, value, color }) {
  return <div className="flex justify-between gap-2">
    <dt>{label}</dt>
    <dd className={value === "—" ? "text-slate-400" : "font-semibold " + color}>{value}</dd>
  </div>;
}

function DetailColumn({ docked, children }) {
  return docked ? <div className="pair-evidence">{children}</div> : <>{children}</>;
}

// S7 quotes are premium rupees. The spot invalidation stays in index points
// beside the reference levels. OI changes use the provider's original units.
const reversalFacts = {
  drawdown_pct: ["Premium drawdown", n => priceText(n) + "%"],
  volume_ratio: ["Volume ratio", n => priceText(n) + "×"],
  ce_oi_change: ["CE OI change over 5m", n => n.toLocaleString("en-IN")],
  pe_oi_change: ["PE OI change over 5m", n => n.toLocaleString("en-IN")],
  reference_high: ["Prior premium high", rupees],
  test_low: ["Test low", rupees],
  test_high: ["Test high", rupees],
  rebound: ["Rebound from low", rupees],
  normal_range: ["Median range", rupees],
  bid: ["Best bid", rupees],
  quote_ms: ["Book time", stamp],
  oi_ms: ["OI received", stamp],
};

function Evidence({ event: e, docked }) {
  const trigger = e.trigger ?? e.details?.trigger;
  const efficiency = e.details?.efficiency_pct;
  const reversal = e.kind === "shadow" && e.strategy === "S7";
  const regime = { TREND_UP: "Uptrend", TREND_DOWN: "Downtrend", RANGE: "Range", UNKNOWN: "Unknown" };
  const facts = Object.entries(e.details || {}).filter(([key, value]) =>
    !["premium_basis", "spot_target", "trigger", "recovered_history"].includes(key) &&
    !(reversal && key === "spot_invalidation") &&
    !(e.earlyClose && ["regime_state", "efficiency_pct"].includes(key)) &&
    (Number.isFinite(value) || typeof value === "boolean" || typeof value === "string"));
  return <details open={docked || undefined} key={e.id} className="text-[11px]">
    <summary className="cursor-pointer text-blue-200">{reversal ? "Evidence at reversal" : "Why? " + reasonText(e.reason)}</summary>
    {e.arbitration && <p>{reasonText(e.arbitration)}</p>}
    {e.regime && <p>Regime · {readable(e.regime)}</p>}
    {e.earlyClose && <>
      <p>1m candle ended · {stamp(e.closed_minute_ms, true)}</p>
      {e.kind === "early" && <p>Recheck by · {stamp(e.valid_until_ms, true)}</p>}
      {Object.hasOwn(regime, e.details?.regime_state) && <p>Market context · {regime[e.details.regime_state]}
        {Number.isFinite(efficiency) && efficiency >= 0 && efficiency <= 100 &&
          " · Path efficiency " + Number(efficiency.toFixed(1)) + "%"}</p>}
    </>}
    {positive(trigger) && <p>Trigger ₹{thresholdText(trigger)}</p>}
    {typeof trigger === "string" && <p>Trigger · {readable(trigger)}</p>}
    {facts.map(([key, value]) => {
      if (reversal && Object.hasOwn(reversalFacts, key) && Number.isFinite(value)) {
        const [name, format] = reversalFacts[key];
        return <p key={key}>{name} · {format(value)}</p>;
      }
      return <p key={key}>{readable(key)} · {key.endsWith("_ms") ? stamp(value) : String(value)}</p>;
    })}
    <code>{e.id}</code>
  </details>;
}

function BidSummary({ bids, preview }) {
  const caution = bids.stale || bids.delayed || ["BID_GAP", "UNAVAILABLE"].includes(bids.status);
  return <div aria-label="Tick bid observations" className="space-y-0.5 text-[11px]">
    <div className="flex flex-wrap justify-between gap-x-2">
      <strong className={caution ? "text-amber-200" : "text-blue-200"}>
        Tick bids{Number.isSafeInteger(bids.samples) && " · " + bids.samples.toLocaleString("en-IN")}
      </strong>
      {validMs(bids.quote_ms) && <span>Quote {stamp(bids.quote_ms, true)}</span>}
    </div>
    {bids.samples > 0 && <>
      <div className="flex flex-wrap justify-between gap-x-2">
        <span>Last <b className={caution ? "text-amber-200" : "text-slate-50"}>{rupees(bids.last_bid)}</b></span>
        <span>Peak <b className="text-emerald-300">{rupees(bids.high_bid)}</b></span>
        <span>Low <b className="text-rose-300">{rupees(bids.low_bid)}</b></span>
      </div>
      {!preview && <div className="flex flex-wrap justify-between gap-x-2 text-slate-400">
        <span title="Maximum favourable move above the entry reference">MFE {priceText(bids.mfe)} pts</span>
        <span title="Maximum adverse move below the entry reference">MAE {priceText(bids.mae)} pts</span>
      </div>}
    </>}
  </div>;
}

export default function AstraSignalCard({ model, onClose, docked = false }) {
  const { event: e, replay, synthetic, option, entry, basis, stop, targets = [], trail,
    trailRule, spotTarget, indicative, status, lastUpdate, note, bids, links = [] } = model;
  const conflict = e.arbitration === "SIDE_CONFLICT" || e.reason === "SIDE_CONFLICT";
  const signal = e.kind === "signal" && !conflict;
  const stage = e.chartOnly ? chartStage(e) : e.kind !== "signal" ? (docked && e.kind === "armed" ? "Watch" : readable(e.kind))
    : conflict ? "Conflict" : docked && !replay ? "Observed" : "BUY";
  const source = replay ? (synthetic ? "Synthetic replay" : "Offline replay")
    : e.chartOnly || e.mode === "strict" || e.mode === "local_ws_v1" ? observationSource(e) : "Source unavailable";
  const Icon = replay ? History : Eye;

  return <section aria-label="ASTRA signal details"
    className="w-full rounded-lg border border-[#3c506e] bg-[#101a2a] px-3 py-2 text-left text-xs tabular-nums text-slate-300 shadow-xl [overflow-wrap:anywhere]">
    <DetailColumn docked={docked}>
      <div className="flex min-h-6 items-center justify-between gap-2">
        <span className="flex items-center gap-1.5 text-[11px] font-semibold text-blue-300">
          <Icon size={14} aria-hidden="true" />ASTRA · {replay ? "Simulation only" : "Observation only"}
        </span>
        {onClose && <button type="button" aria-label="Close ASTRA signal details" onClick={onClose}
          className="flex h-6 w-6 items-center justify-center rounded hover:bg-slate-700">
          <X size={15} aria-hidden="true" />
        </button>}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-2">
        <strong className="text-[15px] leading-6 text-slate-50">{e.symbol} {e.strike} {e.side}</strong>
        <span className={"rounded px-1.5 py-0.5 font-semibold " + (e.chartOnly ? "" : "uppercase ") +
          (e.kind === "early" ? "bg-cyan-400/10 text-cyan-200" : e.kind === "shadow" ? "bg-violet-400/10 text-violet-200"
          : e.kind === "invalidated" ? "bg-rose-400/10 text-rose-200"
          : !signal ? "bg-amber-400/10 text-amber-200" : e.side === "PE"
            ? "bg-rose-400/10 text-rose-300" : "bg-emerald-400/10 text-emerald-300")}>{stage} {e.side}</span>
      </div>
      <div className="flex flex-wrap justify-between gap-x-2 text-[11px]">
        <span className="font-semibold text-slate-100">{e.strategy} · {e.kind === "shadow" && e.strategy === "S3" ? "Controlled pullback" : strategyNames[e.strategy]}</span>
        <span>Expiry {e.expiry}</span>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-2 text-[11px]">
        <span className="flex items-center gap-1"><Clock3 size={12} aria-hidden="true" />{stamp(e.decision_ms)}</span>
        <span className={replay || e.mode === "local_ws_v1" ? "text-amber-200" : "text-blue-200"}>{source}</span>
      </div>
      {!replay && e.mode === "local_ws_v1" && e.details?.recovered_history === true &&
        <p className="text-[11px] text-amber-200">Recovered history</p>}
      <div className="my-1.5 flex flex-wrap justify-between gap-x-2 rounded bg-[#1b2a40] px-2 py-1.5 text-[11px]">
        <span>Spot <b className={option ? "text-slate-100" : "text-blue-200"}>{points(e.spot)}</b></span>
        <span>Premium <b className={option ? "text-blue-200" : "text-slate-100"}>{rupees(e.premium)}</b></span>
      </div>
    </DetailColumn>
    {(signal || model.shadowLevels) && <DetailColumn docked={docked}>
        {indicative && <p className="text-[11px] text-amber-200">Indicative levels</p>}
        <dl className="space-y-0.5">
          <Level label={<>{replay ? "Simulated entry" : "Entry reference"}
            {basis && <span className="text-[11px] text-slate-400"> · {basis}</span>}</>}
            value={rupees(entry)} color="text-blue-300" />
          <Level label="Stop" value={rupees(stop)} color="text-rose-300" />
          {!targets.length && <Level label="Target" color="text-slate-200"
            value={e.strategy === "S5" ? "Trailing exit" : e.strategy === "S6" ? "Structural exit" : "—"} />}
          {targets.map(({ price, portion_bps: bps }, i) => <Level key={i} color="text-emerald-300"
            label={"Target" + (targets.length > 1 ? " " + (i + 1) : "") +
              (positive(bps) && bps <= 10000 ? " · " + bps / 100 + "% of size" : "")} value={rupees(price)} />)}
          {positive(spotTarget) && <Level label="Spot objective" value={points(spotTarget)} color="text-emerald-300" />}
          {model.shadowLevels && positive(e.details?.spot_invalidation) &&
            <Level label="Spot invalidation" value={points(e.details.spot_invalidation)} color="text-rose-300" />}
          {signal && <Level label="Trail" value={rupees(trail)} color="text-amber-200" />}
        </dl>
        {trailRule && <p className="mt-0.5 text-[11px] text-slate-400">{trailRule}</p>}
    </DetailColumn>}
    <DetailColumn docked={docked}>
      <div className="mt-1.5 space-y-0.5 border-t border-slate-700 pt-1.5">
        {signal && !replay && bids && <BidSummary bids={bids} preview={model.preview} />}
        <div className="flex flex-wrap justify-between gap-x-2">
          <strong className="text-slate-100">{status}</strong>
          {validMs(lastUpdate) && <span className="text-[11px]">{stamp(lastUpdate, true)}</span>}
        </div>
        {note && <p className="text-[11px]">{note}</p>}
        {e.tickCaution && <p className="text-[11px] text-amber-200">
          {e.tickCaution === "QUOTE_GAP" ? "Live ticks unavailable." : "Latest ticks no longer meet the price rule."} Awaiting the next 1m check.
        </p>}
        {model.preview ? <>
          <p className="text-[11px] text-blue-200">{reasonText(e.reason)}</p>
          <p className="text-[11px] text-slate-400">Click to pin and inspect evidence</p>
        </> : <Evidence event={e} docked={docked} />}
      </div>
      {links.length > 0 && <div className="mt-1 flex flex-wrap gap-x-3">
        {links.map(({ href, label }) => <a key={href} href={href}
          className="flex items-center gap-0.5 py-1 text-[11px] font-medium text-blue-300 hover:underline">
          {label}<ArrowUpRight size={12} aria-hidden="true" />
        </a>)}
      </div>}
    </DetailColumn>
  </section>;
}
