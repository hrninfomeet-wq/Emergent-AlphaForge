import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { apiClient } from "@/lib/api";
import CashSwingStudy from "@/components/CashSwingStudy";
import "@/components/charts/chartTerminal.css";
import "./signalLab.css";

const SYMBOLS = { NIFTY: "NIFTY 50", SENSEX: "SENSEX" };
const RULES = {
  confirmed: "Confirmed break", follow: "Follow gap", fade: "Fade gap", shock: "Opening Shock",
};
const labels = {
  waiting: "Waiting for five completed candles. The first check runs at 09:20:10 IST.",
  outside_regular_session: "No regular opening session on this date.",
  calendar_unverified: "The exchange calendar does not cover this year yet.",
  small_gap: "Gap below 0.30%. No setup.",
  inside_range: "The fifth close stayed within the first three minutes’ range.",
  missing_peer_minutes: "Confirmation unavailable from the other index.",
  missing_opening_minutes: "Incomplete opening candles at the cutoff.",
  missing_daily_close: "No timely prior daily close. The last minute cannot replace it.",
  missing_expiry: "No verified nearest expiry.",
  peer_disagrees: "The other index did not confirm the break.",
  unknown_contract: "Dated contract or lot unavailable.",
  missing_ask: "No eligible opening ask. No simulated fill.",
  missing_bid: "No eligible exit bid. Outcome unresolved.",
  missing_signal_minute: "The option did not have a usable signal candle.",
  unresolved: "Incomplete option history. Outcome unresolved.",
  missing_contract: "No exact contract for this date.",
};
const number = n => n == null ? "—" : n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const money = n => n == null ? "—" : (n < 0 ? "−₹" : "₹") + number(Math.abs(n));
const tone = n => n > 0 ? "lab-gain" : n < 0 ? "lab-loss" : "";
const nameDte = n => n === "all" ? "All expiries" : n === "3" ? "DTE 3+" : "DTE " + n;
const button = (on, activate, label) => (
  <button type="button" key={label} aria-pressed={on} onClick={activate}>{label}</button>
);

function Observation({ row, stats }) {
  const outcome = row.result;
  const policy = row.dte != null ? stats[row.symbol + "/confirmed/" + Math.min(row.dte, 3)] : null;
  return <article className="lab-box">
    <div className="lab-line"><strong>{SYMBOLS[row.symbol]}</strong>
      <span className="font-mono text-dim">{row.expiry && <>DTE {row.dte} · {row.expiry}</>}</span>
    </div>
    <div className="lab-metrics">
      <div><small>Opening gap</small><b>{row.gap_bp == null ? "—" : number(row.gap_bp / 100) + "%"}</b></div>
      <div><small>Prior close</small><b>{number(row.prior_close)}</b></div>
      <div><small>Open</small><b>{number(row.open)}</b></div>
      <div><small>09:19 close</small><b>{number(row.close)}</b></div>
    </div>
    <p className="text-dim">First three minutes · {number(row.low)} – {number(row.high)}</p>
    {!row.side ? <p>{labels[row.reason] || "No setup."}</p> : <>
      <p><strong>{row.strike} {row.side}</strong> · Gap {row.regime} · Research only</p>
      <p className="text-dim">{policy?.issues.length ? "No preference for this expiry group." : "Paper study only."}
        {" "}Other index moved {number(row.peer_bp / 100)}% from its open.</p>
      {outcome?.net != null
        ? <p className="font-mono">{outcome.state === "closed" ? "Simulated" : "Sampled"} · {money(outcome.buy)} → {money(outcome.sell)} · <span className={tone(outcome.net)}>{money(outcome.net)}</span> net</p>
        : <p>{outcome?.state === "waiting" ? "Waiting for sampled quotes." : labels[outcome?.state] || "No priced outcome."}</p>}
    </>}
  </article>;
}

