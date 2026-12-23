import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ChevronDown, ChevronRight, FileJson, FlaskConical, LineChart, Play, RotateCcw, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { apiClient } from "@/lib/api";
import { colorPnL, fmtNum, tsToIstDate } from "@/lib/fmt";
import { journalTime, validMs } from "@/lib/s5JournalTime";
import { reasonText, validSessionDate, validVenueKey } from "@/lib/s5Observation";
import { LOCAL_STRATEGIES, validObservationBasis, variantLabel } from "@/lib/astraVariants";
import AstraLiveJournal from "./AstraLiveJournal";

import { KEY, MAX_BYTES, STRATEGIES, DEFAULTS, INPUTS, fits, clocks, text, count, onDay,
  validSettings, validTape, validResult, restore } from "@/lib/astraReplay";

const selectClass = "rounded-md border border-input bg-background px-2 h-8 text-xs text-foreground focus-visible:ring-1 focus-visible:ring-ring";
const rupees = n => n == null ? "—" : "₹" + fmtNum(n);
const time = ms => journalTime(ms, true);
const label = v => String(v).replace(/_/g, " ");
const ARCHIVE = "astra-journal-v1";

function exportJournal(run) {
  const { session, through_ms: until } = run.result;
  const contents = JSON.stringify({ schema: ARCHIVE, as_of_ms: until, ...run });
  const url = URL.createObjectURL(new Blob([contents], { type: "application/json" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = "astra-journal-" + session + "-" + until + ".json";
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function save(bundle) {
  try {
    const raw = JSON.stringify(bundle);
    if (!fits(raw)) return "Replay exceeds the 2 MiB browser limit. Results are visible here only. Charts retain the previous saved replay.";
    window.localStorage.setItem(KEY, raw);
    window.dispatchEvent(new Event("astra-replay-changed"));
    return "";
  } catch {
    return "Could not save in this browser. Results are visible here only. Charts may show an earlier replay.";
  }
}

function readFile(file, signal) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    signal.addEventListener("abort", () => reader.abort(), { once: true });
    reader.onerror = reader.onabort = () => reject(new Error("Could not read the selected file."));
    reader.onload = () => resolve(reader.result);
    reader.readAsText(file);
  });
}

function ReplaySettings({ settings, setSettings }) {
  const change = (key, value) => setSettings(previous => ({ ...previous, [key]: value }));
  const windows = settings.no_entry;
  return <>
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Strategies">
      <span className="mr-1 font-medium">Strategies</span>
      {STRATEGIES.map(id => {
        const checked = settings.enabled.includes(id);
        return <label key={id} className={`flex cursor-pointer items-center gap-1.5 rounded-md border px-2 py-1 font-mono ${checked ? "border-primary/50 bg-primary/10 text-primary" : "border-border"}`}>
          <input type="checkbox" className="accent-primary" checked={checked}
            onChange={() => change("enabled", checked ? settings.enabled.filter(key => key !== id) : [...settings.enabled, id])} />{id}
        </label>;
      })}
    </div>
    <details className="rounded-md border border-border">
      <summary className="cursor-pointer p-2.5 font-medium">Risk, costs and timing
        <span className="ml-3 font-normal text-muted-foreground">{rupees(settings.capital)} · {settings.risk_pct}% risk · {settings.max_positions} max positions</span>
      </summary>
      <div className="space-y-3 border-t border-border p-3">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
          {INPUTS.map(([key, name, min, max, step]) => <label key={key} className="text-muted-foreground">{name}
            <Input className="mt-1 h-8 font-mono text-foreground md:text-xs invalid:border-destructive" type="number"
              min={min} max={max} required step={step || "any"} title={`${min} to ${max}`}
              value={settings[key]} onChange={e => change(key, e.target.value === "" ? "" : Number(e.target.value))} />
          </label>)}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2"><input type="checkbox" checked={settings.dead_zone}
            onChange={e => change("dead_zone", e.target.checked)} />Dead zone filter</label>
          <span className="font-medium">No entry (IST)</span>
          {windows.map((pair, i) => <div className="flex items-center gap-1" key={i}>
            {pair.map((value, n) => <input key={n} type="time" className={selectClass}
              aria-label={`No entry ${i + 1} ${n ? "end" : "start"}`} value={value}
              onChange={e => change("no_entry", windows.map((old, j) => i === j ? old.map((v, k) => n === k ? e.target.value : v) : old))} />)}
            <Button type="button" size="icon" variant="ghost" aria-label={`Remove window ${i + 1}`}
              onClick={() => change("no_entry", windows.filter((_, j) => i !== j))}><Trash2 /></Button>
          </div>)}
          <Button type="button" size="sm" variant="outline" disabled={windows.length >= 12} onClick={() => change("no_entry", [...windows, ["12:00", "12:30"]])}>Add window</Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => setSettings(DEFAULTS)}><RotateCcw />Reset settings</Button>
        </div>
      </div>
    </details>
  </>;
}

