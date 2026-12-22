import { useState } from "react";
import { priceText, timeText } from "./chartPresentation";

const labels = { active:"Active", target:"Target hit", stop:"Stop hit", ambiguous:"Both levels touched",
  time_exit:"Timed exit", session_exit:"Session exit", data_gap:"Data gap", retracted:"Retracted" };
const knownExits = new Set(["target","stop","time_exit","session_exit"]);
const originText = origin => origin === "observed" ? "Observed" : origin === "replay" ? "Replay" : "Unknown";
const number = value => Number.isFinite(value) ? priceText(value) : "—";
const points = value => Number.isFinite(value) ? (value > 0 ? "+" : "") + priceText(value) : "—";

export function performanceRows(summary) {
  const groups = new Map();
  for (const row of summary) {
    const key = row.strategy_id + "/" + row.origin;
    const group = groups.get(key) || { key, strategy:row.strategy_id, origin:row.origin, counts:{}, net:0, scored:0 };
    group.counts[row.status] = (group.counts[row.status] || 0) + row.count;
    if (knownExits.has(row.status) && Number.isFinite(row.net_points)) {
      group.net += row.net_points; group.scored += row.count;
    }
    groups.set(key, group);
  }
  return [...groups.values()].sort((a,b) => a.key.localeCompare(b.key));
}

function SignalRows({rows, active}) {
  if (!rows.length) return <p>{active ? "No active signals for these strategies." : "No signals on this ledger page."}</p>;
  return <div className="research-table-scroll"><table><thead><tr>
    <th>Decision · IST</th><th>Strategy</th><th>Signal</th><th>Entry</th><th>Stop</th><th>Target</th>
    {!active && <><th>Result</th><th>Exit · IST</th><th>Exit level</th><th>Index pts</th></>}
    <th>Source</th></tr></thead>
    <tbody>{rows.map(row => <tr key={row.id}>
      <td>{timeText(row.decision_time)}</td><td>{row.strategy_name}</td>
      <td className={row.direction === "CE" ? "research-up" : "research-down"}>{row.direction === "CE" ? "Buy call" : "Buy put"}</td>
      <td>{number(row.entry)}</td><td>{number(row.stop)}</td><td>{number(row.target)}</td>
      {!active && <><td>{labels[row.status] || row.status}</td><td>{row.exit_time ? timeText(row.exit_time) : "—"}</td>
        <td>{number(row.exit_price)}</td><td>{points(row.result_points)}</td></>}
      <td>{originText(row.origin)}</td></tr>)}</tbody></table></div>;
}

export default function StrategyResultsPane({ledger, catalog, enabled, replaying = false}) {
  const [section, setSection] = useState("Active");
  const data = ledger.data;
  const metrics = data ? performanceRows(data.summary) : [];
  return <section className="strategy-results" aria-label="Strategy signals and results">
    <header><div><strong>{replaying ? "Replay strategy results" : "Strategy results"}</strong><span>1m decisions · Index levels and points</span></div>
      <div role="group" aria-label="Results view">{["Active","Ledger","Performance"].map(name =>
        <button type="button" className={section === name ? "selected" : ""} aria-pressed={section === name}
          key={name} onClick={() => setSection(name)}>{name}{name === "Active" && data ? " · " + data.active.length : ""}</button>)}</div>
    </header>
    {!enabled ? <p>Waiting for an eligible strategy on this chart.</p> : <>
      {ledger.loading && <p role="status">Loading signal ledger…</p>}
      {ledger.error && <p role="status" className="chart-analysis-warning">{ledger.error}</p>}
      {data && <>
        {ledger.stale && <p role="status" className="chart-analysis-warning">Last received {timeText(data.as_of_ms/1000)} IST · awaiting refresh.</p>}
        {section === "Active" && <SignalRows rows={data.active} active />}
        {section === "Ledger" && <><SignalRows rows={data.records} />
          {(ledger.hasPrevious || ledger.hasNext) && <div className="research-paging">
            <button type="button" disabled={!ledger.hasPrevious} onClick={ledger.previousPage}>Newer signals</button>
            <button type="button" disabled={!ledger.hasNext} onClick={ledger.nextPage}>Older signals</button></div>}</>}
        {section === "Performance" && (metrics.length ? <><div className="research-table-scroll"><table><thead><tr>
          <th>Strategy</th><th>Source</th><th>Target hits</th><th>Stop hits</th><th>Timed exits</th><th>Session exits</th>
          <th>Ambiguous</th><th>Data gaps</th><th>Retracted</th><th>Scored</th><th>Index pts</th></tr></thead><tbody>
          {metrics.map(item => <tr key={item.key}><td>{catalog?.strategies.find(strategy => strategy.id === item.strategy)?.name || item.strategy}</td>
            <td>{originText(item.origin)}</td>{["target","stop","time_exit","session_exit","ambiguous","data_gap","retracted"].map(status =>
              <td key={status}>{item.counts[status] || 0}</td>)}<td>{item.scored}</td><td>{points(item.scored ? item.net : null)}</td></tr>)}
        </tbody></table></div><p>Index points sum completed signals with a known exit. Both-level touches have unknown order.</p></>
          : <p>No recorded results for these strategies.</p>)}
      </>}
    </>}
  </section>;
}