function Comparison({ data }) {
  const [symbol, setSymbol] = useState("NIFTY");
  const [dte, setDte] = useState("all");
  const [rule, setRule] = useState("confirmed");
  const [period, setPeriod] = useState("final");
  const periods = { final: "Jun–17 Dec 2026", validation: "Jan–May 2026", development: "Nov 2024–Dec 2025" };
  const get = arm => data.stats[[symbol, arm, dte].join("/")];
  const selected = get(rule);
  const [lower, upper] = selected.interval;
  return <section className="lab-box" aria-label="Strategy comparison">
    <div className="lab-line">
      <h2>Option results by expiry</h2>
      <div className="lab-choices" aria-label="Index">
        {Object.entries(SYMBOLS).map(([key, name]) => button(symbol === key, () => setSymbol(key), name))}
      </div>
    </div>
    <div className="lab-line">
      <div className="lab-choices" aria-label="Trading days to expiry">
        {["all", "0", "1", "2", "3"].map(n => button(dte === n, () => setDte(n), nameDte(n)))}
      </div>
      <select aria-label="Study period" value={period} onChange={event => setPeriod(event.target.value)}>
        {Object.entries(periods).map(([key, value]) => <option key={key} value={key}>{value}</option>)}
      </select>
    </div>
    <div className="overflow-x-auto">
      <table>
        <thead><tr>{["Entry rule", "Closes", "Unpriced", "Wins", "Net", "Max drawdown", "Without best day", "0.80% costs¹", "+1 min delay"].map(h => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{Object.entries(RULES).map(([key, label]) => {
          const p = get(key)[period];
          return <tr key={key} className={key === rule ? "lab-current" : ""}>
            <td><button type="button" aria-pressed={rule === key} onClick={() => setRule(key)}>{label}</button></td>
            <td>{p.closed}</td><td>{p.unresolved}</td><td>{p.wins}</td>
            {[p.net, p.drawdown, p.ex_best, p.stress, p.delayed].map((n, i) =>
              <td className={i !== 1 && p.closed ? tone(n) : ""} key={i}>{p.closed ? money(n) : "—"}</td>)}
          </tr>;
        })}</tbody>
      </table>
    </div>
    <div className="lab-note" role="status">
      <strong>{RULES[rule]} · {SYMBOLS[symbol]} · {nameDte(dte)}</strong>
      <p>{selected.issues.length ? "No preference. " + selected.issues.join(", ") + "." : "Eligible for further paper observation only."}</p>
      <p className="text-dim">Final period · {selected.final.closed} closes · 95% resampled net range {money(lower)} to {money(upper)}.
        {" "}The assessment uses validation and final results regardless of the table period.</p>
    </div>
    <p className="text-dim">¹ One dated lot per attempt, 0.40% adverse pricing each way plus modeled charges. The stress case doubles this to 0.80% each way.
      {" "}No entry for a missing contract. Each row is a separate simulation.</p>
    <details>
      <summary>Rules, sample limits and timing</summary>
      <p>Follow and fade buy with or against gaps of at least 0.30%. A confirmed break also requires a close outside the first three minutes’ range and a matching move from the other index. All use five closed bars. The simulated entry is at 09:21 and exit at 09:31 IST.</p>
      <p>Opening Shock uses the existing 30-minute breakout trigger. All rows use a ten-minute hold to compare entry quality. The normal strategy exits can produce different results.</p>
      <p>The final block needs at least 30 closes, no unpriced outcomes, positive validation, positive results under each stress and a positive lower bound. The interval resamples five-session blocks. Correlated trades, historical revisions and prior use of these dates limit inference.</p>
      <p>Historical candles cannot establish executable fills. After {data.last}, this view reconstructs openings from time-stamped inputs and compares sampled asks and bids when available. It creates no orders or paper ledger entries.</p>
    </details>
  </section>;
}

function OptionsStudy() {
  const [day, setDay] = useState("");
  const [revision, refresh] = useState(0);
  const [data, setData] = useState(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let timer;
    const read = async () => {
      try {
        const response = await apiClient.get("/charts/opening-study", {
          params: day ? { day } : {}, signal: controller.signal, timeout: 10000,
        });
        if (controller.signal.aborted) return;
        const next = response.data;
        setData(next);
        setError(false);
        if (next.day === next.today) {
          const ms = next.now_ms;
          const start = Date.parse(next.day + "T09:20:10+05:30");
          const end = Date.parse(next.day + "T09:31:10+05:30");
          // Time the next read to the decision or a sampled quote gate.
          const nextGate = [start, start + 55000, end, Date.parse(next.day + "T23:59:59+05:30") + 2000].find(t => t > ms);
          if (nextGate) timer = setTimeout(read, Math.max(1000, nextGate-ms+250));
        }
      } catch {
        if (!controller.signal.aborted) { setError(true); setData(null); }
      }
    };
    read();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [day, revision]);
  const choose = value => { if (value !== day) { setData(null); setDay(value); } };
  return <>
    <div className="lab-line">
      <h2>Opening gap review</h2>
      <div className="lab-controls">
        <input aria-label="Opening session" type="date" value={day || data?.today || ""} min={data?.first} max={data?.today}
          onChange={event => choose(event.target.value)} />
        <button type="button" onClick={() => choose("")}>Today</button>
        <button type="button" disabled={!data?.latest_example} onClick={() => choose(data.latest_example)}>Last example</button>
        <button type="button" aria-label="Refresh study" onClick={() => refresh(n => n+1)}><RefreshCw size={14} /></button>
      </div>
    </div>
    {error && <p role="alert">Study unavailable for this date. Select a valid session or refresh.</p>}
    {!data && !error && <p role="status">Reading recorded observations…</p>}
    {data && <>
      {data.source === "archive" || data.source === "recorded"
        ? <><p className="text-dim">{data.day} · {data.source === "archive" ? "Historical candle simulation" : "Recorded quote reconstruction"} · 09:20 IST decision</p>
          <div className="lab-cards">{Object.values(data.observations).map(row => <Observation key={row.symbol} row={row} stats={data.stats} />)}</div></>
        : <p className="lab-note">{labels[data.source] || "No recorded observations."}</p>}
      <Comparison data={data} />
    </>}
  </>;
}

export default function SignalLab() {
  const [cash, setCash] = useState(false);
  return <div className="signal-lab">
    <div className="lab-line">
      <div className="lab-choices">
        {button(!cash, () => setCash(false), "Index options")}
        {button(cash, () => setCash(true), "Cash swing")}
      </div>
      <span className="text-dim">Research only · No order placement</span>
    </div>
    {cash ? <CashSwingStudy /> : <OptionsStudy />}
  </div>;
}