function ReplaySummary({ result }) {
  const { summary, health } = result;
  return <>
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 pt-3">
      <h3 className="font-semibold">Simulation through {time(result.through_ms)} IST</h3>
      <span className="text-muted-foreground">{summary.signals} signals · {summary.rejected} rejected · {summary.filled} filled · {summary.closed} closed · {summary.open} open</span>
      {summary.halted && <strong role="status" className="text-destructive">Simulation halted</strong>}
    </div>
    <dl className="grid grid-cols-3 divide-x divide-border px-4 py-3">
      {[["Gross", summary.gross], ["Charges", summary.charges], ["Net", summary.net]].map(([name, value]) =>
        <div key={name} className="min-w-0 px-3 first:pl-0 last:pr-0">
          <dt className="text-muted-foreground">{name}</dt>
          <dd className={`break-words font-mono text-sm font-semibold sm:text-base ${name === "Net" ? colorPnL(value) : ""}`}>{rupees(value)}</dd>
        </div>)}
    </dl>
    <section aria-label="Input coverage" className="space-y-2 border-t border-border bg-muted/30 px-4 py-3">
      <h3 className="font-medium">Input coverage</h3>
      {!health.length && <p className="text-muted-foreground">No coverage recorded through this decision.</p>}
      {health.map((row, index) => <div key={index} className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <strong className="min-w-40 font-mono font-medium">{row.symbol} · {row.expiry || "Expiry unknown"}</strong>
        <progress aria-label={`${row.symbol} valid observations`} className="h-1.5 w-24 accent-primary"
          max={row.expected || 1} value={row.valid} />
        <span className="font-mono">{row.valid} / {row.expected} valid</span>
        <span className={row.gaps || row.stale ? "font-medium text-destructive" : "text-muted-foreground"}>
          {row.gaps} gaps · {row.stale} stale
        </span>
        <span className="text-muted-foreground">Last {time(row.last_ms)} IST</span>
      </div>)}
    </section>
  </>;
}

