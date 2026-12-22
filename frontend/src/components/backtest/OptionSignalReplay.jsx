import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { fmtInt, fmtNum, fmtPct, fmtPnL, tsToDateTime, tsToIstDate } from "@/lib/fmt";

const DAY = 86400000;
const triggers = ["1m", "5m"];
const fields = [
  ["signals", "Signals", fmtInt], ["fills", "Filled", fmtInt], ["closed", "Closed", fmtInt],
  ["no_fills", "No fill", fmtInt], ["unavailable", "Unavailable", fmtInt],
  ["unresolved", "Unresolved", fmtInt], ["wins", "Net wins", fmtInt],
  ["net_pnl_inr", "Net P&L (₹)", fmtPnL], ["charges_inr", "Charges (₹)", fmtNum],
  ["spread_inr", "Modeled spread (₹)", fmtNum], ["max_drawdown_inr", "Realized drawdown (₹)", fmtNum],
];
const inputStyle = "mt-1 block rounded border border-line bg-bg-2 px-2 py-1.5 text-sm text-foreground";
const tableStyle = "w-full text-left text-xs [&_th]:p-2 [&_td]:p-2 [&_th]:font-medium [&_tr]:border-b [&_tr]:border-line";

function Contract({ strike, side, expiry, identity }) {
  if (strike == null || !expiry) return <span>Unavailable</span>;
  return <span title={identity || undefined}>{strike} {side} · {expiry}</span>;
}

function ReplayResult({ result }) {
  const { arms, coverage, observed = [], methodology } = result;
  return <div className="space-y-3" aria-live="polite">
    <p className="text-xs text-dim">{result.symbol} · {result.start} to {result.end} IST · {fmtInt(coverage.evaluated_sessions)} of {fmtInt(coverage.expected_sessions)} regular sessions evaluated · {fmtInt(coverage.spot_bars)} index minutes</p>
    {(coverage.missing_spot_bars > 0 || coverage.evaluated_sessions < coverage.expected_sessions) &&
      <p className="text-xs text-warning">Coverage is incomplete. Missing index minutes: {fmtInt(coverage.missing_spot_bars)}. Results include evaluable contiguous periods only.</p>}
    {result.status === "unavailable" && <p className="text-xs text-warning">Insufficient warehouse data for this comparison. Review the coverage and signal outcomes below.</p>}
    <div className="overflow-x-auto"><table className={tableStyle} aria-label="Trigger comparison">
      <thead><tr><th>Warehouse replay</th><th>1m trigger</th><th>5m trigger</th></tr></thead>
      <tbody>{fields.map(([key, label, render]) => <tr key={key}><th scope="row">{label}</th>
        {triggers.map(tf => <td key={tf}>{render(arms[tf].metrics[key])}</td>)}</tr>)}
        <tr><th scope="row">Win rate on closed trades</th>{triggers.map(tf => {
          const { wins, closed } = arms[tf].metrics;
          return <td key={tf}>{fmtPct(closed > 0 ? 100 * wins / closed : null, 1)}</td>;
        })}</tr></tbody>
    </table></div>
    <p className="text-xs text-dimmer">{methodology.fill_model} · {fmtNum(methodology.spread_pct)}% modeled spread · {methodology.setup_version}</p>
    {!!methodology.same_day_expiry_sessions?.length && <p className="text-xs text-dimmer">Same-day expiry modeled for the session on {methodology.same_day_expiry_sessions.join(", ")}.</p>}
    <p className="text-xs text-dimmer">{methodology.price_availability} Sessions with a frozen chart prefix: {Object.keys(coverage.frozen_prefix_through_ms || {}).length}.</p>
    {triggers.map(tf => <details key={tf} className="rounded border border-line p-2">
      <summary className="cursor-pointer text-sm">{tf} signal outcomes ({arms[tf].trades.length})</summary>
      {arms[tf].trades.length ? <div className="overflow-x-auto"><table className={tableStyle} aria-label={tf + " modeled outcomes"}>
        <thead><tr>{["Decision IST", "Contract", "Result", "Entry IST / ₹", "Exit IST / ₹", "Reason", "Net ₹"].map(s => <th key={s}>{s}</th>)}</tr></thead>
        <tbody>{arms[tf].trades.map((r,i) => <tr key={r.decision_ts_ms + "-" + i}>
          <td>{tsToDateTime(r.decision_ts_ms)}</td><td><Contract strike={r.strike} side={r.side} expiry={r.expiry} identity={r.contract_key} /></td>
          <td>{r.status}</td><td>{tsToDateTime(r.entry_ts_ms) || "—"} / {fmtNum(r.entry_premium)}</td>
          <td>{tsToDateTime(r.exit_ts_ms) || "—"} / {fmtNum(r.exit_premium)}</td><td>{r.reason || "—"}</td><td>{fmtPnL(r.net_pnl_inr)}</td>
        </tr>)}</tbody></table></div> : <p className="pt-2 text-xs text-dim">No signals at this trigger timeframe.</p>}
    </details>)}
    <details className="rounded border border-line p-2">
      <summary className="cursor-pointer text-sm">Observed paper journal ({observed.length})</summary>
      {observed.length ? <div className="overflow-x-auto"><table className={tableStyle} aria-label="Observed chart records">
        <thead><tr>{["Trigger", "Signal IST", "Contract", "State", "Fill IST / ₹", "Exit IST / ₹", "Reason", "Net ₹"].map(s => <th key={s}>{s}</th>)}</tr></thead>
        <tbody>{observed.map(r => <tr key={r.id}><td>{r.trigger_timeframe}</td><td>{tsToDateTime(r.signal_ms)}</td>
          <td><Contract strike={r.contract?.strike} side={r.side} expiry={r.contract?.expiry} identity={r.contract?.instrument_key} /></td>
          <td>{r.status}</td><td>{tsToDateTime(r.filled_ms) || "—"} / {fmtNum(r.fill_price)}</td>
          <td>{tsToDateTime(r.exit_ms) || "—"} / {fmtNum(r.exit_price)}</td><td>{r.exit_reason || r.blocker || "—"}</td><td>{fmtPnL(r.net_rupees)}</td>
        </tr>)}</tbody></table></div> : <p className="pt-2 text-xs text-dim">No recorded chart decisions for this setup and period.</p>}
    </details>
  </div>;
}

