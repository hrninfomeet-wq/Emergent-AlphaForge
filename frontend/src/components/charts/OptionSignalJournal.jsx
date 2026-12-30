import { memo, useLayoutEffect, useSyncExternalStore } from "react";
import { toast } from "sonner";
import { isExpirySettlement } from "../../lib/exitReason";
import { chance, createJournal, journalEmpty, journalStatuses, journalTime, setupLabel, validMs } from "../../lib/optionSignalJournal";
import { amountText, priceText, readable } from "./chartPresentation";
import { CurrentContext, PaperComparison, PlanContext, PlanDerivatives, SignalTiming } from "./OptionSignalContext";
import "./optionSignalJournal.css";

const indexPrice = value => typeof value === "number" && Number.isFinite(value) ? priceText(value) : "—";
const premium = value => typeof value === "number" && Number.isFinite(value) ? `₹${priceText(value)}` : "—";
const reasonText = value => typeof value === "string" ? readable(value) : "";
const sideLabel = plan => ["CE", "PE"].includes(plan.side) ? plan.side : "";
const contractName = plan => plan.contract ? [plan.symbol, plan.contract.expiry, plan.contract.strike, plan.contract.side].filter(Boolean).join(" ") : "Contract unavailable";
const expiryRoute = { same_day: "Same-day expiry", rollover: "Expiry-day rollover", ordinary: "Ordinary session" };
const candleSources = { upstox_ohlc: "Upstox OHLC quote", upstox_intraday: "Upstox intraday history fallback" };

function probabilitySource(plan) {
  const version = plan.probability?.version || plan.policy_version;
  const verdict = plan.challenger?.decision;
  const filterUsed = verdict === "take" && version && version === plan.challenger?.version;
  const model = filterUsed ? "Validated higher-timeframe filter" : !verdict || verdict === "unknown" ?
    "Baseline (higher-timeframe assessment unavailable)" : "Baseline";
  return `Probability model · ${model} · ${version || "Version unavailable"}`;
}

function notifyOpportunity(plan) {
  const evidence = plan.probability;
  const lines = [`${contractName(plan)} · Entry cap ${premium(plan.entry_limit)} · SL ${premium(plan.stop)} · Target ${premium(plan.target)} · Until ${journalTime(plan.expires_ms, true)} IST`,
    `Net profit given a fill ${chance(evidence.profit_if_filled)} · Fill probability ${chance(evidence.fill_rate)}`];
  if (evidence.profit_interval?.length === 2) lines.push(`Observed profit interval ${evidence.profit_interval.map(chance).join("–")}`);
  if (evidence.as_of) lines.push(`Evidence as of ${evidence.as_of}`);
  lines.push(probabilitySource(plan));
  if (Array.isArray(plan.reasons)) lines.push(...plan.reasons.map(reasonText).filter(Boolean));
  toast(`${plan.symbol} · BUY ${sideLabel(plan)}`, { id: plan.id, duration: 12000, description:
    lines.join(" · ") });
}
const journals = new Map(["NIFTY", "SENSEX"].map(symbol => [symbol, createJournal(symbol, { alert: notifyOpportunity })]));
const closedJournal = { subscribe: () => () => {}, getSnapshot: () => journalEmpty };

export function useOptionSignalJournal(symbol, panelVisible = true, passive = false) {
  const journal = journals.get(symbol) || closedJournal;
  const state = useSyncExternalStore(passive && journal.observe ? journal.observe : journal.subscribe, journal.getSnapshot, journal.getSnapshot);
  useLayoutEffect(() => {
    if (panelVisible) journal.chartCommitted?.(state.snapshot);
  }, [journal, state.snapshot, panelVisible]);
  return { ...state, loadMore: journal.loadMore };
}

function Fact({ label, children }) {
  return <div><dt>{label}</dt><dd>{children}</dd></div>;
}

function DevelopingPatterns({ latest, transport, now }) {
  const fresh = latest?.status === "developing" && validMs(latest.bar_ms) && latest.bar_ms <= now && now < latest.bar_ms + 60000;
  const patterns = fresh && Array.isArray(latest.patterns) ? latest.patterns.filter(mark => typeof mark?.label === "string") : [];
  const available = transport !== "reconnecting" && fresh;
  return <div className="option-journal-forming"><strong>Forming 1m candle</strong>
    {available && <time>{journalTime(latest.bar_ms, true)} IST</time>}
    <span>{!available ? reasonText(latest?.reason) || "Waiting for a fresh index tick." :
      !patterns.length ? "No developing pattern." : patterns.map(mark =>
        `${mark.label}${Number.isFinite(mark.level) ? ` at ${indexPrice(mark.level)}` : ""}`).join(" · ")}</span>
    {available && patterns.length > 0 && <small>Provisional until the candle closes.</small>}
  </div>;
}