const PAGE = 40;
function ReplayJournal({ receipts, selected, select }) {
  const [filters, setFilters] = useState({});
  const [page, setPage] = useState(0);
  const details = useRef(null);
  const rows = useMemo(() => receipts.filter(row => Object.entries(filters).every(([k, value]) => !value || row[k] === value))
    .sort((a, b) => b.decision_ms - a.decision_ms), [receipts, filters]);
  const match = rows.findIndex(row => row.id === selected);
  const start = (match >= 0 ? Math.floor(match / PAGE) : page) * PAGE;
  useEffect(() => { details.current?.scrollIntoView?.({ block: "nearest" }); }, [match, selected]);
  function changePage(value) {
    setPage(value);
    select(null);
  }
  return <section aria-label="Replay journal" className="border-t border-border">
    <div className="flex flex-wrap items-center gap-2 p-3">
      <h3 className="mr-2 font-semibold">Replay journal <span className="font-normal text-muted-foreground">· {rows.length} of {receipts.length}</span></h3>
      {["symbol", "strategy", "kind"].map(field => <select key={field} className={selectClass} aria-label={"Filter " + field}
        value={filters[field] || ""} onChange={e => {
          setFilters({ ...filters, [field]: e.target.value });
          changePage(0);
        }}>
        <option value="">{field === "strategy" ? "All strategies" : field === "symbol" ? "All symbols" : "All events"}</option>
        {[...new Set(receipts.map(row => row[field]).filter(Boolean))].sort().map(value => <option key={value} value={value}>{value}</option>)}
      </select>)}
      {rows.length > PAGE && <div className="ml-auto flex items-center gap-2">
        <Button size="sm" variant="outline" disabled={!start} onClick={() => changePage(start / PAGE - 1)}>Previous</Button>
        <span>{start + 1}–{Math.min(rows.length, start + PAGE)}</span>
        <Button size="sm" variant="outline" disabled={start + PAGE >= rows.length} onClick={() => changePage(start / PAGE + 1)}>Next</Button>
      </div>}
    </div>
    {!rows.length ? <p className="p-5 text-center text-muted-foreground">{receipts.length ? "No matching events." : "No journal entries at this cutoff."}</p>
      : <div className="overflow-x-auto">
        <table aria-label="ASTRA receipts" className="w-full text-left [&_th]:px-3 [&_th]:py-2 [&_th]:font-medium [&_td]:px-3 [&_td]:py-2">
          <thead className="bg-muted/60 text-muted-foreground"><tr>
            {["Decision (IST)", "Strategy", "Contract", "Event", "Premium", "Reason"].map(key => <th scope="col" key={key}>{key}</th>)}
          </tr></thead>
          <tbody>{rows.slice(start, start + PAGE).map(row => {
            const open = row.id === selected;
            const Icon = open ? ChevronDown : ChevronRight;
            return <Fragment key={row.id}>
              <tr className={`border-t border-border ${open ? "bg-primary/10" : "hover:bg-muted/40"}`}>
                <td className="whitespace-nowrap font-mono">{time(row.decision_ms)}</td>
                <td>{row.strategy || "—"}</td>
                <td className="whitespace-nowrap">{[row.symbol, row.expiry, row.strike, row.side].filter(Boolean).join(" ")}</td>
                <td><button type="button" aria-expanded={open} className="inline-flex items-center gap-1 font-semibold capitalize text-primary hover:underline"
                  aria-label={`Inspect ${row.kind} ${row.id}`} onClick={() => { setPage(start / PAGE); select(open ? null : row.id); }}>
                  <Icon size={14} />{row.kind}</button></td>
                <td className="font-mono">{rupees(row.premium)}</td>
                <td className="break-words">{row.reason ? label(row.reason) : "—"}</td>
              </tr>
              {open && <tr><td colSpan={6} className="bg-muted/30">
                <div ref={details} role="region" aria-label="Replay receipt" className="space-y-2 p-1">
                  <p className="break-all font-mono">Event {row.id}</p>
                  <p>Spot {fmtNum(row.spot)} · Premium {rupees(row.premium)} · Stop {rupees(row.stop)} · {row.contract_key || "No contract"}</p>
                  {row.signal_id && row.signal_id !== row.id && <p className="break-all font-mono">Signal {row.signal_id}</p>}
                  <details><summary className="cursor-pointer text-muted-foreground">Receipt data</summary>
                    <pre className="mt-2 max-h-48 max-w-3xl overflow-auto whitespace-pre-wrap break-all rounded-md bg-background p-3">{JSON.stringify(row, null, 2)}</pre>
                  </details>
                </div>
              </td></tr>}
            </Fragment>;
          })}</tbody>
        </table>
      </div>}
  </section>;
}

// The capture journal and the user's replay tape are separate evidence sources.
// Never save these diagnostics with a replay or fetch them when opening a link.
function validCoverage(data, symbol, session) {
  if (!text(data?.status) || data.symbol !== symbol || data.session !== session || !validMs(data.through_ms) ||
      (data.expiry != null && (!validSessionDate(data.expiry) || data.expiry < session)) ||
      ![data.slots, data.complete, data.expected, data.valid, data.recovered].every(count) ||
      data.complete > data.slots || data.valid > data.expected ||
      !Array.isArray(data.opening) || !Array.isArray(data.gaps) || data.recovered > data.gaps.length) return false;
  const prefix = symbol === "NIFTY" ? "NSE_FO|" : "BSE_FO|";
  return data.opening.every(row => text(row?.contract_key) && row.contract_key.startsWith(prefix) &&
    row.contract_key.endsWith("|" + data.expiry) && ["CE", "PE"].includes(row.side) &&
    Number.isFinite(row.strike) && text(row.reason) && onDay(row.bar_ms, session) &&
    onDay(row.deadline_ms, session) && (row.received_ms == null || validMs(row.received_ms))) &&
    data.gaps.every(gap => onDay(gap?.first_bar_ms, session) && onDay(gap.last_bar_ms, session) &&
      gap.first_bar_ms <= gap.last_bar_ms && count(gap.missing) &&
      (gap.restored_ms == null || (onDay(gap.restored_ms, session) && gap.last_bar_ms < gap.restored_ms &&
        gap.restored_ms <= data.through_ms)));
}

