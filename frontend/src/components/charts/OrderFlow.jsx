import { useMemo, useState, useSyncExternalStore } from "react";
import { journalDay } from "../../lib/optionSignalJournal";
import { priceText } from "./chartPresentation";
import { Rows } from "./PremiumResults";
import "./orderFlow.css";

const KEYS = { "NSE_INDEX|Nifty 50": "NIFTY", "BSE_INDEX|SENSEX": "SENSEX" };
const ARMS = { original: "Original", flow: "Flow v2", flow_chop: "Flow v2 strict", pressure: "Order flow" };
const REASONS = {
  spot_gap: "Waiting for continuous index ticks", pair_gap: "Waiting for both option books",
  pair_unavailable: "Waiting for the dated ATM pair", out_of_sync: "Quote clocks differ",
  contract_mismatch: "Checking contract identity", late: "Skipped a late check",
  liquidity: "Spread or size outside limits", participation: "Waiting for volume and depth",
  sideways: "No sustained move", bid_not_holding: "Waiting for the bid to hold",
  opposite_not_fading: "Opposite option still firm", weak_pressure: "Book pressure unconfirmed",
  risk: "Risk too high", cooldown: "Cooling down after an attempt",
  daily_lock: "Daily research limit reached", unknown_lock: "On hold after a quote gap",
  in_trade: "Tracking a paper attempt", signal: "Checking the next ask",
};
const time = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit" });
const stamp = value => Number.isSafeInteger(value) && value > 0;
const positive = x => Number.isFinite(x) && x > 0;
const EMPTY = [];

// One read per workspace, regardless of the number of charts. Never issue an
// execution request. A late response cannot revive a previous subscription.
const listeners = new Set();
let snapshot, timer, request;
const get = () => snapshot;
const disabled = () => undefined;
const skip = () => () => {};
async function read() {
  const controller = new AbortController();
  request = controller;
  const timeout = setTimeout(() => controller.abort(), 4500);
  let value = null;
  try {
    const r = await fetch("/api/charts/orderflow-forward", {
      signal: controller.signal, cache: "no-store", credentials: "omit",
    });
    if (r.ok) value = await r.json();
  } catch { /* Fail closed and retry while the overlay is mounted. */ }
  finally { clearTimeout(timeout); }
  if (controller !== request || !listeners.size) return;
  snapshot = value;
  listeners.forEach(update => update());
  timer = setTimeout(read, 2000);
}
function subscribe(update) {
  listeners.add(update);
  if (listeners.size === 1) read();
  return () => {
    listeners.delete(update);
    if (listeners.size) return;
    clearTimeout(timer);
    request?.abort();
    request = snapshot = undefined;
  };
}

export function pressureSymbol(instrument) {
  const key = instrument?.kind === "option" ? instrument.underlying_key :
    instrument?.kind === "index" ? instrument.instrument_key : null;
  return Object.hasOwn(KEYS, key) ? KEYS[key] : null;
}

function toRow(trade, subject, symbol, data) {
  const c = trade?.contract;
  const underlying = subject.kind === "option" ? subject.underlying_key : subject.instrument_key;
  if (!c || trade.symbol !== symbol || trade.arm !== "pressure" || trade.day !== data.day ||
      c.underlying_key !== underlying || !["CE", "PE"].includes(c.option_type) ||
      !positive(c.strike) || !c.instrument_key || !/^\d{4}-\d{2}-\d{2}$/.test(c.expiry) || c.expiry < data.day ||
      !stamp(trade.decision_ms) || journalDay(trade.decision_ms) !== data.day || trade.decision_ms > data.as_of_ms ||
      !["open", "closed", "pending", "missed", "unknown"].includes(trade.state)) return null;
  if (subject.kind === "option" && !["instrument_key","strike","option_type","expiry"].every(k => c[k] === subject[k]))
    return null;
  const filled = positive(trade.buy) && stamp(trade.bought_ms);
  if (filled && (!stamp(trade.entry_after_ms) || trade.entry_after_ms <= trade.decision_ms ||
      trade.bought_ms < trade.entry_after_ms || trade.bought_ms > data.as_of_ms ||
      !(0 < trade.stop && trade.stop < trade.buy && trade.buy < trade.target1 && trade.target1 < trade.target2))) return null;
  if (["open","closed"].includes(trade.state) && !filled) return null;
  if (trade.state === "closed" && (!stamp(trade.ended_ms) || trade.ended_ms <= trade.bought_ms ||
      trade.ended_ms > data.as_of_ms || !positive(trade.sell) || !Number.isFinite(trade.net))) return null;
  return { id: trade.id, contract: c, decision_ms: trade.decision_ms, status:
    trade.state === "unknown" && filled ? "unresolved" : trade.state,
    filled, pressure: true, entry_ms: trade.bought_ms, entry: trade.buy, limit: trade.limit,
    stop: trade.stop, target1: trade.target1, target2: trade.target2, target1_hit: !!trade.target1_hit,
    exit_ms: trade.ended_ms, exit: trade.sell, net: trade.net,
    exit_reason: trade.reason === "signal" ? null : trade.reason,
    reason: "Sustained bid · opposite leg fading" };
}