function Feedback({ value }) {
  if (!value) return null;
  const reasons = Object.entries(value.loss_reasons || {}).filter(([, count]) => Number.isInteger(count) && count > 0);
  return <details className="option-journal-feedback">
    <summary>Outcome feedback{Number.isInteger(value.samples) && ` · ${value.samples} settled`}{Number.isInteger(value.losses) && ` · ${value.losses} losses`}</summary>
    <p>{reasonText(value.reason)}{value.as_of && ` · As of ${value.as_of}`}</p>
    {value.filter === "restrict" && Array.isArray(value.filters) && value.filters.map(f =>
      <p key={`${f.side}-${f.regime}`}>Alerts suppressed · {f.side} · {reasonText(f.regime)} · {f.samples} outcomes across {f.sessions} sessions</p>)}
    {reasons.length > 0 && <p>Non-winning outcomes · {reasons.map(([reason, count]) => `${reasonText(reason)} (${count})`).join(" · ")}</p>}
  </details>;
}

const PlanDetail = memo(function PlanDetail({ plan }) {
  const probability = plan.probability;
  const filled = validMs(plan.filled_ms);
  const closed = plan.status === "closed" && validMs(plan.exit_ms);
  const quote = plan.entry_quote;
  const missingCandle = plan.blocker === "previous_closed_option_bar_missing";
  const candle = plan.option_candle;
  const candleTime = candle?.expected_ms ?? (missingCandle ? Math.floor(plan.decision_ms / 60000) * 60000 - 60000 : null);
  const candleSource = candleSources[candle?.source];
  const reasons = Array.isArray(plan.reasons) ? plan.reasons.map(reasonText).filter(Boolean) : [];
  return <article className="option-journal-detail" aria-label="Selected option plan">
    <header><strong>{contractName(plan)}</strong><span>{journalStatuses[plan.status]}</span></header>
    <p>{setupLabel(plan.setup)} · {plan.kind === "candidate" && !plan.research_only ? "Forward candidate" : "Research only"} · Decision {journalTime(plan.decision_ms)} IST</p>
    {(plan.kind === "experiment" || plan.research_only) && <p>Trigger {plan.trigger_timeframe || "unavailable"} · Signal close {journalTime(plan.signal_ms)} IST · Armed {journalTime(plan.arm_ms)} IST · Version {plan.setup_version || "unavailable"}</p>}
    {plan.adaptive_filter && <p>Adaptive paper comparison · {reasonText(plan.adaptive_filter.decision)}
      {Number.isFinite(plan.adaptive_filter.signed_efficiency) && ` · 15m directional efficiency ${(100 * plan.adaptive_filter.signed_efficiency).toFixed(1)}%`}
      {Number.isFinite(plan.adaptive_filter.reference) && ` · Reference ${(100 * plan.adaptive_filter.reference).toFixed(1)}% from ${plan.adaptive_filter.observations} prior sessions`}</p>}
    {plan.contract?.expiry_rollover && <p>Expiry rollover · Front expiry {plan.contract.front_expiry} · Selected expiry {plan.contract.expiry}</p>}
    <dl className="option-journal-facts">
      {Number.isFinite(plan.trigger_level) && <Fact label="Trigger level">{indexPrice(plan.trigger_level)}</Fact>}
      <Fact label="Index entry">{indexPrice(plan.entry_spot)}</Fact>
      <Fact label="Invalidation">{indexPrice(plan.invalid_spot)}</Fact>
      <Fact label="Index target">{indexPrice(plan.target_spot)}</Fact>
      <Fact label="Entry cap">{premium(plan.entry_limit)}</Fact>
      <Fact label="Premium stop">{premium(plan.stop)}</Fact>
      <Fact label="Premium target">{premium(plan.target)}</Fact>
      <Fact label="Setup candle">{journalTime(plan.bar_ms, true)}</Fact>
      <Fact label="Entry deadline">{journalTime(plan.expires_ms, true)}</Fact>
      {plan.regime && <Fact label="Entry regime">{reasonText(plan.regime)}</Fact>}
      {Number.isFinite(plan.features?.clearance_atr) && <Fact label="Entry clearance">{plan.features.clearance_atr} × ATR</Fact>}
      {plan.contract?.lot_size > 0 && <Fact label="Lot size">{plan.contract.lot_size}</Fact>}
      {Number.isInteger(plan.features?.dte) && plan.features.dte >= 0 && <Fact label="Days to expiry">{plan.features.dte}</Fact>}
      {filled && <Fact label="Shadow fill">{premium(plan.fill_price)} · {journalTime(plan.filled_ms, true)}</Fact>}
      {closed && <Fact label={isExpirySettlement(plan) ? "Cash settlement" : "Sell to exit"}>{premium(plan.exit_price)} · {journalTime(plan.exit_ms, true)}</Fact>}
      {closed && <Fact label="Net outcome">{amountText(plan.net_rupees)}</Fact>}
    </dl>
    <PlanContext plan={plan} />
    <PlanDerivatives value={plan.derivatives} />
    {plan.status === "expired" && <p>No fill · {reasonText(plan.exit_reason) || "Entry expired."}</p>}
    {plan.status === "unresolved" && <p>Outcome unresolved{plan.exit_reason && ` · ${reasonText(plan.exit_reason)}`}.</p>}
    {plan.blocker && <p className="option-journal-warning">Blocked · {reasonText(plan.blocker)}</p>}
    {validMs(candleTime) && (missingCandle || candleSource) && <p>
      Previous option candle · {journalTime(candleTime)} IST · {candleSource ||
        (candle?.fallback_attempted ? "Unverified after checking intraday history. Premium stop unavailable." :
          "Unverified at decision time. Premium stop unavailable.")}
    </p>}
    {closed && plan.exit_reason && <p>Exit · {reasonText(plan.exit_reason)}</p>}
    {closed && plan.review?.outcome === "loss" && <p className="option-journal-warning">Loss review · {reasonText(plan.review.reason)}
      {Number.isFinite(plan.review.gross_rupees) && ` · Gross ${amountText(plan.review.gross_rupees)} before costs`}</p>}
    {(plan.kind === "experiment" || plan.research_only) && <p>Context timestamps · Prior daily close {journalTime(plan.features?.prior_daily_close_ms)} IST · Hour close {journalTime(plan.features?.hour_close_ms)} IST · Decision {journalTime(plan.decision_ms)} IST</p>}
    {plan.exit_policy && <p>Exit policy · {reasonText(plan.exit_policy)}</p>}
    {quote && <p>Decision quote · Bid {premium(quote.bid)} × {quote.bid_qty} · Ask {premium(quote.ask)} × {quote.ask_qty} · {journalTime(quote.quote_ms, true)} IST</p>}
    {reasons.length > 0 && <p>{reasons.join(" · ")}</p>}
    {probability?.eligible === true && plan.kind !== "experiment" && !plan.research_only
      ? <><p>Net profit given a fill {chance(probability.profit_if_filled)} · Fill probability {chance(probability.fill_rate)}</p>
        <p className="option-journal-muted">{probabilitySource(plan)}</p>
        {probability.profit_interval?.length === 2 && <p className="option-journal-muted">Observed profit interval {probability.profit_interval.map(chance).join("–")}
          {probability.fill_interval?.length === 2 && ` · Fill interval ${probability.fill_interval.map(chance).join("–")}`}
          {Number.isInteger(probability.trades) && ` · ${probability.trades} fills`}{Number.isInteger(probability.sessions) && ` across ${probability.sessions} sessions`}
          {probability.as_of && ` · Evidence as of ${probability.as_of}`}</p>}</>
      : <p className="option-journal-muted">Profit probability unavailable · {reasonText(probability?.reason) || "Collecting evidence"}</p>}
  </article>;
});