function CoverageReport({ data }) {
  if (data.status === "DISABLED") return <p role="status">Current-expiry coverage is disabled.</p>;
  return <div className="space-y-3">
    <div className="flex flex-wrap gap-x-4 gap-y-1" role="status">
      <strong>{data.symbol} · {data.session} · {reasonText(data.status)}</strong>
      {data.expiry && <span>Expiry {data.expiry}</span>}
      <span>{data.valid} of {data.expected} option bars usable</span>
      <span>{data.complete} of {data.slots} minutes complete</span>
    </div>
    {!!data.gaps.length && <div className="rounded-md border border-border p-2">
      <h4 className="mb-1 font-medium">Interruptions (IST) · {data.recovered} restored</h4>
      {data.gaps.map(gap => <div key={gap.first_bar_ms} className="flex flex-wrap gap-x-4 py-0.5">
        <span className="font-mono">{time(gap.first_bar_ms)} – {time(gap.last_bar_ms)}</span>
        <span>{gap.missing} missing</span>
        {gap.restored_ms ? <span>Restored {time(gap.restored_ms)}</span> : <span className="text-destructive">Still interrupted</span>}
      </div>)}
    </div>}
    {!!data.opening.length && <div className="max-h-64 overflow-auto">
      <table className="w-full text-left [&_th]:p-2 [&_td]:p-2" aria-label="Opening contract coverage">
        <thead className="sticky top-0 bg-muted text-muted-foreground"><tr>
          {["Contract", "Bar (IST)", "Deadline", "Received", "Attempts", "Opening check"].map(name => <th key={name} scope="col">{name}</th>)}
        </tr></thead>
        <tbody>{data.opening.map(row => <tr key={row.contract_key} className="border-t border-border">
          <td className="font-mono" title={row.contract_key}>{row.strike} {row.side}</td>
          <td>{time(row.bar_ms)}</td><td>{time(row.deadline_ms)}</td><td>{time(row.received_ms)}</td>
          <td>{Array.isArray(row.attempts) ? row.attempts.length : "—"}</td>
          <td className={row.reason === "VALID" ? "text-success" : "text-destructive"}>{reasonText(row.reason)}</td>
        </tr>)}</tbody>
      </table>
    </div>}
  </div>;
}

const strategyNames = {
  S1: "Straddle VWAP", S2: "AVWAP and falling OI", S3: "Expiry CHoCH gamma",
  S4: "Theta seller trap", S5: "50% premium breakout", S6: "Heavyweight divergence",
};

// Older sessions and the first part of a session can precede the S6 feed.
const localStrategies = data => Object.hasOwn(data.strategies || {}, "S6")
  ? [...LOCAL_STRATEGIES, "S6"] : LOCAL_STRATEGIES;

function validObservations(data, symbol, session, mode = "strict") {
  if (data?.symbol !== symbol || data.session !== session) return false;
  if (["EMPTY", "UNAVAILABLE"].includes(data.status)) return true;
  if (data.status !== "OBSERVED" || !onDay(data.through_ms, session) ||
      (data.expiry != null && (!validSessionDate(data.expiry) || data.expiry < session)) ||
      !Array.isArray(data.signals)) return false;
  const names = mode === "strict" ? STRATEGIES : localStrategies(data);
  if (mode !== "strict" && Object.keys(data.strategies || {}).some(name => !names.includes(name))) return false;
  const decision = (row, name) => text(row?.reason) && onDay(row.decision_ms, session) && row.decision_ms <= data.through_ms
    && (row.symbol === undefined || row.symbol === symbol)
    && (row.strategy === undefined || row.strategy === name) && (row.mode === undefined || row.mode === mode)
    && validObservationBasis(mode, symbol, name, row.variant);
  const contract = row => text(row.signal_id) && ["CE", "PE"].includes(row.side) && text(row.contract_key) &&
    data.expiry != null && row.contract_key.endsWith("|" + data.expiry) &&
    validVenueKey(symbol, row.contract_key.slice(0, -data.expiry.length - 1));
  return names.every(name => {
    const row = data.strategies?.[name];
    return decision(row, name) && (row.signal_id == null || contract(row));
  }) && data.signals.every(row => names.includes(row?.strategy) && decision(row, row.strategy) && contract(row)) &&
    new Set(data.signals.map(row => row.signal_id)).size === data.signals.length;
}

