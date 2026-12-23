import { useMemo, useState } from "react";
import { colorPnL, fmtNum, fmtPct } from "@/lib/fmt";
import { journalTime, validMs } from "@/lib/s5JournalTime";
import { dimensions, groupLabel, replayOutcomes, scoreOutcomes } from "@/lib/astraPerformance";

const money = n => n == null ? "—" : "₹" + fmtNum(n);
const duration = ms => ms == null ? "—" : ms < 60000 ? fmtNum(ms / 1000, 1) + " s" : fmtNum(ms / 60000, 1) + " min";
const multiple = r => r == null ? "—" : fmtNum(r) + "R";
const filterKeys = ["symbol", "strategy", "side", "dte"];
const control = "h-8 rounded-md border border-input bg-background px-2 text-xs";

function breakdown(attempts, dimension) {
  const groups = new Map();
  for (const item of attempts) {
    const label = groupLabel(item, dimension);
    if (!groups.has(label)) groups.set(label, []);
    groups.get(label).push(item);
  }
  return [...groups].sort(([a], [b]) => a.localeCompare(b, "en", { numeric: true }))
    .map(([label, group]) => [label, scoreOutcomes(group)]);
}

function Results({ stats }) {
  if (!stats.closed) return <p className="rounded-md bg-muted/40 p-3 text-muted-foreground">
    No fully priced exits in this selection. Returns and win rate are unavailable.</p>;
  const cells = [
    ["Closed net", money(stats.net)], ["Win rate", fmtPct(stats.winRate)],
    ["Expectancy", multiple(stats.expectancy)], ["Profit factor", fmtNum(stats.profitFactor)],
    ["Realized drawdown", money(stats.drawdown)], ["Mean hold", duration(stats.heldMs)],
    ["Avg win", fmtPct(stats.avgWin)], ["Avg loss", fmtPct(stats.avgLoss)],
    ["Mean MFE", money(stats.mfe)], ["Mean MAE", money(stats.mae)],
    ["Best win streak", stats.best], ["Longest loss streak", stats.worst],
  ];
  return <>
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
      <span>{stats.wins} wins · {stats.losses} losses · {stats.flat} flat</span>
      <span aria-hidden="true" className="flex h-1.5 min-w-24 max-w-64 flex-1 overflow-hidden rounded-full bg-muted">
        <span className="bg-success" style={{ width: stats.winRate + "%" }} />
        <span className="bg-danger" style={{ width: 100 * stats.losses / stats.closed + "%" }} />
      </span>
      <span className="ml-auto text-muted-foreground">Gross {money(stats.gross)} · Costs {money(stats.fees)}</span>
    </div>
    <dl className="grid grid-cols-2 gap-x-3 gap-y-2 rounded-md bg-muted/40 p-3 sm:grid-cols-3 lg:grid-cols-6">
      {cells.map(([title, value]) => <div key={title}>
        <dt className="text-muted-foreground">{title}</dt>
        <dd className={"break-words font-mono text-sm font-semibold " + (title === "Closed net" ? colorPnL(stats.net) : "")}>{value}</dd>
      </div>)}
    </dl>
  </>;
}