export function CompactResearchState({ journal, symbol, now }) {
  const snapshot = journal.snapshot, research = snapshot?.resumption_research;
  const fresh = journal.transport === "open" && !journal.error && snapshot?.symbol === symbol &&
    validMs(now) && snapshot.current_session === new Date(now + 330 * 60000).toISOString().slice(0, 10) &&
    validMs(snapshot.as_of_ms) && snapshot.as_of_ms <= now && now - snapshot.as_of_ms <= 90000;
  const plan = fresh && journal.items.find(row => (row.kind === "experiment" || row.research_only) &&
    row.session === snapshot.current_session && validMs(row.decision_ms) && row.decision_ms <= now);
  return <div className="option-journal-compact" role="status">
    <div><strong>MTF resumption · Research only</strong> · {!fresh ? "Waiting for a fresh journal snapshot" : reasonText(research?.reason) || reasonText(research?.status) || "Research status unavailable"}
      {fresh && research?.target_expiry && ` · Paper expiry ${research.target_expiry}`}
      {fresh && validMs(research?.observed_through_ms) && ` · Observed through ${journalTime(research.observed_through_ms, true)} IST`}</div>
    {plan && <div className="option-journal-compact-facts">
      <span>Last {plan.trigger_timeframe || "timeframe unavailable"} {sideLabel(plan)} · {journalStatuses[plan.status]}</span>
      <span>Signal close {journalTime(plan.signal_ms, true)} IST</span><span>{contractName(plan)}</span>
      <span>{validMs(plan.filled_ms) ? `Fill ${premium(plan.fill_price)} at ${journalTime(plan.filled_ms, true)} IST` : `Entry cap ${premium(plan.entry_limit)}`}</span>
      <span>Premium stop {premium(plan.stop)} · target {premium(plan.target)}</span>
      <span>Index invalidation {indexPrice(plan.invalid_spot)}</span>
      {(plan.exit_reason || validMs(plan.exit_ms) || Number.isFinite(plan.net_rupees)) && <span>{plan.exit_reason && `Exit ${reasonText(plan.exit_reason)}`}{validMs(plan.exit_ms) && `${plan.exit_reason ? " at" : "Exit at"} ${journalTime(plan.exit_ms, true)} IST`}{Number.isFinite(plan.net_rupees) && `${plan.exit_reason || validMs(plan.exit_ms) ? " · " : ""}Net ${amountText(plan.net_rupees)}`}</span>}
      <span>{plan.setup_version || "Version unavailable"}</span>
    </div>}
  </div>;
}