function validLocalReport({ local, symbol, session, expiry, signals, status }) {
  if (local?.mode !== "local_ws_v1" || !validObservations(local, symbol, session, local.mode)) return false;
  if (local.status !== "OBSERVED") return true;
  if (expiry && local.expiry !== expiry) return false;
  const strictIds = new Set(status === "OBSERVED" ? signals.map(row => row.signal_id) : []);
  if (local.signals.some(row => strictIds.has(row.signal_id))) return false;
  const e = local.evidence;
  if (e == null) return true;
  if (!onDay(e.as_of_ms, session) || e.as_of_ms > local.through_ms || typeof e.continuous !== "boolean" ||
      !count(e.listed)) return false;
  return ["oi", "delta"].every(field => {
    const seen = e[field + "_seen"], changed = e[field + "_changed"];
    const latest = e["last_" + field + "_seen_ms"], change = e["last_" + field + "_change_ms"];
    return count(seen) && count(changed) && changed <= seen && seen <= e.listed &&
      (latest == null || (seen > 0 && onDay(latest, session) && latest <= e.as_of_ms)) &&
      (change == null || (changed > 0 && onDay(change, session) && change <= (latest ?? e.as_of_ms)));
  });
}

function LocalEvidence({ evidence: e }) {
  return <section aria-label="Local WebSocket evidence" className="space-y-1 rounded-md bg-muted/50 p-2">
    <p><strong>Local WebSocket research</strong> · Observation only. Times show when AlphaForge received a field or saw it change.
      {" "}Exchange update times remain unknown.</p>
    {!e ? <p>Field timing unavailable.</p> : <>
      <p>As of {time(e.as_of_ms)} IST · {e.continuous ? "Repeated observations on at least one field. Coverage varies by contract." : "Feed continuity unconfirmed. Local timing requires a continuous connection."}</p>
      <div className="grid gap-2 sm:grid-cols-2">
        {["oi", "delta"].map(field => <div key={field}>
          <strong>{field === "oi" ? "Open interest" : "Delta"}</strong>
          <div className="tabular-nums">Seen {e[field + "_seen"]}/{e.listed} · Last seen {time(e["last_" + field + "_seen_ms"])}</div>
          <div className="tabular-nums">Changed {e[field + "_changed"]}/{e.listed} · Last change {time(e["last_" + field + "_change_ms"])}</div>
        </div>)}
      </div>
    </>}
  </section>;
}

function DecisionCell({ name, row, optional }) {
  if (!row) return <td className="text-muted-foreground">{optional ? "No local decision" : "Strict only"}</td>;
  return <td title={row.reason}>
    <span className="mr-2 whitespace-nowrap font-mono text-muted-foreground">{time(row.decision_ms)}</span>{" "}
    {name === "S5" ? reasonText(row.reason) : label(row.reason)}
    {row.variant && <span className="ml-2 font-medium">{variantLabel(row.variant)}</span>}
    {row.signal_id && <span className="ml-2 break-all font-mono text-primary">{row.side} · {row.contract_key}</span>}
  </td>;
}

function ObservationSignals({ data, local = false }) {
  if (!data?.signals.length) return null;
  return <details className="rounded-md border border-border">
    <summary className="cursor-pointer p-2 font-medium">{local ? "Local WebSocket" : "Strict"} signals and IDs ({data.signals.length})</summary>
    <ul aria-label={local ? "Local WebSocket signals" : "Recorded signals"} className="max-h-56 divide-y divide-border overflow-auto">
      {[...data.signals].sort((a, b) => b.decision_ms - a.decision_ms).map(row => <li key={row.signal_id} className="p-2">
        <span className="font-mono">{time(row.decision_ms)} IST · {row.strategy} {row.side} · {row.contract_key}</span>
        {row.variant && <span className="ml-2 font-medium">{variantLabel(row.variant)}</span>}
        <span className="ml-2" title={row.reason}>{row.strategy === "S5" ? reasonText(row.reason) : label(row.reason)}</span>
        <div className="break-all font-mono text-muted-foreground">{row.signal_id}</div>
      </li>)}
    </ul>
  </details>;
}