function Dashboard({ result }) {
  const [filters, setFilters] = useState({});
  const [by, setBy] = useState("strategy");
  const { attempts, gaps, orphans, rejected } = useMemo(() => replayOutcomes(result), [result]);
  const selected = attempts.filter(item =>
    filterKeys.every(k => !filters[k] || groupLabel(item, k) === filters[k]));
  const stats = scoreOutcomes(selected);
  return <div className="space-y-3 border-t border-border px-4 py-3 tabular-nums">
    <p className="text-muted-foreground">Full replay through {journalTime(result.through_ms, true)} IST · {attempts.length} signals · {rejected} rejection receipts · {gaps} feed gaps</p>
    {orphans > 0 && <p className="text-warning">{orphans} unmatched receipts excluded. Inspect the replay journal.</p>}
    <div className="flex flex-wrap items-end gap-2">
      {filterKeys.map(k => <label key={k} className="grid gap-1 text-muted-foreground">{dimensions[k]}
        <select aria-label={"Performance " + dimensions[k]} className={control + " text-foreground"}
          value={filters[k] || ""} onChange={event => setFilters({ ...filters, [k]: event.target.value })}>
          <option value="">All</option>
          {[...new Set(attempts.map(r => groupLabel(r, k)))].sort().map(v => <option key={v}>{v}</option>)}
        </select>
      </label>)}
      <label className="ml-auto grid gap-1 text-muted-foreground">Group by
        <select aria-label="Performance breakdown" value={by} className={control + " text-foreground"}
          onChange={event => setBy(event.target.value)}>
          {Object.entries(dimensions).map(([k, name]) => <option key={k} value={k}>{name}</option>)}
        </select>
      </label>
    </div>
    <div aria-live="polite">
      <strong>{stats.closed} closed of {stats.signals} selected</strong>
      <span className="text-muted-foreground"> · {stats.pending} pending · {stats.unfilled} unfilled · {stats.open} open · {stats.gaps} affected by gaps</span>
      {stats.inconsistent > 0 && <span className="text-warning"> · {stats.inconsistent} inconsistent or unpriced</span>}
      {stats.openPartials > 0 && <p className="text-muted-foreground">Excluded from closed net · {money(stats.openPartialNet)} realized on open positions.</p>}
    </div>
    <Results stats={stats} />
    {selected.length > 0 && <div className="overflow-x-auto">
      <table aria-label="Replay performance breakdown" className="w-full text-right [&_th]:px-2 [&_th]:py-2 [&_th]:font-medium [&_td]:px-2 [&_td]:py-2 [&_td]:whitespace-nowrap">
        <thead className="bg-muted/60 text-muted-foreground"><tr>
          <th scope="col" className="text-left">{dimensions[by]}</th>
          {["Signals", "Closed", "Win rate", "Net", "Avg R", "Profit factor", "Drawdown", "MFE", "MAE"].map(h =>
            <th scope="col" key={h}>{h}</th>)}
        </tr></thead>
        <tbody>{breakdown(selected, by).map(([label, s]) =>
          <tr key={label} className="border-t border-border hover:bg-muted/30">
            <th scope="row" className="text-left">{label}</th>
            <td>{s.signals}</td><td>{s.closed}</td><td>{fmtPct(s.winRate)}</td>
            <td className={colorPnL(s.net)}>{money(s.net)}</td><td>{multiple(s.expectancy)}</td>
            <td>{fmtNum(s.profitFactor)}</td><td>{money(s.drawdown)}</td><td>{money(s.mfe)}</td><td>{money(s.mae)}</td>
          </tr>)}</tbody>
      </table>
    </div>}
    <p className="text-muted-foreground">
      Only fully closed positions count, including priced exits after gaps. Net includes all partial exits and modeled costs. Returns use the entry premium paid.
      R uses risk reserved at signal time. Drawdown follows realized cash flows. MFE and MAE are mean bid excursions per unit before costs.
      Confirmation groups show simultaneous support. A dash marks insufficient evidence or an undefined ratio.
    </p>
  </div>;
}

export default function AstraPerformance({ result }) {
  const [expanded, setExpanded] = useState(false);
  if (!result?.verified || result.version !== "astra-replay-v1" || !validMs(result.through_ms) ||
      !Array.isArray(result.receipts)) return null;
  return <details aria-label="Hypothetical performance" className="border-t border-border"
    onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary className="cursor-pointer px-4 py-3 font-semibold">
      Replay performance <span className="ml-2 font-normal text-muted-foreground">
        {result.synthetic ? "Synthetic sample · " : ""}Hypothetical · {result.session}
      </span>
    </summary>
    {expanded && <Dashboard key={result.checkpoint?.digest || result.session + result.through_ms} result={result} />}
  </details>;
}