export default function OptionSignalJournal({ symbol, journal, view, selected, onSelect, onSetup, onScope, contract, now = Date.now() }) {
  const { snapshot, livePattern, loading, error, transport, nextBefore, moreError, loadingMore, loadMore } = journal;
  const items = view.plans;
  const breadth = snapshot?.breadth;
  const model = snapshot?.models;
  const adaptive = snapshot?.resumption_research?.adaptive_filter;
  const reason = reasonText(snapshot?.reason);
  const coverage = snapshot?.current_session === view.scope?.day ? snapshot?.session_observation : null;
  return <section className="option-journal" aria-label={`${symbol} option signal journal`}>
    <div className="option-journal-status">
      <strong>Option signal journal</strong><span>Shadow research</span><a href={`/backtest?tab=option-signals&symbol=${encodeURIComponent(symbol)}`}>Lab comparison</a>
      {contract && <strong>{symbol} {contract.strike} {contract.option_type} · {contract.expiry}</strong>}
      {onScope && <label>Session <select aria-label="Journal session" value={view.scope?.history ? "history" : "current"}
        onChange={event => onScope(event.target.value === "history")}>
        <option value="current">Current session</option><option value="history">Previous sessions</option>
      </select></label>}
      <label>Setup <select aria-label="Option signal setup" value={view.setup} onChange={event => onSetup(event.target.value)}>
        <option value="">All setups</option>{view.choices.map(id => <option key={id} value={id}>{setupLabel(id)}</option>)}
      </select></label>
      {validMs(snapshot?.observed_through_ms) && <small>Last confirmed candle {journalTime(snapshot.observed_through_ms)} IST</small>}
    </div>
    {loading && <p role="status">Loading journal…</p>}
    {(error || transport === "reconnecting") && <p role="status" className="option-journal-warning">{error || "Journal stream reconnecting."}{items.length > 0 ? " Showing last received plans." : ""}</p>}
    {!contract && <>
      {snapshot?.resumption_research && <p className="option-journal-muted">MTF resumption · Research only · {reasonText(snapshot.resumption_research.reason) || reasonText(snapshot.resumption_research.status)}{snapshot.resumption_research.target_expiry && ` · Paper expiry ${snapshot.resumption_research.target_expiry}`}{snapshot.resumption_research.setup_version && ` · ${snapshot.resumption_research.setup_version}`}{validMs(snapshot.resumption_research.observed_through_ms) && ` · Observed through ${journalTime(snapshot.resumption_research.observed_through_ms)} IST`}</p>}
      {adaptive && <details className="option-journal-fold">
        <summary>Adaptive paper comparison · {adaptive.reference_sessions} prior spot sessions</summary>
        <p>Compares 15m directional efficiency with the same time of day in prior sessions. Outcomes are measured on the existing paper plans.</p>
        {adaptive.comparison?.length ? adaptive.comparison.map(row => <p key={row.trigger + row.expiry_route}>
          {row.trigger} · {expiryRoute[row.expiry_route]} · {row.paired} of {row.opportunities} comparable · {row.closed} closed
          {row.paired > 0 && ` · Baseline ${amountText(row.baseline_net)} · With filter ${amountText(row.filter_net)}`}
        </p>) : <p>Collecting paired paper outcomes.</p>}
      </details>}
      {snapshot && <p className="option-journal-muted">{reason || readable(snapshot.status)}{snapshot.regime && ` · Last confirmed 5m regime ${reasonText(snapshot.regime)}`}{breadth?.status && ` · Breadth ${readable(breadth.status)}`}{breadth?.reason && ` · ${reasonText(breadth.reason)}`}</p>}
      {(snapshot || livePattern) && <DevelopingPatterns latest={livePattern} transport={transport} now={now} />}
      {snapshot && <CurrentContext context={snapshot.higher_timeframe} />}
      {Number.isFinite(breadth?.coverage) && <p className="option-journal-muted">Constituent coverage {chance(breadth.coverage)}
        {Number.isFinite(breadth.up) && ` · Advancing ${chance(breadth.up)}`}{Number.isFinite(breadth.down) && ` · Declining ${chance(breadth.down)}`}</p>}
      {typeof model?.eligible === "boolean" && <p className="option-journal-muted">{model.eligible ? "Validated alert bands available" : "Research only"}
        {Number.isInteger(model.sessions) && ` · ${model.sessions} evidence sessions`}{model.reason && ` · ${reasonText(model.reason)}`}</p>}
      <Feedback value={snapshot?.feedback} />
      {snapshot && <PaperComparison comparison={snapshot.comparison} setup={view.setup} symbol={symbol} />}
      {(snapshot?.latency || journal.transitMs != null || journal.chartLatency) &&
        <SignalTiming latency={snapshot?.latency} transitMs={journal.transitMs} chartLatency={journal.chartLatency} />}
      {snapshot && view.scope && !view.scope.history && coverage?.regular_session && <p className="option-journal-muted">
        {coverage.entry_observed_closes} of {coverage.entry_elapsed_closes} elapsed entry-window closes observed
        {validMs(coverage.first_close_ms) && ` · First observation ${journalTime(coverage.first_close_ms, true)} IST`}
      </p>}
    </>}
    {snapshot && !items.length && contract && <p>No matching plans for this contract in the loaded results.</p>}
    {snapshot && !items.length && !contract && <p>No journaled plans for {symbol}{view.setup && ` · ${setupLabel(view.setup)}`} {view.scope
      ? view.scope.history ? "in the loaded previous sessions." : `for the current session (${view.scope.day} IST).` : "in this window."}</p>}
    {items.length > 0 && <div className="option-journal-body">
      <div className="option-journal-list" role="group" aria-label="Journaled plans">
        {items.map(plan => <button type="button" key={plan.id} aria-pressed={selected?.id === plan.id}
          onClick={() => onSelect(plan.id)}><time>{journalTime(plan.decision_ms)}</time><b>{sideLabel(plan)} {setupLabel(plan.setup)}</b>
          <span>{journalStatuses[plan.status]}</span></button>)}
      </div>
      {selected && <PlanDetail plan={selected} />}
    </div>}
    {!contract && items.some(row => row.kind === "experiment" || row.research_only) &&
      <p className="option-journal-muted" aria-label="Research chart marker key">Paper markers · ● Research event · ↑ Call fill · ↓ Put fill · ■ Exit. Select a marker for the trade details.</p>}
    {nextBefore != null && (!view.scope || view.scope.history || journal.items.at(-1)?.session === view.scope.day) &&
      <button className="option-journal-more" type="button" disabled={loadingMore} onClick={loadMore}>{loadingMore ? "Loading…" : "Earlier plans"}</button>}
    {moreError && <p role="status" className="option-journal-warning">{moreError}</p>}
  </section>;
}