function ObservationReport({ data }) {
  if (data.status === "DISABLED") return <p role="status">Recorded strategy observations are disabled.</p>;
  const strict = data.status === "OBSERVED" ? data : null;
  const localReport = validLocalReport(data) ? data.local : null;
  const local = localReport?.status === "OBSERVED" ? localReport : null;
  const expiry = strict?.expiry ?? local?.expiry;
  return <section aria-label="Recorded strategy observations" className="space-y-2 rounded-md border border-border p-2">
    {data.status === "EMPTY" && <p role="status">No strategy decisions recorded in strict mode for this session.</p>}
    {data.status === "UNAVAILABLE" && <p role="alert">Strategy observations are unavailable in strict mode. Try again.</p>}
    {(strict || local) && <div role="status" className="flex flex-wrap items-center gap-x-4 gap-y-1">
      <strong>{data.symbol} · {data.session} · {expiry ? "Expiry " + expiry : "Expiry unavailable"}</strong>
      {strict && <span>Strict through {time(strict.through_ms)} IST · Signals {strict.signals.length}</span>}
      {local && <span>Local through {time(local.through_ms)} IST · Signals {local.signals.length}</span>}
    </div>}
    {data.local != null && !localReport && <p role="alert">Local WebSocket observations failed validation and were hidden.</p>}
    {localReport?.status === "EMPTY" && <p role="status">No local WebSocket decisions recorded for this session.</p>}
    {localReport?.status === "UNAVAILABLE" && <p role="alert">Local WebSocket observations are unavailable.</p>}
    {local && <LocalEvidence evidence={local.evidence} />}
    {(strict || local) && <div className="overflow-x-auto">
      <table aria-label="Strategy decisions" className="w-full text-left [&_th]:p-2 [&_td]:p-2">
        <thead className="bg-muted text-muted-foreground"><tr>
          <th scope="col">Strategy</th>
          {strict && <th scope="col">Strict decision (IST)</th>}
          {local && <th scope="col">Local WebSocket decision (IST)</th>}
        </tr></thead>
        <tbody>{(strict ? STRATEGIES : localStrategies(local)).map(name => <tr key={name} className="border-t border-border">
          <th scope="row" className="font-medium"><span className="font-mono text-primary">{name}</span> {strategyNames[name]}</th>
          {strict && <DecisionCell name={name} row={strict.strategies[name]} />}
          {local && <DecisionCell name={name} row={local.strategies[name]} optional={name === "S6" && data.symbol === "SENSEX"} />}
        </tr>)}</tbody>
      </table>
    </div>}
    <ObservationSignals data={strict} />
    <ObservationSignals data={local} local />
  </section>;
}

function useRecordedRead(path, validate, symbol, session) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const request = useRef(null);
  useEffect(() => () => request.current?.abort(), []);
  function reset() {
    request.current?.abort();
    request.current = null;
    setData(null);
    setError("");
    setLoading(false);
  }
  async function check() {
    if (request.current || !validSessionDate(session)) return;
    reset();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    try {
      const { data: reply } = await apiClient.get("/option-engine/lab/" + path,
        { params: { symbol, session }, signal: controller.signal });
      if (controller.signal.aborted) return;
      if (reply?.status === "DISABLED" || validate(reply, symbol, session)) setData(reply);
      else setError("This report does not match the selected session or index.");
    } catch {
      if (!controller.signal.aborted) setError("Could not load recorded " + path + ". Try again.");
    } finally {
      if (!controller.signal.aborted) {
        request.current = null;
        setLoading(false);
      }
    }
  }
  return { data, loading, error, check, reset };
}

function RecordedCoverage() {
  const [symbol, setSymbol] = useState("NIFTY");
  const [session, setSession] = useState(() => tsToIstDate(Date.now()));
  const coverage = useRecordedRead("coverage", validCoverage, symbol, session);
  const observations = useRecordedRead("observations", validObservations, symbol, session);
  function reset() {
    coverage.reset();
    observations.reset();
  }
  return <details className="rounded-lg border border-border bg-card text-xs text-card-foreground">
    <summary className="cursor-pointer p-3 font-medium">Recorded current-expiry coverage and strategy observations
      <span className="ml-2 font-normal text-muted-foreground">S1–S6 · Observation only</span>
    </summary>
    <div className="space-y-3 border-t border-border p-3">
      <p className="text-muted-foreground">Check S5 opening coverage or review all six strategies for this session. Recorded observations are separate from replay and cannot place orders.</p>
      <div className="flex flex-wrap items-end gap-3">
        <label>Index<select aria-label="Coverage index" className={selectClass + " mt-1 block"} value={symbol}
          onChange={e => { reset(); setSymbol(e.target.value); }}>
          <option>NIFTY</option><option>SENSEX</option>
        </select></label>
        <label>Session (IST)<input type="date" aria-label="Coverage session" className={selectClass + " mt-1 block"} value={session}
          onChange={e => { reset(); setSession(e.target.value); }} /></label>
        <Button size="sm" variant="outline" disabled={coverage.loading || !validSessionDate(session)}
          onClick={coverage.check}>{coverage.loading ? "Checking…" : "Check coverage"}</Button>
        <Button size="sm" variant="outline" disabled={observations.loading || !validSessionDate(session)}
          onClick={observations.check}>{observations.loading ? "Loading…" : "Load observations"}</Button>
      </div>
      {observations.error && <p role="alert" className="text-destructive">{observations.error}</p>}
      {observations.data && <ObservationReport data={observations.data} />}
      {coverage.error && <p role="alert" className="text-destructive">{coverage.error}</p>}
      {coverage.data && <CoverageReport data={coverage.data} />}
    </div>
  </details>;
}

