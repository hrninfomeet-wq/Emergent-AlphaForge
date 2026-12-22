import { useCallback, useMemo, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { History, X } from "lucide-react";
import { chartAnalysisApi } from "../../lib/chartAnalysisApi";
import { normalizeBars } from "../../lib/chartModel";
import ChartCanvas from "./ChartCanvas";
import { priceText } from "./chartPresentation";
import { useResearchRequest } from "./useChartAnalysis";
import "./premiumResults.css";

const EMPTY = [];
const labels = { pending: "Limit pending", missed: "No fill", open: "Open", closed: "Closed",
  unknown: "Fill unknown", unresolved: "Exit unknown" };
const descriptions = {
  recorded: "Chart records · Signals saved while the study was running. Fills use option candles.",
  paper: "Paper quotes · Ranked index attempts using sampled asks and bids. Unknowns have no return.",
  replay: "Bar replay · Reconstructed from archived candles and timestamped chains. This can differ from a saved signal.",
  candles: "Candle study · Guarded pullback only · No chain ranking or scalps · Modeled exit by 15:00 IST.",
};
const stamp = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const session = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", year: "numeric" });
const money = value => Number.isFinite(value) ? priceText(value) : "—";
const cash = value => Number.isFinite(value) ? (value < 0 ? "−" : value > 0 ? "+" : "") + "₹" + priceText(Math.abs(value)) : "—";
const dateLabel = day => session.format(new Date(day + "T09:15:00+05:30"));
const filled = row => ["open", "closed", "unresolved"].includes(row.status);
const closed = row => row.status === "closed" && Number.isFinite(row.net);
const exitLabel = name => ({ stop: "Stop", target: "T2", time: "Time", limit: "Limit", quote_gap: "Quote gap",
  entry_gap: "Entry gap", invalidated: "Invalidated", stream_overflow: "Stream gap" })[name] || name?.replaceAll("_", " ");

export function validHistory(data, params) {
  const exact = Boolean(params.expiry);
  const fields = exact ? ["instrument_key", "expiry", "strike", "option_type"] : ["instrument_key"];
  const matches = c => fields.every(key => c?.[key] === params[key]);
  return data?.version === "af-flow-1" && matches(data.instrument) &&
    data.instrument.kind === (exact ? "option" : "index") &&
    data.index_key === (exact ? data.instrument.underlying_key : params.instrument_key) &&
    typeof descriptions[data.source] === "string" && (!params.source || data.source === params.source) &&
    data.strict_chop === Boolean(params.strict_chop) && (!params.day || data.day === params.day) &&
    Array.isArray(data.sessions) && data.sessions.includes(data.day) &&
    data.sessions.every(day => /^\d{4}-\d{2}-\d{2}$/.test(day) && Number.isFinite(Date.parse(day))) &&
    Number.isSafeInteger(data.as_of_ms) && data.as_of_ms <= Date.now() + 5000 &&
    Array.isArray(data.signals) && data.signals.every(row => row?.id && row.contract?.underlying_key === data.index_key &&
      (!exact || matches(row.contract)) && Object.hasOwn(labels, row.status) &&
      Number.isSafeInteger(row.decision_ms) && row.decision_ms <= data.as_of_ms &&
      Number.isSafeInteger(row.entry_ms) && row.entry_ms <= data.as_of_ms &&
      (row.exit_ms == null || row.exit_ms <= data.as_of_ms));
}

export function Rows({ rows, instrument, selected, onSelect }) {
  return <div className="premium-results-scroll"><table><thead><tr>
    <th>Signal · IST</th><th>Contract · Expiry</th><th>Outcome</th><th>Limit</th><th>Entry</th>
    <th>SL</th><th>T1 / T2</th><th>Exit</th><th>Net · 1 lot</th>
  </tr></thead><tbody>{rows.map(row => {
    const c = row.contract || instrument;
    const contract = <>{c.strike} {c.option_type}<small>{dateLabel(c.expiry)}</small></>;
    return <tr key={row.id} data-selected={selected === row.id}>
      <td>{stamp.format(row.decision_ms)}</td>
      <td>{onSelect ? <button type="button" onClick={() => onSelect(row.id)}
        aria-label={`Inspect ${c.strike} ${c.option_type} at ${stamp.format(row.decision_ms)}`}
        aria-pressed={selected === row.id}>{contract}</button> : contract}</td>
      <td><span className={"premium-state is-" + row.status}>{labels[row.status]}</span>
        {row.exit_reason && <small>{exitLabel(row.exit_reason)}</small>}
        {row.status === "closed" && row.entry_ms === row.exit_ms && <small>Same 1m candle</small>}</td>
      <td>{money(row.limit ?? (!filled(row) ? row.entry : null))}</td>
      <td>{filled(row) ? <>{money(row.entry)}<small>{stamp.format(row.entry_ms)}</small></> : "—"}</td>
      <td>{money(row.stop)}</td><td>{money(row.target1)} / {money(row.target2)}</td>
      <td>{row.status === "closed" ? <>{money(row.exit)}<small>{stamp.format(row.exit_ms)}</small></> : "—"}</td>
      <td className={closed(row) ? row.net < 0 ? "loss" : "gain" : ""}>{closed(row) ? cash(row.net) : "—"}</td>
    </tr>;
  })}</tbody></table></div>;
}

export function PremiumResults({ signals, instrument, flow, replaying, strict, message }) {
  const rows = signals || EMPTY;
  return <section className="premium-results" aria-label="Premium signal results">
    <header><strong>{flow ? "Flow v2" : "Afternoon pullback"}{strict ? " · Strict" : ""} results</strong>
      <span>{replaying ? "Replay" : flow ? "Chart records" : "Current session"} · Option premiums in ₹ · Modeled fills</span>
      {!!rows.length && <span>{rows.filter(closed).length} closed / {rows.length} {rows.length === 1 ? "signal" : "signals"}</span>}</header>
    {rows.length ? <Rows rows={rows} instrument={instrument} /> :
      <p>{message || "No premium signal in this session."}{!replaying && flow ? " Open Flow history for past sessions." : ""}</p>}
  </section>;
}

// Descriptive only. Exclude the partial fill minute, the exit candle and any
// future context displayed to the right of the exit. Never bridge missing bars.
export function optionProgress(row, series) {
  const risk = row.entry - row.stop;
  if (!closed(row) || !Array.isArray(series) || !Number.isFinite(risk) || risk <= 0 ||
      !Number.isSafeInteger(row.entry_ms) || !Number.isSafeInteger(row.exit_ms)) return null;
  const start = Math.ceil(row.entry_ms / 60000) * 60;
  const end = Math.floor(row.exit_ms / 60000) * 60;
  const elapsed = series.filter(b => b.time >= start && b.time < end);
  if (!elapsed.length || elapsed.length * 60 !== end - start ||
      elapsed.some((b,i) => b.time !== start + 60*i || !Number.isFinite(b.close) || b.close <= 0 || !(b.volume > 0))) return null;
  const moves = elapsed.map(b => (b.close - row.entry) / risk);
  return { risk, third: moves[2], best: Math.max(...moves), worst: Math.min(...moves), count: moves.length };
}

const inRisk = v => (v > 0 ? "+" : "") + v.toFixed(2) + "R";
function Progress({ row, series }) {
  const stats = optionProgress(row, series);
  if (!stats) return null;
  return <div className="premium-progress" aria-label="Option price movement before exit">
    <span>Option closes before exit · {stats.count} full {stats.count === 1 ? "minute" : "minutes"}</span>
    {stats.third != null && <span>3rd close <b>{inRisk(stats.third)}</b></span>}
    <span>Best <b>{inRisk(stats.best)}</b></span><span>Worst <b>{inRisk(stats.worst)}</b></span>
    <span>1R = entry − SL = ₹{money(stats.risk)} · Before costs</span>
  </div>;
}

function ReviewChart({ data, row, background, settings, view }) {
  const isIndex = view === "index";
  const series = isIndex ? data.charts?.index : data.charts?.options?.[row.id];
  const bars = useMemo(() => {
    // Center the one-minute context on the actual event, including both
    // markers. Long trades can be inspected by panning back to the setup.
    const end = Math.min(data.as_of_ms, (row.exit_ms || row.entry_ms) + 16 * 60000);
    return normalizeBars(series || EMPTY).filter(b => (b.time + 60)*1000 <= end && b.time*1000 >= row.decision_ms - 65*60000);
  }, [series, data.as_of_ms, row]);
  const instrument = useMemo(() => isIndex
    ? {kind: "index", instrument_key: data.index_key, symbol: data.symbol}
    : {...row.contract, symbol: `${data.symbol} ${row.contract.strike} ${row.contract.option_type}`}, [isIndex, row, data]);
  const signals = useMemo(() => [{ ...row, history: true, candleStudy: data.source === "candles" }], [row, data.source]);
  const decision = row.decision_ms - 60000;
  if (!bars.some(b => b.time*1000 === decision)) return <p className="premium-empty">
    {isIndex ? "Index" : "Dated option"} candles are unavailable for this signal. The recorded levels remain above.</p>;
  return <ChartCanvas instrument={instrument} timeframe="1m" chartBackground={background}
    bars={bars} configs={EMPTY} volumeAvailable={!isIndex} positions={EMPTY} now={data.as_of_ms}
    tradingDisabled replaying showDrawingTools={false} showFullscreenControl={false}
    premiumSignals={signals} analysisSettings={settings} />;
}

function SessionReview({ subject, initialDay, strict, background, settings }) {
  const [day, setDay] = useState(initialDay);
  const [source, setSource] = useState(null);
  const [indexKey, setIndexKey] = useState(null);
  const [selected, setSelected] = useState(null);
  const [view, setView] = useState(subject.expiry ? "option" : "index");
  const [filter, setFilter] = useState(Boolean(strict));
  const [retry, setRetry] = useState(0);
  const identity = JSON.stringify({ ...(indexKey ? { instrument_key: indexKey } : subject), day, source, strict_chop: filter, retry });
  const read = useCallback(async signal => {
    const params = JSON.parse(identity);
    const frame = await chartAnalysisApi.premiumHistory(params, { signal });
    if (!validHistory(frame, params)) throw new Error("Flow history mismatch");
    return frame;
  }, [identity]);
  const request = useResearchRequest(identity, read, 0, "Could not load this session. Check the dated contract or try again.");
  const data = request.data;
  const scope = data?.source === "candles" ? "09:30 ATM" : "Ranked strikes";
  const row = data?.signals.find(v => v.id === selected) || data?.signals[0];
  const reset = () => { setSource(null); setSelected(null); };
  return <>
    <header><div><Dialog.Title>Flow v2 history</Dialog.Title>
      <Dialog.Description>Read-only · 1m decisions · IST · Premium prices in ₹</Dialog.Description></div>
      <Dialog.Close type="button" aria-label="Close Flow history"><X size={18} /></Dialog.Close></header>
    {request.error ? <p role="alert">{request.error} <button type="button" onClick={() => setRetry(r => r+1)}>Retry</button></p>
      : !data ? <p role="status" className="premium-empty">Loading dated signals…</p> : <>
        <div className="premium-history-filters">
          <label>Session <select aria-label="Flow history session" value={data.day}
            onChange={e => { setDay(e.target.value); reset(); }}>
            {data.sessions.map(d => <option key={d} value={d}>{dateLabel(d)}{data.candle_only?.includes(d) ? " · Candles" : ""}</option>)}
          </select></label>
          {subject.expiry ? <label>Scope <select value={indexKey || ""} aria-label="Flow history scope"
            onChange={e => { setIndexKey(e.target.value || null); setDay(data.day); reset(); }}>
            <option value="">{data.symbol} {subject.strike} {subject.option_type} · {dateLabel(subject.expiry)}</option>
            <option value={data.index_key}>{data.symbol} index · {scope}</option>
          </select></label> : <strong>{data.symbol} index · {scope}</strong>}
          <label><input type="checkbox" checked={filter} onChange={e => { setDay(data.day); setFilter(e.target.checked); setSelected(null); }} />
            Strict sideways filter</label>
        </div>
        <div className="premium-history-modes" role="group" aria-label="Flow history source">
          {[["recorded", "Chart records", data.recorded_count], ["paper", "Paper quotes", data.paper_count],
            ["replay", "Bar replay"], ["candles", "Candle study"]].map(([key, label, count]) =>
            <button type="button" key={key} aria-pressed={data.source === key}
              onClick={() => { setDay(data.day); setSource(key); setSelected(null); }}>
              {label}{count != null && ` · ${count}`}</button>)}
        </div>
        <p className="premium-history-note">{data.study_note && <strong>{data.study_note} · </strong>}{descriptions[data.source]}
          {data.closing_candles && (["replay","candles"].includes(data.source)
            ? " Includes after-close candles." : " Chart uses after-close candles. Recorded outcomes are unchanged.")}</p>
        {row ? <>
          <Rows rows={data.signals} selected={row.id} onSelect={setSelected} />
          <Progress row={row} series={data.charts?.options?.[row.id]} />
          <div className="premium-chart-heading">
            <div role="group" aria-label="Inspect historical chart">
              <button type="button" aria-pressed={view === "index"} onClick={() => setView("index")}>{data.symbol} index</button>
              <button type="button" aria-pressed={view === "option"} onClick={() => setView("option")}>
                {row.contract.strike} {row.contract.option_type} option</button>
            </div>
            <span>{row.reason || "Flow v2"} · {dateLabel(row.contract.expiry)} expiry</span>
          </div>
          <ReviewChart key={identity + row.id + view} {...{ data, row, background, settings, view }} />
        </> : <p className="premium-empty">{data.reason || "No matching setup for this session."}</p>}
      </>}
  </>;
}

export function FlowHistory(props) {
  return <Dialog.Root>
    <Dialog.Trigger asChild><button type="button" className="flow-history-trigger" title="Review previous Flow v2 sessions">
      <History size={14} aria-hidden="true" /> Flow history
    </button></Dialog.Trigger>
    <Dialog.Portal>
      <Dialog.Overlay className="chart-date-jump-overlay" />
      <Dialog.Content className="premium-history-dialog"><SessionReview {...props} /></Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}