export function pressureView(data, instrument, now) {
  const symbol = pressureSymbol(instrument);
  const current = data?.symbols?.[symbol];
  if (!current || !Array.isArray(current.trades) || data.version !== "book-pressure-1" ||
      data.day !== journalDay(now) || !stamp(data.as_of_ms) || data.as_of_ms > now+3000 ||
      now-data.as_of_ms > 15000 || !data.worker?.healthy) return null;
  const rows = current.trades.map(t => toRow(t, instrument, symbol, data)).filter(Boolean);
  const latest = current.latest;
  const active = data.worker.active && latest && data.as_of_ms-latest.decision_ms < 15000;
  const signals = rows.filter(row => ["closed","unresolved"].includes(row.status) || (row.status === "open" && active));
  return { ...current, active, symbol, rows, signals, start: data.started_ms,
    exact: instrument.kind === "option", selected: instrument.strike };
}

export function useOrderFlow(instrument, enabled, now) {
  const data = useSyncExternalStore(enabled ? subscribe : skip, enabled ? get : disabled, disabled);
  const view = useMemo(() => enabled && data && pressureView(data, instrument, now), [data, enabled, instrument, now]);
  return { view, signals: view?.signals || EMPTY, loading: enabled && data === undefined };
}

export function FlowStatus({ view, loading, onFocus }) {
  const [missing, setMissing] = useState(null);
  const latest = view?.latest;
  const live = view?.rows.find(t => t.status === "open" || t.status === "pending");
  const scanned = latest?.strike && latest?.side ? latest.strike + " " + latest.side : "";
  const suffix = scanned && !live ? " · scanning " + scanned : "";
  let label = loading ? "Connecting…" : !view ? "Feed unavailable" : !view.active ? "Scanner idle" :
    (REASONS[latest?.reason] || "Waiting for quotes") + suffix;
  if (view?.active && live) label = live.status === "open" ?
    "Simulated BUY " + live.contract.strike + " " + live.contract.option_type + " · ₹" + priceText(live.entry) :
    "Waiting for a fresh ask · no fill yet";
  if (view && !view.active && !live) label = "Scanner idle · " +
    (view.signals.length ? "Recorded fills" : view.exact ? "No fill for this contract" : "No fills");
  return <div className="chart-premium-status book-paper-state" role="status">
    <strong>Order flow · Paper</strong><span>{label}</span>
    {view?.active && stamp(latest?.decision_ms) && <time>{time.format(latest.decision_ms)} IST</time>}
    {!!view?.signals.length && <div className="book-paper-links">
      <span>View fills</span>
      {view.signals.map(row => <button type="button" key={row.id}
        title={`Show paper BUY at ₹${priceText(row.entry)} · Exp ${row.contract.expiry} · ${row.status}`}
        onClick={() => setMissing(onFocus(row.entry_ms) ? null : row.id)}>
        {time.format(row.entry_ms)} · {row.contract.strike} {row.contract.option_type}
      </button>)}
      {view.signals.some(row => row.id === missing) && <span>Fill candle unavailable. Load earlier bars.</span>}
    </div>}
  </div>;
}

export function FlowComparison({ view, instrument }) {
  if (!view || !stamp(view.start)) return null;
  const { symbol, rows, summary, latest } = view;
  return <section className="premium-results book-paper-results" aria-label="Order flow paper results">
    <header><strong>Order flow · {view.exact ? instrument.strike + " " + instrument.option_type : symbol}</strong>
      <span>Sampled quotes · {rows.length} {rows.length === 1 ? "attempt" : "attempts"}</span></header>
    {rows.length > 0 && <Rows rows={rows} instrument={instrument} />}
    {view.exact && !rows.length && <p>No attempt for this contract. Only matching fills draw arrows.</p>}
    <details>
      <summary>Compare 4 paper strategies · {symbol} · all strikes</summary>
      <p>Since {time.format(view.start)} IST · {view.checks} scanner records · {view.control_checks} control minutes</p>
      {stamp(view.locked_ms) && <p>Order flow stopped taking setups at {time.format(view.locked_ms)} IST
        {view.reasons?.unknown_lock ? " after a quote gap." : " at the daily limit."}</p>}
      {((view.active && !view.control_active) || view.absent > 0 || view.control_gaps > 0) && <p className="loss">
        {view.active && !view.control_active && "Control feed inactive. "}
        {view.absent > 0 && view.absent + " missing scanner checks. "}
        {view.control_gaps > 0 && view.control_gaps + " control minutes with incomplete option data."}</p>}
      <div className="premium-results-scroll"><table aria-label="Paper strategy comparison">
        <thead><tr>{["Strategy","Attempts","Active","Missed","Unknown","Closed","Wins","Net ₹"].map(h => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{Object.entries(ARMS).map(([id,label]) => {
          const s = summary?.[id];
          if (!s) return null;
          return <tr key={id}><th>{label}</th><td>{s.attempts}</td><td>{s.open+s.pending}</td><td>{s.missed}</td>
            <td>{s.unknown}</td><td>{s.closed}</td><td>{s.wins}</td><td className={s.net_inr < 0 ? "loss" : "gain"}>
              {Number.isFinite(s.net_inr) ? priceText(s.net_inr) : "—"}</td></tr>;
        })}</tbody></table></div>
      <p>One lot · Closed simulations after charges. Each strategy keeps its own entry delay and quoting method.
        Queue changes estimate pressure. The feed does not identify the initiating trader.</p>
      {view.active && Number.isFinite(latest?.pressure) && <p>Latest ATM scan · {latest.strike} {latest.side} · Bid ₹{priceText(latest.bid)}
        {" · Ask ₹"}{priceText(latest.ask)} · Pressure {latest.pressure.toFixed(2)} · {latest.volume_lots ?? "—"} lots in 20s</p>}
    </details>
  </section>;
}
