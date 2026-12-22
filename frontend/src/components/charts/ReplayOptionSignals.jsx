import { journalStatuses, journalTime, setupLabel } from "../../lib/optionSignalJournal";
import { priceText } from "./chartPresentation";

export default function ReplayOptionSignals({ plans, loading, selected, onSelect }) {
  return <section className="strategy-results" aria-label="Recorded paper signals">
    <header><div><strong>Recorded paper signals</strong><span>Through the replay close</span></div></header>
    {loading && !plans && <p role="status">Loading recorded paper signals…</p>}
    {!loading && !plans && <p>Recorded paper signals are unavailable.</p>}
    {plans?.length === 0 && <p>No paper signals were recorded by this replay close.</p>}
    {plans?.length > 0 && <div className="research-table-scroll">
      <table>
        <thead><tr><th>Decision · IST</th><th>Setup</th><th>Contract</th><th>Status</th></tr></thead>
        <tbody>{plans.map(plan => <tr key={plan.id}>
          <td><button type="button" aria-pressed={plan.id === selected?.id}
            onClick={() => onSelect(plan.id)}>{journalTime(plan.decision_ms)}</button></td>
          <td>{setupLabel(plan.setup)}</td>
          <td>{plan.contract ? `${plan.contract.strike} ${plan.side} · ${plan.contract.expiry}` : plan.side}</td>
          <td>{journalStatuses[plan.status]}</td>
        </tr>)}</tbody>
      </table>
    </div>}
    {selected && <div aria-label="Selected paper signal">
      {Number.isFinite(selected.entry_spot) && <p>Index entry {priceText(selected.entry_spot)} · Invalidation {priceText(selected.invalid_spot)} · Target {priceText(selected.target_spot)}</p>}
      {Number.isFinite(selected.fill_price) && <p>Paper fill ₹{priceText(selected.fill_price)} at {journalTime(selected.filled_ms, true)} IST</p>}
      {Number.isFinite(selected.exit_price) && <p>Paper exit ₹{priceText(selected.exit_price)} at {journalTime(selected.exit_ms, true)} IST</p>}
      {(selected.blocker || selected.exit_reason) && <p>{selected.blocker || selected.exit_reason}</p>}
    </div>}
  </section>;
}