export default function AstraLab() {
  const [query, setQuery] = useSearchParams();
  const [initial] = useState(restore);
  const [run, setRun] = useState(initial.saved);
  const [tape, setTape] = useState(run?.tape);
  const [settings, setSettings] = useState(run?.settings || DEFAULTS);
  const stamps = useMemo(() => tape ? clocks(tape) : [], [tape]);
  const [cursor, setCursor] = useState(() => run && run.result.through_ms !== stamps.at(-1) ? String(run.result.through_ms) : "");
  const [warning, setWarning] = useState(initial.warning || "");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState("");
  const request = useRef(null);
  const file = useRef(null);
  useEffect(() => () => request.current?.abort(), []);

  const selected = query.get("event");
  const missing = selected !== null && (query.getAll("event").length !== 1 || !run?.result.receipts.some(row => row.id === selected));
  const until = cursor ? Number(cursor) : stamps.at(-1);
  const ready = validSettings(settings);
  const current = !missing && tape && run?.tape === tape && run.result.through_ms === until &&
    JSON.stringify(settings) === JSON.stringify(run.settings);

  function select(id) {
    const next = new URLSearchParams(query);
    if (id == null) next.delete("event");
    else {
      for (const key of ["live", "symbol", "session"]) next.delete(key);
      next.set("event", id);
    }
    setQuery(next, { replace: true });
  }

  // The lane never starts a read, simulation or storage write on mount.
  async function load(action, selectedFile) {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    const { signal } = controller;
    setLoading(action === "run" ? "Running replay…" : "Loading tape…");
    setError("");
    try {
      if (action === "run") {
        if (!tape || !ready || !stamps.includes(until)) return;
        const body = { tape, settings, ...(cursor ? { as_of_ms: until } : {}) };
        const { data } = await apiClient.post("/option-engine/lab/replay", body, { signal });
        if (signal.aborted) return;
        if (!validResult(data, tape, until)) {
          setError("Replay did not verify against this session and cutoff. No new results saved.");
          return;
        }
        const bundle = { result: data, tape, settings };
        setRun(bundle);
        setWarning(save(bundle));
      } else {
        if (selectedFile?.size > MAX_BYTES) {
          setError("Choose a JSON tape up to 2 MiB.");
          return;
        }
        const sample = action === "sample";
        const source = sample ? (await apiClient.get("/option-engine/lab/sample", { signal })).data
          : JSON.parse(await readFile(selectedFile, signal));
        if (signal.aborted) return;
        const archive = !sample && source?.schema === ARCHIVE;
        const next = archive ? source.tape : source;
        if (!validTape(next) || !fits(JSON.stringify(next)) || (sample && next.synthetic !== true)) {
          setError("Invalid tape. Use astra-tape-v1 JSON up to 2 MiB with decision times in the selected IST session.");
          return;
        }
        if (archive && (!validSettings(source.settings) || !clocks(next).includes(source.as_of_ms))) {
          setError("Invalid journal settings or decision time.");
          return;
        }
        // Recompute archived receipts through the original cutoff. Never trust imported outcomes.
        if (archive) setSettings(source.settings);
        setTape(next);
        setCursor(archive ? String(source.as_of_ms) : "");
      }
      if (selected !== null) select(null);
    } catch (err) {
      if (signal.aborted) return;
      const detail = err.response?.data?.detail;
      setError(text(detail) ? detail : action === "file" ? "Could not read the JSON tape. Check its format."
        : action === "run" ? "Replay failed. Check the tape and settings, then retry." : "Could not load the synthetic sample.");
    } finally {
      if (!signal.aborted) {
        request.current = null;
        setLoading("");
      }
    }
  }

  function clear() {
    setRun(null);
    setTape(null);
    setSettings(DEFAULTS);
    setCursor("");
    setWarning("");
    setError("");
    select(null);
    try {
      window.localStorage.removeItem(KEY);
      window.dispatchEvent(new Event("astra-replay-changed"));
    } catch {
      setWarning("Browser storage is unavailable. A saved replay may remain on this device.");
    }
  }

  return <>
  <AstraLiveJournal names={strategyNames} />
  <section aria-label="ASTRA Replay" aria-busy={!!loading} className="min-w-0 overflow-hidden rounded-lg border border-border bg-card text-xs text-card-foreground">
    <header className="flex flex-wrap items-center gap-2 border-b border-border bg-muted/30 px-4 py-3">
      <FlaskConical size={17} className="text-primary" />
      <h2 className="text-sm font-semibold">ASTRA Replay</h2>
      <span className="rounded border border-primary/40 bg-primary/10 px-2 py-0.5 text-primary">Simulation only</span>
      {tape?.synthetic && <strong className="text-warning">Synthetic sample</strong>}
      <span className="text-muted-foreground">Offline research · No account access or orders</span>
      <a href="/charts" className="ml-auto inline-flex items-center gap-1 font-medium text-primary hover:underline"><LineChart size={14} /> Charts</a>
    </header>
    <fieldset disabled={!!loading} className="min-w-0 space-y-3 border-b border-border p-4">
      <legend className="sr-only">Replay inputs</legend>
      <div className="flex flex-wrap items-center gap-2">
        <input ref={file} className="hidden" type="file" accept=".json,application/json" aria-label="Local JSON tape"
          onChange={e => {
            const selectedFile = e.target.files?.[0];
            e.target.value = "";
            if (selectedFile) load("file", selectedFile);
          }} />
        <Button size="sm" variant="outline" onClick={() => file.current?.click()}><FileJson />Open JSON</Button>
        <Button size="sm" variant="outline" onClick={() => load("sample")}>Load synthetic sample</Button>
        {tape && <span className="font-mono text-muted-foreground">{tape.session} IST · {tape.events.length} inputs · {stamps.length} decision times</span>}
        <Button size="sm" variant="ghost" className="ml-auto" onClick={clear}><Trash2 />Clear replay</Button>
      </div>
      <ReplaySettings settings={settings} setSettings={setSettings} />
      <div className="flex flex-wrap items-end gap-3">
        <label className="space-y-1"><span className="block text-muted-foreground">Replay through (IST)</span>
          <select className={selectClass} value={cursor} onChange={e => setCursor(e.target.value)} disabled={!tape}>
            <option value="">Full tape</option>
            {stamps.map(ms => <option key={ms} value={ms}>{time(ms)}</option>)}
          </select>
        </label>
        <Button size="sm" disabled={!tape || !ready || !!loading} onClick={() => load("run")}><Play />Run replay</Button>
        {current && <Button size="sm" variant="outline" onClick={() => exportJournal(run)}
          title="Save inputs, settings and journal. Opening an archive reloads inputs only.">Export journal</Button>}
        <span className="max-w-xl self-end pb-1 text-muted-foreground">
          {!ready ? "Select a strategy and check numeric settings and time windows."
            : loading || (run && !current && !missing ? "Inputs changed. Run again to update this view."
              : current && !warning ? "Replay saved in this browser." : "Open a tape or journal (up to 2 MiB) or load the sample. Run replay sends inputs to the local simulator.")}
        </span>
      </div>
    </fieldset>
    <div role="status" className="sr-only">{loading || (current ? "Replay ready." : "Waiting for replay.")}</div>
    {warning && <p role="status" className="px-4 py-2 text-warning">{warning}</p>}
    {error && <p role="alert" className="px-4 py-2 text-destructive">{error}</p>}
    {missing && <p role="alert" className="flex flex-wrap items-center gap-2 px-4 py-3 text-destructive">
      Linked event unavailable in the saved replay.
      <Button size="sm" variant="outline" onClick={() => select(null)}>Dismiss link</Button>
    </p>}
    {current && <>
      <ReplaySummary result={run.result} />
      <ReplayJournal receipts={run.result.receipts} selected={selected} select={select} />
    </>}
  </section>
  <RecordedCoverage />
  </>;
}
