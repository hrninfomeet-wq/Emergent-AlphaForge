import { useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Activity, Bell, ChevronRight, Download, LineChart, RefreshCw, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { fmtNum } from "@/lib/fmt";
import { journalDay, journalTime } from "@/lib/s5JournalTime";
import { reasonText, validSessionDate, validVenueKey } from "@/lib/s5Observation";
import { STRATEGIES } from "@/lib/astraReplay";
import { useAstraLive, useAstraPreferences, matchesAstra, liveJournalUrl, liveChartUrl } from "@/lib/astraLive";
import { observationSource, validObservationBasis } from "@/lib/astraVariants";
import { LiveShadow } from "./AstraShadow";

const SYMBOLS = ["NIFTY", "SENSEX"];
const KINDS = { signal: "Signal", setup: "Setup", armed: "Armed", invalidated: "Invalidated" };
const availability = value => value === true ? "available" : value === false ? "missing" : "unknown";
const PAGE_SIZE = 20;
const FIELD = "h-8 min-w-0 rounded-md border border-input bg-background px-2 text-xs";
const LINK = "inline-flex items-center gap-1 font-medium text-primary hover:underline";
const stamp = ms => journalTime(ms, true);
const price = value => Number.isFinite(value) && value > 0 ? "₹" + fmtNum(value) : "—";
const count = v => Number.isSafeInteger(v) && v >= 0;
const ratio = (value, total) => count(value) && count(total) && value <= total ? value + "/" + total : "—";
const reasons = {
  UNPROVEN_MASTER: "Pre-open contract list unavailable",
  CURRENT_MASTER_UNAVAILABLE: "Current contract list unavailable",
  ANCHOR_INCOMPLETE: "Dated cycle history incomplete",
  MISSING_TIMED_DELTA: "No timestamped delta",
  MISSING_TIMED_OI: "No timestamped open interest",
  MISSING_STRICT_CYCLE: "Strict cycle history unavailable",
  MISSING_DATED_BASKET: "No constituent list for this session",
  MISSING_MEMBER_PREFIX: "Constituent minute history incomplete",
  MISSING_FUTURES_PREFIX: "Futures minute history incomplete",
  NO_EXPANSION: "No qualifying straddle expansion",
  NO_RECLAIM: "No qualifying premium reclaim",
  NO_CONFIRMED_RECLAIM: "Premium reclaim unconfirmed",
  NO_FRESH_THETA_BREAK: "No fresh theta break",
  NO_DIVERGENCE: "No qualifying constituent divergence",
  MISSING_LOCAL_DELTA: "No qualifying delta observation",
  MISSING_LOCAL_OI: "No qualifying open interest observation",
  MISSING_PRIOR_LOCAL_OI: "Earlier OI sample unavailable",
  LOCAL_FEED_GAP: "Feed interrupted during the comparison",
  OI_MISSING: "OI ranking or comparison incomplete",
  LOCAL_OI_BOOK_MISMATCH: "OI and book publications differ",
  WINDOW_BLOCKED: "Outside strategy hours",
  AWAITING_5M: "Awaiting five-minute close",
  NOT_EXPIRY_DAY: "Requires an expiry session",
};
const reason = value => typeof value === "string"
  ? (Object.hasOwn(reasons, value) ? reasons[value] : reasonText(value)) : "—";

const prepStatuses = {
  WAITING: "Waiting", PREPARING: "Preparing", BLOCKED: "Blocked",
  PARTIAL: "Partially prepared", PINNED: "Prepared", MISSED: "Preparation window missed",
  UNAVAILABLE: "No saved check",
};
const prepReasons = {
  PINNED: "Pinned", READY: "Ready", NOT_STARTED: "Not started",
  SESSION_PRESENT: "Signed in at last check", AUTH_UNAVAILABLE: "Sign-in check unavailable",
  AUTH_REQUIRED: "Sign-in required", MISSING_PRIOR_EXPIRY: "Check the previous expiry in the contract calendar",
};
const prepReason = code => typeof code === "string" && /^[A-Z][A-Z0-9_]{0,63}$/.test(code)
  ? (Object.hasOwn(prepReasons, code) ? prepReasons[code] : reason(code)) : "—";

function dailyPreparation(prep, session, asOf) {
  if (typeof prep?.status !== "string" || !Object.hasOwn(prepStatuses, prep.status)) return null;
  if (prep.checked_ms == null && ["WAITING", "UNAVAILABLE", "BLOCKED"].includes(prep.status)) return prep;
  return Number.isSafeInteger(prep.checked_ms) && prep.checked_ms <= asOf && journalDay(prep.checked_ms) === session ? prep : null;
}

function DailyPreparation({ symbol, daily, asOf, session }) {
  if (daily.status === "UNAVAILABLE") return <p className="text-muted-foreground">
    No preparation check is available for this session. Temporary checks expire after the close.
  </p>;
  const retry = daily.next_retry_ms;
  const scheduled = Number.isSafeInteger(retry) && retry > asOf && retry - asOf < 86400000 &&
    journalDay(retry) === session && !["PINNED", "MISSED"].includes(daily.status);
  return <section aria-label={symbol + " daily preparation"} className="space-y-1 rounded-md bg-muted/40 p-2">
    <p>Contracts · {prepReason(daily.master)} <span className="ml-3">Upstox · {prepReason(daily.upstox)}</span></p>
    <p>S2 cycle · {prepReason(daily.cycle)}
      {count(daily.cycle_keys) && <span> · Contracts {daily.cycle_keys}</span>}
      {count(daily.prior_sessions) && <span> · Prior sessions {daily.prior_sessions}</span>}</p>
    <p>S6 basket · {prepReason(daily.basket)}
      {count(daily.member_count) && <span> · Members {daily.member_count}</span>}</p>
    {scheduled && <p className="font-mono">Next retry {stamp(retry)} IST</p>}
    <p className="text-muted-foreground">Signals still require fresh live data and strategy checks.</p>
  </section>;
}

function Choices({ title, options, labels, values, onChange, names }) {
  return <div role="group" aria-label={title} className="flex flex-wrap items-center gap-1">
    <span className="mr-1 text-muted-foreground">{title}</span>
    {options.map(key => {
      const selected = values.includes(key);
      return <button type="button" key={key} aria-pressed={selected} title={names?.[key]}
        onClick={() => onChange(selected ? values.filter(x => x !== key) : [...values, key])}
        className={"rounded-md border px-2 py-1 font-medium " + (selected
          ? "border-primary/40 bg-primary/10 text-primary" : "border-border text-muted-foreground hover:bg-muted")}>
        {labels?.[key] || key}
      </button>;
    })}
  </div>;
}

function Settings({ prefs, update, names }) {
  const choices = (field, title, options, labels) => <Choices title={title} options={options} names={names}
    values={prefs[field]} labels={labels} onChange={values => update({ [field]: values })} />;
  return <div className="space-y-2.5 border-b border-border px-4 py-3">
    <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
      {choices("symbols", "Indices", SYMBOLS)}
      <label className="flex items-center gap-2 text-muted-foreground">Direction
        <select className={FIELD + " text-foreground"} value={prefs.direction}
          onChange={e => update({ direction: e.target.value })}>
          <option value="all">Both sides</option><option value="CE">CE</option><option value="PE">PE</option>
        </select>
      </label>
      <label className="flex items-center gap-2 text-muted-foreground">Timing
        <select className={FIELD + " text-foreground"} value={prefs.mode}
          onChange={e => update({ mode: e.target.value })}>
          <option value="all">Both sources</option><option value="strict">Strict</option>
          <option value="local_ws_v1">Local WebSocket and studies</option>
        </select>
      </label>
      <button type="button" className="ml-auto text-primary hover:underline"
        onClick={() => update({ symbols: SYMBOLS, strategies: STRATEGIES, direction: "all",
          mode: "all", kinds: Object.keys(KINDS), shadowMarkers: true, adaptiveMarkers: true, earlyMarkers: true })}>Show all</button>
    </div>
    <div className="flex flex-wrap gap-x-5 gap-y-2">
      {choices("strategies", "Visible strategies", STRATEGIES)}
      {choices("kinds", "Status", Object.keys(KINDS), { ...KINDS, armed: "Watch / armed" })}
      <button type="button" aria-pressed={prefs.earlyMarkers !== false}
        onClick={() => update({ earlyMarkers: prefs.earlyMarkers === false })}
        title="Show experimental 1m price checks ahead of the full 5m decision"
        className={"rounded-md border px-2 py-1 font-medium " + (prefs.earlyMarkers !== false
          ? "border-cyan-400/50 bg-cyan-400/10 text-cyan-300" : "border-border text-muted-foreground hover:bg-muted")}>
        1m early markers
      </button>
      {[["shadowMarkers", "S3", "controlled pullback"], ["adaptiveMarkers", "S7", "SENSEX Adaptive Reversal"]]
        .map(([key, id, label]) => <button key={key} type="button" aria-pressed={prefs[key] !== false}
        onClick={() => update({ [key]: prefs[key] === false })}
        title={`Show ${id} ${label} on charts when both timing sources are selected`}
        className={"rounded-md border px-2 py-1 font-medium " + (prefs[key] !== false
          ? "border-violet-400/50 bg-violet-400/10 text-violet-300" : "border-border text-muted-foreground hover:bg-muted")}>
        {id} shadow markers
      </button>)}
    </div>
    <details className="rounded-md border border-border">
      <summary className="cursor-pointer px-3 py-2 font-medium">
        <Bell aria-hidden size={13} className="mx-1 inline" />Signal alerts
        <span className="ml-2 text-muted-foreground">{prefs.alerts
          ? (prefs.alertStrategies.length && prefs.symbols.length ? "On" : "No strategies or indices selected") : "Off"}</span>
      </summary>
      <div className="space-y-2 border-t border-border bg-muted/20 p-3">
        <div className="flex flex-wrap gap-4">
          <label className="flex items-center gap-2"><input type="checkbox" checked={prefs.alerts}
            onChange={e => update({ alerts: e.target.checked })} />In-app alerts for new signals</label>
          <label className="flex items-center gap-2"><input type="checkbox" disabled={!prefs.alerts} checked={prefs.sound}
            onChange={e => update({ sound: e.target.checked })} />Play a sound</label>
        </div>
        {choices("alertStrategies", "Alert strategies", STRATEGIES)}
        <p className="text-muted-foreground">Alerts follow the indices, direction and timing above. Choose alert strategies separately from visible strategies. Settings apply in this browser.</p>
      </div>
    </details>
    <p className="text-muted-foreground">Filters also apply to ASTRA Live charts. They do not change strategy rules or stop observation.</p>
  </div>;
}

function SessionDiagnostics({ symbol, session, asOf, diagnostics, current }) {
  if (!diagnostics || journalDay(asOf) !== session) return null;
  const inScope = ms => ms <= asOf && journalDay(ms) === session;
  const saved = !current && inScope(diagnostics.last_sample?.as_of_ms) ? diagnostics.last_sample : null;
  const rows = Array.isArray(diagnostics.rows) ? diagnostics.rows.filter(row =>
    STRATEGIES.includes(row?.strategy) && validObservationBasis(row.mode, symbol, row.strategy, row.variant) &&
    inScope(row.last_ms) && row.checks > 0 &&
    ["checks", "signals", "data_gaps", "no_setup", "restricted", "other"].every(key => count(row[key]))) : [];
  if (!saved && !rows.length) return null;
  const gaps = ["strict", "local_ws_v1"]
    .filter(mode => count(diagnostics.gaps?.[mode]) && rows.some(row => row.mode === mode))
    .map(mode => observationSource({ mode }) + " " + diagnostics.gaps[mode]);
  return <details aria-label={symbol + " session diagnostics"} className="rounded-md border border-border">
    <summary className="cursor-pointer px-2 py-2 font-semibold">
      Session diagnostics <span className="font-normal text-muted-foreground">· Through {stamp(asOf)} IST</span>
    </summary>
    <div className="space-y-2 border-t border-border p-2 tabular-nums">
      {saved && <p>Last saved field sample · {stamp(saved.as_of_ms)} IST · OI {ratio(saved.oi_seen, saved.listed)}
        {" · "}Delta {ratio(saved.delta_seen, saved.listed)} <span className="text-muted-foreground">(historical only)</span></p>}
      {rows.length > 0 && <>
        <p className="text-muted-foreground">Checks exclude repeated waits. Signals count distinct IDs. One S5 check can produce two.
          {" "}Top reasons prioritize issues during strategy hours.</p>
        {gaps.length > 0 && <p>Missing minutes between observations · {gaps.join(" · ")}</p>}
        <ul className="divide-y divide-border">
          {rows.map(row => <li key={[row.mode, row.strategy, row.variant].join("/")} className="space-y-0.5 py-2">
            <div className="flex flex-wrap items-baseline gap-x-3">
              <strong>{row.strategy} · {observationSource(row)}</strong>
              <span>Checks {row.checks} · Signals {row.signals}</span>
              <span className="ml-auto text-muted-foreground">Last {stamp(row.last_ms)} IST</span>
            </div>
            {typeof row.top_reason === "string" && row.top_reason && count(row.top_count) && row.top_count > 0 &&
              <p title={row.top_reason}>Top reason · {reason(row.top_reason)} ({row.top_count})</p>}
            <p className="text-muted-foreground">Data gaps {row.data_gaps} · No setup {row.no_setup} · Restricted {row.restricted} · Other {row.other}</p>
          </li>)}
        </ul>
      </>}
    </div>
  </details>;
}

function Coverage({ symbol, feed, session }) {
  const { data, error, loading } = feed;
  if (!data || data.status !== "ENABLED" || data.symbol !== symbol || data.session !== session) return <div className="rounded-md border border-border p-3">
    <strong>{symbol}</strong>
    <span className="ml-3 text-muted-foreground">{error ? "Read failed. Retry with Refresh."
      : loading ? "Loading observations…" : data?.status === "DISABLED" ? "Observations disabled." : "Awaiting observations."}</span>
  </div>;
  const { coverage, readiness: ready, decisions, expiry } = data;
  const daily = dailyPreparation(ready?.daily, session, data.as_of_ms);
  const c = coverage && journalDay(coverage.as_of_ms) === session && coverage.as_of_ms <= data.as_of_ms ? coverage : null;
  const missing = c && ["oi", "delta"].some(k => !count(c[k + "_seen"]) || c[k + "_seen"] < c.listed ||
    !count(c[k + "_ce"]) || !count(c[k + "_pe"]) || c[k + "_ce"] + c[k + "_pe"] < c.listed);
  const partial = ready?.master !== "PREOPEN" || !c?.continuous || missing;
  return <details className="min-w-0 rounded-md border border-border">
    <summary className="cursor-pointer p-3" aria-label={symbol + " coverage and gates"}>
      <strong className="mr-2">{symbol}</strong>
      <span className="text-muted-foreground">{expiry ? "Expiry " + expiry : "Expiry unavailable"}</span>
      {expiry && expiry === session && <span className="ml-2 rounded bg-primary/10 px-1 text-primary">0 DTE</span>}
      {daily && <div className="mt-2 flex flex-wrap items-baseline gap-x-2">
        <strong className={["BLOCKED", "PARTIAL", "MISSED"].includes(daily.status) ? "text-warning" : ""}>
          Daily prep · {prepStatuses[daily.status]}
        </strong>
        {daily.checked_ms != null && <span className="text-muted-foreground">Checked {stamp(daily.checked_ms)} IST</span>}
      </div>}
      {error && <span role="status" className="mt-1 block text-warning">Read failed. Showing the last verified result through {stamp(data.as_of_ms)} IST.</span>}
      {data.view_gaps?.length > 0 && <span role="status" className="mt-1 block text-warning">
        Some chart annotations are unavailable ({[...new Set(data.view_gaps.map(g => g.strategy))].join(", ")}). Check the shared decisions.
      </span>}
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 font-mono tabular-nums">
        <span>OI {ratio(c?.oi_seen, c?.listed)}</span>
        <span>Delta {ratio(c?.delta_seen, c?.listed)}</span>
        <span className="ml-auto text-muted-foreground">{c ? stamp(c.as_of_ms) + " IST" : "No field sample"}</span>
      </div>
      <div className={"mt-2 text-xs " + (partial ? "text-warning" : "text-muted-foreground")}>
        {ready?.master === "LATE" ? "Contract list arrived after the open"
          : ready?.master === "MISSING" ? "Contract list unavailable"
            : !c?.continuous ? "Repeated observations unconfirmed"
              : missing ? "Partial contract coverage" : "Inspect strategy gates"}
        <ChevronRight size={13} className="ml-1 inline" aria-hidden />
      </div>
    </summary>
    <div className="space-y-2 border-t border-border p-3">
      {daily && <DailyPreparation symbol={symbol} daily={daily} session={session} asOf={data.as_of_ms} />}
      {c && <table className="w-full text-right tabular-nums [&_th]:font-medium" aria-label={symbol + " field coverage"}>
        <thead><tr><th className="text-left">Field</th><th>CE repeated</th><th>PE repeated</th><th>Changed</th></tr></thead>
        <tbody>{[["oi","OI"],["delta","Delta"]].map(([key, title]) =>
          <tr key={key}><th scope="row" className="text-left">{title}</th>
            <td>{ratio(c[key + "_ce"], c.listed_ce)}</td><td>{ratio(c[key + "_pe"], c.listed_pe)}</td>
            <td>{count(c[key + "_changed"]) ? c[key + "_changed"] : "—"}</td>
          </tr>)}</tbody>
      </table>}
      <p className="text-muted-foreground">Totals count fresh local sightings. The side columns require repeated readings on one connection. An unchanged field can be fresh. Exchange update times remain unknown.</p>
      {c?.timing_policy === "local_grace_v1" && <p>
        Local timing allowance · Up to 5 extra seconds for OI and delta age, 2 for feed lag and 1 for S4 quotes.
        {" "}Readings outside the original age or lag limit · OI {c.oi_grace ?? "—"} · Delta {c.delta_grace ?? "—"}.
      </p>}
      {ready && <>
        <p>{count(ready.subscribed) && <span>{ready.subscribed} subscribed · </span>}
          {count(ready.oi_pairs) && <span>{ready.oi_pairs} OI pairs over 15 min · </span>}
          {ready.local ? "Local WS enabled" : "Local WS disabled"}</p>
        <p>Strict cycle {availability(ready.cycle)} · Strict basket {availability(ready.basket)} · {!expiry ? "Awaiting expiry" : ready.expiry_day ? "Expiry day" : "Non-expiry session"}</p>
        {typeof ready.preopen_cycle === "boolean" && <p>
          S2 · Prior days + WS {availability(ready.preopen_cycle)} · Closed prior sessions, REST chain OI ranking and WebSocket changes.
        </p>}
        {typeof ready.daily_cash === "boolean" && <p>
          S6 · Daily NSE cash {availability(ready.daily_cash)} · Requires membership verified by ISIN for this session.
        </p>}
        {ready.daily_cash !== true && symbol === "SENSEX" && typeof ready.fixed_cash === "boolean" && <p>
          S6 · Fixed NSE cash {availability(ready.fixed_cash)} · Same-session quotes for five configured SENSEX companies matched by ISIN.
        </p>}
        {Array.isArray(ready.notes) && ready.notes.filter(note => typeof note === "string").map(note =>
          <p key={note} className="text-muted-foreground">{reason(note)}</p>)}
      </>}
      <SessionDiagnostics symbol={symbol} session={session} asOf={data.as_of_ms} diagnostics={data.diagnostics} current={c} />
      <LiveShadow data={data} />
      <h4 className="font-semibold">Latest decisions · IST</h4>
      {!decisions.length && <p className="text-muted-foreground">No recorded decisions.</p>}
      {decisions.map(d => <div key={d.mode + d.strategy} className="flex items-baseline gap-2 border-t border-border pt-1">
        <span className="font-medium">{d.strategy} · {observationSource(d)}</span>
        <span title={d.reason}>{reason(d.reason)}</span>
        <span className="ml-auto font-mono text-muted-foreground">{stamp(d.decision_ms)}</span>
      </div>)}
    </div>
  </details>;
}

function ObservationDetail({ event: e, names, dismiss, hidden }) {
  const detail = useRef(null);
  useEffect(() => { detail.current?.scrollIntoView?.({ block: "nearest" }); }, [e.id]);
  const term = validVenueKey(e.symbol, e.instrument_key) && e.contract_key === e.instrument_key + "|" + e.expiry &&
    validSessionDate(e.expiry) && e.expiry >= e.session && e.strike > 0 && ["CE", "PE"].includes(e.side);
  const spotLink = e.spot > 0 && liveChartUrl(e, "spot");
  const optionLink = term && e.premium > 0 && liveChartUrl(e, "option");
  return <section aria-label="Selected live observation" ref={detail}
    className="mx-4 my-3 space-y-3 rounded-md border border-primary/40 bg-primary/5 p-3">
    <header className="flex flex-wrap items-baseline gap-2">
      <strong>{e.symbol} · {e.strategy} {names[e.strategy]}</strong>
      <span>{e.session} · {stamp(e.decision_ms)} IST</span>
      <span className="rounded bg-muted px-2 py-0.5">{observationSource(e)} · {KINDS[e.kind]}</span>
      <Button variant="ghost" size="icon" className="ml-auto h-6 w-6 self-center"
        aria-label="Close observation" onClick={dismiss}><X /></Button>
    </header>
    {hidden && <p role="status">This linked observation is outside the current filters.</p>}
    <dl className="flex flex-wrap gap-x-6 gap-y-2">
      {[["Contract", term ? [e.strike, e.side].join(" ") : "—"], ["Expiry", e.expiry],
        ["Spot", fmtNum(e.spot)], ["Premium", price(e.premium)], ["Stop", price(e.stop)],
        ["Target", price(e.target)], ["Regime", e.regime && reason(e.regime)]].map(([key,value]) =>
        <div key={key}><dt className="text-muted-foreground">{key}</dt><dd className="font-mono">{value || "—"}</dd></div>)}
    </dl>
    <p className="font-medium">{reason(e.reason)}{typeof e.arbitration === "string" && <span className="ml-2 text-muted-foreground">· {reason(e.arbitration)}</span>}</p>
    <p className="text-muted-foreground">Observed prices are references. A dash means a value was not recorded. No order or fill is implied.</p>
    <div className="flex flex-wrap gap-4">
      {spotLink && <a href={spotLink} className={LINK}><LineChart size={14} />Spot chart</a>}
      {optionLink && <a href={optionLink} className={LINK}><LineChart size={14} />Option chart</a>}
      <a href={liveJournalUrl(e)} className={LINK}>Permalink</a>
    </div>
    <p className="break-all font-mono text-muted-foreground">{e.id}</p>
    <details key={e.id}>
      <summary className="cursor-pointer font-medium">Recorded evidence</summary>
      <pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap break-all rounded-md bg-background p-3">{JSON.stringify(e, null, 2)}</pre>
    </details>
  </section>;
}

const compare = (sort, a, b) => {
  const byTime = b.decision_ms - a.decision_ms;
  const first = sort === "strategy" ? a.strategy.localeCompare(b.strategy)
    : sort === "contract" ? a.symbol.localeCompare(b.symbol) || (a.strike || 0) - (b.strike || 0)
      : sort === "oldest" ? -byTime : byTime;
  return first || byTime || a.id.localeCompare(b.id);
};

function exportRows(session, rows) {
  const payload = JSON.stringify({ schema: "astra-live-export-v1", session, observation_only: true, events: rows });
  const url = URL.createObjectURL(new Blob([payload], { type: "application/json" }));
  try {
    const link = document.createElement("a");
    link.download = "astra-observations-" + session + ".json";
    link.href = url;
    link.click();
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

function ObservationList({ session, names, feeds, prefs, linked, select }) {
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("newest");
  const [page, setPage] = useState(0);
  const [exportError, setExportError] = useState(false);
  // Preserve verified rows through a failed poll. The index panel dates them as stale.
  const events = feeds.flatMap(({ feed: { data }, symbol }) =>
    data?.status === "ENABLED" && data.symbol === symbol && data.session === session
      ? data.events.filter(e => e.symbol === symbol && e.session === session && e.decision_ms <= data.as_of_ms) : []);
  const rows = events.filter(e => matchesAstra(e, prefs) &&
    [e.id, e.strategy, names[e.strategy], e.symbol, e.side, e.strike, e.contract_key, e.reason, reason(e.reason), e.expiry,
      observationSource(e), e.variant]
      .join(" ").toLowerCase().includes(search.toLowerCase().trim()))
    .sort((a, b) => compare(sort, a, b));
  const matching = linked ? events.filter(e => e.id === linked.id && e.symbol === linked.symbol) : [];
  const chosen = matching.length === 1 ? matching[0] : null;
  const start = Math.max(0, Math.min(page, Math.ceil(rows.length / PAGE_SIZE) - 1)) * PAGE_SIZE;
  const loading = feeds.some(({ feed }) => feed.loading);
  const incomplete = feeds.some(({ feed }) => feed.error || feed.data?.status !== "ENABLED" || feed.data?.view_gaps?.length);
  useEffect(() => { setPage(0); }, [prefs, search, sort]);
  return <>
    <div className="flex flex-wrap items-center gap-2 px-4 py-3">
      <Input type="search" className="h-8 min-w-40 max-w-sm flex-1 md:text-xs" aria-label="Search observations"
        placeholder="Search symbol, strike, reason or ID" value={search} onChange={e => setSearch(e.target.value)} />
      <select aria-label="Sort observations" className={FIELD} value={sort} onChange={e => setSort(e.target.value)}>
        <option value="newest">Newest first</option><option value="oldest">Oldest first</option>
        <option value="strategy">Strategy</option><option value="contract">Contract</option>
      </select>
      <span className="text-muted-foreground">{rows.length} of {events.length} records</span>
      <Button type="button" variant="outline" size="sm" className="ml-auto" disabled={!rows.length}
        onClick={() => {
          try { exportRows(session, rows); setExportError(false); }
          catch { setExportError(true); }
        }}><Download />Export filtered JSON</Button>
    </div>
    {exportError && <p role="alert" className="px-4 pb-2 text-destructive">Could not export observations in this browser.</p>}
    {chosen && <ObservationDetail event={chosen} names={names} hidden={!rows.includes(chosen)} dismiss={() => select(null)} />}
    {linked && !chosen && !loading && <p className="mx-4 mb-2 text-warning" role="alert">
      Linked observation unavailable for this index and session.
      <button type="button" onClick={() => select(null)} className={LINK + " ml-2"}>Dismiss observation link</button>
    </p>}
    {!rows.length ? <p role="status" className="p-5 text-center text-muted-foreground">
      {loading ? "Checking recorded observations…" : !prefs.symbols.length ? "Choose an index to view observations."
        : events.length ? "No observations match the current filters." : incomplete ? "No verified observations available."
          : "No signals or setup events recorded. Check the index panels above for strategy decisions."}
    </p> : <div className="overflow-x-auto">
      <table aria-label="Live observations" className="w-full whitespace-nowrap text-left [&_th]:px-3 [&_th]:py-2 [&_th]:font-medium [&_td]:px-3 [&_td]:py-2">
        <thead className="bg-muted/50 text-muted-foreground"><tr>
          {["Time (IST)", "Status", "Strategy", "Contract", "Timing", "Spot", "Premium", "Reason"].map(k => <th key={k} scope="col">{k}</th>)}
        </tr></thead>
        <tbody>{rows.slice(start, start + PAGE_SIZE).map(e =>
          <tr className={"border-t border-border " + (e === chosen ? "bg-primary/10" : "hover:bg-muted/40")} key={e.id}>
            <td className="font-mono">{stamp(e.decision_ms)}</td>
            <td><button type="button" className={LINK} aria-label={"Inspect observation " + e.id} aria-pressed={e === chosen}
              onClick={() => select(e === chosen ? null : e)}><ChevronRight size={13} />{KINDS[e.kind]}</button></td>
            <td title={names[e.strategy]}>{e.strategy}</td>
            <td className="font-mono">{[e.symbol, e.strike, e.side].filter(Boolean).join(" ")}</td>
            <td>{observationSource(e)}</td><td className="font-mono">{fmtNum(e.spot)}</td>
            <td className="font-mono">{price(e.premium)}</td><td title={e.reason}>{reason(e.reason)}</td>
          </tr>)}</tbody>
      </table>
    </div>}
    {rows.length > PAGE_SIZE && <div className="flex items-center justify-end gap-2 border-t border-border p-2">
      <button type="button" disabled={!start} onClick={() => setPage(start / PAGE_SIZE - 1)} className={FIELD}>Previous</button>
      <span>{start + 1}–{Math.min(start + PAGE_SIZE, rows.length)} of {rows.length}</span>
      <button type="button" disabled={start + PAGE_SIZE >= rows.length} onClick={() => setPage(start / PAGE_SIZE + 1)} className={FIELD}>Next</button>
    </div>}
  </>;
}

function useIndex(symbol, session, enabled) {
  const scope = useMemo(() => ({ symbol, session }), [symbol, session]);
  return useAstraLive(scope, enabled);
}

function LiveBody({ names, linked, select }) {
  const [prefs, update] = useAstraPreferences();
  const today = journalDay(Date.now());
  const [date, setDate] = useState(null);
  const session = linked?.session ?? date ?? today;
  const valid = validSessionDate(session) && session <= today;
  const include = symbol => prefs.symbols.includes(symbol) || linked?.symbol === symbol;
  const nifty = useIndex("NIFTY", session, valid && include("NIFTY"));
  const sensex = useIndex("SENSEX", session, valid && include("SENSEX"));
  const feeds = [{ symbol: "NIFTY", feed: nifty }, { symbol: "SENSEX", feed: sensex }]
    .filter(row => include(row.symbol));
  function selectEvent(e) {
    setDate(session);
    select(e);
  }
  return <>
    <Settings names={names} prefs={prefs} update={update} />
    <div className="flex flex-wrap items-center gap-3 px-4 py-3">
      <label className="flex items-center gap-2">Session (IST)
        <input type="date" className={FIELD} value={session} max={today} onChange={e => {
          setDate(e.target.value);
          if (linked) select(null);
        }} />
      </label>
      {session !== today && <button type="button" className={LINK} onClick={() => {
        setDate(null); select(null);
      }}>Today</button>}
      <span className="text-muted-foreground">{session === today ? "Updates automatically" : "Recorded session"}</span>
      <Button type="button" variant="outline" size="sm" className="ml-auto"
        disabled={!valid || !feeds.length || feeds.some(({ feed }) => feed.loading)}
        onClick={() => feeds.forEach(({ feed }) => feed.refresh())}>
        <RefreshCw />Refresh</Button>
    </div>
    {valid ? <>
      <div className="grid items-start gap-3 px-4 md:grid-cols-2">
        {feeds.map(row => <Coverage key={row.symbol + session} {...row} session={session} />)}
      </div>
      <ObservationList key={session} {...{ names, session, feeds, prefs, linked }} select={selectEvent} />
    </> : <p role="alert" className="p-4">Choose a valid session through today.</p>}
  </>;
}

export default function AstraLiveJournal({ names }) {
  const [query, setQuery] = useSearchParams();
  const [expanded, setExpanded] = useState(false);
  const id = query.get("live");
  const symbol = query.get("symbol");
  const session = query.get("session");
  const invalid = id !== null && (!id.trim() || !SYMBOLS.includes(symbol) || !validSessionDate(session)
    || session > journalDay(Date.now()) || ["symbol", "session", "live"].some(k => query.getAll(k).length !== 1));
  const open = expanded || id !== null;
  function select(e) {
    const next = new URLSearchParams(query);
    for (const key of ["live", "symbol", "session"]) next.delete(key);
    if (e) {
      next.delete("event");
      next.set("live", e.id);
      next.set("symbol", e.symbol);
      next.set("session", e.session);
    }
    setExpanded(true);
    setQuery(next, { replace: true });
  }
  return <section aria-label="ASTRA live journal" className="min-w-0 overflow-hidden rounded-lg border border-border bg-card text-xs text-card-foreground">
    <header className="flex flex-wrap items-center gap-2 bg-muted/30 px-4 py-3">
      <Activity size={17} className="text-primary" aria-hidden />
      <h2 className="text-sm font-semibold">Live observations</h2>
      <span className="rounded border border-primary/40 bg-primary/10 px-2 py-0.5 text-primary">Observation only</span>
      <span className="text-muted-foreground">S1–S6 · Index and option charts · Alerts</span>
      <Button size="sm" type="button" className="ml-auto" variant={open ? "outline" : "default"} aria-expanded={open}
        onClick={() => {
          if (open && id !== null) select(null);
          setExpanded(!open);
        }}>{open ? "Close live journal" : "Open live journal"}</Button>
    </header>
    {open && (invalid ? <p role="alert" className="p-3 text-destructive">
      Invalid live observation link.
      <button type="button" className={LINK + " ml-2"} onClick={() => select(null)}>Dismiss observation link</button>
    </p> : <LiveBody names={names} linked={id === null ? null : { id, symbol, session }} select={select} />)}
  </section>;
}