export default function OptionSignalReplay({ expanded = false, symbol = "NIFTY", date }) {
  const [open, setOpen] = useState(expanded);
  const lastDay = tsToIstDate(Date.now() - DAY);
  const initialDay = /^\d{4}-\d{2}-\d{2}$/.test(date || "") && date <= lastDay ? date : null;
  const [query, setQuery] = useState(() => ({
    symbol: symbol === "SENSEX" ? symbol : "NIFTY",
    start: initialDay || tsToIstDate(Date.now() - 7 * DAY), end: initialDay || lastDay,
  }));
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef(null);
  useEffect(() => () => active.current?.abort(), []);
  const valid = query.start && query.end && query.end <= lastDay && query.start <= query.end &&
    Date.parse(query.end) - Date.parse(query.start) < 31 * DAY;

  function change(key, value) {
    active.current?.abort();
    active.current = null;
    setQuery(current => ({ ...current, [key]: value }));
    setResult(null); setError(""); setBusy(false);
  }

  async function compare(event) {
    event.preventDefault();
    if (!valid || busy) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true); setError(""); setResult(null);
    try {
      const data = await api.optionSignalReplay(query, controller.signal);
      if (!controller.signal.aborted) setResult(data);
    } catch (err) {
      if (!controller.signal.aborted) {
        const detail = err.response?.data?.detail;
        setError(typeof detail === "string" ? detail : "The comparison could not be loaded. Retry with a shorter date range.");
      }
    } finally {
      if (active.current === controller) { active.current = null; setBusy(false); }
    }
  }

  return <section className="rounded-lg border border-line bg-bg-1" aria-label="Option Signals replay">
    <button type="button" aria-expanded={open} className="w-full p-3 text-left text-sm font-semibold" onClick={() => setOpen(!open)}>
      {open ? "▾" : "▸"} Compare Option Signals · 1m and 5m triggers
    </button>
    {open && <div className="space-y-3 p-3 pt-0">
      <p className="text-xs text-dim">Compare closed-candle entries on actual option premiums. Warehouse fills are modeled. The observed paper journal shows the chart’s recorded fills.</p>
      <form className="flex flex-wrap items-end gap-3" onSubmit={compare}>
        <label className="text-xs text-dim">Index<select className={inputStyle} value={query.symbol} onChange={e => change("symbol", e.target.value)}><option>NIFTY</option><option>SENSEX</option></select></label>
        <label className="text-xs text-dim">From (IST)<input className={inputStyle} type="date" required max={lastDay} value={query.start} onChange={e => change("start", e.target.value)} /></label>
        <label className="text-xs text-dim">Through (IST)<input className={inputStyle} type="date" required min={query.start} max={lastDay} value={query.end} onChange={e => change("end", e.target.value)} /></label>
        <button type="submit" disabled={!valid || busy} className="rounded bg-primary px-3 py-2 text-xs font-semibold text-primary-foreground disabled:opacity-50">{busy ? "Comparing…" : "Compare triggers"}</button>
      </form>
      {!valid && <p className="text-xs text-warning" role="status">Choose up to 31 completed calendar days in chronological order.</p>}
      {error && <p className="text-xs text-warning" role="alert">{error}</p>}
      {result && <ReplayResult result={result} />}
    </div>}
  </section>;
}
